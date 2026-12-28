"""Interface web : services (sans Streamlit) et rendu des pages (AppTest), sans reseau."""

from __future__ import annotations

import time
import zipfile
from io import BytesIO
from pathlib import Path

import pytest

from agents.etat import SUIVI, Ambiguite, EtatAgent
from interface import services as sv

RACINE = Path(__file__).resolve().parent.parent


def _attendre(condition, delai_s: float = 10.0) -> None:
    fin = time.monotonic() + delai_s
    while not condition():
        assert time.monotonic() < fin, "delai depasse"
        time.sleep(0.01)


# --------------------------------------------------------------------------- #
# Suivi des etapes, taches, questions
# --------------------------------------------------------------------------- #
def test_suivi_des_etapes_sans_casser_l_agent():
    vues = []
    jeton = SUIVI.set(vues.append)
    try:
        etat = EtatAgent(besoin="b")
        etat.noter("critique", "valider_spec", "ok")
    finally:
        SUIVI.reset(jeton)
    assert [(e.agent, e.outil) for e in vues] == [("critique", "valider_spec")]

    def casse(_e):
        raise RuntimeError("observateur en panne")

    jeton = SUIVI.set(casse)
    try:
        etat.noter("critique", "x", "y")  # l'erreur de l'observateur est avalee
    finally:
        SUIVI.reset(jeton)
    assert len(etat.evenements) == 2
    etat.noter("critique", "hors suivi", "z")  # sans observateur
    assert len(vues) == 1


def test_tache_collecte_les_etapes_et_le_resultat():
    def travail(_t):
        EtatAgent(besoin="b").noter("concepteur", "ajouter_visuel", "bar_chart")
        return 42

    t = sv.Tache("essai").demarrer(travail)
    t.attendre(10)
    assert not t.en_cours and t.resultat == 42 and t.erreur is None
    assert [e.outil for e in t.etapes] == ["ajouter_visuel"]


def test_tache_rapporte_une_erreur():
    def travail(_t):
        raise ValueError("budget atteint")

    t = sv.Tache("essai").demarrer(travail)
    t.attendre(10)
    assert t.erreur == "ValueError : budget atteint"


def test_tache_relaie_la_question_de_l_analyste():
    dico = sv.charger_source(sv.CATALOGUE[0])[0]
    cle = dico.mesures[0].cle
    amb = Ambiguite(question="Quel indicateur ?", options=[cle, "autre"], hypothese=cle)
    t = sv.Tache("essai").demarrer(lambda tache: tache.demander(amb, dico))
    _attendre(lambda: t.question is not None)
    assert t.question.ambiguite.question == "Quel indicateur ?"
    assert dico.mesures[0].nom in t.question.libelles[0]
    t.repondre("autre")
    t.attendre(10)
    assert t.resultat == "autre" and t.question is None


def test_question_sans_reponse_garde_l_hypothese(monkeypatch):
    monkeypatch.setattr(sv, "ATTENTE_REPONSE_S", 0.05)
    amb = Ambiguite(question="?", options=["a", "b"], hypothese="a")
    dico = sv.charger_source(sv.CATALOGUE[0])[0]
    t = sv.Tache("essai").demarrer(lambda tache: tache.demander(amb, dico))
    t.attendre(10)
    assert t.resultat == ""


# --------------------------------------------------------------------------- #
# Generation : memes parametres que la ligne de commande
# --------------------------------------------------------------------------- #
def _capturer(monkeypatch) -> dict:
    vu: dict = {}

    def faux(description, **kw):
        vu["description"] = description
        vu.update(kw)
        return "rapport"

    import generator.build

    monkeypatch.setattr(generator.build, "generer_depuis_besoin", faux)
    return vu


def test_generer_passe_les_options_au_generateur(monkeypatch, tmp_path):
    vu = _capturer(monkeypatch)
    t = sv.Tache("essai")
    params = sv.ParametresGeneration(besoin="Taux de résiliation par opérateur.",
                                     source=sv.CATALOGUE[1], nom="Churn", sortie=tmp_path)
    assert sv.generer(params, t) == "rapport"
    assert vu["description"] == "Taux de résiliation par opérateur."
    assert vu["modele_nom"] == "TelecomChurn" and vu["nom_rapport"] == "Churn"
    assert vu["mode"] == "agent" and vu["demander"] == t.demander
    assert vu["valideur_pbir"] is not None and vu["valideur_dax"] is None
    assert len(vu["champs_modele"]) == 23
    assert {m.cle for m in vu["dico"].mesures} >= {"taux_de_resiliation"}


def test_generer_sans_questions_ni_schemas_en_pipeline(monkeypatch, tmp_path):
    vu = _capturer(monkeypatch)
    params = sv.ParametresGeneration(besoin="b", source=sv.CATALOGUE[0], questions=False,
                                     schemas_pbir=False, mesures=True, mode="pipeline",
                                     modele="Mon modele", sortie=tmp_path)
    sv.generer(params, sv.Tache("essai"))
    assert vu["demander"] is None and vu["valideur_pbir"] is None
    assert vu["mesures"] is False  # les mesures demandent le mode agent
    assert vu["modele_nom"] == "Mon modele"


def test_generer_avec_desktop_construit_le_valideur(monkeypatch, tmp_path):
    vu = _capturer(monkeypatch)
    params = sv.ParametresGeneration(besoin="b", source=sv.CATALOGUE[0], mesures=True,
                                     modele_desktop="teleco", sortie=tmp_path)
    sv.generer(params, sv.Tache("essai"))
    assert vu["mesures"] is True
    assert type(vu["valideur_dax"]).__name__ == "ValideurDaxDesktop"
    assert vu["valideur_dax"].instance == "teleco"


