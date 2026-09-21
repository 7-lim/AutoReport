"""Agent Critique et boucle de correction Linguiste-Critique."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from nlu.config import Settings, load_settings
from dictionary_builder.enrich import assembler_dictionnaire, enrichir_table
from dictionary_builder.model_reader import InventaireModele
from dictionary_builder.profiler import ProfilTable
from dictionary_builder.schema import DictionnaireDico, ValeurDico

NIVEAU_ERREUR = "erreur"
NIVEAU_AVERTISSEMENT = "avertissement"


@dataclass(frozen=True)
class ProblemeCritique:
    niveau: str
    chemin: str
    message: str
    table: str | None = None
    champ: str | None = None
    corrigible: bool = False

    def __str__(self) -> str:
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


def _refs_dax(expr: str | None) -> list[str]:
    return re.findall(r"\[([^\]]+)\]", expr or "")


def _verifier_alias_uniques(dico: DictionnaireDico) -> list[ProblemeCritique]:
    proprietaire: dict[str, tuple[str, str]] = {}
    problemes: list[ProblemeCritique] = []
    for d in dico.dimensions:
        for alias in {d.champ, *d.alias}:
            cle = alias.strip().lower()
            if not cle:
                continue
            avant = proprietaire.get(cle)
            # Un meme champ peut exister dans plusieurs tables reliees
            # (`customer_id`, `telecom_partner`). Seuls les alias de concepts
            # differents restent ambigus.
            if avant and avant[1] != d.champ:
                problemes.append(ProblemeCritique(
                    NIVEAU_ERREUR, f"alias[{alias!r}]",
                    f"alias ambigu : partage entre {avant} et {(d.table, d.champ)}",
                ))
            else:
                proprietaire[cle] = (d.table, d.champ)
    for m in dico.mesures:
        for alias in {m.cle, *m.alias}:
            cle = alias.strip().lower()
            if not cle:
                continue
            avant = proprietaire.get(cle)
            if avant and avant[1] != m.cle:
                problemes.append(ProblemeCritique(
                    NIVEAU_ERREUR, f"alias[{alias!r}]",
                    f"alias ambigu : partage entre {avant} et {(m.table, m.cle)}",
                ))
            else:
                proprietaire[cle] = (m.table, m.cle)
    return problemes


def _verifier_completude(dico: DictionnaireDico) -> list[ProblemeCritique]:
    problemes: list[ProblemeCritique] = []
    for d in dico.dimensions:
        manque = [nom for nom, valeur in (("libelle", d.libelle), ("description", d.description))
                  if not valeur.strip()]
        if manque:
            problemes.append(ProblemeCritique(
                NIVEAU_AVERTISSEMENT, f"{d.table}.{d.champ}",
                f"{', '.join(manque)} manquant(s)", table=d.table, champ=d.champ,
                corrigible=True,
            ))
    for m in dico.mesures:
        if not m.description.strip():
            problemes.append(ProblemeCritique(
                NIVEAU_AVERTISSEMENT, f"{m.table}.{m.cle}",
                "description manquante", table=m.table, champ=m.nom, corrigible=True,
            ))
    return problemes


def _verifier_valeurs_enumerees(dico: DictionnaireDico) -> list[ProblemeCritique]:
    return [
        ProblemeCritique(
            NIVEAU_AVERTISSEMENT, f"{d.table}.{d.champ}",
            f"type {d.type!r} sans aucune valeur enumeree",
            table=d.table, champ=d.champ,
        )
        for d in dico.dimensions
        if d.type in {"categoriel", "booleen"} and not d.valeurs
    ]


def _verifier_derive(dico: DictionnaireDico) -> list[ProblemeCritique]:
    problemes: list[ProblemeCritique] = []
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
                "colonne derivee sans colonnes_sources identifiees",
                table=d.table, champ=d.champ,
            ))
    return problemes


def _verifier_dax(dico: DictionnaireDico) -> list[ProblemeCritique]:
    colonnes_par_table: dict[str, set[str]] = {}
    for d in dico.dimensions:
        colonnes_par_table.setdefault(d.table, set()).add(d.champ)
    noms_mesures = {m.nom for m in dico.mesures}
    problemes: list[ProblemeCritique] = []

    def verifier(table: str, expression: str | None, chemin: str, champ: str) -> None:
        connues = colonnes_par_table.get(table, set()) | noms_mesures
        inconnues = [ref for ref in _refs_dax(expression) if ref not in connues]
        if inconnues:
            problemes.append(ProblemeCritique(
                NIVEAU_ERREUR, chemin,
                f"references DAX non resolues dans la table {table!r} : {inconnues}",
                table=table, champ=champ,
            ))

    for d in dico.dimensions:
        if d.derive:
            verifier(d.table, d.definition_dax, f"{d.table}.{d.champ}.definition_dax", d.champ)
    for m in dico.mesures:
        verifier(m.table, m.definition_dax, f"{m.table}.{m.cle}.definition_dax", m.nom)
    return problemes


def _verifier_tables(dico: DictionnaireDico) -> list[ProblemeCritique]:
    return [
        ProblemeCritique(
            NIVEAU_AVERTISSEMENT, f"tables.{t.nom}",
            "aucune cle identifiee pour cette table", table=t.nom,
        )
        for t in dico.modele_semantique.tables
        if not t.cle and not any(
            d.table == t.nom and d.type == "identifiant" for d in dico.dimensions
        )
    ]


def _verifier_relations(
    dico: DictionnaireDico, profils: dict[str, ProfilTable] | None
) -> list[ProblemeCritique]:
    problemes: list[ProblemeCritique] = []
    noms_tables = dico.noms_tables()

    def colonnes(table: str) -> set[str]:
        noms = {d.champ for d in dico.dimensions_de(table)}
        table_dico = next((t for t in dico.modele_semantique.tables if t.nom == table), None)
        if table_dico and table_dico.cle:
            noms.add(table_dico.cle)
        return noms

    for index, relation in enumerate(dico.modele_semantique.relations):
        chemin = f"relations[{index}]"
        if relation.de not in noms_tables:
            problemes.append(ProblemeCritique(
                NIVEAU_ERREUR, chemin, f"table 'de' inconnue : {relation.de!r}",
            ))
            continue
        if relation.vers not in noms_tables:
            problemes.append(ProblemeCritique(
                NIVEAU_ERREUR, chemin, f"table 'vers' inconnue : {relation.vers!r}",
            ))
            continue
        if relation.colonne_de not in colonnes(relation.de):
            problemes.append(ProblemeCritique(
                NIVEAU_ERREUR, chemin, f"colonne_de {relation.colonne_de!r} absente de {relation.de!r}",
                table=relation.de,
            ))
        if relation.colonne_vers not in colonnes(relation.vers):
            problemes.append(ProblemeCritique(
                NIVEAU_ERREUR, chemin,
                f"colonne_vers {relation.colonne_vers!r} absente de {relation.vers!r}",
                table=relation.vers,
            ))
        if profils and relation.vers in profils and relation.colonne_vers in profils[relation.vers].colonnes:
            profil = profils[relation.vers].colonnes[relation.colonne_vers]
            remplis = profil.n_lignes - profil.n_vides
            if remplis and profil.n_distinct != remplis:
                problemes.append(ProblemeCritique(
                    NIVEAU_AVERTISSEMENT, chemin,
                    f"{relation.vers}.{relation.colonne_vers} n'est pas unique "
                    f"(cote '1' attendu) : {profil.n_distinct} valeurs distinctes pour {remplis} lignes",
                    table=relation.vers,
                ))
    return problemes


def _verifier_types_profils(
    dico: DictionnaireDico, profils: dict[str, ProfilTable] | None
) -> list[ProblemeCritique]:
    if not profils:
        return []
    problemes: list[ProblemeCritique] = []
    for d in dico.dimensions:
        profil = profils.get(d.table)
        if not profil or d.champ not in profil.colonnes:
            continue
        attendu = profil.colonnes[d.champ].nature
        if d.type != attendu:
            problemes.append(ProblemeCritique(
                NIVEAU_AVERTISSEMENT, f"{d.table}.{d.champ}.type",
                f"type {d.type!r} incoherent avec le profil des donnees ({attendu!r})",
                table=d.table, champ=d.champ,
            ))
    return problemes


def critiquer(
    dico: DictionnaireDico, profils: dict[str, ProfilTable] | None = None
) -> ResultatCritique:
    problemes: list[ProblemeCritique] = []
    for controle in (
        _verifier_tables,
        _verifier_alias_uniques,
        _verifier_completude,
        _verifier_valeurs_enumerees,
        _verifier_derive,
        _verifier_dax,
    ):
        problemes.extend(controle(dico))
    problemes.extend(_verifier_relations(dico, profils))
    problemes.extend(_verifier_types_profils(dico, profils))
    return ResultatCritique(dico=dico, problemes=problemes)


def _reinjecter(dico: DictionnaireDico, table: str, enrichissement) -> None:
    par_champ = {champ.nom: champ for champ in enrichissement.champs}
    for dimension in dico.dimensions:
        if dimension.table != table:
            continue
        source = par_champ.get(dimension.champ)
        if source is None:
            continue
        if not dimension.libelle.strip() and source.libelle:
            dimension.libelle = source.libelle
        if not dimension.description.strip() and source.description:
            dimension.description = source.description
        if not dimension.synonymes and source.synonymes:
            dimension.synonymes = list(source.synonymes)
        if len(dimension.alias) <= 1 and source.alias:
            dimension.alias = list(dict.fromkeys([dimension.champ, *source.alias]))
        if not dimension.valeurs and source.valeurs:
            dimension.valeurs = [
                ValeurDico(source=v.source, libelle=v.libelle) for v in source.valeurs
            ]

    par_mesure = {mesure.nom: mesure for mesure in enrichissement.mesures}
    for mesure in dico.mesures:
        if mesure.table != table:
            continue
        source = par_mesure.get(mesure.nom)
        if source and not mesure.description.strip() and source.description:
            mesure.description = source.description
        if source and not mesure.synonymes and source.synonymes:
            mesure.synonymes = list(source.synonymes)


def boucle_correction(
    inv: InventaireModele,
    profils: dict[str, ProfilTable],
    *,
    nom_modele: str = "",
    langue_donnees: str = "fr",
    settings: Settings | None = None,
    max_tours: int = 2,
    trace: dict | None = None,
) -> ResultatCritique:
    if max_tours < 1:
        raise ValueError("max_tours doit etre au moins egal a 1")
    settings = settings or load_settings()
    dico = assembler_dictionnaire(
        inv, profils, nom_modele=nom_modele, langue_donnees=langue_donnees,
        settings=settings, trace=trace,
    )
    resultat = critiquer(dico, profils)
    tour = 1
    while tour < max_tours:
        cibles = resultat.corrigibles_par_table()
        if not cibles:
            break
        nb_avant = len(resultat.problemes)
        for nom_table, champs in cibles.items():
            table = inv.table(nom_table)
            if table is None:
                continue
            role = next(
                (t.role for t in dico.modele_semantique.tables if t.nom == nom_table),
                "fait",
            )
            retour = [
                f"'{champ}' : libelle/description manquant, a completer"
                for champ in sorted(champs)
            ]
            enrichissement = enrichir_table(
                table, profils.get(nom_table), role=role, langue_donnees=langue_donnees,
                settings=settings, trace=trace,
                retour_critique=retour,
            )
            _reinjecter(dico, nom_table, enrichissement)
        tour += 1
        resultat = critiquer(dico, profils)
        resultat.tours = tour
        if len(resultat.problemes) >= nb_avant:
            break
    resultat.tours = tour
    return resultat
