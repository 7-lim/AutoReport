"""Harnais d'evaluation (scripts/evaluer_agent.py) : rejeu, enregistrement, garde-fous.

Aucun appel reseau : le "vrai" LLM est remplace par une fonction locale et la
validation des schemas PBIR par un valideur factice.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from pydantic_ai.exceptions import ModelHTTPError

from nlu.binding import champs_depuis_source
from nlu.config import Settings
from nlu.dictionary import load_dictionary
from nlu.schema import RapportSpec

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import evaluer_agent as ev  # noqa: E402

CLE_TEST = "cle-de-test-tres-secrete"
FICHE_1 = "01_churn_par_type_de_contrat.json"


def _interdit(nom, prompt):
    raise AssertionError("appel LLM reel pendant un rejeu")


def _pbir_ok(dossier: Path) -> tuple[bool, str]:
    return True, ""


def _reglages(*secours: str) -> Settings:
    return Settings(modele="groq:m1", modeles_secours=secours,
                    cles={"groq": CLE_TEST}, tentatives=1)


def _spec_attendue(fixture_id: int) -> dict:
    ((_, fixture),) = ev.charger_fixtures_metier([fixture_id])
    return fixture["spec_attendu"]


def _evaluer(
    tmp_path: Path, ids: list[int], *, enregistrer: bool = False,
    settings: Settings | None = None, mode: str = "pipeline", **kw,
):
    return ev.evaluer(
        ev.charger_fixtures_metier(ids),
        mode=mode,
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
def faux_llm(llm_simule) -> list[str]:
    """Remplace le vrai LLM : repond la spec attendue du besoin cite dans le prompt.
    Renvoie la liste des modeles appeles."""
    specs = {
        f'"""{f["description_metier"].strip()}"""': f["spec_attendu"]
        for _, f in ev.charger_fixtures_metier()
    }

    def repondre(nom, prompt):
        for besoin, spec in specs.items():
            if besoin in prompt:
                return spec
        raise AssertionError("prompt sans besoin de reference")

    return llm_simule(repondre)


# --------------------------------------------------------------------------- #
def test_rejeu_sans_enregistrement_n_appelle_pas_le_llm(tmp_path, llm_simule):
    llm_simule(_interdit)
    (ligne,) = _evaluer(tmp_path, [1])
    assert ligne.statut == ev.STATUT_SANS_ENREGISTREMENT
    assert "--enregistrer" in ligne.message
    assert ligne.appels_llm == 0
    assert not (tmp_path / "enregistrements").exists()


def test_enregistrement_puis_rejeu_identique(tmp_path, faux_llm, llm_simule):
    (enregistree,) = _evaluer(tmp_path, [1], enregistrer=True)
    assert faux_llm == ["groq:m1"]
    assert enregistree.appels_reels == 1

    fiche = json.loads((tmp_path / "enregistrements" / FICHE_1).read_text(encoding="utf-8"))
    assert fiche["fixture"] == 1
    ((reponse,),) = fiche["reponses"].values()
    assert (reponse["fournisseur"], reponse["modele"]) == ("groq", "m1")
    assert reponse["sortie"] == "native"
    assert reponse["reponse"] == _spec_attendue(1)

    llm_simule(_interdit)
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
    assert faux_llm == ["groq:m1"]  # un seul appel reel sur les deux passages
    assert (ligne.appels_llm, ligne.appels_reels) == (1, 0)


def test_reponses_rejouees_dans_l_ordre(tmp_path, llm_simule):
    """Reponse non conforme puis conforme (reessai) pour le meme prompt : les deux
    sont enregistrees, puis rejouees dans le meme ordre."""
    reponses = iter(["pas du json", _spec_attendue(1)])
    llm_simule(lambda nom, prompt: next(reponses))
    (enregistree,) = _evaluer(tmp_path, [1], enregistrer=True)
    assert enregistree.appels_llm == 2

    fiche = json.loads((tmp_path / "enregistrements" / FICHE_1).read_text(encoding="utf-8"))
    ((premiere, seconde),) = fiche["reponses"].values()
    assert (premiere["texte"], premiere["sortie"]) == ("pas du json", "native")
    assert seconde["reponse"] == _spec_attendue(1)

    llm_simule(_interdit)
    (rejouee,) = _evaluer(tmp_path, [1])
    assert rejouee.appels_llm == 2
    assert rejouee.spec_valide is True


def test_incidents_notes_sur_la_reponse_puis_rejoues(tmp_path, llm_simule):
    """m1 hors quota, m2 repond : l'incident est resume sur la reponse de m2,
    sans le message du serveur, et reapparait au rejeu."""

    def repondre(nom, prompt):
        if nom == "groq:m1":
            raise ModelHTTPError(
                429, nom, body="requests per day (RPD). consumer: projects/123456789"
            )
        return _spec_attendue(1)

    llm_simule(repondre)
    (enregistree,) = _evaluer(tmp_path, [1], enregistrer=True, settings=_reglages("groq:m2"))
    assert enregistree.incidents == ["m1 / native : 429 quota epuise"]
    assert enregistree.appels_llm == 1  # l'erreur 429 ne compte pas

    texte = (tmp_path / "enregistrements" / FICHE_1).read_text(encoding="utf-8")
    assert "projects/123456789" not in texte
    ((reponse,),) = json.loads(texte)["reponses"].values()
    assert (reponse["modele"], reponse["incidents"]) == ("m2", ["m1 / native : 429 quota epuise"])

    llm_simule(_interdit)
    (rejouee,) = _evaluer(tmp_path, [1])
    assert rejouee.incidents == enregistree.incidents
    assert rejouee.modeles == ["m2"]


@pytest.mark.parametrize(
    ("erreur", "attendu"),
    [
        (ModelHTTPError(429, "m", body="RESOURCE_EXHAUSTED projects/123456789"), "429 quota epuise"),
        (ModelHTTPError(503, "m", body="high demand"), "503 modele sature"),
        (ModelHTTPError(418, "m", body="teapot"), "418 erreur"),
        (TimeoutError("The read operation timed out"), "TimeoutError"),
    ],
)
def test_incident_resume_sans_message_du_serveur(erreur, attendu):
    assert ev.decrire_incident(erreur) == attendu


def test_plafond_d_appels_reels(tmp_path, faux_llm):
    lignes = _evaluer(tmp_path, [1, 2], enregistrer=True, plafond_appels_reels=1)
    assert [l.statut for l in lignes] == [ev.STATUT_OK, ev.STATUT_BUDGET]
    assert faux_llm == ["groq:m1"]
    assert not (tmp_path / "enregistrements" / "02_churn_selon_anciennete.json").exists()


def test_cle_dans_une_reponse_jamais_ecrite(tmp_path, monkeypatch, llm_simule):
    monkeypatch.setenv("GROQ_API_KEY", CLE_TEST)
    spec = dict(_spec_attendue(1), titre_rapport=f"fuite {CLE_TEST}")
    llm_simule(lambda nom, prompt: spec)
    with pytest.raises(ev.CleDetectee):
        _evaluer(tmp_path, [1], enregistrer=True)
    assert not (tmp_path / "enregistrements").exists()


@pytest.mark.parametrize(
    "cle", ["AIza" + "B" * 35, "gsk_" + "c3" * 12, "sk-" + "a1" * 12, "xai-" + "Z9" * 12]
)
def test_motifs_de_cle_refuses(cle):
    with pytest.raises(ev.CleDetectee):
        ev.verifier_absence_de_cle(json.dumps({"titre_rapport": cle}))


def test_texte_ordinaire_accepte():
    ev.verifier_absence_de_cle(json.dumps(_spec_attendue(1), ensure_ascii=False))


def test_enregistrements_versionnes_lisibles_et_sans_cle():
    for chemin in sorted(ev.DOSSIER_ENREGISTREMENTS.rglob("*.json")):  # modifications/ compris
        texte = chemin.read_text(encoding="utf-8")
        ev.verifier_absence_de_cle(texte)
        fiche = ev.FicheEnregistrement.model_validate_json(texte)
        assert chemin.name.startswith(f"{fiche.fixture:02d}_")


def test_pertinence_indice_de_jaccard():
    attendu = RapportSpec.model_validate(_spec_attendue(1))
    partiel = attendu.model_copy(update={"kpis": ["taux_resiliation"]})
    (k, d, v), ecarts = ev.comparer(attendu, partiel)
    assert (k, d, v) == (0.5, 1.0, 1.0)
    assert ecarts == ["kpis attendu=['arpu', 'taux_resiliation'] obtenu=['taux_resiliation']"]


def test_mode_inconnu(tmp_path):
    with pytest.raises(ev.ModeIndisponible):
        _evaluer(tmp_path, [1], mode="inexistant")


def _script_agent(fixture_id: int) -> list:
    """Reponses d'un Concepteur qui reconstruit la spec attendue en une requete."""
    from pydantic_ai.messages import ToolCallPart

    spec = _spec_attendue(fixture_id)
    parts = []
    for v in spec["visualisations"]:
        args = {"type": v["type"], "titre": v["titre"], "mesures": v["mesures"]}
        if v.get("axe"):
            args["axe"] = v["axe"]
        parts.append(ToolCallPart("ajouter_visuel", args))
    parts.append(ToolCallPart("terminer", {"titre": spec["titre_rapport"],
                                           "reformulation": spec["reformulation"]}))
    return parts


