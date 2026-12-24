"""Score de pertinence de l'extraction LLM sur les 10 besoins de reference.

Ignore par defaut (`addopts = -m "not live"` dans pyproject.toml). 10 appels LLM.
Pour l'executer :  pytest -m live tests/test_extractor_live.py
(necessite GROQ_API_KEY ou GEMINI_API_KEY dans .env)
"""

from __future__ import annotations

import pytest

from nlu.config import load_settings
from nlu.extractor import extraire_et_valider
from tests.conftest import spec_depuis_fixture

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(
        not load_settings().peut_appeler_llm,
        reason="aucune cle LLM (GROQ_API_KEY, GEMINI_API_KEY) : test en ligne ignore.",
    ),
]


def _jaccard(a: set[str], b: set[str]) -> float:
    if not a and not b:
        return 1.0
    return len(a & b) / len(a | b)


def test_extraction_valide_et_pertinente(fixtures_metier, dico):
    scores_kpis: list[float] = []
    scores_dims: list[float] = []

    for cas in fixtures_metier:
        attendu = spec_depuis_fixture(cas)
        obtenu, res = extraire_et_valider(cas["description_metier"], dico=dico)

        assert res.ok, f"{cas['nom']} : spec invalide -> {[str(p) for p in res.erreurs]}"

        scores_kpis.append(_jaccard(set(attendu.kpis), set(obtenu.kpis)))
        scores_dims.append(_jaccard(set(attendu.dimensions), set(obtenu.dimensions)))

    moy_kpis = sum(scores_kpis) / len(scores_kpis)
    moy_dims = sum(scores_dims) / len(scores_dims)
    print(f"\nJaccard moyen  KPIs={moy_kpis:.2f}  dimensions={moy_dims:.2f}")

    assert moy_kpis >= 0.6
    assert moy_dims >= 0.6
