"""Langue du besoin : detection, consigne dans les prompts, regles du code en anglais.
LLM scripte, aucun reseau."""

from __future__ import annotations

import functools
import json

import pytest
from pydantic_ai.messages import ToolCallPart

from agents import orchestrer, outils
from agents.analyste import _RE_REPARTITION, _RE_TEMPS, prompt_analyste
from agents.concepteur import prompt_initial, prompt_modification
from agents.critique import prompt_revue
from agents.mesures import _RE_AXE, prompt_mesures
from nlu.config import FIXTURES_DIR, Settings
from nlu.dictionary import normaliser
from nlu.langue import (
    ANGLAIS, AUTRE, FRANCAIS, consigne_langue, consigne_langue_mesures, detecter_langue,
)
from nlu.prompt import construire_prompt
from nlu.schema import RapportSpec
from skills import obtenir_skill

BESOIN_FR = "Taux de résiliation par type de contrat, avec le revenu mensuel moyen associé."
BESOIN_EN = "Churn rate by contract type, with the average monthly revenue."
MARQUE = "LANGUE DU RAPPORT"


def _besoins_fixtures() -> list[str]:
    besoins = []
    for chemin in sorted(FIXTURES_DIR.rglob("*.json")):
        if "telco_en" in chemin.parts:
            continue
        try:
            donnees = json.loads(chemin.read_text("utf-8"))
        except (ValueError, UnicodeDecodeError):
            continue
        if isinstance(donnees, dict):
            for cle in ("description_metier", "besoin", "demande"):
                if isinstance(donnees.get(cle), str):
                    besoins.append(donnees[cle])
    return besoins


# --------------------------------------------------------------------------- #
# Detection
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("texte, langue", [
    (BESOIN_FR, FRANCAIS),
    ("Quelle part de nos clients est en contrat mensuel ?", FRANCAIS),
    ("Revenu par mois", FRANCAIS),
    ("Churn", FRANCAIS),  # aucun indice : comportement par defaut
    ("", FRANCAIS),
    (BESOIN_EN, ANGLAIS),
    ("Show the monthly churn trend", ANGLAIS),
    ("What share of our customers is on a monthly contract?", ANGLAIS),
    ("Tasa de abandono por tipo de contrato", AUTRE),
    ("Kündigungsrate nach Vertragsart", AUTRE),
    ("按合同类型的流失率", AUTRE),
])
def test_detecter_langue(texte, langue):
    assert detecter_langue(texte) == langue


def test_tous_les_besoins_de_test_sont_lus_en_francais():
    besoins = _besoins_fixtures()
    assert len(besoins) >= 18
    assert [b for b in besoins if detecter_langue(b) != FRANCAIS] == []


def test_besoins_telco_en_lus_en_anglais():
    besoins = [json.loads(c.read_text("utf-8"))["description_metier"]
               for c in sorted((FIXTURES_DIR / "telco_en").glob("[0-9]*.json"))]
    assert len(besoins) == 5 and all(detecter_langue(b) == ANGLAIS for b in besoins)


def test_consigne_vide_en_francais_et_nommee_sinon():
    assert consigne_langue(BESOIN_FR) == ""
    assert "anglais" in consigne_langue(BESOIN_EN)
    assert "langue du besoin" in consigne_langue("Tasa de abandono por tipo de contrato")


# --------------------------------------------------------------------------- #
# Prompts : identiques en francais, consigne sinon
# --------------------------------------------------------------------------- #
def test_prompts_francais_sans_consigne(dico):
    for prompt in (prompt_analyste(BESOIN_FR, dico), prompt_initial(BESOIN_FR),
                   construire_prompt(BESOIN_FR, dico), prompt_mesures(BESOIN_FR, dico)):
        assert MARQUE not in prompt and "LANGUE DES MESURES" not in prompt


def test_prompts_anglais_avec_consigne_avant_le_besoin(dico):
    spec = RapportSpec(titre_rapport="Churn", reformulation="Churn.", kpis=["taux_resiliation"])
    for prompt in (prompt_analyste(BESOIN_EN, dico), prompt_initial(BESOIN_EN),
                   construire_prompt(BESOIN_EN, dico), prompt_revue(BESOIN_EN, "", spec, dico)):
        assert f"{MARQUE} : anglais" in prompt
        assert prompt.index(MARQUE) < prompt.index("BESOIN METIER")