def test_agent_enregistre_puis_rejoue(tmp_path, llm_scripte, reponse_analyste, reponse_revue):
    analyse = reponse_analyste(mesures=["taux_resiliation", "arpu"], axes=["contrat"])
    appels = llm_scripte(analyse, _script_agent(1), reponse_revue())
    (enregistree,) = _evaluer(tmp_path, [1], enregistrer=True, mode="agent")
    assert appels == ["groq:m1"] * 3
    assert enregistree.statut == ev.STATUT_OK
    assert (enregistree.spec_valide, enregistree.binding_ok, enregistree.pbir_ok) == (True, True, True)
    assert enregistree.pertinence == (1.0, 1.0, 1.0)

    fiche = json.loads((tmp_path / "enregistrements" / FICHE_1).read_text(encoding="utf-8"))
    assert fiche["format"] == 2
    # une conversation par etape : Analyste, Concepteur, revue du Critique
    (analyste,), (reponse,), (revue,) = fiche["reponses"].values()
    assert analyste["sortie"] == revue["sortie"] == "native"
    assert reponse["sortie"] == "outils" and "reponse" not in reponse
    noms = [p["tool_name"] for p in reponse["message"]["parts"]]
    assert noms == ["ajouter_visuel", "ajouter_visuel", "terminer"]

    llm_scripte()  # plus aucune reponse : un appel reel ferait echouer le test
    (rejouee,) = _evaluer(tmp_path, [1], mode="agent")
    assert (rejouee.statut, rejouee.appels_llm, rejouee.appels_reels) == (ev.STATUT_OK, 3, 0)
    assert rejouee.pertinence == (1.0, 1.0, 1.0)


