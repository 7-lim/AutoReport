"""Validation DAX par le serveur MCP Power BI Modeling (Phase 7) : lecture seule
imposee, liste blanche d'operations, licence jamais acceptee a la place de
l'utilisateur, choix de l'instance Desktop, lecture des reponses. Serveur simule :
aucun processus lance, aucun reseau. Le test `mcp_powerbi` (hors suite par defaut)
parle a un vrai Power BI Desktop."""

from __future__ import annotations

import json
import os
from contextlib import contextmanager

import pytest

from agents.mesures import (
    STATUT_NON_VALIDEE,
    STATUT_VALIDEE,
    PropositionMesure,
    ValidationIndisponible,
    proposer_mesures,
)
from generator import mcp_powerbi
from generator.mcp_powerbi import (
    OperationInterdite,
    ValideurDaxDesktop,
    chaine_connexion,
    choisir_instance,
    commande_serveur,
    requete_validation,
)
from nlu.config import DEFAULT_MCP_POWERBI, Settings

BONNE = PropositionMesure(
    cle="part_contrats_mensuels", nom="Part des contrats mensuels",
    expression_dax="DIVIDE(CALCULATE([Nombre de clients], 'Clients'[contrat] = \"Mensuel\"), "
                   "[Nombre de clients])",
    format="0.0%", description="d", notion="n",
)
CASSEE = BONNE.model_copy(update={"cle": "cassee", "nom": "Cassee",
                                  "expression_dax": "DIVIDE([Nombre de clients])"})
INSTANCES = json.dumps([{"port": 51234, "parentProcessName": "PBIDesktop",
                         "windowTitle": "telco_churn - Power BI Desktop"}])
LICENCE = json.dumps({"message": "The Power BI Authoring MCP EULA must be accepted before using "
                                 "this tool. ... set PBI_MODELING_MCP_ACCEPT_EULA=true.",
                      "operation": "connection_operations"})


@pytest.fixture
def serveur(monkeypatch):
    """Serveur simule. `serveur(reponses)` : (outil, operation) -> (erreur, texte) ou
    fonction(requete) -> (erreur, texte). Renvoie la liste des appels (commande, puis
    (outil, requete))."""
    monkeypatch.setattr(mcp_powerbi.shutil, "which", lambda nom: f"C:/bin/{nom}")
    journal: list = []

    def installer(reponses: dict) -> list:
        @contextmanager
        def ouvrir(commande, delai_s=mcp_powerbi.DELAI_S):
            journal.append(commande)

            def appeler(outil, requete):
                journal.append((outil, requete))
                r = reponses[(outil, requete["operation"])]
                return r(requete) if callable(r) else r

            yield appeler

        monkeypatch.setattr(mcp_powerbi, "_ouvrir_session", ouvrir)
        return journal

    return installer


def _valideur(**kw) -> ValideurDaxDesktop:
    return ValideurDaxDesktop(table="Clients", commande=DEFAULT_MCP_POWERBI, **kw)


def _validate(requete):
    if "DIVIDE([Nombre de clients])" in requete["query"]:
        return True, json.dumps({"message": "Too few arguments were passed to the DIVIDE function."})
    return False, json.dumps({"isValid": True})


SERVEUR_OK = {
    ("connection_operations", "ListLocalInstances"): (False, INSTANCES),
    ("connection_operations", "Connect"): (False, json.dumps({"connectionName": "c1"})),
    ("dax_query_operations", "Validate"): _validate,
}


# --------------------------------------------------------------------------- #
# Commande et liste blanche
# --------------------------------------------------------------------------- #
def test_commande_lecture_seule_imposee(monkeypatch):
    monkeypatch.setattr(mcp_powerbi.shutil, "which", lambda nom: f"C:/bin/{nom}")
    assert commande_serveur(DEFAULT_MCP_POWERBI) == [
        "C:/bin/npx", "-y", "@microsoft/powerbi-modeling-mcp@1.0.2", "--start", "--readonly"]
    cmd = commande_serveur('"C:/outils/powerbi-modeling-mcp.exe" --readwrite')
    assert cmd == ["C:/bin/C:/outils/powerbi-modeling-mcp.exe", "--start", "--readonly"]


