"""Fixtures pytest partagees."""

from __future__ import annotations

import copy
import functools
import json
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from pydantic import BaseModel

from nlu import llm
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
    Les tests `live` gardent leurs cles. Second garde-fou : Pydantic AI refuse
    toute requete a un vrai modele (les modeles de test restent permis).
    """
    if request.node.get_closest_marker("live"):
        return
    for nom in list(os.environ):
        if nom.upper().endswith("_API_KEY"):
            monkeypatch.delenv(nom, raising=False)
    import pydantic_ai.models

    monkeypatch.setattr(pydantic_ai.models, "ALLOW_MODEL_REQUESTS", False)


Repondeur = Callable[[str, str], "BaseModel | dict | str"]


@pytest.fixture
def llm_simule(monkeypatch: pytest.MonkeyPatch) -> Callable[[Repondeur], list[str]]:
    """Remplace les vrais modeles par une fonction locale.

    `llm_simule(repondre)` : `repondre(nom, prompt)` recoit le nom canonique du
    modele ("fournisseur:modele") et le prompt, et renvoie la sortie (modele
    Pydantic, dict ou texte) ou leve une erreur d'API simulee
    (`pydantic_ai.exceptions.ModelHTTPError`...). Renvoie la liste des modeles
    sollicites, dans l'ordre.
    """
    from pydantic_ai.models.function import AgentInfo, FunctionModel

    appels: list[str] = []

    def installer(repondre: Repondeur) -> list[str]:
        def construire(nom: str, settings: Any) -> FunctionModel:
            def fonction(messages: list, info: AgentInfo):
                appels.append(nom)
                sortie = repondre(nom, llm.prompt_utilisateur(messages))
                if isinstance(sortie, BaseModel):
                    sortie = sortie.model_dump(mode="json")
                return llm.construire_reponse(sortie, info.model_request_parameters, nom)

            return FunctionModel(fonction, model_name=nom)

        monkeypatch.setattr(llm, "_construire_modele", construire)
        monkeypatch.setattr(llm, "_DELAI_REESSAI", 0.0)
        return appels

    return installer


@pytest.fixture(scope="session")
def dico() -> DataDictionary:
    return load_dictionary()


Etape = Callable[[list, Any], "list | Any"]


@pytest.fixture
def llm_scripte(monkeypatch: pytest.MonkeyPatch) -> Callable[..., list[str]]:
    """Remplace les vrais modeles par un script d'appels d'outils (agents).

    `llm_scripte(etape1, etape2, ...)` : chaque etape est une liste de parties de
    reponse (`ToolCallPart`, `TextPart`), ou une fonction (messages, info) qui la
    renvoie, ou une exception a lever. Une etape par requete, dans l'ordre, tous
    modeles confondus. Renvoie la liste des modeles sollicites.
    """
    from pydantic_ai.messages import ModelResponse
    from pydantic_ai.models.function import AgentInfo, FunctionModel

    appels: list[str] = []

    def installer(*etapes: Any) -> list[str]:
        suite = iter(etapes)

        def construire(nom: str, settings: Any) -> FunctionModel:
            def fonction(messages: list, info: AgentInfo) -> ModelResponse:
                appels.append(nom)
                etape = next(suite)
                if isinstance(etape, BaseException):
                    raise etape
                parts = etape(messages, info) if callable(etape) else etape
                return ModelResponse(parts=list(parts), model_name=nom)

            return FunctionModel(fonction, model_name=nom)

        monkeypatch.setattr(llm, "_construire_modele", construire)
        monkeypatch.setattr(llm, "_DELAI_REESSAI", 0.0)
        return appels

    return installer


@pytest.fixture
def reponse_analyste() -> Callable[..., list]:
    """`reponse_analyste(mesures=[...], axes=[...], ...)` : etape de `llm_scripte`
    ou l'Analyste repond (sortie structuree AnalyseBesoin, en texte JSON)."""
    import json

    from pydantic_ai.messages import TextPart

    def construire(mesures: list[str] | None = None, axes: list[str] | None = None,
                   restrictions: list[str] | None = None, ambiguites: list[dict] | None = None,
                   hypotheses: list[dict] | None = None) -> list:
        analyse = {"mesures": mesures or [], "axes": axes or [],
                   "restrictions": restrictions or [], "ambiguites": ambiguites or [],
                   "hypotheses": hypotheses or []}
        return [TextPart(json.dumps(analyse, ensure_ascii=False))]

    return construire


@pytest.fixture
def reponse_revue() -> Callable[..., list]:
    """`reponse_revue("correctif", ...)` : etape de `llm_scripte` ou la revue LLM du
    Critique repond (sortie structuree RevueLLM ; sans argument : rien a corriger)."""
    import json

    from pydantic_ai.messages import TextPart

    def construire(*correctifs: str) -> list:
        return [TextPart(json.dumps({"correctifs": list(correctifs)}, ensure_ascii=False))]

    return construire


@functools.lru_cache(maxsize=None)
def _profil_en_cache(nom: str, chemin: str) -> Any:
    from dictionary_builder.profiler import profiler_table

    return profiler_table(nom, chemin)


@pytest.fixture
def profils_csv() -> Callable[[dict], dict]:
    """`profiler_tables` partage entre les tests : chaque CSV n'est profile qu'une
    fois par session (les CSV telecom font 243 000 lignes) ; chaque test recoit
    sa propre copie."""

    def profiler(mapping: dict) -> dict:
        return {nom: copy.deepcopy(_profil_en_cache(nom, str(chemin)))
                for nom, chemin in mapping.items()}

    return profiler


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