def test_agent_et_pipeline_n_ont_pas_la_meme_empreinte(tmp_path, faux_llm, llm_scripte):
    """Les reponses du pipeline ne doivent pas etre servies a l'agent."""
    _evaluer(tmp_path, [1], enregistrer=True)
    llm_scripte()
    (ligne,) = _evaluer(tmp_path, [1], mode="agent")
    assert ligne.statut == ev.STATUT_SANS_ENREGISTREMENT


def test_changer_les_instructions_invalide_les_enregistrements(tmp_path, llm_scripte, monkeypatch):
    from agents import concepteur

    llm_scripte(_script_agent(1))
    _evaluer(tmp_path, [1], enregistrer=True, mode="agent")
    monkeypatch.setattr(concepteur, "METHODE", concepteur.METHODE + "Nouvelle consigne.\n")
    llm_scripte()
    (ligne,) = _evaluer(tmp_path, [1], mode="agent")
    assert ligne.statut == ev.STATUT_SANS_ENREGISTREMENT


def test_correction_rejoue_les_enregistrements_du_pipeline(tmp_path, faux_llm, llm_simule):
    """Meme prompt au premier tour : le mode correction rejoue la reponse du
    pipeline, sans appel reel ni tour de correction si la spec est bonne."""
    _evaluer(tmp_path, [1], enregistrer=True)
    llm_simule(_interdit)
    (ligne,) = _evaluer(tmp_path, [1], mode="correction")
    assert ligne.statut == ev.STATUT_OK
    assert (ligne.tours_correction, ligne.appels_llm, ligne.appels_reels) == (0, 1, 0)
    assert ligne.spec_valide and ligne.binding_ok


