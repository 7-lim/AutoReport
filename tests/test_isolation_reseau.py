"""Invariant : la suite par defaut ne voit aucune cle LLM, donc ne fait aucun appel.

Sans le masquage de `tests/conftest.py`, une cle presente dans `.env` rendait
les tests du constructeur de dictionnaire dependants du vrai Gemini (lents, et
consommateurs du quota gratuit).
"""

from __future__ import annotations

import os

from nlu.config import load_settings


def test_aucune_cle_llm_visible_hors_tests_live():
    assert load_settings().gemini_api_key is None
    assert not [nom for nom in os.environ if nom.upper().endswith("_API_KEY")]
