"""Appels reels a chaque fournisseur (Groq, Gemini) via la couche LLM.

Ignore par defaut. 3 appels au plus :  pytest -m live tests/test_llm_live.py
Chaque test cible un seul modele (pas de secours) pour verifier le fournisseur
lui-meme : sortie structuree native, cle lue dans l'environnement, trace.
"""

from __future__ import annotations

import pytest
from pydantic import BaseModel

from nlu import llm
from nlu.config import FIXTURES_DIR, Settings, lire_cles
from nlu.dictionary import load_dictionary
from nlu.extractor import extraire_spec
from nlu.validation import valider_spec

pytestmark = pytest.mark.live

GROQ = "groq:openai/gpt-oss-120b"
GEMINI = "google:gemini-3.5-flash"


class Capitale(BaseModel):
    pays: str
    capitale: str


def _settings(modele: str) -> Settings:
    cles = lire_cles()
    if not cles.get(modele.partition(":")[0]):
        pytest.skip(f"pas de cle pour {modele}")
    return Settings(modele=modele, cles=cles, tentatives=1, max_appels=2)


@pytest.mark.parametrize("modele", [GROQ, GEMINI])
def test_sortie_structuree_par_fournisseur(modele):
    trace: dict = {}
    sortie = llm.generer_structure(
        "Quelle est la capitale de la France ? Reponds en francais.",
        Capitale, settings=_settings(modele), trace=trace,
    )
    assert sortie.capitale.lower() == "paris"
    assert f"{trace['fournisseur']}:{trace['modele']}" == modele


def test_extraction_reelle_rapportspec_sur_groq():
    """Le schema RapportSpec complet passe en sortie JSON schema chez Groq."""
    import json

    dico = load_dictionary()
    fixture = json.loads((FIXTURES_DIR / "01_churn_par_type_de_contrat.json").read_text("utf-8"))
    trace: dict = {}
    spec = extraire_spec(
        fixture["description_metier"], settings=_settings(GROQ), dico=dico, trace_appel=trace
    )
    print(f"\n{trace}")
    assert valider_spec(spec, dico).ok
    assert "taux_resiliation" in spec.kpis