def test_correction_enregistre_les_tours(tmp_path, llm_simule):
    """Spec inventee puis corrigee : 2 reponses enregistrees (2 prompts), 1 tour
    de correction, puis meme resultat au rejeu."""
    bonne = _spec_attendue(1)
    fausse = json.loads(json.dumps(bonne))
    fausse["kpis"][0] = "churn_rate"
    fausse["visualisations"][0]["mesures"] = ["churn_rate"]
    reponses = iter([fausse, bonne])
    llm_simule(lambda nom, prompt: next(reponses))
    (enregistree,) = _evaluer(tmp_path, [1], enregistrer=True, mode="correction")
    assert (enregistree.tours_correction, enregistree.appels_llm) == (1, 2)
    assert enregistree.spec_valide is True
    assert any("tour 1 : kpis[0]" in n for n in enregistree.notes)

    fiche = json.loads((tmp_path / "enregistrements" / FICHE_1).read_text(encoding="utf-8"))
    assert len(fiche["reponses"]) == 2  # un prompt d'extraction, un de correction

    llm_simule(_interdit)
    (rejouee,) = _evaluer(tmp_path, [1], mode="correction")
    assert (rejouee.tours_correction, rejouee.appels_llm, rejouee.spec_valide) == (1, 2, True)


def test_main_enregistre_puis_rejoue_et_ecrit_le_tableau(
    tmp_path, faux_llm, llm_simule, monkeypatch
):
    monkeypatch.setattr(ev, "valideur_pbir_microsoft", lambda: _pbir_ok)
    argv = ["--fixtures", "1", "--enregistrements", str(tmp_path / "enr"),
            "--sortie", str(tmp_path / "out")]
    monkeypatch.setenv("AUTOREPORT_MODELE", "groq:m1")
    monkeypatch.setenv("AUTOREPORT_MODELES_SECOURS", "groq:m1")
    monkeypatch.setenv("GROQ_API_KEY", CLE_TEST)
    assert ev.main([*argv, "--enregistrer"]) == 0
    assert len(faux_llm) == 1

    llm_simule(_interdit)
    monkeypatch.delenv("GROQ_API_KEY")
    assert ev.main(argv) == 0

    (tableau,) = (tmp_path / "out").glob("evaluation_pipeline_*.md")
    texte = tableau.read_text(encoding="utf-8")
    assert "rejeu de" in texte
    assert ("| 01 | churn_par_type_de_contrat | oui | oui | oui | 0 | 1 | 1.00 / 1.00 / 1.00 |"
            in texte)
    assert "| **Total** | **1/1** | 1/1 | 1/1 | 0 | 1 | 1.00 / 1.00 / 1.00 |" in texte
    assert CLE_TEST not in texte


# --------------------------------------------------------------------------- #
# Jeu telecomchurn : modele a plusieurs tables
# --------------------------------------------------------------------------- #
def test_jeu_telecomchurn_coherent():
    from nlu.binding import reconcilier_pour_spec
    from nlu.validation import valider_spec

    jeu = ev.JEUX["telecomchurn"]
    dico = load_dictionary(jeu.dictionnaire)
    champs = champs_depuis_source(jeu.champs)
    cas = ev.charger_fixtures("agent", jeu="telecomchurn")
    assert [c["id"] for _, c in cas] == list(range(1, 9))
    for _, c in cas:
        spec = RapportSpec.model_validate(c["spec_attendu"])
        assert valider_spec(spec, dico).ok, c["nom"]
        assert reconcilier_pour_spec(dico, spec, champs).ok, c["nom"]
    # un besoin au moins passe par la relation clients -> operateurs
    assert any(v["axe"] == "operator_status"
               for _, c in cas for v in c["spec_attendu"]["visualisations"])


