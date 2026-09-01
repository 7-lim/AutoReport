"""Extraction en mode hors-ligne : plomberie + rejeu du corpus de reference."""

from __future__ import annotations

import pytest

from tests.conftest import spec_depuis_fixture
from nlu.extractor import ExtractionError, extraire_et_valider, extraire_spec, trace_lisible


def test_extraction_hors_ligne_rejoue_la_fixture(fixture_metier, dico):
    spec, res = extraire_et_valider(fixture_metier["description_metier"], dico=dico, offline=True)
    assert res.ok
    assert spec == spec_depuis_fixture(fixture_metier)


def test_trace_lisible_est_francaise_et_complete(fixture_metier, dico):
    spec = extraire_spec(fixture_metier["description_metier"], dico=dico, offline=True)
    trace = trace_lisible(spec, dico)
    assert "TITRE DU RAPPORT" in trace
    assert "KPIs (mesures)" in trace
    assert "VISUALISATIONS" in trace
    assert "INCONNU DU DICTIONNAIRE" not in trace


def test_description_vide_leve_une_erreur():
    with pytest.raises(ExtractionError):
        extraire_spec("   ", offline=True)


def test_description_inconnue_hors_ligne_leve_une_erreur():
    with pytest.raises(ExtractionError):
        extraire_spec("Combien de clients habitent a Marseille ?", offline=True)


def test_offline_par_defaut_sans_cle(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    monkeypatch.delenv("AUTOREPORT_OFFLINE", raising=False)
    from nlu.config import load_settings

    assert load_settings().offline is True
