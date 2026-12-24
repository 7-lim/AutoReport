"""Reconciliation : concepts canoniques du dictionnaire <-> champs reels d'un modele.

Probleme resolu : le nom technique d'un meme concept change d'une table / d'un
dataset a l'autre (ex. `charges_mensuelles` vs `prix` vs `prix_eur`). Le pipeline
NLU raisonne sur des cles canoniques ; cette couche fait le pont avec les vrais
noms de colonnes / mesures du modele que l'utilisateur a ouvert dans Power BI
Desktop, pour que la generation du rapport reference les bons noms.

Strategie de rapprochement, par concept :
  1. exact      : un nom canonique/alias == un champ reel (sensible a la casse) ;
  2. normalise  : egalite apres minuscule, sans accents ni separateurs (_ - . espace) ;
  3. approche   : similarite textuelle (difflib) >= seuil ;
  4. absent     : aucun rapprochement.

Sont remontes : les concepts non resolus, les rapprochements approches, les
ambiguites (plusieurs champs reels plausibles) et les collisions (deux concepts
vers le meme champ reel).
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path
from typing import Iterable, Literal

from nlu.dictionary import DataDictionary, load_dictionary, normaliser

Genre = Literal["dimension", "mesure"]

METHODE_EXACT = "exact"
METHODE_ALIAS = "alias"
METHODE_NORMALISE = "normalise"
METHODE_APPROCHE = "approche"
METHODE_ABSENT = "absent"

SEUIL_APPROCHE = 0.84
ECART_AMBIGUITE = 0.06


def _norme_technique(nom: str) -> str:
    """Normalisation pour comparer des noms techniques : minuscule, sans accents,
    sans separateurs."""
    base = normaliser(nom)
    for sep in ("_", "-", ".", " ", "/"):
        base = base.replace(sep, "")
    return base


@dataclass(frozen=True)
class Correspondance:
    cle: str                       # cle canonique du dictionnaire
    genre: Genre
    nom_reel: str | None           # nom dans le modele cible, ou None
    methode: str                   # METHODE_*
    score: float                   # 1.0 = exact ; < 1 = approche
    candidats: tuple[str, ...] = ()  # autres champs reels plausibles (ambiguite)

    @property
    def resolue(self) -> bool:
        return self.nom_reel is not None

    @property
    def ambigue(self) -> bool:
        return bool(self.candidats)


@dataclass
class Binding:
    correspondances: dict[str, Correspondance]
    champs_reels: tuple[str, ...]
    champs_non_utilises: tuple[str, ...]
    collisions: dict[str, tuple[str, ...]]  # nom_reel -> cles canoniques en conflit

    def nom_reel(self, cle: str) -> str | None:
        c = self.correspondances.get(cle)
        return c.nom_reel if c else None

    def non_resolues(self) -> list[Correspondance]:
        return [c for c in self.correspondances.values() if not c.resolue]

    def approximatives(self) -> list[Correspondance]:
        return [c for c in self.correspondances.values() if c.methode == METHODE_APPROCHE]

    def ambigues(self) -> list[Correspondance]:
        return [c for c in self.correspondances.values() if c.ambigue]

    @property
    def ok(self) -> bool:
        """Vrai si tous les concepts demandes sont resolus, sans collision."""
        return not self.non_resolues() and not self.collisions


class BindingIncomplet(RuntimeError):
    """Un concept utilise par la spec n'a pas pu etre rapproche du modele."""


# --------------------------------------------------------------------------- #
def _concepts(dico: DataDictionary):
    """Iterateur (cle, genre, noms_techniques) sur dimensions puis mesures."""
    for d in dico.dimensions:
        yield d.champ, "dimension", d.noms_techniques()
    for m in dico.mesures:
        yield m.cle, "mesure", m.noms_techniques()


