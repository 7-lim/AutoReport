"""Couche LLM commune (nlu/llm.py) : chaine de modeles, quota, budget, reglages.

Aucun appel reseau : les modeles sont remplaces par des FunctionModel locaux
(fixture `llm_simule` de conftest.py).
"""

from __future__ import annotations

import pytest
from pydantic import BaseModel
from pydantic_ai.exceptions import (
    ModelHTTPError,
    ModelQuotaExceededError,
    ModelRateLimitError,
    ModelRequestTimeout,
)

from nlu import llm
from nlu.config import Settings, load_settings, normaliser_modele


class Sortie(BaseModel):
    titre: str
    valeur: int = 0


OK = Sortie(titre="T", valeur=1)


def _settings(principal: str = "groq:m1", *secours: str, tentatives: int = 1, **kw) -> Settings:
    return Settings(
        modele=principal,
        modeles_secours=tuple(secours),
        cles={"groq": "cle-groq-de-test", "google": "cle-google-de-test"},
        tentatives=tentatives,
        **kw,
    )


def _http(code: int, nom: str, message: str = "erreur", **kw) -> ModelHTTPError:
    return ModelHTTPError(code, nom, body={"error": {"message": message}}, **kw)


def _quota_jour(nom: str) -> ModelHTTPError:
    return _http(429, nom, "Rate limit reached for model on requests per day (RPD): Limit 100")


# --------------------------------------------------------------------------- #
# Configuration
# --------------------------------------------------------------------------- #
def test_noms_de_modeles_normalises_et_dedoublonnes():
    s = _settings("groq:a", "b", "google:b", "gemini:c", "groq:a")
    assert s.modeles == ("groq:a", "google:b", "google:c")
    assert normaliser_modele("google-gla:x") == "google:x"


def test_modeles_sans_cle_ignores():
    s = Settings(modele="groq:a", modeles_secours=("google:b",), cles={"google": "k"})
    assert s.modeles_utilisables == ("google:b",)
    assert Settings(modele="groq:a", cles={}).peut_appeler_llm is False


def test_la_cle_n_apparait_pas_dans_repr():
    assert "cle-groq-de-test" not in repr(_settings())


def test_load_settings_defauts_et_alias(monkeypatch):
    for nom in ("AUTOREPORT_MODELE", "AUTOREPORT_MODELES_SECOURS", "GEMINI_MODELES_SECOURS",
                "AUTOREPORT_MAX_APPELS", "AUTOREPORT_DELAI_S"):
        monkeypatch.delenv(nom, raising=False)
    monkeypatch.setenv("GROQ_API_KEY", "cle-groq")
    s = load_settings()
    assert s.modeles[0] == "groq:openai/gpt-oss-120b"
    assert any(m.startswith("google:") for m in s.modeles)
    assert s.cles == {"groq": "cle-groq"}
    assert (s.max_appels, s.delai_s) == (10, 90.0)

    # alias obsolete : noms nus = modeles Gemini
    monkeypatch.setenv("GEMINI_MODELES_SECOURS", "gemini-x, gemini-y")
    monkeypatch.setenv("AUTOREPORT_MODELE", "groq:openai/gpt-oss-20b")
    monkeypatch.setenv("AUTOREPORT_MAX_APPELS", "3")
    s = load_settings()
    assert s.modeles == ("groq:openai/gpt-oss-20b", "google:gemini-x", "google:gemini-y")
    assert s.max_appels == 3


# --------------------------------------------------------------------------- #
# Chaine de modeles
# --------------------------------------------------------------------------- #
def test_le_principal_repond(llm_simule):
    appels = llm_simule(lambda nom, prompt: OK)
    trace: dict = {}
    sortie = llm.generer_structure("bonjour", Sortie, settings=_settings(), trace=trace)
    assert sortie == OK
    assert appels == ["groq:m1"]
    assert trace["fournisseur"] == "groq" and trace["modele"] == "m1"
    assert trace["appels"] == 1 and trace["incidents"] == []


def test_bascule_sur_le_secours_d_un_autre_fournisseur(llm_simule):
    def repondre(nom, prompt):
        if nom == "groq:retire":
            raise _http(404, nom, "model not found")
        return OK

    appels = llm_simule(repondre)
    trace: dict = {}
    llm.generer_structure("x", Sortie, settings=_settings("groq:retire", "google:g1"), trace=trace)
    assert appels == ["groq:retire", "google:g1"]
    assert trace["fournisseur"] == "google" and trace["modele"] == "g1"
    assert trace["incidents"] == ["[1] groq:retire : 404 modele introuvable"]


