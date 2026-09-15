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

    @property
    def enumerable(self) -> bool:
        return bool(self.valeurs_distinctes)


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


def _deviner_nature(nom: str, non_vides: list[str], n_distinct: int) -> str:
    if not non_vides:
        return "texte_libre"

    nom_bas = nom.lower()
    ressemble_id = nom_bas in {"id", "code"} or nom_bas.endswith("_id") or nom_bas.startswith("id_") \
        or nom_bas.endswith("_code") or nom_bas.startswith("code_")

    tout_unique = n_distinct == len(non_vides)

    if all(_est_entier(v) for v in non_vides):
        valeurs = {int(v) for v in non_vides}
        if valeurs <= {0, 1} and n_distinct == 2:
            return "booleen"
        if ressemble_id and tout_unique:
            return "identifiant"
        if n_distinct <= 15:
            return "numerique_discret"
        return "numerique_continu"

    if all(_est_flottant(v) for v in non_vides):
        return "numerique_continu"

    if all(_est_date(v) for v in non_vides):
        return "date"

    # Texte
    if tout_unique and (ressemble_id or len(non_vides) > 20):
        return "identifiant"
    if n_distinct == 2:
        return "booleen"
    if n_distinct <= MAX_VALEURS_ENUMEREES:
        return "categoriel"
    return "texte_libre"


def profiler_table(nom: str, chemin_csv: str | Path, *, encoding: str = "utf-8-sig") -> ProfilTable:
    chemin = Path(chemin_csv)
    with chemin.open(encoding=encoding, newline="") as f:
        lecteur = csv.DictReader(f)
        entetes = lecteur.fieldnames or []
        lignes = list(lecteur)

    n = len(lignes)
    table = ProfilTable(nom=nom, chemin=chemin, n_lignes=n)

    for col in entetes:
        brut = [(r.get(col) or "") for r in lignes]
        strippes = [v.strip() for v in brut]
        non_vides = [v for v in strippes if v != ""]
        n_vides = n - len(non_vides)
        distinct = sorted(set(non_vides))
        n_distinct = len(distinct)

        nature = _deviner_nature(col, non_vides, n_distinct)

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
            nums = [_en_nombre(v) for v in non_vides]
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
