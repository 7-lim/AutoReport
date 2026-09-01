"""Validation des fichiers PBIR generes contre les schemas JSON officiels.

Ignore par defaut : necessite `jsonschema` + un acces reseau (telechargement des
schemas Microsoft). Pour l'executer :

    pip install jsonschema
    set PBIR_SCHEMA_VALIDATION=1   &&   pytest -m pbir_schema
"""

from __future__ import annotations

import json
import os

import pytest

from tests.conftest import spec_depuis_fixture
from generator import generer_rapport

pytestmark = [
    pytest.mark.pbir_schema,
    pytest.mark.skipif(
        not os.environ.get("PBIR_SCHEMA_VALIDATION"),
        reason="PBIR_SCHEMA_VALIDATION non defini : validation de schema PBIR ignoree.",
    ),
]

jsonschema = pytest.importorskip("jsonschema")

import sys  # noqa: E402
from pathlib import Path  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import valider_pbir  # noqa: E402


def test_rapport_genere_conforme_aux_schemas(fixture_metier, tmp_path, dico):
    spec = spec_depuis_fixture(fixture_metier)
    res = generer_rapport(spec, sortie=tmp_path, nom_rapport="Test", dico=dico)

    cibles = []
    for rel, sch in valider_pbir.FICHIERS_FIXES.items():
        if (res.dossier / rel).exists():
            cibles.append((res.dossier / rel, valider_pbir.BASE + sch + "/schema.json"))
    for pj in res.dossier.glob("definition/pages/*/page.json"):
        cibles.append((pj, valider_pbir.BASE + "definition/page/2.0.0/schema.json"))
    for vj in res.dossier.glob("definition/pages/*/visuals/*/visual.json"):
        cibles.append((vj, valider_pbir.BASE + "definition/visualContainer/2.4.0/schema.json"))

    problemes = {}
    for chemin, uri in cibles:
        erreurs = valider_pbir._valider(chemin, uri)
        if erreurs:
            problemes[str(chemin.relative_to(res.dossier))] = erreurs
    assert not problemes, json.dumps(problemes, indent=2, ensure_ascii=False)