def test_commande_sans_node(monkeypatch):
    monkeypatch.setattr(mcp_powerbi.shutil, "which", lambda nom: None)
    with pytest.raises(ValidationIndisponible, match="Node.js est requis"):
        commande_serveur(DEFAULT_MCP_POWERBI)


@pytest.mark.parametrize(("outil", "operation"), [
    ("measure_operations", "Create"),
    ("dax_query_operations", "Execute"),
    ("accept_eula", None),
    ("connection_operations", "ConnectFabric"),
])
def test_operations_hors_liste_blanche(outil, operation):
    with pytest.raises(OperationInterdite):
        mcp_powerbi._verifier_operation(outil, {"operation": operation})


def test_environnement_serveur_transmet_seulement_la_licence(monkeypatch):
    monkeypatch.delenv("PBI_MODELING_MCP_ACCEPT_EULA", raising=False)
    monkeypatch.setenv("GROQ_API_KEY", "cle-de-test")
    assert mcp_powerbi.environnement_serveur() == {}
    monkeypatch.setenv("PBI_MODELING_MCP_ACCEPT_EULA", " true ")
    assert mcp_powerbi.environnement_serveur() == {"PBI_MODELING_MCP_ACCEPT_EULA": "true"}


def test_requete_validation():
    q = requete_validation(BONNE.model_copy(update={"nom": "Part [x]"}), "Clients d'un an")
    assert q.startswith("DEFINE\n    MEASURE 'Clients d''un an'[Part [x]]] =\n")
    assert q.endswith("EVALUATE\n    ROW(\"v\", [Part [x]]])")


# --------------------------------------------------------------------------- #
# Instances Desktop
# --------------------------------------------------------------------------- #
def test_chaine_connexion():
    assert chaine_connexion({"port": 51234}) == "Data Source=localhost:51234"
    assert chaine_connexion({"dataSource": "localhost:6000"}) == "Data Source=localhost:6000"
    assert chaine_connexion({"connectionString": "Data Source=x;"}) == "Data Source=x;"
    with pytest.raises(ValidationIndisponible):
        chaine_connexion({"nom": "telco"})


def test_titre_instance():
    # forme reelle de ListLocalInstances (serveur 1.0.2, Power BI Desktop ouvert sur Teleco)
    reel = {"processId": 10072, "port": 61118,
            "connectionString": "data source=localhost:61118;Application Name=MCP-PBIModeling",
            "parentProcessName": "PBIDesktop", "parentWindowTitle": "Teleco"}
    assert mcp_powerbi._titre_instance(reel) == "Teleco"
    assert choisir_instance([reel], "teleco") is reel
    assert chaine_connexion(reel) == reel["connectionString"]
    assert mcp_powerbi._titre_instance({"port": 1}) == "port 1"


def test_choisir_instance():
    a = {"port": 1, "windowTitle": "Télco churn"}
    b = {"port": 2, "windowTitle": "Ventes"}
    assert choisir_instance([a], None) is a
    assert choisir_instance([a, b], "telco") is a
    with pytest.raises(ValidationIndisponible, match="aucun Power BI Desktop ouvert"):
        choisir_instance([], "telco")
    with pytest.raises(ValidationIndisponible, match="2 instances Power BI Desktop ouvertes"):
        choisir_instance([a, b], "auto")
    with pytest.raises(ValidationIndisponible, match="ne correspond a 'rh'"):
        choisir_instance([a, b], "rh")


def test_choisir_instance_titre_exact_parmi_plusieurs():
    # "teleco" est contenu dans "TelecomChurn" : le titre exact l'emporte
    teleco = {"port": 1, "parentWindowTitle": "Teleco"}
    churn = {"port": 2, "parentWindowTitle": "TelecomChurn"}
    assert choisir_instance([churn, teleco], "teleco") is teleco
    assert choisir_instance([churn, teleco], "telecomchurn") is churn
    with pytest.raises(ValidationIndisponible, match="2 instances"):
        choisir_instance([churn, teleco], "tele")


