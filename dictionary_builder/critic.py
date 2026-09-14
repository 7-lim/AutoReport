"""Agent Critique + boucle de correction Linguiste <-> Critique.

Le Critique ne fait aucun appel LLM : c'est un ensemble de controles de
coherence sur le dictionnaire assemble (memes deux niveaux que le garde-fou de
`nlu/validation.py` : "erreur" bloquant, "avertissement" non bloquant).

Les problemes marques `corrigible=True` (libelle/description manquants) peuvent
etre resolus par un nouveau passage du Linguiste ; `boucle_correction` fait cet
aller-retour jusqu'a stabilisation ou budget de tours epuise. Les problemes
structurels (DAX invalide, relation cassee...) viennent de l'inventaire
deterministe : le Linguiste ne peut pas les corriger, ils restent dans le
rapport final pour revue humaine.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from nlu.config import Settings, load_settings
from dictionary_builder.enrich import assembler_dictionnaire, enrichir_table
from dictionary_builder.model_reader import InventaireModele
from dictionary_builder.profiler import ProfilTable
from dictionary_builder.schema import DictionnaireDico, DimensionDico, MesureDico, ValeurDico

NIVEAU_ERREUR = "erreur"
NIVEAU_AVERTISSEMENT = "avertissement"


@dataclass(frozen=True)
class ProblemeCritique:
    niveau: str
    chemin: str
    message: str
    table: str | None = None
    champ: str | None = None  # champ/mesure en cause (nom reel), pour cibler une correction
    corrigible: bool = False  # True si un nouveau passage du Linguiste peut le resoudre

    def __str__(self) -> str:  # pragma: no cover - confort d'affichage
        return f"[{self.niveau}] {self.chemin} : {self.message}"


@dataclass
class ResultatCritique:
    dico: DictionnaireDico
    problemes: list[ProblemeCritique] = field(default_factory=list)
    tours: int = 1

    @property
    def erreurs(self) -> list[ProblemeCritique]:
        return [p for p in self.problemes if p.niveau == NIVEAU_ERREUR]

    @property
    def avertissements(self) -> list[ProblemeCritique]:
        return [p for p in self.problemes if p.niveau == NIVEAU_AVERTISSEMENT]

    @property
    def ok(self) -> bool:
        return not self.erreurs

    def corrigibles_par_table(self) -> dict[str, set[str]]:
        out: dict[str, set[str]] = {}
        for p in self.problemes:
            if p.corrigible and p.table and p.champ:
                out.setdefault(p.table, set()).add(p.champ)
        return out


# --------------------------------------------------------------------------- #
# Controles individuels
# --------------------------------------------------------------------------- #
def _refs_dax(expr: str | None) -> list[str]:
    return re.findall(r"\[([^\]]+)\]", expr or "")


def _verifier_alias_uniques(dico: DictionnaireDico) -> list[ProblemeCritique]:
    """Un alias qui pointe vers 2 concepts differents casse la reconciliation
    (nlu/binding.py) : impossible de savoir lequel il designe."""
    proprietaire: dict[str, tuple[str, str]] = {}
    problemes: list[ProblemeCritique] = []
    for d in dico.dimensions:
        for a in {d.champ, *d.alias}:
            cle = a.strip().lower()
            if not cle:
                continue
            avant = proprietaire.get(cle)
            if avant and avant != (d.table, d.champ):
                problemes.append(ProblemeCritique(
                    NIVEAU_ERREUR, f"alias[{a!r}]",
                    f"alias ambigu : partage entre {avant} et {(d.table, d.champ)}",
                ))
            else:
                proprietaire[cle] = (d.table, d.champ)
    for m in dico.mesures:
        for a in {m.cle, *m.alias}:
            cle = a.strip().lower()
            if not cle:
                continue
            avant = proprietaire.get(cle)
            if avant and avant != (m.table, m.cle):
                problemes.append(ProblemeCritique(
                    NIVEAU_ERREUR, f"alias[{a!r}]",
                    f"alias ambigu : partage entre {avant} et {(m.table, m.cle)}",
                ))
            else:
                proprietaire[cle] = (m.table, m.cle)
    return problemes


def _verifier_completude(dico: DictionnaireDico) -> list[ProblemeCritique]:
    problemes: list[ProblemeCritique] = []
    for d in dico.dimensions:
        manque = [n for n, v in (("libelle", d.libelle), ("description", d.description)) if not v.strip()]
        if manque:
            problemes.append(ProblemeCritique(
                NIVEAU_AVERTISSEMENT, f"{d.table}.{d.champ}",
                f"{', '.join(manque)} manquant(s)", table=d.table, champ=d.champ, corrigible=True,
            ))
    for m in dico.mesures:
        if not m.description.strip():
            problemes.append(ProblemeCritique(
                NIVEAU_AVERTISSEMENT, f"{m.table}.{m.cle}",
                "description manquante", table=m.table, champ=m.nom, corrigible=True,
            ))
    return problemes


def _verifier_valeurs_enumerees(dico: DictionnaireDico) -> list[ProblemeCritique]:
    problemes = []
    for d in dico.dimensions:
        if d.type in {"categoriel", "booleen"} and not d.valeurs:
            problemes.append(ProblemeCritique(
                NIVEAU_AVERTISSEMENT, f"{d.table}.{d.champ}",
                f"type {d.type!r} sans aucune valeur enumeree", table=d.table, champ=d.champ,
            ))
    return problemes


def _verifier_derive(dico: DictionnaireDico) -> list[ProblemeCritique]:
    problemes = []
    for d in dico.dimensions:
        if not d.derive:
            continue
        if not (d.definition_dax or "").strip():
            problemes.append(ProblemeCritique(
                NIVEAU_ERREUR, f"{d.table}.{d.champ}",
                "colonne derivee sans definition_dax : impossible a creer dans le modele",
                table=d.table, champ=d.champ,
            ))
        if not d.colonnes_sources:
            problemes.append(ProblemeCritique(
                NIVEAU_AVERTISSEMENT, f"{d.table}.{d.champ}",
                "colonne derivee sans colonnes_sources identifiees", table=d.table, champ=d.champ,
            ))
    return problemes


def _verifier_dax(dico: DictionnaireDico) -> list[ProblemeCritique]:
    """Toute reference [Machin] d'une formule DAX doit resoudre a une colonne de
    la meme table ou a une mesure existante."""
    colonnes_par_table: dict[str, set[str]] = {}
    for d in dico.dimensions:
        colonnes_par_table.setdefault(d.table, set()).add(d.champ)
    noms_mesures = {m.nom for m in dico.mesures}

    problemes: list[ProblemeCritique] = []

    def _vues(table: str, expr: str | None, chemin: str, champ: str) -> None:
        refs = _refs_dax(expr)
        connues = colonnes_par_table.get(table, set()) | noms_mesures
        inconnues = [r for r in refs if r not in connues]
        if inconnues:
            problemes.append(ProblemeCritique(
                NIVEAU_ERREUR, chemin,
                f"references DAX non resolues dans la table {table!r} : {inconnues}",
                table=table, champ=champ,
            ))

    for d in dico.dimensions:
        if d.derive:
            _vues(d.table, d.definition_dax, f"{d.table}.{d.champ}.definition_dax", d.champ)
    for m in dico.mesures:
        _vues(m.table, m.definition_dax, f"{m.table}.{m.cle}.definition_dax", m.nom)
    return problemes


def _verifier_tables(dico: DictionnaireDico) -> list[ProblemeCritique]:
    problemes = []
    for t in dico.modele_semantique.tables:
        a_identifiant = any(
            d.table == t.nom and d.type == "identifiant" for d in dico.dimensions
        )
        if not t.cle and not a_identifiant:
            problemes.append(ProblemeCritique(
                NIVEAU_AVERTISSEMENT, f"tables.{t.nom}",
                "aucune cle identifiee pour cette table", table=t.nom,
            ))
    return problemes


def _verifier_relations(
    dico: DictionnaireDico, profils: dict[str, ProfilTable] | None
) -> list[ProblemeCritique]:
    problemes: list[ProblemeCritique] = []
    noms_tables = dico.noms_tables()

    def _colonnes(table: str) -> set[str]:
        cols = {d.champ for d in dico.dimensions_de(table)}
        t = next((x for x in dico.modele_semantique.tables if x.nom == table), None)
        if t and t.cle:
            cols.add(t.cle)
        return cols

    for i, r in enumerate(dico.modele_semantique.relations):
        base = f"relations[{i}]"
        if r.de not in noms_tables:
            problemes.append(ProblemeCritique(NIVEAU_ERREUR, base, f"table 'de' inconnue : {r.de!r}"))
            continue
        if r.vers not in noms_tables:
            problemes.append(ProblemeCritique(NIVEAU_ERREUR, base, f"table 'vers' inconnue : {r.vers!r}"))
            continue
        if r.colonne_de not in _colonnes(r.de):
            problemes.append(ProblemeCritique(
                NIVEAU_ERREUR, base, f"colonne_de {r.colonne_de!r} absente de {r.de!r}", table=r.de,
            ))
        if r.colonne_vers not in _colonnes(r.vers):
            problemes.append(ProblemeCritique(
                NIVEAU_ERREUR, base, f"colonne_vers {r.colonne_vers!r} absente de {r.vers!r}", table=r.vers,
            ))
        if profils and r.vers in profils and r.colonne_vers in profils[r.vers].colonnes:
            pc = profils[r.vers].colonnes[r.colonne_vers]
            n_remplies = pc.n_lignes - pc.n_vides
            if n_remplies and pc.n_distinct != n_remplies:
                problemes.append(ProblemeCritique(
                    NIVEAU_AVERTISSEMENT, base,
                    f"{r.vers}.{r.colonne_vers} n'est pas unique (cote '1' attendu) : "
                    f"{pc.n_distinct} valeurs distinctes pour {n_remplies} lignes",
                    table=r.vers,
                ))
    return problemes


def _verifier_types_profils(
    dico: DictionnaireDico, profils: dict[str, ProfilTable] | None
) -> list[ProblemeCritique]:
    if not profils:
        return []
    problemes = []
    for d in dico.dimensions:
        p = profils.get(d.table)
        if not p or d.champ not in p.colonnes:
            continue
        attendu = p.colonnes[d.champ].nature
        if d.type != attendu:
            problemes.append(ProblemeCritique(
                NIVEAU_AVERTISSEMENT, f"{d.table}.{d.champ}.type",
                f"type {d.type!r} incoherent avec le profil des donnees ({attendu!r})",
                table=d.table, champ=d.champ,
            ))
    return problemes


# --------------------------------------------------------------------------- #
# API
# --------------------------------------------------------------------------- #
def critiquer(
    dico: DictionnaireDico, profils: dict[str, ProfilTable] | None = None
) -> ResultatCritique:
    problemes: list[ProblemeCritique] = []
    problemes += _verifier_tables(dico)
    problemes += _verifier_alias_uniques(dico)
    problemes += _verifier_completude(dico)
    problemes += _verifier_valeurs_enumerees(dico)
    problemes += _verifier_derive(dico)
    problemes += _verifier_dax(dico)
    problemes += _verifier_relations(dico, profils)
    problemes += _verifier_types_profils(dico, profils)
    return ResultatCritique(dico=dico, problemes=problemes)


def _reinjecter(dico: DictionnaireDico, table: str, enr) -> None:
    """Complete en place les champs vides de `table` avec la reponse du Linguiste
    (ne remplace jamais un contenu deja present)."""
    par_champ = {c.nom: c for c in enr.champs}
    for d in dico.dimensions:
        if d.table != table:
            continue
        e = par_champ.get(d.champ)
        if e is None:
            continue
        if not d.libelle.strip() and e.libelle:
            d.libelle = e.libelle
        if not d.description.strip() and e.description:
            d.description = e.description
        if not d.synonymes and e.synonymes:
            d.synonymes = list(e.synonymes)
        if len(d.alias) <= 1 and e.alias:
            d.alias = list(dict.fromkeys([d.champ, *e.alias]))
        if not d.valeurs and e.valeurs:
            d.valeurs = [ValeurDico(source=v.source, libelle=v.libelle) for v in e.valeurs]

    par_mesure = {m.nom: m for m in enr.mesures}
    for m in dico.mesures:
        if m.table != table:
            continue
        e = par_mesure.get(m.nom)
        if e is None:
            continue
        if not m.description.strip() and e.description:
            m.description = e.description
        if not m.synonymes and e.synonymes:
            m.synonymes = list(e.synonymes)


def boucle_correction(
    inv: InventaireModele,
    profils: dict[str, ProfilTable],
    *,
    nom_modele: str = "",
    langue_donnees: str = "fr",
    settings: Settings | None = None,
    offline: bool | None = None,
    max_tours: int = 2,
    trace: dict | None = None,
) -> ResultatCritique:
    """Assemble le dictionnaire puis fait dialoguer Linguiste et Critique jusqu'a
    stabilisation (plus aucun probleme corrigible) ou `max_tours` atteint.

    S'arrete aussi des qu'un tour n'ameliore plus rien (utile en hors-ligne : le
    stub est deterministe, reessayer ne change jamais le resultat)."""
    settings = settings or load_settings()
    dico = assembler_dictionnaire(
        inv, profils, nom_modele=nom_modele, langue_donnees=langue_donnees,
        settings=settings, offline=offline, trace=trace,
    )
    res = critiquer(dico, profils)

    tour = 1
    while tour < max_tours:
        cibles = res.corrigibles_par_table()
        if not cibles:
            break
        nb_avant = len(res.problemes)

        for nom_table, champs in cibles.items():
            t = inv.table(nom_table)
            if t is None:
                continue
            role = next(
                (x.role for x in dico.modele_semantique.tables if x.nom == nom_table), "fait"
            )
            retour = [f"'{c}' : libelle/description manquant, a completer" for c in sorted(champs)]
            enr = enrichir_table(
                t, profils.get(nom_table), role=role, langue_donnees=langue_donnees,
                settings=settings, offline=offline, trace=trace, retour_critique=retour,
            )
            _reinjecter(dico, nom_table, enr)

        tour += 1
        res = critiquer(dico, profils)
        res.tours = tour
        if len(res.problemes) >= nb_avant:  # aucune amelioration -> stagnation
            break

    res.tours = tour
    return res