def test_modele_sature_ou_trop_lent_passe_la_main(llm_simule):
    def repondre(nom, prompt):
        if nom == "groq:sature":
            raise _http(503, nom)
        if nom == "groq:lent":
            raise ModelRequestTimeout(nom, 90.0)
        return OK

    appels = llm_simule(repondre)
    trace: dict = {}
    llm.generer_structure(
        "x", Sortie, settings=_settings("groq:sature", "groq:lent", "google:g"), trace=trace
    )
    assert appels == ["groq:sature", "groq:lent", "google:g"]
    assert trace["incidents"][1] == "[1] groq:lent : delai depasse (90 s)"


def test_reponse_hors_schema_reessayee_sur_le_meme_modele(llm_simule):
    reponses = iter(["pas du json", OK])
    appels = llm_simule(lambda nom, prompt: next(reponses))
    assert llm.generer_structure("x", Sortie, settings=_settings()) == OK
    assert appels == ["groq:m1", "groq:m1"]


def test_reponse_toujours_hors_schema_modele_suivant(llm_simule):
    def repondre(nom, prompt):
        return {"autre": 1} if nom == "groq:m1" else OK

    appels = llm_simule(repondre)
    trace: dict = {}
    llm.generer_structure("x", Sortie, settings=_settings("groq:m1", "google:g"), trace=trace)
    assert appels == ["groq:m1", "groq:m1", "google:g"]
    assert "reponse non conforme" in trace["incidents"][0]


def test_tous_les_modeles_indisponibles(llm_simule):
    def repondre(nom, prompt):
        raise _http(404, nom)

    llm_simule(repondre)
    with pytest.raises(llm.AppelLLMError) as exc:
        llm.generer_structure("x", Sortie, settings=_settings("groq:a", "google:b"))
    assert "groq:a, google:b" in str(exc.value)
    assert not isinstance(exc.value, llm.QuotaEpuiseError)


def test_reessai_apres_echec_transitoire(llm_simule):
    appels: list[str] = []

    def repondre(nom, prompt):
        if len(appels) <= 2:  # 1er passage : les 2 modeles satures
            raise _http(503, nom)
        return OK

    appels = llm_simule(repondre)
    trace: dict = {}
    llm.generer_structure(
        "x", Sortie, settings=_settings("groq:a", "google:b", tentatives=2), trace=trace
    )
    assert trace["tentative"] == 2
    assert appels == ["groq:a", "google:b", "groq:a"]


def test_quota_journalier_bascule_et_n_est_plus_sollicite(llm_simule):
    def repondre(nom, prompt):
        if nom == "groq:a":
            raise _quota_jour(nom)
        raise _http(503, nom)

    appels = llm_simule(repondre)
    with pytest.raises(llm.AppelLLMError):
        llm.generer_structure("x", Sortie, settings=_settings("groq:a", "google:b", tentatives=3))
    assert appels == ["groq:a", "google:b", "google:b", "google:b"]


def test_quota_epuise_partout(llm_simule):
    def repondre(nom, prompt):
        raise _quota_jour(nom)

    appels = llm_simule(repondre)
    with pytest.raises(llm.QuotaEpuiseError) as exc:
        llm.generer_structure(
            "x", Sortie, settings=_settings("groq:a", "groq:b", "google:c", tentatives=3)
        )
    assert appels == ["groq:a", "groq:b", "google:c"]  # jamais deux fois le meme
    assert "autre cle" in str(exc.value)


def test_limite_par_minute_n_exclut_pas_le_modele(llm_simule):
    vus: list[str] = []

    def repondre(nom, prompt):
        if len(vus) == 1:
            raise _http(429, nom, "Rate limit reached on tokens per minute (TPM)", retry_after=20)
        return OK

    vus = llm_simule(repondre)
    llm.generer_structure("x", Sortie, settings=_settings("groq:a", tentatives=2))
    assert vus == ["groq:a", "groq:a"]


def test_session_partagee_garde_les_modeles_hors_quota(llm_simule):
    def repondre(nom, prompt):
        if nom == "groq:a":
            raise _quota_jour(nom)
        return OK

    appels = llm_simule(repondre)
    session = llm.SessionLLM()
    reglages = _settings("groq:a", "google:b")
    llm.generer_structure("x", Sortie, settings=reglages, session=session)
    llm.generer_structure("y", Sortie, settings=reglages, session=session)
    assert appels == ["groq:a", "google:b", "google:b"]
    assert session.hors_quota == {"groq:a"}
    assert session.reponses == ["google:b", "google:b"]


