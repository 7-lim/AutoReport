"""Valide un dossier <Nom>.Report genere contre les schemas JSON PBIR officiels.

Necessite `jsonschema` (pip install jsonschema) et un acces reseau : les schemas
Microsoft sont telecharges a la demande et mis en cache.

    python scripts/valider_pbir.py out/MonRapport.Report

Sortie : une ligne OK/FAIL par fichier, code retour 1 si au moins une erreur.
Ne verifie que la conformite de SCHEMA (structure). La resolution des champs
contre le vrai modele se verifie en ouvrant le rapport dans Power BI Desktop.
"""

from __future__ import annotations

import json
import sys
import tempfile
import urllib.request
from pathlib import Path

try:
    from jsonschema import Draft7Validator
    from referencing import Registry, Resource
    from referencing.jsonschema import DRAFT7
    from referencing.exceptions import NoSuchResource
except ModuleNotFoundError:
    sys.exit("Module 'jsonschema' absent : pip install jsonschema")

BASE = "https://developer.microsoft.com/json-schemas/fabric/item/report/"
CACHE = Path(tempfile.gettempdir()) / "pbir_schemas_cache"
CACHE.mkdir(parents=True, exist_ok=True)

FICHIERS_FIXES = {
    "definition.pbir": "definitionProperties/2.0.0",
    "definition/version.json": "definition/versionMetadata/1.0.0",
    "definition/report.json": "definition/report/3.0.0",
    "definition/pages/pages.json": "definition/pagesMetadata/1.0.0",
}


def _fetch(uri: str) -> Resource:
    nom = uri.replace("https://developer.microsoft.com/json-schemas/", "").replace("/", "__")
    fichier = CACHE / nom
    if not fichier.exists():
        try:
            urllib.request.urlretrieve(uri, fichier)
        except Exception as exc:  # noqa: BLE001
            raise NoSuchResource(ref=uri) from exc
    return Resource.from_contents(json.loads(fichier.read_text("utf-8")), default_specification=DRAFT7)


_registry = Registry(retrieve=_fetch)


def _valider(fichier: Path, schema_uri: str) -> list[str]:
    schema = _fetch(schema_uri).contents
    validateur = Draft7Validator(schema, registry=_registry)
    instance = json.loads(fichier.read_text("utf-8"))
    return [
        f"{'/'.join(map(str, e.path)) or '<racine>'} : {e.message}"
        for e in validateur.iter_errors(instance)
    ]


def cibles(report: Path) -> list[tuple[Path, str]]:
    """Fichiers PBIR du dossier .Report, chacun avec l'URI de son schema Microsoft."""
    resultat: list[tuple[Path, str]] = []
    for rel, sch in FICHIERS_FIXES.items():
        if (report / rel).exists():
            resultat.append((report / rel, BASE + sch + "/schema.json"))
    for pj in sorted(report.glob("definition/pages/*/page.json")):
        resultat.append((pj, BASE + "definition/page/2.0.0/schema.json"))
    for vj in sorted(report.glob("definition/pages/*/visuals/*/visual.json")):
        resultat.append((vj, BASE + "definition/visualContainer/2.4.0/schema.json"))
    return resultat


def valider_dossier(report: Path) -> dict[Path, list[str]]:
    """Valide tout un dossier .Report contre les schemas.

    Renvoie {chemin relatif au dossier : erreurs} pour chaque fichier (liste vide
    si conforme). Leve `NoSuchResource` si un schema est introuvable (reseau
    indisponible et cache vide).
    """
    return {chemin.relative_to(report): _valider(chemin, uri) for chemin, uri in cibles(report)}


def main(argv: list[str] | None = None) -> int:
    argv = argv or sys.argv[1:]
    if not argv:
        sys.exit("usage: python scripts/valider_pbir.py <dossier .Report>")
    report = Path(argv[0])
    if not (report / "definition.pbir").exists():
        sys.exit(f"{report} ne ressemble pas a un dossier .Report (definition.pbir absent)")

    resultats = valider_dossier(report)
    total = 0
    for rel, erreurs in resultats.items():
        print(f"[{'OK  ' if not erreurs else 'FAIL'}] {rel}")
        for e in erreurs:
            print(f"        - {e}")
        total += len(erreurs)

    print(f"\n{total} erreur(s) de schema sur {len(resultats)} fichier(s).")
    return 1 if total else 0


if __name__ == "__main__":
    raise SystemExit(main())
