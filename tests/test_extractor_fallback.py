"""Chaine de modeles Gemini : repli sur un modele de secours, repli sans schema.

Aucun appel reseau : `_appeler_gemini` est remplace.
"""

from __future__ import annotations

import pytest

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


class _Reponse:
    def __init__(self, parsed=None, text=None):
        self.parsed = parsed
        self.text = text


def _settings(principal: str, *secours: str, tentatives: int = 1) -> Settings:
    return Settings(
        gemini_api_key="cle-de-test",
        gemini_model=principal,
        temperature=0.0,
        offline=False,
        modeles_secours=tuple(secours),
        thinking_budget=0,
        tentatives=tentatives,
    )


def test_modeles_dedoublonne():
    s = _settings("a", "b", "a", "c")
    assert s.modeles == ("a", "b", "c")


def test_bascule_sur_modele_de_secours(monkeypatch, dico):
    appels: list[tuple[str, bool]] = []

    def faux(client, types, modele, prompt, temperature, avec_schema, thinking=None):
        appels.append((modele, avec_schema))
        if modele == "retire":
            raise RuntimeError("404 NOT_FOUND: this model is no longer available to new users")
        return _Reponse(parsed=SPEC)

    monkeypatch.setattr(extractor, "_appeler_gemini", faux)
    trace: dict = {}
    spec = extractor.extraire_spec(
        "besoin", settings=_settings("retire", "vivant"), dico=dico,
        offline=False, trace_appel=trace,
    )
    assert spec.kpis == ["nb_clients"]
    assert trace["modele"] == "vivant"
    # le modele retire n'est essaye qu'une fois (pas de second essai sans schema)
    assert appels == [("retire", True), ("vivant", True)]
    assert trace["incidents"]


def test_modele_sature_est_abandonne(monkeypatch, dico):
    appels: list[str] = []

    def faux(client, types, modele, prompt, temperature, avec_schema, thinking=None):
        appels.append(modele)
        if modele == "sature":
            raise RuntimeError("503 UNAVAILABLE: this model is currently experiencing high demand")
        return _Reponse(parsed=SPEC)

    monkeypatch.setattr(extractor, "_appeler_gemini", faux)
    trace: dict = {}
    extractor.extraire_spec(
        "besoin", settings=_settings("sature", "vivant"), dico=dico,
        offline=False, trace_appel=trace,
    )
    assert appels == ["sature", "vivant"]
    assert trace["modele"] == "vivant"


def test_repli_sans_schema_sur_le_meme_modele(monkeypatch, dico):
    appels: list[tuple[str, bool]] = []

    def faux(client, types, modele, prompt, temperature, avec_schema, thinking=None):
        appels.append((modele, avec_schema))
        if avec_schema:
            raise RuntimeError("response_schema not supported for this configuration")
        return _Reponse(text=SPEC.model_dump_json())

    monkeypatch.setattr(extractor, "_appeler_gemini", faux)
    trace: dict = {}
    spec = extractor.extraire_spec(
        "besoin", settings=_settings("m1", "m2"), dico=dico, offline=False, trace_appel=trace
    )
    assert spec.kpis == ["nb_clients"]
    assert appels[:2] == [("m1", True), ("m1", False)]
    assert trace["modele"] == "m1"
    assert trace["mode"] == "json"


def test_reponse_non_conforme_puis_json_libre(monkeypatch, dico):
    def faux(client, types, modele, prompt, temperature, avec_schema, thinking=None):
        if avec_schema:
            return _Reponse(text="pas du json")
        return _Reponse(text="```json\n" + SPEC.model_dump_json() + "\n```")

    monkeypatch.setattr(extractor, "_appeler_gemini", faux)
    spec = extractor.extraire_spec("besoin", settings=_settings("m1"), dico=dico, offline=False)
    assert spec.titre_rapport == "T"


