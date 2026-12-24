"""Fixtures pytest partagees."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from nlu.config import FIXTURES_DIR
from nlu.dictionary import DataDictionary, load_dictionary
from nlu.schema import RapportSpec

FIXTURE_FILES = sorted(FIXTURES_DIR.glob("[0-9]*.json"))


@pytest.fixture(autouse=True)
def _sans_cle_llm(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """Invariant : `pytest` par defaut ne fait aucun appel reseau.

    `nlu/config.py` charge `.env` a l'import. Sans ce masquage, tout code qui
    appelle `load_settings()` sans reglages de test (le constructeur de
    dictionnaire, par exemple) appellerait le vrai LLM avec la cle de `.env`.
    Les tests `live` gardent leurs cles.
    """
    if request.node.get_closest_marker("live"):
        return
    for nom in list(os.environ):
        if nom.upper().endswith("_API_KEY"):
            monkeypatch.delenv(nom, raising=False)


@pytest.fixture(scope="session")
def dico() -> DataDictionary:
    return load_dictionary()


def charger_fixtures() -> list[dict]:
    donnees = []
    for chemin in FIXTURE_FILES:
        donnees.append(json.loads(Path(chemin).read_text(encoding="utf-8")))
    return donnees


@pytest.fixture(scope="session")
def fixtures_metier() -> list[dict]:
    return charger_fixtures()


def pytest_generate_tests(metafunc):
    """Parametre les tests qui demandent `fixture_metier` avec les 10 besoins."""
    if "fixture_metier" in metafunc.fixturenames:
        cas = charger_fixtures()
        metafunc.parametrize(
            "fixture_metier",
            cas,
            ids=[f"{c['id']:02d}-{c['nom']}" for c in cas],
        )


def spec_depuis_fixture(fixture: dict) -> RapportSpec:
    return RapportSpec.model_validate(fixture["spec_attendu"])
