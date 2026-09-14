"""CLI : ``python -m dictionary_builder``."""

from __future__ import annotations

import argparse
from pathlib import Path

from dictionary_builder.build import construire_dictionnaire


def _csv_mapping(values: list[str]) -> dict[str, Path]:
    mapping: dict[str, Path] = {}
    for value in values:
        table, separator, path = value.partition("=")
        if not separator or not table.strip() or not path.strip():
            raise argparse.ArgumentTypeError("--csv attend TABLE=CHEMIN.")
        table = table.strip()
        if table in mapping:
            raise argparse.ArgumentTypeError(f"Table CSV dupliquee : {table}")
        mapping[table] = Path(path.strip())
    return mapping


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Construire un dictionnaire de donnees FR.")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--modele", type=Path, help="Dossier .SemanticModel contenant le TMDL.")
    source.add_argument("--csv", action="append", default=[], metavar="TABLE=CHEMIN")
    parser.add_argument("--sortie", type=Path, default=Path("."))
    parser.add_argument("--nom", default="dataset")
    parser.add_argument("--langue-donnees", default="fr")
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--max-tours", type=int, default=2)
    args = parser.parse_args(argv)
    try:
        csv = _csv_mapping(args.csv) if args.csv else None
        resultat = construire_dictionnaire(
            modele=args.modele,
            csv=csv,
            sortie=args.sortie,
            nom=args.nom,
            langue_donnees=args.langue_donnees,
            offline=True if args.offline else None,
            max_tours=args.max_tours,
        )
    except (FileNotFoundError, ValueError, argparse.ArgumentTypeError) as exc:
        parser.error(str(exc))
    print(f"Dictionnaire : {resultat.dictionnaire}")
    print(f"Rapport      : {resultat.rapport}")
    print(f"Verdict      : {'OK' if resultat.critique.ok else 'ERREURS'}")
    return 0 if resultat.critique.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