# --------------------------------------------------------------------------- #
# Fichiers
# --------------------------------------------------------------------------- #
def _rapport(dossier: Path, nom: str) -> Path:
    rapport = dossier / f"{nom}.Report"
    (rapport / "definition" / "pages").mkdir(parents=True)
    (rapport / "definition.pbir").write_text("{}", encoding="utf-8")
    (rapport / "definition" / "report.json").write_text("{}", encoding="utf-8")
    (dossier / f"{nom}.trace.md").write_text("# trace", encoding="utf-8")
    return rapport


def test_lister_zipper_et_trace(tmp_path):
    a = _rapport(tmp_path, "a")
    (tmp_path / "pas_un_rapport.Report").mkdir()
    assert sv.lister_rapports(tmp_path) == [a]
    assert sv.trace_de(a) == tmp_path / "a.trace.md"
    noms = zipfile.ZipFile(BytesIO(sv.zipper(a))).namelist()
    assert sorted(noms) == ["a.Report/definition.pbir", "a.Report/definition/report.json", "a.trace.md"]


def test_enregistrer_csv_nettoie_les_noms(tmp_path):
    chemins = sv.enregistrer_csv({"mes clients": b"a,b\n1,2\n"}, tmp_path)
    assert list(chemins) == ["mes_clients"]
    assert chemins["mes_clients"].read_bytes() == b"a,b\n1,2\n"


def test_configuration_sans_valeur_de_cle(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_secret_de_test")
    conf = sv.etat_configuration()
    assert "gsk_secret_de_test" not in repr(conf)
    assert all(isinstance(v, bool) for v in conf["cles"].values())


def test_catalogue_et_dictionnaires_construits(tmp_path):
    for source in sv.CATALOGUE:
        dico, champs = sv.charger_source(source)
        assert dico.mesures and champs
    (tmp_path / "x").mkdir()
    (tmp_path / "x" / "ventes_dictionary.draft.json").write_text("{}", encoding="utf-8")
    (construit,) = sv.dictionnaires_construits(tmp_path)
    assert construit.libelle == "ventes_dictionary (construit)" and construit.modele == "ventes"


def test_evaluation_par_rejeu_sans_reseau(tmp_path):
    t = sv.lancer_evaluation(["mesures"], tmp_path)
    t.attendre(120)
    assert t.erreur is None
    (r,) = t.resultat
    assert r.ok and r.nom == "mesures"
    lignes = sv.tableau_evaluation(r)
    assert len(lignes) == 8 and {"attendu", "réponses rejouées"} <= set(lignes[0])


# --------------------------------------------------------------------------- #
# Pages (Streamlit AppTest, sans navigateur)
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("page, titre", [
    ("Nouveau rapport", "Nouveau rapport"), ("Modifier un rapport", "Modifier un rapport"),
    ("Évaluation", "Évaluation (rejeu, aucun appel)"), ("Dictionnaire", "Construire un dictionnaire"),
])
def test_pages_s_affichent(page, titre):
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_file(str(RACINE / "interface" / "app.py"), default_timeout=60)
    at.session_state["page"] = page
    at.run()
    assert not at.exception
    assert at.header[0].value == titre


def test_page_nouveau_rapport_affiche_un_resultat(monkeypatch, tmp_path):
    """Une tache terminee : le resultat s'affiche (trace, telechargement)."""
    from streamlit.testing.v1 import AppTest

    rapport = _rapport(tmp_path, "churn")
    from generator.build import RapportGenere

    res = RapportGenere(dossier=rapport, trace=sv.trace_de(rapport),
                        fichiers=[rapport / "definition.pbir"])
    tache = sv.Tache("generation").demarrer(lambda _t: res)
    tache.attendre(10)
    at = AppTest.from_file(str(RACINE / "interface" / "app.py"), default_timeout=60)
    at.session_state["page"] = "Nouveau rapport"
    at.session_state["tache_gen"] = tache
    at.run()
    assert not at.exception
    assert any("Rapport généré" in s.value for s in at.success)


def test_page_affiche_la_question_de_l_analyste():
    from streamlit.testing.v1 import AppTest

    dico = sv.charger_source(sv.CATALOGUE[0])[0]
    cle = dico.mesures[0].cle
    amb = Ambiguite(question="Quel indicateur suivre ?", options=[cle, "autre"], hypothese=cle)
    tache = sv.Tache("generation").demarrer(lambda t: t.demander(amb, dico))
    _attendre(lambda: tache.question is not None)
    at = AppTest.from_file(str(RACINE / "interface" / "app.py"), default_timeout=60)
    at.session_state["page"] = "Nouveau rapport"
    at.session_state["tache_gen"] = tache
    at.run()
    assert not at.exception
    assert any("Quel indicateur suivre ?" in i.value for i in at.info)
    (radio,) = [r for r in at.radio if r.label == "Réponse"]
    assert "(par défaut)" in radio.options[0]
    [b for b in at.button if b.label == "Répondre"][0].click().run()
    tache.attendre(10)
    assert tache.resultat == cle


def test_lancement_sur_localhost_seulement(monkeypatch):
    import subprocess

    import interface.__main__ as lanceur

    vu = {}
    monkeypatch.setattr(subprocess, "call", lambda commande: vu.setdefault("c", commande) and 0)
    assert lanceur.main(["--server.port=9000"]) == 0
    assert "--server.address=localhost" in vu["c"]
    assert vu["c"][-1] == "--server.port=9000" and vu["c"][3] == "run"