# --------------------------------------------------------------------------- #
# Valideur
# --------------------------------------------------------------------------- #
def test_validation_sans_donnees(serveur):
    journal = serveur(SERVEUR_OK)
    retours = _valideur(instance="telco")([BONNE, CASSEE])
    assert retours == {"part_contrats_mensuels": None,
                       "cassee": "Too few arguments were passed to the DIVIDE function."}
    assert journal[0][-2:] == ["--start", "--readonly"]
    operations = [(o, r["operation"]) for o, r in journal[1:]]
    assert operations == [("connection_operations", "ListLocalInstances"),
                          ("connection_operations", "Connect"),
                          ("dax_query_operations", "Validate"),
                          ("dax_query_operations", "Validate")]
    assert journal[2][1]["connectionString"] == "Data Source=localhost:51234"
    assert all(set(r) <= {"operation", "connectionString", "query"} for _, r in journal[1:])


def test_licence_non_acceptee(serveur):
    serveur({("connection_operations", "ListLocalInstances"): (True, LICENCE)})
    with pytest.raises(ValidationIndisponible, match="PBI_MODELING_MCP_ACCEPT_EULA=true") as exc:
        _valideur()([BONNE])
    assert "ne l'accepte pas a votre place" in str(exc.value)


def test_connexion_refusee(serveur):
    serveur({**SERVEUR_OK,
             ("connection_operations", "Connect"): (True, json.dumps({"message": "refus"}))})
    with pytest.raises(ValidationIndisponible, match="connexion au modele impossible : refus"):
        _valideur()([BONNE])


@pytest.mark.parametrize(("reponse", "attendu"), [
    ((False, json.dumps({"isValid": True})), None),
    ((False, "Query is valid."), None),
    ((False, json.dumps({"isValid": False, "errors": [{"message": "Colonne inconnue"}]})),
     "Colonne inconnue"),
    ((True, "x" * 1000), "x" * (mcp_powerbi.MAX_MESSAGE - 1) + "…"),
])
def test_lecture_de_validate(reponse, attendu):
    assert mcp_powerbi._echec_validation(*reponse) == attendu


def test_agent_avec_le_valideur_desktop(serveur, llm_scripte, dico):
    from pydantic_ai.messages import TextPart

    serveur(SERVEUR_OK)
    llm_scripte([TextPart(json.dumps({"mesures": [BONNE.model_dump()]}))])
    settings = Settings(modele="groq:m1", cles={"groq": "cle-de-test"}, tentatives=1)
    res = proposer_mesures("part des contrats mensuels", dico, settings=settings,
                           valideur=_valideur(instance="telco"))
    assert res.mesures[0].statut == STATUT_VALIDEE
    assert res.validation_modele.startswith("ok (Power BI Desktop, ")
    assert "telco_churn" in res.validation_modele


def test_agent_sans_licence(serveur, llm_scripte, dico):
    from pydantic_ai.messages import TextPart

    serveur({("connection_operations", "ListLocalInstances"): (True, LICENCE)})
    llm_scripte([TextPart(json.dumps({"mesures": [BONNE.model_dump()]}))])
    settings = Settings(modele="groq:m1", cles={"groq": "cle-de-test"}, tentatives=1)
    res = proposer_mesures("part des contrats mensuels", dico, settings=settings,
                           valideur=_valideur())
    assert res.mesures[0].statut == STATUT_NON_VALIDEE
    assert res.validation_modele.startswith("indisponible : licence du serveur MCP non acceptee")


# --------------------------------------------------------------------------- #
# Vrai Power BI Desktop (pytest -m mcp_powerbi)
# --------------------------------------------------------------------------- #
@pytest.mark.mcp_powerbi
def test_vrai_power_bi_desktop():
    """Necessite Node.js, Power BI Desktop ouvert sur le modele telco et la licence du
    serveur acceptee par l'utilisateur. AUTOREPORT_TEST_MCP_DESKTOP = nom du fichier
    ouvert (ou 'auto')."""
    instance = os.environ.get("AUTOREPORT_TEST_MCP_DESKTOP")
    if not instance:
        pytest.skip("AUTOREPORT_TEST_MCP_DESKTOP non renseigne")
    from nlu.config import load_settings

    retours = ValideurDaxDesktop(table="Clients", commande=load_settings().mcp_powerbi,
                                 instance=instance)([BONNE, CASSEE])
    assert retours["part_contrats_mensuels"] is None
    assert retours["cassee"]