def test_modification_suit_la_langue_du_rapport():
    spec_en = RapportSpec(titre_rapport="Churn by contract",
                          reformulation="Compare the churn rate across contract types.",
                          kpis=["taux_resiliation"])
    spec_fr = RapportSpec(titre_rapport="Résiliation par contrat",
                          reformulation="Comparer le taux de résiliation selon le contrat.",
                          kpis=["taux_resiliation"])
    # demande en francais sur un rapport anglais : le rapport reste en anglais
    assert f"{MARQUE} : anglais" in prompt_modification("ajoute une carte KPI", spec_en)
    # demande en anglais sur un rapport francais : rien ne change
    assert MARQUE not in prompt_modification("add a KPI card", spec_fr)


def test_mesures_suivent_la_langue_du_modele():
    assert consigne_langue_mesures(["Nombre de clients", "Taux de résiliation"]) == ""
    assert consigne_langue_mesures([]) == ""
    consigne = consigne_langue_mesures(["Number of customers", "Churn rate", "Average revenue"])
    assert "LANGUE DES MESURES : anglais" in consigne


# --------------------------------------------------------------------------- #
# Regles du code qui lisent les mots du besoin
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("besoin", [
    "Show the monthly churn trend", "Churn over time", "Revenue per quarter",
    "Customer signups by year", "Évolution du revenu par mois",
])
def test_periode_reconnue(besoin):
    assert _RE_TEMPS.search(normaliser(besoin))


def test_sans_periode_pas_d_axe_date():
    assert not _RE_TEMPS.search(normaliser("Churn rate by contract type"))


def test_repartition_des_clients_en_anglais():
    assert _RE_REPARTITION.search(normaliser("Breakdown of customers by region"))
    assert _RE_REPARTITION.search(normaliser("Répartition des clients par région"))


def test_axe_dans_un_nom_de_mesure_en_anglais():
    assert _RE_AXE.search("churn rate by contract")
    assert _RE_AXE.search("revenue per region")


@pytest.mark.parametrize("skill, besoin", [
    ("donut", "Show the share of total by contract as a pie chart"),
    ("matrix", "A pivot of revenue by region and contract"),
    ("scatter", "The relationship between tenure and monthly charges"),
    ("combo", "Revenue and churn rate on the same chart"),
    ("slicer", "An interactive report where I can pick the region"),
])
def test_declencheurs_en_anglais(skill, besoin):
    assert outils._demande_par_le_besoin(obtenir_skill(skill).declencheurs, besoin)


def test_selection_francaise_ne_declenche_pas_un_segment():
    declencheurs = obtenir_skill("slicer").declencheurs
    assert not outils._demande_par_le_besoin(declencheurs, "Une sélection de clients fidèles")


# --------------------------------------------------------------------------- #
# Run complet scripte sur un besoin anglais
# --------------------------------------------------------------------------- #
def _settings() -> Settings:
    return Settings(modele="groq:m1", cles={"groq": "cle-de-test"}, tentatives=1)


def test_run_agent_sur_un_besoin_anglais(llm_scripte, reponse_analyste, dico):
    prompts: list[str] = []

    def capturer(reponse):
        def etape(messages, info):
            prompts.append(str(messages[0].parts[-1].content))
            return reponse
        return etape

    llm_scripte(
        capturer(reponse_analyste(mesures=["taux_resiliation", "arpu"], axes=["contrat"])),
        capturer([
            ToolCallPart("ajouter_visuel", {"type": "bar_chart", "titre": "Churn rate by contract",
                                            "mesures": ["taux_resiliation"], "axe": "contrat"}),
            ToolCallPart("ajouter_visuel", {"type": "bar_chart",
                                            "titre": "Average monthly revenue by contract",
                                            "mesures": ["arpu"], "axe": "contrat"}),
            ToolCallPart("terminer", {"titre": "Churn and revenue by contract type",
                                      "reformulation": "Compare churn and revenue by contract."}),
        ]),
    )
    orch = functools.partial(orchestrer, revue=False)
    res = orch(BESOIN_EN, dico=dico, settings=_settings())
    assert res.ok
    assert len(prompts) == 2 and all(f"{MARQUE} : anglais" in p for p in prompts)
    assert res.spec.titre_rapport == "Churn and revenue by contract type"
    assert [v.titre for v in res.spec.visualisations] == [
        "Churn rate by contract", "Average monthly revenue by contract"]