# --------------------------------------------------------------------------- #
# Budget et reglages
# --------------------------------------------------------------------------- #
def test_budget_d_appels(llm_simule):
    def repondre(nom, prompt):
        raise _http(503, nom)

    appels = llm_simule(repondre)
    with pytest.raises(llm.BudgetLLMEpuise):
        llm.generer_structure(
            "x", Sortie, settings=_settings("groq:a", "google:b", "google:c", max_appels=2)
        )
    assert appels == ["groq:a", "google:b"]


def test_reglages_transmis_au_modele(monkeypatch):
    from pydantic_ai.models.function import AgentInfo, FunctionModel
    from pydantic_ai.profiles import ModelProfile

    vus: list[AgentInfo] = []

    def fonction(messages, info: AgentInfo):
        vus.append(info)
        return llm.construire_reponse(OK.model_dump(), info.model_request_parameters, "m")

    # profil d'un modele a raisonnement (gpt-oss) : sinon `thinking` est ignore
    profil = ModelProfile(supports_thinking=True, supports_json_schema_output=True)
    monkeypatch.setattr(
        llm, "_construire_modele", lambda nom, s: FunctionModel(fonction, profile=profil)
    )
    llm.generer_structure("x", Sortie, settings=_settings(temperature=0.2, delai_s=42.0))
    (info,) = vus
    assert info.model_settings["temperature"] == 0.2
    assert info.model_settings["request_timeout"] == 42.0
    assert info.model_request_parameters.thinking is False  # reflexion au plus bas
    assert info.model_request_parameters.output_mode == "native"


def test_sans_cle_aucun_appel(llm_simule):
    appels = llm_simule(lambda nom, prompt: OK)
    with pytest.raises(llm.AppelLLMError, match="GROQ_API_KEY"):
        llm.generer_structure("x", Sortie, settings=Settings(modele="groq:a", cles={}))
    assert appels == []


def test_vrai_modele_refuse_hors_tests_live():
    """Garde-fou de conftest : un vrai modele ne peut pas envoyer de requete."""
    with pytest.raises(RuntimeError, match="ALLOW_MODEL_REQUESTS"):
        llm.generer_structure("x", Sortie, settings=_settings("groq:openai/gpt-oss-120b"))


# --------------------------------------------------------------------------- #
# Description des erreurs
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    ("erreur", "attendu"),
    [
        (_http(404, "m", "projects/123456789 not found"), "404 modele introuvable"),
        (_http(503, "m"), "503 modele sature"),
        (_http(429, "m", "tokens per minute", retry_after=10), "429 limite de debit"),
        (_quota_jour("m"), "429 quota epuise"),
        (_http(429, "m", "slow down", retry_after=3600), "429 quota epuise"),
        (ModelHTTPError.for_category(ModelQuotaExceededError, status_code=429, model_name="m"),
         "429 quota epuise"),
        (ModelHTTPError.for_category(ModelRateLimitError, status_code=429, model_name="m"),
         "429 limite de debit"),
        (ModelRequestTimeout("m", 90.0), "delai depasse (90 s)"),
        (ValueError("boum"), "ValueError"),
    ],
)
def test_decrire_erreur_sans_message_du_serveur(erreur, attendu):
    texte = llm.decrire_erreur(erreur)
    assert texte == attendu
    assert "123456789" not in texte


def test_jetons_hors_cache():
    from pydantic_ai.usage import RequestUsage

    jetons = llm.Jetons()
    jetons.ajouter(RequestUsage(input_tokens=2000, cache_read_tokens=1792, output_tokens=80))
    jetons.ajouter(RequestUsage(input_tokens=2100, cache_read_tokens=1792, output_tokens=60))
    jetons.ajouter(None)  # reponse sans usage (rejeu au format 1)
    assert (jetons.entree, jetons.cache, jetons.sortie) == (4100, 3584, 140)
    assert jetons.comptes == 656
    assert jetons.lisible() == "4100 en entree (dont 3584 en cache), 140 en sortie : 656 hors cache"
    assert not llm.Jetons() and (jetons + llm.Jetons(1, 0, 1)).comptes == 658


def test_la_session_compte_les_jetons(llm_simule, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "cle-de-test")
    llm_simule(lambda nom, prompt: {"pays": "France", "capitale": "Paris"})
    session = llm.SessionLLM(max_appels=2)
    from pydantic import BaseModel

    class Capitale(BaseModel):
        pays: str
        capitale: str

    from nlu.config import load_settings
    llm.generer_structure("Capitale de la France ?", Capitale, settings=load_settings(), session=session)
    assert session.jetons.entree > 0 and session.jetons.sortie > 0