def _rapprocher(
    cle: str,
    genre: Genre,
    noms: tuple[str, ...],
    reels: list[str],
    reels_normes: dict[str, str],
    *,
    seuil: float,
    ecart: float,
) -> Correspondance:
    reels_set = set(reels)

    # 1. exact (casse comprise)
    exacts = [n for n in noms if n in reels_set]
    if exacts:
        choisi = exacts[0]
        methode = METHODE_EXACT if choisi == cle else METHODE_ALIAS
        autres = tuple(dict.fromkeys(e for e in exacts[1:] if e != choisi))
        return Correspondance(cle, genre, choisi, methode, 1.0, autres)

    # 2. normalise (sans accents ni separateurs)
    cibles = {_norme_technique(n) for n in noms}
    normalises = [r for r in reels if reels_normes[r] in cibles]
    if normalises:
        return Correspondance(
            cle, genre, normalises[0], METHODE_NORMALISE, 0.97,
            tuple(normalises[1:]),
        )

    # 3. approche (similarite)
    proches: list[tuple[float, str]] = []
    for r in reels:
        rn = reels_normes[r]
        score = max(SequenceMatcher(None, _norme_technique(n), rn).ratio() for n in noms)
        if score >= seuil:
            proches.append((score, r))
    proches.sort(key=lambda t: (-t[0], t[1]))
    if proches:
        meilleur_score, meilleur = proches[0]
        candidats = tuple(r for s, r in proches[1:] if meilleur_score - s <= ecart)
        return Correspondance(cle, genre, meilleur, METHODE_APPROCHE, round(meilleur_score, 3), candidats)

    # 4. absent
    return Correspondance(cle, genre, None, METHODE_ABSENT, 0.0, ())


def reconcilier(
    dico: DataDictionary,
    champs_reels: Iterable[str],
    *,
    concepts: Iterable[str] | None = None,
    seuil: float = SEUIL_APPROCHE,
    ecart_ambiguite: float = ECART_AMBIGUITE,
) -> Binding:
    """Rapproche les concepts du dictionnaire des champs reels d'un modele.

    `concepts` : restreint la reconciliation a ces cles canoniques (ex. celles
    utilisees par une spec). Par defaut, tout le dictionnaire.
    """
    reels = list(dict.fromkeys(c for c in champs_reels if c and c.strip()))
    reels_normes = {r: _norme_technique(r) for r in reels}
    filtre = set(concepts) if concepts is not None else None

    correspondances: dict[str, Correspondance] = {}
    for cle, genre, noms in _concepts(dico):
        if filtre is not None and cle not in filtre:
            continue
        correspondances[cle] = _rapprocher(
            cle, genre, noms, reels, reels_normes, seuil=seuil, ecart=ecart_ambiguite
        )

    collisions = _detecter_collisions(correspondances)

    utilises = {c.nom_reel for c in correspondances.values() if c.nom_reel}
    non_utilises = tuple(r for r in reels if r not in utilises)

    return Binding(
        correspondances=correspondances,
        champs_reels=tuple(reels),
        champs_non_utilises=non_utilises,
        collisions=collisions,
    )


def _detecter_collisions(
    correspondances: dict[str, Correspondance]
) -> dict[str, tuple[str, ...]]:
    par_reel: dict[str, list[str]] = {}
    for c in correspondances.values():
        if c.nom_reel:
            par_reel.setdefault(c.nom_reel, []).append(c.cle)
    return {reel: tuple(cles) for reel, cles in par_reel.items() if len(cles) > 1}


# --------------------------------------------------------------------------- #
def champs_depuis_source(source: str | Path) -> list[str]:
    """Liste des champs reels a partir d'une source :
    - fichier .csv  -> l'entete ;
    - fichier .txt  -> une ligne par nom ;
    - sinon         -> liste separee par des virgules.
    """
    texte = str(source)
    chemin = Path(texte)
    if chemin.suffix.lower() == ".csv" and chemin.exists():
        with chemin.open(encoding="utf-8-sig", newline="") as f:
            return next(csv.reader(f))
    if chemin.suffix.lower() in {".txt", ".list"} and chemin.exists():
        return [l.strip() for l in chemin.read_text(encoding="utf-8").splitlines() if l.strip()]
    return [t.strip() for t in texte.split(",") if t.strip()]


