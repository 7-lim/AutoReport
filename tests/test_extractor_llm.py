"""Extracteur branche sur la couche LLM commune (nlu/llm.py).

La chaine de modeles elle-meme est testee dans test_llm.py. Ici : l'API
publique de l'extracteur (spec completee, trace, erreurs). Aucun appel reseau.
"""

from __future__ import annotations

import pytest
from pydantic_ai.exceptions import ModelHTTPError

from nlu import extractor
from nlu.config import Settings
from nlu.schema import RapportSpec, Visualisation

SPEC = RapportSpec(
    titre_rapport="T",
    reformulation="R",
    kpis=["nb_clients"],
    dimensions=[],
    visualisations=[Visualisation(type="carte_kpi", titre="C", mesures=["nb_clients"])],
)


def _settings(*modeles: str, **kw) -> Settings:
    principal, *secours = modeles or ("groq:m1",)
    return Settings(
        modele=principal, modeles_secours=tuple(secours),
        cles={"groq": "cle-de-test", "google": "cle-de-test"}, tentatives=1, **kw,
    )


def _quota_jour(nom: str) -> ModelHTTPError:
    return ModelHTTPError(429, nom, body={"error": {"message": "requests per day (RPD)"}})


def test_extraction_par_le_principal(llm_simule, dico):
    appels = llm_simule(lambda nom, prompt: SPEC)
    trace: dict = {}
    spec = extractor.extraire_spec("besoin", settings=_settings(), dico=dico, trace_appel=trace)
    assert spec.kpis == ["nb_clients"]
    assert appels == ["groq:m1"]
    assert (trace["fournisseur"], trace["modele"], trace["appels"]) == ("groq", "m1", 1)


def test_le_prompt_contient_le_besoin_et_le_dictionnaire(llm_simule, dico):
    prompts: list[str] = []

    def repondre(nom, prompt):
        prompts.append(prompt)
        return SPEC

    llm_simule(repondre)
    extractor.extraire_spec("churn par contrat", settings=_settings(), dico=dico)
    assert "churn par contrat" in prompts[0]
    assert "nb_clients" in prompts[0]


def test_bascule_vers_gemini_tracee(llm_simule, dico):
    def repondre(nom, prompt):
        if nom.startswith("groq:"):
            raise ModelHTTPError(503, nom)
        return SPEC

    llm_simule(repondre)
    trace: dict = {}
    extractor.extraire_spec(
        "besoin", settings=_settings("groq:m1", "google:g1"), dico=dico, trace_appel=trace
    )
    assert (trace["fournisseur"], trace["modele"]) == ("google", "g1")
    assert trace["incidents"] == ["[1] groq:m1 : 503 modele sature"]


def test_quota_partout_leve_quota_epuise_error(llm_simule, dico):
    def repondre(nom, prompt):
        raise _quota_jour(nom)

    llm_simule(repondre)
    with pytest.raises(extractor.QuotaEpuiseError) as exc:
        extractor.extraire_spec("besoin", settings=_settings("groq:a", "google:b"), dico=dico)
    assert isinstance(exc.value, extractor.ExtractionError)
    assert "quota" in str(exc.value).lower()


def test_echec_leve_extraction_error(llm_simule, dico):
    llm_simule(lambda nom, prompt: "pas du json")
    with pytest.raises(extractor.ExtractionError, match="non conforme"):
        extractor.extraire_spec("besoin", settings=_settings(), dico=dico)


def test_sans_cle_aucun_appel(llm_simule, dico):
    appels = llm_simule(lambda nom, prompt: SPEC)
    with pytest.raises(extractor.ExtractionError, match="GROQ_API_KEY"):
        extractor.extraire_spec("besoin", settings=Settings(modele="groq:m1"), dico=dico)
    assert appels == []


def test_description_vide(dico):
    with pytest.raises(extractor.ExtractionError, match="vide"):
        extractor.extraire_spec("  ", settings=_settings(), dico=dico)
