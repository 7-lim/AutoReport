"""Revue LLM du Critique (Phase 5) : filtre des correctifs, prompt, une seule revue
par execution, apres les controles deterministes, et seulement si le budget permet
de l'appliquer. LLM scripte, aucun reseau."""

from __future__ import annotations

import functools
import json

from pydantic_ai.exceptions import ModelHTTPError
from pydantic_ai.messages import ToolCallPart

from agents import orchestrer, rendre_trace_agent
from agents.critique import MAX_CORRECTIFS_REVUE, filtrer_correctifs, prompt_revue
from nlu.binding import champs_depuis_source
from nlu.config import FIXTURES_DIR, Settings
from nlu.schema import RapportSpec

FIXTURE_1 = json.loads((FIXTURES_DIR / "01_churn_par_type_de_contrat.json").read_text("utf-8"))
BESOIN = FIXTURE_1["description_metier"]
ATTENDUE = RapportSpec.model_validate(FIXTURE_1["spec_attendu"])
CHAMPS = champs_depuis_source(FIXTURES_DIR / "champs_modele_telco.txt")

#: Concepteur + Critique (revue comprise), sans l'Analyste
_orch = functools.partial(orchestrer, analyser=False)

CONSTRUCTION = [
    ToolCallPart("ajouter_visuel", {"type": "bar_chart", "titre": "Taux de resiliation par contrat",
                                    "mesures": ["taux_resiliation"], "axe": "contrat"}),
    ToolCallPart("ajouter_visuel", {"type": "bar_chart", "titre": "Revenu mensuel moyen par contrat",
                                    "mesures": ["arpu"], "axe": "contrat"}),
]
TERMINER = [ToolCallPart("terminer", {"titre": "Resiliation et revenu par contrat"})]
CORRECTIF = "visuel 2 : remplace bar_chart par line_chart"


def _settings(**kw) -> Settings:
    return Settings(modele="groq:m1", cles={"groq": "cle-de-test"}, tentatives=1, **kw)


# --------------------------------------------------------------------------- #
# Filtre et prompt
# --------------------------------------------------------------------------- #
def test_filtrer_correctifs(dico):
    retenus, ecartes = filtrer_correctifs([
        "visuel 1 : titre plus clair, ex. 'Taux de resiliation par type de contrat'",
        "  ",
        "visuel 2 : remplace bar_chart par line_chart sur tranche_anciennete",
        "ajoute un visuel pour churn_score_client",  # cle inventee
        "retirer_visuel 3 puis ajouter_cartes_kpi pour nb_clients",
        "quatrieme correctif",
    ], dico)
    assert retenus == [
        "visuel 1 : titre plus clair, ex. 'Taux de resiliation par type de contrat'",
        "visuel 2 : remplace bar_chart par line_chart sur tranche_anciennete",
        "retirer_visuel 3 puis ajouter_cartes_kpi pour nb_clients",
    ]
    assert len(retenus) == MAX_CORRECTIFS_REVUE
    assert ecartes == ["ajoute un visuel pour churn_score_client", "quatrieme correctif"]


def test_prompt_revue(dico):
    prompt = prompt_revue(BESOIN, "ANALYSE DU BESOIN : ...", ATTENDUE, dico)
    assert "GRILLE DE RELECTURE" in prompt and "## Titres" in prompt
    assert "name: revue_rapport" not in prompt  # sans l'en-tete du SKILL.md
    assert "INDEX DU DICTIONNAIRE" in prompt
    assert "ANALYSE DU BESOIN : ..." in prompt
    assert prompt.endswith(
        "visuel 2 : bar_chart(arpu par contrat) - 'Revenu mensuel moyen par type de contrat'")
    # partie fixe identique d'un besoin a l'autre (cache des jetons)
    autre = prompt_revue("Vue d'ensemble", "", ATTENDUE, dico)
    fixe = prompt.index("BESOIN METIER")
    assert autre[:fixe] == prompt[:fixe]


# --------------------------------------------------------------------------- #
# Dans l'orchestrateur
# --------------------------------------------------------------------------- #
def test_revue_sans_correctif(llm_scripte, reponse_revue, dico):
    appels = llm_scripte(CONSTRUCTION + TERMINER, reponse_revue())
    res = _orch(BESOIN, dico=dico, settings=_settings())
    assert res.ok and len(appels) == 2 and res.boucles == 1
    assert "revue_llm" in res.critique.controles
    assert res.autres_appels == [("revue", "groq:m1")]
    texte = "\n".join(rendre_trace_agent(res))
    assert "critique · revue_llm → ok, rien a corriger" in texte
    assert "revue : Groq (m1)" in texte


