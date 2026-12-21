"""Harnais d'evaluation (scripts/evaluer_agent.py) : rejeu, enregistrement, garde-fous.

Aucun appel reseau : le "vrai" LLM est remplace par une fonction locale et la
validation des schemas PBIR par un valideur factice.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from nlu import extractor
from nlu.binding import champs_depuis_source
from nlu.config import Settings
from nlu.dictionary import load_dictionary
from nlu.schema import RapportSpec

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import evaluer_agent as ev  # noqa: E402

CLE_TEST = "cle-de-test-tres-secrete"
FICHE_1 = "01_churn_par_type_de_contrat.json"


class _Reponse:
    def __init__(self, text: str):
        self.text = text
        self.parsed = None


def _interdit(*args, **kwargs):
    raise AssertionError("appel LLM reel pendant un rejeu")


def _pbir_ok(dossier: Path) -> tuple[bool, str]:
    return True, ""


def _reglages() -> Settings:
    return Settings(
        gemini_api_key=CLE_TEST, gemini_model="m1", temperature=0.0,
        modeles_secours=(), thinking_budget=0, tentatives=1,
    )


def _spec_attendue(fixture_id: int) -> dict:
    ((_, fixture),) = ev.charger_fixtures_metier([fixture_id])
    return fixture["spec_attendu"]


def _evaluer(
    tmp_path: Path, ids: list[int], *, enregistrer: bool = False,
    settings: Settings | None = None, **kw,
):
    return ev.evaluer(
        ev.charger_fixtures_metier(ids),
        mode="pipeline",
        enregistrer=enregistrer,
        dico=load_dictionary(),
        champs=champs_depuis_source(ev.CHAMPS_MODELE_DEFAUT),
        dossier_enregistrements=tmp_path / "enregistrements",
        dossier_rapports=tmp_path / "rapports",
        valideur_pbir=_pbir_ok,
        settings=settings or (_reglages() if enregistrer else None),
        afficher=lambda _texte: None,
        **kw,
    )


@pytest.fixture
def faux_llm(monkeypatch) -> list[str]:
    """Remplace le vrai LLM : repond la spec attendue du besoin cite dans le prompt.
    Renvoie la liste des modeles appeles."""
    appels: list[str] = []
    specs = {
        f'"""{f["description_metier"].strip()}"""': f["spec_attendu"]
        for _, f in ev.charger_fixtures_metier()
    }

    def repondre(client, types, modele, prompt, temperature, avec_schema, thinking_budget=None):
        appels.append(modele)
        for besoin, spec in specs.items():
            if besoin in prompt:
                return _Reponse(json.dumps(spec, ensure_ascii=False))
        raise AssertionError("prompt sans besoin de reference")

    monkeypatch.setattr(extractor, "_appeler_gemini", repondre)
    return appels


# --------------------------------------------------------------------------- #
def test_rejeu_sans_enregistrement_n_appelle_pas_le_llm(tmp_path, monkeypatch):
    monkeypatch.setattr(extractor, "_appeler_gemini", _interdit)
    (ligne,) = _evaluer(tmp_path, [1])
    assert ligne.statut == ev.STATUT_SANS_ENREGISTREMENT
    assert "--enregistrer" in ligne.message
    assert ligne.appels_llm == 0
    assert not (tmp_path / "enregistrements").exists()


def test_enregistrement_puis_rejeu_identique(tmp_path, faux_llm, monkeypatch):
    (enregistree,) = _evaluer(tmp_path, [1], enregistrer=True)
    assert faux_llm == ["m1"]
    assert enregistree.appels_reels == 1

    fiche = json.loads((tmp_path / "enregistrements" / FICHE_1).read_text(encoding="utf-8"))
    assert fiche["fixture"] == 1
    ((reponse,),) = fiche["reponses"].values()
    assert reponse["modele"] == "m1"
    assert reponse["sortie"] == "structure"
    assert reponse["reponse"] == _spec_attendue(1)

    monkeypatch.setattr(extractor, "_appeler_gemini", _interdit)
    (rejouee,) = _evaluer(tmp_path, [1])
    for ligne in (enregistree, rejouee):
        assert ligne.statut == ev.STATUT_OK
        assert ligne.spec_valide is True
        assert ligne.binding_ok is True
        assert ligne.pbir_ok is True
        assert ligne.tours_correction == 0
        assert ligne.appels_llm == 1
        assert ligne.pertinence == (1.0, 1.0, 1.0)
    assert rejouee.appels_reels == 0
    assert rejouee.modeles == ["m1"]


def test_enregistrement_ne_rappelle_pas_ce_qui_est_deja_enregistre(tmp_path, faux_llm):
    _evaluer(tmp_path, [1], enregistrer=True)
    (ligne,) = _evaluer(tmp_path, [1], enregistrer=True)
    assert faux_llm == ["m1"]  # un seul appel reel sur les deux passages
    assert (ligne.appels_llm, ligne.appels_reels) == (1, 0)


def test_reponses_rejouees_dans_l_ordre(tmp_path, monkeypatch):
    """Reponse non conforme puis conforme pour le meme prompt : les deux sont
    enregistrees, puis rejouees dans le meme ordre."""
    reponses = iter([_Reponse("pas du json"), _Reponse(json.dumps(_spec_attendue(1)))])
    monkeypatch.setattr(extractor, "_appeler_gemini", lambda *a, **k: next(reponses))
    (enregistree,) = _evaluer(tmp_path, [1], enregistrer=True)
    assert enregistree.appels_llm == 2

    fiche = json.loads((tmp_path / "enregistrements" / FICHE_1).read_text(encoding="utf-8"))
    ((premiere, seconde),) = fiche["reponses"].values()
    assert (premiere["texte"], premiere["sortie"]) == ("pas du json", "structure")
    assert seconde["sortie"] == "json"

    monkeypatch.setattr(extractor, "_appeler_gemini", _interdit)
    (rejouee,) = _evaluer(tmp_path, [1])
    assert rejouee.appels_llm == 2
    assert rejouee.spec_valide is True


def test_incidents_notes_sur_la_reponse_puis_rejoues(tmp_path, monkeypatch):
    """m1 hors quota, m2 repond : l'incident est resume sur la reponse de m2,
    sans le message du serveur, et reapparait au rejeu."""
    spec = json.dumps(_spec_attendue(1))

    def repondre(client, types, modele, prompt, temperature, avec_schema, thinking_budget=None):
        if modele == "m1":
            raise RuntimeError("429 RESOURCE_EXHAUSTED. consumer: projects/123456789")
        return _Reponse(spec)

    monkeypatch.setattr(extractor, "_appeler_gemini", repondre)
    reglages = Settings(gemini_api_key=CLE_TEST, gemini_model="m1", temperature=0.0,
                        modeles_secours=("m2",), thinking_budget=0, tentatives=1)
    (enregistree,) = _evaluer(tmp_path, [1], enregistrer=True, settings=reglages)
    assert enregistree.incidents == ["m1 / structure : 429 quota epuise"]
    assert enregistree.appels_llm == 1  # l'erreur 429 ne compte pas

    texte = (tmp_path / "enregistrements" / FICHE_1).read_text(encoding="utf-8")
    assert "projects/123456789" not in texte
    ((reponse,),) = json.loads(texte)["reponses"].values()
    assert (reponse["modele"], reponse["incidents"]) == ("m2", ["m1 / structure : 429 quota epuise"])

    monkeypatch.setattr(extractor, "_appeler_gemini", _interdit)
    (rejouee,) = _evaluer(tmp_path, [1])
    assert rejouee.incidents == enregistree.incidents
    assert rejouee.modeles == ["m2"]


@pytest.mark.parametrize(
    ("erreur", "attendu"),
    [
        (RuntimeError("429 RESOURCE_EXHAUSTED. projects/123456789"), "429 quota epuise"),
        (RuntimeError("503 UNAVAILABLE. high demand"), "503 modele sature"),
        (RuntimeError("418 I'm a teapot"), "418 erreur"),
        (RuntimeError("resource_exhausted"), "quota epuise"),
        (TimeoutError("The read operation timed out"), "TimeoutError"),
    ],
)
def test_incident_resume_sans_message_du_serveur(erreur, attendu):
    assert ev.decrire_incident(erreur) == attendu


def test_plafond_d_appels_reels(tmp_path, faux_llm):
    lignes = _evaluer(tmp_path, [1, 2], enregistrer=True, plafond_appels_reels=1)
    assert [l.statut for l in lignes] == [ev.STATUT_OK, ev.STATUT_BUDGET]
    assert faux_llm == ["m1"]
    assert not (tmp_path / "enregistrements" / "02_churn_selon_anciennete.json").exists()


def test_cle_dans_une_reponse_jamais_ecrite(tmp_path, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", CLE_TEST)
    spec = dict(_spec_attendue(1), titre_rapport=f"fuite {CLE_TEST}")
    monkeypatch.setattr(extractor, "_appeler_gemini", lambda *a, **k: _Reponse(json.dumps(spec)))
    with pytest.raises(ev.CleDetectee):
        _evaluer(tmp_path, [1], enregistrer=True)
    assert not (tmp_path / "enregistrements").exists()


@pytest.mark.parametrize("cle", ["AIza" + "B" * 35, "sk-" + "a1" * 12, "xai-" + "Z9" * 12])
def test_motifs_de_cle_refuses(cle):
    with pytest.raises(ev.CleDetectee):
        ev.verifier_absence_de_cle(json.dumps({"titre_rapport": cle}))


def test_texte_ordinaire_accepte():
    ev.verifier_absence_de_cle(json.dumps(_spec_attendue(1), ensure_ascii=False))


def test_enregistrements_versionnes_lisibles_et_sans_cle():
    for chemin in sorted(ev.DOSSIER_ENREGISTREMENTS.glob("*.json")):
        texte = chemin.read_text(encoding="utf-8")
        ev.verifier_absence_de_cle(texte)
        fiche = ev.FicheEnregistrement.model_validate_json(texte)
        assert chemin.name.startswith(f"{fiche.fixture:02d}_")


def test_pertinence_meme_methode_que_score_extraction():
    attendu = RapportSpec.model_validate(_spec_attendue(1))
    partiel = attendu.model_copy(update={"kpis": ["taux_resiliation"]})
    (k, d, v), ecarts = ev.comparer(attendu, partiel)
    assert (k, d, v) == (0.5, 1.0, 1.0)
    assert ecarts == ["kpis attendu=['arpu', 'taux_resiliation'] obtenu=['taux_resiliation']"]


def test_mode_pas_encore_disponible(capsys):
    assert ev.main(["--mode", "correction"]) == 2
    assert "Phase 1" in capsys.readouterr().err


def test_main_enregistre_puis_rejoue_et_ecrit_le_tableau(tmp_path, faux_llm, monkeypatch):
    monkeypatch.setattr(ev, "valideur_pbir_microsoft", lambda: _pbir_ok)
    argv = ["--fixtures", "1", "--enregistrements", str(tmp_path / "enr"),
            "--sortie", str(tmp_path / "out")]
    monkeypatch.setenv("GEMINI_API_KEY", CLE_TEST)
    assert ev.main([*argv, "--enregistrer"]) == 0
    assert len(faux_llm) == 1

    monkeypatch.setattr(extractor, "_appeler_gemini", _interdit)
    monkeypatch.delenv("GEMINI_API_KEY")
    assert ev.main(argv) == 0

    (tableau,) = (tmp_path / "out").glob("evaluation_pipeline_*.md")
    texte = tableau.read_text(encoding="utf-8")
    assert "rejeu de" in texte
    assert ("| 01 | churn_par_type_de_contrat | oui | oui | oui | 0 | 1 | 1.00 / 1.00 / 1.00 |"
            in texte)
    assert "| **Total** | **1/1** | 1/1 | 1/1 | 0 | 1 | 1.00 / 1.00 / 1.00 |" in texte
    assert CLE_TEST not in texte