def test_main_jeu_telecomchurn_enregistre_puis_rejoue(tmp_path, llm_simule, monkeypatch):
    monkeypatch.setattr(ev, "valideur_pbir_microsoft", lambda: _pbir_ok)
    specs = {f'"""{c["description_metier"].strip()}"""': c["spec_attendu"]
             for _, c in ev.charger_fixtures("pipeline", jeu="telecomchurn")}

    def repondre(nom, prompt):
        assert "operator_status" in prompt  # dictionnaire du jeu, pas celui de Telco
        return next(s for b, s in specs.items() if b in prompt)

    appels = llm_simule(repondre)
    argv = ["--jeu", "telecomchurn", "--fixtures", "1", "--enregistrements",
            str(tmp_path / "enr"), "--sortie", str(tmp_path / "out")]
    monkeypatch.setenv("AUTOREPORT_MODELE", "groq:m1")
    monkeypatch.setenv("AUTOREPORT_MODELES_SECOURS", "groq:m1")
    monkeypatch.setenv("GROQ_API_KEY", CLE_TEST)
    assert ev.main([*argv, "--enregistrer"]) == 0
    assert len(appels) == 1
    assert (tmp_path / "enr" / "telecomchurn" / "01_churn_par_operateur.json").exists()

    llm_simule(_interdit)
    monkeypatch.delenv("GROQ_API_KEY")
    assert ev.main(argv) == 0
    (tableau,) = (tmp_path / "out").glob("evaluation_pipeline_telecomchurn_*.md")
    texte = tableau.read_text(encoding="utf-8")
    assert "jeu `telecomchurn`" in texte and "dictionnaire_multi_tables.json" in texte
    assert "| 01 | churn_par_operateur | oui | oui | oui | 0 | 1 | 1.00 / 1.00 / 1.00 |" in texte


@pytest.mark.parametrize("mode", ["modification", "mesures"])
def test_jeu_refuse_hors_modes_besoins(mode, capsys):
    with pytest.raises(SystemExit):
        ev.main(["--mode", mode, "--jeu", "telecomchurn"])
    assert "--jeu concerne les modes" in capsys.readouterr().err


# --------------------------------------------------------------------------- #
# Mode modification (Phase 6)
# --------------------------------------------------------------------------- #
def _cas_modification(cas_id: int) -> dict:
    ((_, cas),) = ev.charger_fixtures("modification", [cas_id])
    return cas


def test_cas_de_modification_coherents(dico):
    from nlu.validation import valider_spec

    cas = ev.charger_fixtures("modification")
    assert [c["id"] for _, c in cas] == [1, 2, 3, 4, 5, 6]
    for _, c in cas:
        depart = RapportSpec.model_validate(c["spec_depart"])
        attendu = RapportSpec.model_validate(c["spec_attendu"])
        assert valider_spec(depart, dico).ok and valider_spec(attendu, dico).ok
        assert c["demande"].strip()
        # chaque cas demande vraiment un changement, et la spec attendue le reussit
        assert ev.evaluer_modification(depart, attendu, depart,
                                       titres=c["comparer_titres"])[0] is False
        assert ev.evaluer_modification(depart, attendu, attendu,
                                       titres=c["comparer_titres"])[:2] == (True, True)


def test_evaluer_modification_distingue_les_ecarts():
    cas = _cas_modification(4)  # legende contrat sur le visuel 1
    depart, attendu = (RapportSpec.model_validate(cas[k]) for k in ("spec_depart", "spec_attendu"))
    # demande faite, mais le visuel 2 a change de type
    abime = attendu.model_copy(update={"visualisations": [
        attendu.visualisations[0],
        attendu.visualisations[1].model_copy(update={"type": "line_chart"})]})
    appliquee, reste, ecarts = ev.evaluer_modification(depart, attendu, abime)
    assert (appliquee, reste) == (True, False)
    assert ecarts == ["reste modifie : perdu bar_chart(nb_clients par mode_paiement)",
                      "reste modifie : en plus line_chart(nb_clients par mode_paiement)"]
    # titres ignores, filtre "dans" a une valeur = "egal"
    retitre = attendu.model_copy(update={"visualisations": [
        v.model_copy(update={"titre": "autre"}) for v in attendu.visualisations]})
    assert ev.evaluer_modification(depart, attendu, retitre)[:2] == (True, True)
    cas2 = _cas_modification(2)
    depart2, attendu2 = (RapportSpec.model_validate(cas2[k]) for k in ("spec_depart", "spec_attendu"))
    dans = attendu2.model_copy(update={"filtres": [
        attendu2.filtres[0].model_copy(update={"operateur": "dans"})]})
    assert ev.evaluer_modification(depart2, attendu2, dans)[:2] == (True, True)


