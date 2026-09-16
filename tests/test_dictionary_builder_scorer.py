from __future__ import annotations

import json
from pathlib import Path

from dictionary_builder.scorer import evaluer_dictionnaire

REPO = Path(__file__).resolve().parent.parent
REF = REPO / "data_dictionary" / "telco_dictionary.json"


def test_score_reference_identique():
    brut = json.loads(REF.read_text(encoding="utf-8"))
    score = evaluer_dictionnaire(brut, brut)
    assert score.global_score == 1.0
    assert score.ok is True
    assert score.dimension_score == 1.0
    assert score.mesure_score == 1.0
    assert score.table_score == 1.0
    assert score.quality_score == 1.0
    assert score.metadata_completed == score.metadata_total


def test_score_mesures_rapprochees_par_nom_malgre_cle_differente():
    reference = json.loads(REF.read_text(encoding="utf-8"))
    draft = json.loads(REF.read_text(encoding="utf-8"))
    for mesure in draft["mesures"]:
        mesure["cle"] = mesure["nom"].lower().replace(" ", "_")
        mesure["alias"] = [mesure["cle"]]

    score = evaluer_dictionnaire(draft, reference)

    assert score.mesure_score == 1.0
    assert score.missing_mesures == []
    assert score.extra_mesures == []


def test_score_detecte_les_elements_manquants():
    draft = {
        "version": "2.0.0",
        "modele_semantique": {
            "table": "Clients",
            "tables": [{"nom": "Clients", "role": "fait"}],
        },
        "dimensions": [
            {"champ": "genre", "libelle": "Genre", "table": "Clients", "type": "categoriel"},
        ],
        "mesures": [
            {"cle": "taux_resiliation", "nom": "Taux de resiliation", "table": "Clients", "type": "pourcentage"},
        ],
    }
    score = evaluer_dictionnaire(draft, REF)
    assert score.global_score < 1.0
    assert len(score.missing_dimensions) > 0
    assert len(score.missing_mesures) > 0
    assert score.ok is False


def test_score_qualite_signale_metadata_incompletes():
    reference = json.loads(REF.read_text(encoding="utf-8"))
    draft = {
        "modele_semantique": {"tables": [{"nom": "Clients"}], "relations": []},
        "dimensions": [{
            "table": "Clients", "champ": "genre", "libelle": "Genre",
            "type": "categoriel", "alias": ["genre"],
        }],
        "mesures": [],
    }

    score = evaluer_dictionnaire(draft, reference)

    assert score.quality_score < 1.0
    assert score.metadata_completed < score.metadata_total


def test_score_qualite_pondere_identite_et_dax():
    draft = {
        "modele_semantique": {"tables": [{"nom": "Clients"}], "relations": []},
        "dimensions": [{
            "table": "Clients", "champ": "genre", "libelle": "Genre",
            "description": "Genre du client.", "type": "categoriel",
            "alias": ["genre"], "valeurs": [{"source": "F", "libelle": "Femme"}],
        }],
        "mesures": [],
    }

    score = evaluer_dictionnaire(draft, REF)

    assert score.quality_score > 0.5
