"""Agent profileur : un echantillon CSV -> statistiques par colonne.

Deterministe, sans reseau. Alimente le `type`, les `valeurs` et les
`notes_qualite` du dictionnaire, et donne au linguiste des exemples concrets.

Aucune donnee n'est conservee : seules des statistiques agregees sortent d'ici.
"""

from __future__ import annotations

import csv
import datetime as _dt
from dataclasses import dataclass, field
from pathlib import Path

# Au-dela : traite comme une dimension a forte cardinalite (pas d'enumeration).
MAX_VALEURS_ENUMEREES = 50

# Jetons frequents signalant une valeur "absente" deguisee.
SENTINELLES = {
    "",
    "-",
    "--",
    "n/a",
    "na",
    "null",
    "none",
    "nan",
    "unknown",
    "inconnu",
    "non renseigne",
    "no internet service",
    "no phone service",
    "pas d'acces internet",
    "pas de service telephonique",
}

_FORMATS_DATE = ("%Y-%m-%d", "%d/%m/%Y", "%Y-%m-%dT%H:%M:%S", "%m/%d/%Y")


@dataclass
class ProfilColonne:
    table: str
    nom: str
    n_lignes: int
    n_vides: int
    n_distinct: int
    nature: str  # cf. DimensionDico.type
    valeurs_distinctes: list[str] = field(default_factory=list)  # si <= MAX_VALEURS_ENUMEREES
    exemples: list[str] = field(default_factory=list)
    minimum: float | None = None
    maximum: float | None = None
    moyenne: float | None = None
    anomalies: list[str] = field(default_factory=list)


@dataclass
class ProfilTable:
    nom: str
    chemin: Path
    n_lignes: int
    colonnes: dict[str, ProfilColonne] = field(default_factory=dict)

    def notes_qualite(self) -> list[str]:
        notes: list[str] = []
        for c in self.colonnes.values():
            for a in c.anomalies:
                notes.append(f"{self.nom}.{c.nom} : {a}")
        return notes


def _est_entier(v: str) -> bool:
    try:
        int(v)
        return True
    except ValueError:
        return False


def _est_flottant(v: str) -> bool:
    try:
        float(v.replace(",", ".") if v.count(",") == 1 and "." not in v else v)
        return True
    except ValueError:
        return False


def _est_date(v: str) -> bool:
    for fmt in _FORMATS_DATE:
        try:
            _dt.datetime.strptime(v, fmt)
            return True
        except ValueError:
            continue
    return False


def _en_nombre(v: str) -> float:
    return float(v.replace(",", ".") if v.count(",") == 1 and "." not in v else v)


def _deviner_nature(nom: str, distinct: list[str], n_non_vides: int) -> str:
    """Nature d'une colonne d'apres ses valeurs distinctes non vides.

    Les tests de type ne dependent que de la valeur : les faire sur les valeurs
    distinctes plutot que sur chaque ligne (centaines de milliers) donne le meme
    resultat, beaucoup plus vite."""
    if not distinct:
        return "texte_libre"

    nom_bas = nom.lower()
    ressemble_id = nom_bas in {"id", "code"} or nom_bas.endswith("_id") or nom_bas.startswith("id_") \
        or nom_bas.endswith("_code") or nom_bas.startswith("code_")

    n_distinct = len(distinct)
    tout_unique = n_distinct == n_non_vides

    if all(_est_entier(v) for v in distinct):
        valeurs = {int(v) for v in distinct}
        if valeurs <= {0, 1} and n_distinct == 2:
            return "booleen"
        if ressemble_id and tout_unique:
            return "identifiant"
        if n_distinct <= 15:
            return "numerique_discret"
        return "numerique_continu"

    if all(_est_flottant(v) for v in distinct):
        return "numerique_continu"

    if all(_est_date(v) for v in distinct):
        return "date"

    # Texte
    if tout_unique and (ressemble_id or n_non_vides > 20):
        return "identifiant"
    if n_distinct == 2:
        return "booleen"
    if n_distinct <= MAX_VALEURS_ENUMEREES:
        return "categoriel"
    return "texte_libre"


def profiler_table(nom: str, chemin_csv: str | Path, *, encoding: str = "utf-8-sig") -> ProfilTable:
    chemin = Path(chemin_csv)
    with chemin.open(encoding=encoding, newline="") as f:
        lecteur = csv.reader(f)
        entetes = next(lecteur, [])
        largeur = len(entetes)
        # comme DictReader : lignes vides ignorees, champs manquants = ""
        lignes = [r if len(r) == largeur else (r + [""] * largeur)[:largeur]
                  for r in lecteur if r]

    n = len(lignes)
    table = ProfilTable(nom=nom, chemin=chemin, n_lignes=n)
    colonnes = list(zip(*lignes)) if lignes else [()] * largeur
    # en-tete en double : la derniere colonne de ce nom l'emporte (comme DictReader)
    indices = {col: i for i, col in enumerate(entetes)}

    for col in entetes:
        non_vides = [v for v in map(str.strip, colonnes[indices[col]]) if v]
        n_vides = n - len(non_vides)
        distinct = sorted(set(non_vides))
        n_distinct = len(distinct)

        nature = _deviner_nature(col, distinct, len(non_vides))

        pc = ProfilColonne(
            table=nom,
            nom=col,
            n_lignes=n,
            n_vides=n_vides,
            n_distinct=n_distinct,
            nature=nature,
            exemples=distinct[:5] if distinct else [],
        )

        if nature in {"categoriel", "booleen"} and n_distinct <= MAX_VALEURS_ENUMEREES:
            pc.valeurs_distinctes = distinct

        if nature in {"numerique_continu", "numerique_discret"} and non_vides:
            en_nombre = {v: _en_nombre(v) for v in distinct}
            nums = [en_nombre[v] for v in non_vides]  # ordre des lignes : moyenne identique
            pc.minimum = min(nums)
            pc.maximum = max(nums)
            pc.moyenne = sum(nums) / len(nums)
            if pc.minimum is not None and pc.minimum < 0:
                pc.anomalies.append(f"valeurs negatives (min={pc.minimum:g})")

        if n_vides:
            taux = 100 * n_vides / n if n else 0
            pc.anomalies.append(f"valeurs manquantes : {n_vides} ({taux:.1f}%)")

        sentinelles = sorted({v for v in distinct if v.lower() in SENTINELLES})
        if sentinelles:
            pc.anomalies.append("valeurs sentinelles : " + ", ".join(repr(s) for s in sentinelles))

        table.colonnes[col] = pc

    return table


def profiler_tables(mapping: dict[str, str | Path], *, encoding: str = "utf-8-sig") -> dict[str, ProfilTable]:
    """Profile plusieurs tables : {nom_table: chemin_csv}."""
    return {nom: profiler_table(nom, chemin, encoding=encoding) for nom, chemin in mapping.items()}