def test_correctifs_de_la_revue_renvoyes_au_concepteur_une_seule_fois(llm_scripte, reponse_revue,
                                                                       dico):
    retour = []

    def corrige(messages, info):
        retour.append(messages[-1].parts[-1].content)
        return [ToolCallPart("retirer_visuel", {"numero": 2}),
                ToolCallPart("ajouter_visuel", {"type": "line_chart",
                                                "titre": "Revenu mensuel moyen par contrat",
                                                "mesures": ["arpu"], "axe": "contrat"}),
                *TERMINER]

    # 3 etapes seulement : une seconde revue ferait echouer le test
    appels = llm_scripte(CONSTRUCTION + TERMINER, reponse_revue(CORRECTIF), corrige)
    res = _orch(BESOIN, dico=dico, settings=_settings())
    assert res.ok and len(appels) == 3 and res.boucles == 2
    assert res.etat.boucles[0].correctifs == [CORRECTIF]
    assert res.etat.boucles[0].origines == ["revue_llm"]
    assert res.etat.boucles[1].correctifs == []
    assert retour[0].startswith("RETOUR DU CRITIQUE") and CORRECTIF in retour[0]
    assert [v.type for v in res.spec.visualisations] == ["bar_chart", "line_chart"]
    texte = "\n".join(rendre_trace_agent(res))
    assert f"    - correctif (revue_llm) : {CORRECTIF}" in texte


def test_revue_apres_les_controles_deterministes(llm_scripte, reponse_revue, dico):
    """Spec refusee par un controle deterministe : pas de revue avant la correction."""
    en_trop = [ToolCallPart("ajouter_visuel", {"type": "bar_chart", "titre": f"T{i}",
                                               "mesures": [m], "axe": "contrat"})
               for i, m in enumerate(["nb_clients", "revenu_total"])]
    appels = llm_scripte(CONSTRUCTION + en_trop + TERMINER,
                         [ToolCallPart("retirer_visuel", {"numero": 4}), *TERMINER],
                         reponse_revue())
    res = _orch(BESOIN, dico=dico, settings=_settings())
    assert res.ok and len(appels) == 3 and res.boucles == 2
    assert res.etat.boucles[0].origines == ["regles_conception"]
    assert "revue_llm" in res.critique.controles


def test_pas_de_revue_sans_budget_pour_l_appliquer(llm_scripte, dico):
    appels = llm_scripte(CONSTRUCTION + TERMINER)
    res = _orch(BESOIN, dico=dico, settings=_settings(max_appels=2))
    assert res.ok and len(appels) == 1
    assert any(e.outil == "revue_llm" and e.resultat.startswith("non faite : 1 appel(s) restant(s)")
               for e in res.etat.evenements)


def test_pas_de_revue_a_la_derniere_boucle(llm_scripte, dico):
    llm_scripte(CONSTRUCTION + TERMINER)
    res = _orch(BESOIN, dico=dico, settings=_settings(), max_boucles=1)
    assert res.ok
    assert any(e.resultat == "non faite : derniere boucle" for e in res.etat.evenements)


def test_revue_desactivee(llm_scripte, dico):
    appels = llm_scripte(CONSTRUCTION + TERMINER)
    res = _orch(BESOIN, dico=dico, settings=_settings(), revue=False)
    assert res.ok and len(appels) == 1
    assert not any(e.outil == "revue_llm" for e in res.etat.evenements)


def test_revue_indisponible_ne_bloque_pas(llm_scripte, dico):
    llm_scripte(CONSTRUCTION + TERMINER, ModelHTTPError(503, "groq:m1"))
    res = _orch(BESOIN, dico=dico, champs_reels=CHAMPS, settings=_settings())
    assert res.ok and res.autres_appels == []
    assert any(e.outil == "revue_llm" and "indisponible" in e.resultat
               for e in res.etat.evenements)


def test_correctifs_hors_dictionnaire_ecartes(llm_scripte, reponse_revue, dico):
    llm_scripte(CONSTRUCTION + TERMINER, reponse_revue("ajoute un visuel pour score_fidelite"))
    res = _orch(BESOIN, dico=dico, settings=_settings())
    assert res.ok and res.boucles == 1  # rien a appliquer
    assert any(e.outil == "revue_llm ecartes" for e in res.etat.evenements)