def _evaluer_modification(tmp_path: Path, ids: list[int], *, enregistrer: bool = False):
    return ev.evaluer(
        ev.charger_fixtures("modification", ids),
        mode="modification",
        enregistrer=enregistrer,
        dico=load_dictionary(),
        champs=champs_depuis_source(ev.CHAMPS_MODELE_DEFAUT),
        dossier_enregistrements=tmp_path / "enregistrements",
        dossier_rapports=tmp_path / "rapports",
        valideur_pbir=_pbir_ok,
        settings=_reglages() if enregistrer else None,
        afficher=lambda _texte: None,
    )


def test_modification_enregistre_puis_rejoue(tmp_path, llm_scripte):
    from pydantic_ai.messages import ToolCallPart

    vus = []

    def concepteur(messages, info):
        vus.append(messages[0].parts[-1].content)
        return [ToolCallPart("modifier_visuel", {"numero": 1, "legende": "contrat"}),
                ToolCallPart("terminer", {"titre": "Resiliation par mode de paiement"})]

    appels = llm_scripte(concepteur)
    (ligne,) = _evaluer_modification(tmp_path, [4], enregistrer=True)
    assert appels == ["groq:m1"] and ligne.statut == ev.STATUT_OK
    assert (ligne.spec_valide, ligne.pbir_ok, ligne.modification_ok, ligne.reste_ok) == (
        True, True, True, True)
    assert "MODIFICATION D'UN RAPPORT EXISTANT" in vus[0]
    assert "modification : visuel 1 modifie : legende - -> contrat" in ligne.notes
    fiche = tmp_path / "enregistrements" / "modifications" / "04_ajouter_legende.json"
    assert fiche.exists()

    llm_scripte()  # rejeu : aucun appel
    (rejouee,) = _evaluer_modification(tmp_path, [4])
    assert (rejouee.appels_llm, rejouee.appels_reels, rejouee.modification_ok) == (1, 0, True)

    texte = ev.rendre_markdown(
        [rejouee], mode="modification", enregistrer=False, jour="2026-12-27", commande="x",
        source_champs=None, nb_champs=0, dossier_rapports=tmp_path,
        dossier_enregistrements=tmp_path)
    assert "| Modification appliquée | Reste inchangé |" in texte
    assert "| oui | oui |" in texte and "| 1/1 | 1/1 |" in texte


def test_modification_sans_enregistrement(tmp_path, llm_scripte):
    llm_scripte()
    (ligne,) = _evaluer_modification(tmp_path, [1])
    assert ligne.statut == ev.STATUT_SANS_ENREGISTREMENT
    assert ligne.modification_ok is None


# --------------------------------------------------------------------------- #
# Mode mesures (Phase 7)
# --------------------------------------------------------------------------- #
def _evaluer_mesures(tmp_path: Path, ids: list[int], *, enregistrer: bool = False):
    return ev.evaluer(
        ev.charger_fixtures("mesures", ids),
        mode="mesures",
        enregistrer=enregistrer,
        dico=load_dictionary(),
        champs=None,
        dossier_enregistrements=tmp_path / "enregistrements",
        dossier_rapports=tmp_path / "rapports",
        valideur_pbir=_pbir_ok,
        settings=_reglages() if enregistrer else None,
        afficher=lambda _texte: None,
    )


def _reponse_mesures(*mesures: dict) -> list:
    from pydantic_ai.messages import TextPart

    return [TextPart(json.dumps({"mesures": list(mesures)}, ensure_ascii=False))]


PART_MENSUELS = {
    "cle": "part_contrats_mensuels", "nom": "Part des contrats mensuels",
    "expression_dax": "DIVIDE(CALCULATE([Nombre de clients], 'Clients'[contrat] = \"Mensuel\"), "
                      "[Nombre de clients])",
    "format": "0.0%", "description": "d", "notion": "n",
}


def test_cas_de_mesures_coherents():
    from agents.mesures import structure_modele

    cas = ev.charger_fixtures("mesures")
    assert [c["id"] for _, c in cas] == [1, 2, 3, 4, 5, 6, 7, 8]
    defaut = load_dictionary()
    for _, c in cas:
        assert c["aucune_attendue"] == (not c["colonnes_attendues"])
        structure = structure_modele(ev.dictionnaire_du_cas(c, defaut))
        for col in c["colonnes_attendues"]:
            assert structure.table_de(col) is not None, (c["nom"], col)
        if c.get("table_attendue"):
            assert c["table_attendue"] in structure.tables
    # 6 a 8 : modele a plusieurs tables
    assert [c["id"] for _, c in cas if c.get("dictionnaire")] == [6, 7, 8]