def test_tous_les_modeles_indisponibles(monkeypatch, dico):
    def faux(client, types, modele, prompt, temperature, avec_schema, thinking=None):
        raise RuntimeError("404 NOT_FOUND: no longer available")

    monkeypatch.setattr(extractor, "_appeler_gemini", faux)
    with pytest.raises(extractor.ExtractionError) as exc:
        extractor.extraire_spec("besoin", settings=_settings("a", "b"), dico=dico, offline=False)
    assert "a, b" in str(exc.value)


def test_reessai_apres_echec_transitoire(monkeypatch, dico):
    """Un 503 sur tous les modeles au 1er passage doit etre rattrape au 2e."""
    appels: list[str] = []
    monkeypatch.setattr(extractor, "_DELAI_REESSAI", 0.0)

    def faux(client, types, modele, prompt, temperature, avec_schema, thinking=None):
        appels.append(modele)
        if len(appels) <= 2:  # 1er passage : les 2 modeles sont satures
            raise RuntimeError("503 UNAVAILABLE: currently experiencing high demand")
        return _Reponse(parsed=SPEC)

    monkeypatch.setattr(extractor, "_appeler_gemini", faux)
    trace: dict = {}
    spec = extractor.extraire_spec(
        "besoin", settings=_settings("m1", "m2", tentatives=2), dico=dico,
        offline=False, trace_appel=trace,
    )
    assert spec.kpis == ["nb_clients"]
    assert trace["tentative"] == 2
    assert appels == ["m1", "m2", "m1"]


def test_quota_bascule_sur_le_modele_suivant(monkeypatch, dico):
    """Le quota gratuit est par modele : m1 a sec -> essayer m2."""
    appels: list[str] = []
    monkeypatch.setattr(extractor, "_DELAI_REESSAI", 0.0)

    def faux(client, types, modele, prompt, temperature, avec_schema, thinking=None):
        appels.append(modele)
        if modele == "m1":
            raise RuntimeError("429 RESOURCE_EXHAUSTED: you exceeded your current quota")
        return _Reponse(parsed=SPEC)

    monkeypatch.setattr(extractor, "_appeler_gemini", faux)
    trace: dict = {}
    extractor.extraire_spec(
        "besoin", settings=_settings("m1", "m2", tentatives=2), dico=dico,
        offline=False, trace_appel=trace,
    )
    assert trace["modele"] == "m2"
    assert appels == ["m1", "m2"]  # m1 essaye une seule fois


def test_quota_epuise_partout(monkeypatch, dico):
    """Tous les modeles a sec : erreur dediee, et aucun modele re-sollicite."""
    appels: list[str] = []
    monkeypatch.setattr(extractor, "_DELAI_REESSAI", 0.0)

    def faux(client, types, modele, prompt, temperature, avec_schema, thinking=None):
        appels.append(modele)
        raise RuntimeError("429 RESOURCE_EXHAUSTED: you exceeded your current quota")

    monkeypatch.setattr(extractor, "_appeler_gemini", faux)
    with pytest.raises(extractor.QuotaEpuiseError) as exc:
        extractor.extraire_spec(
            "besoin", settings=_settings("m1", "m2", "m3", tentatives=3),
            dico=dico, offline=False,
        )
    # un appel par modele, jamais deux fois le meme malgre tentatives=3
    assert appels == ["m1", "m2", "m3"]
    assert "quota" in str(exc.value).lower()
    assert "offline" in str(exc.value).lower()


def test_budget_de_reflexion_transmis(monkeypatch, dico):
    vus: list = []

    def faux(client, types, modele, prompt, temperature, avec_schema, thinking=None):
        vus.append(thinking)
        return _Reponse(parsed=SPEC)

    monkeypatch.setattr(extractor, "_appeler_gemini", faux)
    extractor.extraire_spec("besoin", settings=_settings("m1"), dico=dico, offline=False)
    assert vus == [0]  # reflexion desactivee au 1er essai


def test_trace_hors_ligne(fixtures_metier, dico):
    trace: dict = {}
    extractor.extraire_spec(
        fixtures_metier[0]["description_metier"], dico=dico, offline=True, trace_appel=trace
    )
    assert trace["mode"] == "hors-ligne"
    assert trace["modele"] is None
