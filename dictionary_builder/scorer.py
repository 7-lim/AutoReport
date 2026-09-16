"""Outils de score / validation d'un dictionnaire genere."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

from dictionary_builder.schema import DictionnaireDico, depuis_v2


def _charger_brut(path: str | Path) -> dict[str, Any]:
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError(f"Fichier introuvable : {p}")
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"JSON invalide dans {p}: {exc}") from exc


def _normaliser_nom(value: str | None) -> str:
    if value is None:
        return ""
    return value.strip().lower().replace(" ", "_")


def _cle_mesure(mesure: Any) -> str:
    if getattr(mesure, "cle", None):
        return _normaliser_nom(str(mesure.cle))
    if getattr(mesure, "nom", None):
        return _normaliser_nom(str(mesure.nom))
    return ""


def _identifiants_mesure(mesure: Any) -> set[str]:
    """Retourne les identifiants utilisables pour rapprocher deux mesures."""
    valeurs = [getattr(mesure, "cle", None), getattr(mesure, "nom", None)]
    valeurs.extend(getattr(mesure, "alias", []) or [])
    return {_normaliser_nom(str(valeur)) for valeur in valeurs if valeur}


def _apparier_mesures(reference: list[Any], draft: list[Any]) -> tuple[set[int], set[int]]:
    """Apparie les mesures une a une via cle, nom affiche ou alias."""
    candidats: list[tuple[int, int, int]] = []
    for index_ref, mesure_ref in enumerate(reference):
        identifiants_ref = _identifiants_mesure(mesure_ref)
        for index_draft, mesure_draft in enumerate(draft):
            identifiants_draft = _identifiants_mesure(mesure_draft)
            communs = identifiants_ref & identifiants_draft
            if communs:
                nom_ref = _normaliser_nom(getattr(mesure_ref, "nom", None))
                nom_draft = _normaliser_nom(getattr(mesure_draft, "nom", None))
                priorite = 100 if nom_ref and nom_ref == nom_draft else len(communs)
                candidats.append((priorite, index_ref, index_draft))

    appariements_ref: set[int] = set()
    appariements_draft: set[int] = set()
    for _, index_ref, index_draft in sorted(candidats, reverse=True):
        if index_ref in appariements_ref or index_draft in appariements_draft:
            continue
        appariements_ref.add(index_ref)
        appariements_draft.add(index_draft)
    return appariements_ref, appariements_draft


def _chargement_dictionnaire(source: dict[str, Any] | str | Path) -> DictionnaireDico:
    if isinstance(source, (str, Path)):
        brut = _charger_brut(source)
    else:
        brut = source
    if not isinstance(brut, dict):
        raise TypeError("Un dictionnaire doit etre un objet JSON de type dict.")
    return DictionnaireDico.model_validate(depuis_v2(brut))


@dataclass(frozen=True)
class ResultatScore:
    global_score: float
    quality_score: float
    dimension_score: float
    mesure_score: float
    table_score: float
    metadata_completed: int
    metadata_total: int
    dimensions_total: int
    mesures_total: int
    tables_total: int
    missing_dimensions: list[str] = field(default_factory=list)
    missing_mesures: list[str] = field(default_factory=list)
    missing_tables: list[str] = field(default_factory=list)
    extra_dimensions: list[str] = field(default_factory=list)
    extra_mesures: list[str] = field(default_factory=list)
    extra_tables: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.global_score >= 0.8


def _precision_recall_f1(expected: set[str], actual: set[str]) -> tuple[float, float, float]:
    if not expected and not actual:
        return 1.0, 1.0, 1.0
    tp = len(expected & actual)
    fp = len(actual - expected)
    fn = len(expected - actual)
    precision = tp / (tp + fp) if (tp + fp) else 0.0
    recall = tp / (tp + fn) if (tp + fn) else 0.0
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) else 0.0
    return precision, recall, f1


def _set_dimensions(d: DictionnaireDico) -> set[str]:
    return {_normaliser_nom(dim.champ) for dim in d.dimensions if dim.champ}


def _set_tables(d: DictionnaireDico) -> set[str]:
    return {_normaliser_nom(t.nom) for t in d.modele_semantique.tables if t.nom}


def _score_qualite(d: DictionnaireDico) -> tuple[float, int, int]:
    """Mesure la completude des metadonnees, avec poids par importance."""
    checks: list[tuple[bool, float]] = []
    for dimension in d.dimensions:
        checks.extend([
            (bool(dimension.libelle.strip()), 2.0),
            (bool(dimension.description.strip()), 1.0),
            (bool(dimension.alias), 2.0),
            (bool(dimension.synonymes), 0.5),
        ])
        if dimension.type in {"categoriel", "booleen"}:
            checks.append((bool(dimension.valeurs), 1.0))
        if dimension.derive:
            checks.extend([
                (bool((dimension.definition_dax or "").strip()), 2.0),
                (bool(dimension.colonnes_sources), 1.0),
            ])

    for mesure in d.mesures:
        checks.extend([
            (bool(mesure.nom.strip()), 2.0),
            (bool(mesure.description.strip()), 1.0),
            (bool(mesure.alias), 2.0),
            (bool(mesure.synonymes), 0.5),
            (bool(mesure.definition_dax.strip()), 2.0),
        ])

    tables = {table.nom for table in d.modele_semantique.tables}
    colonnes = {
        table: {dimension.champ for dimension in d.dimensions if dimension.table == table}
        for table in tables
    }
    for relation in d.modele_semantique.relations:
        checks.append((
            relation.de in tables
            and relation.vers in tables
            and relation.colonne_de in colonnes.get(relation.de, set())
            and relation.colonne_vers in colonnes.get(relation.vers, set()),
            2.0,
        ))

    total = len(checks)
    completed = sum(bool(ok) for ok, _ in checks)
    total_weight = sum(weight for _, weight in checks)
    completed_weight = sum(weight for ok, weight in checks if ok)
    return (
        completed_weight / total_weight if total_weight else 1.0,
        completed,
        total,
    )


def evaluer_dictionnaire(
    draft: DictionnaireDico | dict[str, Any] | str | Path,
    reference: DictionnaireDico | dict[str, Any] | str | Path,
) -> ResultatScore:
    """Compare un dictionnaire genere a un dictionnaire de reference.

    Le score se base sur le recouvrement des dimensions, mesures et tables.
    Il renvoie un score global compris entre 0 et 1 ainsi qu'une liste des
    elements manquants / superflus.
    """
    d_draft = _chargement_dictionnaire(draft)
    d_ref = _chargement_dictionnaire(reference)

    dims_ref = _set_dimensions(d_ref)
    dims_draft = _set_dimensions(d_draft)
    mesures_ref = [m for m in d_ref.mesures if _cle_mesure(m)]
    mesures_draft = [m for m in d_draft.mesures if _cle_mesure(m)]
    tables_ref = _set_tables(d_ref)
    tables_draft = _set_tables(d_draft)

    _, _, dim_f1 = _precision_recall_f1(dims_ref, dims_draft)
    mesures_ref_appariees, mesures_draft_appariees = _apparier_mesures(
        mesures_ref, mesures_draft
    )
    mes_tp = len(mesures_ref_appariees)
    mes_precision = mes_tp / len(mesures_draft) if mesures_draft else (1.0 if not mesures_ref else 0.0)
    mes_recall = mes_tp / len(mesures_ref) if mesures_ref else (1.0 if not mesures_draft else 0.0)
    mes_f1 = (
        2 * mes_precision * mes_recall / (mes_precision + mes_recall)
        if mes_precision + mes_recall
        else 0.0
    )
    _, _, table_f1 = _precision_recall_f1(tables_ref, tables_draft)
    quality_score, metadata_completed, metadata_total = _score_qualite(d_draft)

    global_score = 0.45 * dim_f1 + 0.45 * mes_f1 + 0.10 * table_f1
    missing_dimensions = sorted(dims_ref - dims_draft)
    missing_mesures = sorted(
        _cle_mesure(mesure) for index, mesure in enumerate(mesures_ref)
        if index not in mesures_ref_appariees
    )
    missing_tables = sorted(tables_ref - tables_draft)
    extra_dimensions = sorted(dims_draft - dims_ref)
    extra_mesures = sorted(
        _cle_mesure(mesure) for index, mesure in enumerate(mesures_draft)
        if index not in mesures_draft_appariees
    )
    extra_tables = sorted(tables_draft - tables_ref)

    return ResultatScore(
        global_score=round(global_score, 4),
        quality_score=round(quality_score, 4),
        dimension_score=round(dim_f1, 4),
        mesure_score=round(mes_f1, 4),
        table_score=round(table_f1, 4),
        metadata_completed=metadata_completed,
        metadata_total=metadata_total,
        dimensions_total=len(dims_ref),
        mesures_total=len(mesures_ref),
        tables_total=len(tables_ref),
        missing_dimensions=[_desnormaliser_nom(v) for v in missing_dimensions],
        missing_mesures=[_desnormaliser_nom(v) for v in missing_mesures],
        missing_tables=[_desnormaliser_nom(v) for v in missing_tables],
        extra_dimensions=[_desnormaliser_nom(v) for v in extra_dimensions],
        extra_mesures=[_desnormaliser_nom(v) for v in extra_mesures],
        extra_tables=[_desnormaliser_nom(v) for v in extra_tables],
    )


def _desnormaliser_nom(value: str) -> str:
    return value.replace("_", " ").strip()


def score_dictionnaire(
    draft: DictionnaireDico | dict[str, Any] | str | Path,
    reference: DictionnaireDico | dict[str, Any] | str | Path,
) -> ResultatScore:
    return evaluer_dictionnaire(draft, reference)


def _as_dict_score(score: ResultatScore) -> dict[str, Any]:
    return {
        "global_score": score.global_score,
        "quality_score": score.quality_score,
        "dimension_score": score.dimension_score,
        "mesure_score": score.mesure_score,
        "table_score": score.table_score,
        "metadata_completed": score.metadata_completed,
        "metadata_total": score.metadata_total,
        "dimensions_total": score.dimensions_total,
        "mesures_total": score.mesures_total,
        "tables_total": score.tables_total,
        "missing_dimensions": score.missing_dimensions,
        "missing_mesures": score.missing_mesures,
        "missing_tables": score.missing_tables,
        "extra_dimensions": score.extra_dimensions,
        "extra_mesures": score.extra_mesures,
        "extra_tables": score.extra_tables,
    }


def main(argv: Iterable[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="Evaluer la qualite d'un dictionnaire genere.")
    parser.add_argument("--draft", type=Path, required=True, help="Chemin du dictionnaire genere.")
    parser.add_argument(
        "--reference",
        type=Path,
        default=Path("data_dictionary") / "telco_dictionary.json",
        help="Chemin du dictionnaire de reference (par defaut : data_dictionary/telco_dictionary.json).",
    )
    parser.add_argument("--fail-under", type=float, default=0.8, help="Score minimal pour retourner un code d'erreur.")
    parser.add_argument("--json", action="store_true", help="Sortie JSON compacte au lieu du texte lisible.")
    args = parser.parse_args(list(argv) if argv is not None else None)

    score = evaluer_dictionnaire(args.draft, args.reference)
    if args.json:
        print(json.dumps(_as_dict_score(score), ensure_ascii=False, indent=2))
    else:
        print("Score du dictionnaire")
        print(f"- score global       : {score.global_score:.3f}")
        print(f"- qualite metadata   : {score.quality_score:.3f} ({score.metadata_completed}/{score.metadata_total})")
        print(f"- dimensions         : {score.dimension_score:.3f}")
        print(f"- mesures            : {score.mesure_score:.3f}")
        print(f"- tables             : {score.table_score:.3f}")
        print(f"- reference          : {score.dimensions_total} dimensions / {score.mesures_total} mesures / {score.tables_total} tables")
        if score.missing_dimensions:
            print("- dimensions manquantes : " + ", ".join(score.missing_dimensions[:10]))
        if score.missing_mesures:
            print("- mesures manquantes    : " + ", ".join(score.missing_mesures[:10]))
        if score.extra_dimensions:
            print("- dimensions en trop   : " + ", ".join(score.extra_dimensions[:10]))
        if score.extra_mesures:
            print("- mesures en trop      : " + ", ".join(score.extra_mesures[:10]))
        if score.missing_tables:
            print("- tables manquantes    : " + ", ".join(score.missing_tables[:10]))

    return 0 if score.global_score >= args.fail_under else 1


if __name__ == "__main__":
    raise SystemExit(main())