def reconcilier_pour_spec(dico: DataDictionary, spec, champs_reels: Iterable[str]) -> Binding:
    """Reconciliation limitee aux concepts references par une RapportSpec."""
    cles = set(spec.kpis) | set(spec.dimensions)
    for v in spec.visualisations:
        cles.update(v.mesures)
        if v.axe:
            cles.add(v.axe)
        if v.legende:
            cles.add(v.legende)
    for f in spec.filtres:
        cles.add(f.champ)
    return reconcilier(dico, champs_reels, concepts=cles)


def concepts_dimension(spec) -> set[str]:
    """Dimensions referencees par une spec (liste, axes, legendes, filtres)."""
    cles = set(spec.dimensions)
    for v in spec.visualisations:
        if v.axe:
            cles.add(v.axe)
        if v.legende:
            cles.add(v.legende)
    for f in spec.filtres:
        cles.add(f.champ)
    return cles


def reconcilier_dimensions(dico: DataDictionary, spec, champs_reels: Iterable[str]) -> Binding:
    """Reconciliation des seules dimensions d'une spec : celle du generateur.

    Les mesures ne sont pas rapprochees : le generateur les reference par leur nom
    de mesure du dictionnaire, et une liste de colonnes (entete CSV) n'en contient pas.
    """
    return reconcilier(dico, champs_reels, concepts=concepts_dimension(spec))


def appliquer_binding(spec, binding: Binding):
    """Renvoie une copie de la spec ou toutes les cles canoniques sont remplacees
    par les noms reels du modele. Leve BindingIncomplet si un concept utilise
    n'est pas resolu."""
    def r(cle: str) -> str:
        nom = binding.nom_reel(cle)
        if nom is None:
            raise BindingIncomplet(
                f"Concept non rapproche du modele : {cle!r}. "
                "Ajoute un alias au dictionnaire ou verifie le nom dans le modele."
            )
        return nom

    filtres = [f.model_copy(update={"champ": r(f.champ)}) for f in spec.filtres]
    visus = [
        v.model_copy(update={
            "mesures": [r(m) for m in v.mesures],
            "axe": r(v.axe) if v.axe else None,
            "legende": r(v.legende) if v.legende else None,
        })
        for v in spec.visualisations
    ]
    return spec.model_copy(update={
        "kpis": [r(k) for k in spec.kpis],
        "dimensions": [r(d) for d in spec.dimensions],
        "filtres": filtres,
        "visualisations": visus,
    })


def trace_reconciliation(binding: Binding, dico: DataDictionary | None = None) -> str:
    """Rapport texte lisible de la reconciliation."""
    dico = dico or load_dictionary()
    lignes: list[str] = ["RECONCILIATION MODELE"]

    for cle, c in binding.correspondances.items():
        if c.genre == "dimension":
            libelle = (dico.get_dimension(cle).libelle if dico.get_dimension(cle) else cle)
        else:
            libelle = (dico.get_mesure(cle).nom if dico.get_mesure(cle) else cle)
        if c.resolue:
            details = f"-> {c.nom_reel}  ({c.methode}, {c.score:.2f})"
            if c.candidats:
                details += f"  [ambigu : {', '.join(c.candidats)}]"
        else:
            details = "-> NON TROUVE dans le modele"
        lignes.append(f"  {libelle} [{cle}]  {details}")

    if binding.collisions:
        lignes.append("")
        lignes.append("COLLISIONS (plusieurs concepts -> meme champ)")
        for reel, cles in binding.collisions.items():
            lignes.append(f"  {reel} <- {', '.join(cles)}")

    if binding.champs_non_utilises:
        lignes.append("")
        lignes.append("CHAMPS DU MODELE NON UTILISES")
        lignes.append("  " + ", ".join(binding.champs_non_utilises))

    statut = "OK" if binding.ok else "INCOMPLET"
    lignes.append("")
    lignes.append(f"Statut : {statut}")
    return "\n".join(lignes)