def test_mesures_enregistre_puis_rejoue(tmp_path, llm_scripte):
    appels = llm_scripte(_reponse_mesures(PART_MENSUELS))
    (ligne,) = _evaluer_mesures(tmp_path, [1], enregistrer=True)
    assert appels == ["groq:m1"] and ligne.statut == ev.STATUT_OK
    assert (ligne.mesures_proposees, ligne.mesures_retenues, ligne.mesures_attendu_ok,
            ligne.mesures_controles_ok, ligne.mesures_colonnes_ok) == (1, 1, True, True, True)
    assert ligne.spec_valide is None and not ligne.rapport_genere
    assert (tmp_path / "enregistrements" / "mesures" / "01_part_contrats_mensuels.json").exists()

    llm_scripte()  # rejeu : aucun appel
    (rejouee,) = _evaluer_mesures(tmp_path, [1])
    assert (rejouee.appels_llm, rejouee.appels_reels, rejouee.mesures_attendu_ok) == (1, 0, True)
    texte = ev.rendre_markdown(
        [rejouee], mode="mesures", enregistrer=False, jour="2026-12-27", commande="x",
        source_champs=None, nb_champs=0, dossier_rapports=tmp_path,
        dossier_enregistrements=tmp_path)
    assert "| Propositions | Attendu | Contrôles du dictionnaire | Colonnes attendues |" in texte
    assert "| 01 | part_contrats_mensuels | 1 proposée(s), 1 retenue(s) | oui | oui | oui |" in texte
    assert "| **1/1** | 1/1 | 1/1 |" in texte


def test_mesures_cas_deja_couvert(tmp_path, llm_scripte):
    llm_scripte(_reponse_mesures({**PART_MENSUELS, "cle": "taux_resiliation_par_contrat",
                                  "nom": "Taux de resiliation par contrat"}),
                _reponse_mesures())
    (ligne,) = _evaluer_mesures(tmp_path, [5], enregistrer=True)
    assert (ligne.mesures_proposees, ligne.mesures_attendu_ok, ligne.tours_correction) == (
        0, True, 1)
    assert ligne.mesures_controles_ok is None
    assert any("l'axe contrat n'est pas une mesure" in n for n in ligne.notes)


def test_mesures_colonnes_manquantes(tmp_path, llm_scripte):
    llm_scripte(_reponse_mesures(PART_MENSUELS))  # cas 2 : fibre attendue
    (ligne,) = _evaluer_mesures(tmp_path, [2], enregistrer=True)
    assert (ligne.mesures_attendu_ok, ligne.mesures_colonnes_ok) == (True, False)
    assert "colonnes attendues=['service_internet'] utilisees=['contrat']" in ligne.ecarts


DATA_PAR_APPEL = {
    "cle": "data_par_appel", "nom": "Data par appel",
    "expression_dax": "DIVIDE(SUM('usage'[data_used]), SUM('usage'[calls_made]))",
    "format": "#,0.0", "description": "d", "notion": "n",
}


@pytest.mark.parametrize(("table", "colonnes_ok"), [("usage", True), ("clients", False)])
def test_mesures_cas_multi_tables(tmp_path, llm_scripte, table, colonnes_ok):
    # cas 6 : son propre dictionnaire (plusieurs tables) ; table de rangement attendue
    # ajoutee ici (le cas enregistre ne l'exige pas)
    llm_scripte(_reponse_mesures({**DATA_PAR_APPEL, "table": table}))
    ((chemin, cas),) = ev.charger_fixtures("mesures", [6])
    (ligne,) = ev.evaluer(
        [(chemin, {**cas, "table_attendue": "usage"})], mode="mesures", enregistrer=True,
        dico=load_dictionary(), champs=None,
        dossier_enregistrements=tmp_path / "enregistrements",
        dossier_rapports=tmp_path / "rapports", valideur_pbir=_pbir_ok,
        settings=_reglages(), afficher=lambda _texte: None,
    )
    assert (ligne.mesures_retenues, ligne.mesures_attendu_ok, ligne.mesures_controles_ok) == (
        1, True, True)
    assert ligne.mesures_colonnes_ok is colonnes_ok
    if not colonnes_ok:
        assert "table attendue=usage rangee dans=['clients']" in ligne.ecarts
