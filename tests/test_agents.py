"""Agents (Phase 2) : outils, Critique, orchestrateur. LLM scripte, aucun reseau."""

from __future__ import annotations

import functools
import json
from pathlib import Path

import pytest
from pydantic_ai.exceptions import ModelHTTPError
from pydantic_ai.messages import TextPart, ToolCallPart, ToolReturnPart

from agents import AgentError, orchestrer, rendre_trace_agent
from agents import outils
from agents.concepteur import instructions, prompt_initial
from agents.critique import couverture, critiquer, regles_conception, regles_revue
from agents.etat import AnalyseBesoin, EtatAgent
from nlu.binding import champs_depuis_source
from nlu.config import FIXTURES_DIR, Settings
from nlu.schema import RapportSpec

FIXTURE_1 = json.loads((FIXTURES_DIR / "01_churn_par_type_de_contrat.json").read_text("utf-8"))
BESOIN = FIXTURE_1["description_metier"]
ATTENDUE = RapportSpec.model_validate(FIXTURE_1["spec_attendu"])
CHAMPS = champs_depuis_source(FIXTURES_DIR / "champs_modele_telco.txt")

#: Concepteur + Critique deterministe seuls : le script d'appels ne compte ni
#: l'Analyste (tests/test_analyste.py) ni la revue LLM (tests/test_revue.py)
_orch = functools.partial(orchestrer, analyser=False, revue=False)


def _settings(**kw) -> Settings:
    return Settings(modele="groq:m1", cles={"groq": "cle-de-test"}, tentatives=1, **kw)


def appel(nom: str, **args) -> ToolCallPart:
    return ToolCallPart(nom, args)


RECHERCHES = [appel("rechercher_dictionnaire", requete="taux de resiliation"),
              appel("rechercher_dictionnaire", requete="type de contrat")]
CONSTRUCTION = [
    appel("ajouter_visuel", type="bar_chart", titre="Taux de resiliation par contrat",
          mesures=["taux_resiliation"], axe="contrat"),
    appel("ajouter_visuel", type="bar_chart", titre="Revenu mensuel moyen par contrat",
          mesures=["arpu"], axe="contrat"),
]
TERMINER = [appel("terminer", titre="Resiliation et revenu par type de contrat",
                  reformulation="Comparer le taux de resiliation et l'ARPU selon le contrat.")]


def _retours(messages) -> list[str]:
    """Contenus des retours d'outils de la derniere requete."""
    dernier = messages[-1]
    return [str(p.content) for p in dernier.parts if isinstance(p, ToolReturnPart)]


# --------------------------------------------------------------------------- #
# Outils
# --------------------------------------------------------------------------- #
def test_index_compact_liste_toutes_les_cles(dico):
    index = outils.index_compact(dico)
    for cle in dico.mesure_keys() | dico.dimension_keys():
        assert f"- {cle} : " in index
    assert "- tranche_anciennete : Tranche d'anciennete [ordonnee]" in index
    assert "- nombre_services : Nombre de services souscrits [ordonnee]" in index
    assert "- contrat : Type de contrat\n" in index
    assert len(index) < 2000  # bien plus court que le dictionnaire complet


@pytest.mark.parametrize(
    ("requete", "attendu"),
    [("taux de résiliation", "taux_resiliation"), ("churn", "resiliation"),
     ("type de contrat", "contrat"), ("revenu mensuel moyen", "arpu"),
     ("facture électronique", "facturation_dematerialisee"), ("seniors", "senior")],
)
def test_recherche_dans_le_dictionnaire(dico, requete, attendu):
    (premier, *_) = outils.rechercher_dictionnaire(dico, requete)
    assert attendu in (premier.get("cle"), premier.get("champ"))


def test_recherche_sans_resultat(dico):
    assert outils.rechercher_dictionnaire(dico, "région") == []


def test_ajouter_visuel_verifie_chaque_cle(dico):
    # besoin qui autorise les types RARES utilises plus bas (slicer, scatter)
    etat = EtatAgent(besoin="Pouvoir choisir le contrat ; correler revenu et resiliation.")
    reponse = outils.ajouter_visuel(etat, dico, "bar_chart", "t", ["taux_resiliaton"], "contrat")
    assert reponse.startswith("ERREUR : mesure inconnue du dictionnaire : 'taux_resiliaton'")
    assert "proches : taux_resiliation" in reponse
    # regles du type de visuel : portees par son skill, refusees par l'outil
    assert outils.ajouter_visuel(etat, dico, "bar_chart", "t", ["arpu"]) == (
        "ERREUR : un visuel bar_chart devrait avoir un axe")
    assert "pas avoir d'axe" in outils.ajouter_visuel(etat, dico, "carte_kpi", "t", ["arpu"], "contrat")
    assert "pas de legende" in outils.ajouter_visuel(etat, dico, "carte_kpi", "t", ["arpu"], None, "senior")
    assert "une seule mesure" in outils.ajouter_visuel(etat, dico, "carte_kpi", "t", ["arpu", "nb_clients"])
    assert "au moins une mesure" in outils.ajouter_visuel(etat, dico, "bar_chart", "t", [], "contrat")
    assert "ne porte pas de mesure" in outils.ajouter_visuel(etat, dico, "slicer", "t", ["arpu"], "contrat")
    assert "2 mesures (X puis Y)" in outils.ajouter_visuel(etat, dico, "scatter", "t", ["arpu"], "contrat")
    assert "type de visuel inconnu" in outils.ajouter_visuel(etat, dico, "camembert", "t", ["arpu"])
    assert etat.visualisations == []

    assert outils.ajouter_visuel(etat, dico, "bar_chart", "t", ["arpu"], "contrat") == (
        "ok : visuel 1 = bar_chart(arpu par contrat)")
    assert "doublon du visuel 1" in outils.ajouter_visuel(etat, dico, "line_chart", "t", ["arpu"], "contrat")
    assert outils.retirer_visuel(etat, 1).startswith("ok : visuel 1 retire")
    assert "pas de visuel 1" in outils.retirer_visuel(etat, 1)
    # slicer : aucune mesure requise
    assert outils.ajouter_visuel(etat, dico, "slicer", "Contrat", [], "contrat") == (
        "ok : visuel 1 = slicer(contrat)")


def test_types_rares_reserves_aux_besoins_qui_les_demandent(dico):
    # fixture 1 : "avec le revenu mensuel moyen associe" ne demande pas un combo
    etat = EtatAgent(
        besoin="Taux de resiliation par type de contrat, avec le revenu mensuel moyen associe.")
    reponse = outils.ajouter_visuel(
        etat, dico, "combo", "t", ["taux_resiliation", "arpu"], "contrat")
    assert reponse.startswith("ERREUR : combo est un visuel RARE")
    assert "bar_chart par mesure" in reponse
    assert etat.visualisations == []
    # un type sans declencheurs reste libre
    assert outils.ajouter_visuel(etat, dico, "bar_chart", "t", ["arpu"], "contrat").startswith("ok")
    # declencheur present (accents et casse ignores)
    etat = EtatAgent(besoin="Clients et taux de résiliation par contrat, dans le MÊME graphique.")
    assert outils.ajouter_visuel(
        etat, dico, "combo", "t", ["nb_clients", "taux_resiliation"], "contrat").startswith("ok")


def test_declencheurs_des_skills():
    from skills import skills_visuels

    visuels = skills_visuels()
    for nom in ("combo", "scatter", "donut", "matrix", "slicer"):
        assert visuels[nom].declencheurs, nom
    for nom in ("bar_chart", "line_chart", "carte_kpi", "table"):
        assert visuels[nom].declencheurs == (), nom


def test_maximum_de_visuels(dico):
    etat = EtatAgent(besoin="b")
    for cle in ("nb_clients", "arpu", "revenu_total", "taux_resiliation"):
        assert outils.ajouter_visuel(etat, dico, "carte_kpi", cle, [cle]).startswith("ok")
    assert "maximum atteint" in outils.ajouter_visuel(etat, dico, "carte_kpi", "x", ["nb_clients_resilies"])


def test_ajouter_filtre(dico):
    etat = EtatAgent(besoin="b")
    assert "inconnue(s)" in outils.ajouter_filtre(etat, dico, "contrat", "egal", ["Hebdomadaire"])
    assert "attend 1 valeur" in outils.ajouter_filtre(etat, dico, "contrat", "egal", [])
    assert "operateur inconnu" in outils.ajouter_filtre(etat, dico, "contrat", "environ", ["x"])
    valeur = dico.get_dimension("contrat").valeurs[0].libelle
    assert outils.ajouter_filtre(etat, dico, "contrat", "egal", [valeur]).startswith("ok : filtre 1")
    assert outils.retirer_filtre(etat, 1) == "ok : filtre 1 retire"


def test_spec_assemblee_en_python(dico):
    etat = EtatAgent(besoin="b")
    outils.definir_rapport(etat, "Titre", "Reformulation")
    outils.ajouter_visuel(etat, dico, "bar_chart", "t", ["taux_resiliation"], "contrat")
    spec = etat.assembler_spec()
    assert (spec.kpis, spec.dimensions) == (["taux_resiliation"], ["contrat"])


def test_instructions_sans_dictionnaire_complet(dico):
    texte = instructions(dico)
    assert "INDEX DU DICTIONNAIRE" in texte and "rechercher_dictionnaire" in texte
    assert len(texte) < 6200  # index compact (~6 000 car.), jamais le dictionnaire entier
    assert dico.get_mesure("arpu").description not in texte  # details : par recherche


# --------------------------------------------------------------------------- #
# Critique
# --------------------------------------------------------------------------- #
def test_critique_spec_correcte(dico):
    res = critiquer(ATTENDUE, dico, champs_reels=CHAMPS)
    assert res.ok, res.correctifs
    assert res.controles == ["valider_spec", "regles_conception", "binding", "generation"]


def test_critique_valideur_pbir(dico):
    vus = []
    res = critiquer(ATTENDUE, dico, valideur_pbir=lambda d: (vus.append(d), (False, "x.json : y"))[1])
    assert res.correctifs == ["schema PBIR non respecte : x.json : y"]
    assert vus and res.controles[-1] == "schemas_pbir"


def test_critique_regles_de_conception():
    donnees = ATTENDUE.model_dump(mode="json")
    donnees["visualisations"].append(
        {"type": "table", "titre": "T", "mesures": ["arpu"], "axe": "contrat"})
    donnees["visualisations"].append(
        {"type": "line_chart", "titre": "L", "mesures": ["taux_resiliation"], "axe": "contrat"})
    correctifs = regles_conception(RapportSpec.model_validate(donnees))
    assert correctifs == [
        "visuel 3 : doublon du visuel 2 (meme mesure arpu, meme axe) -> retire le visuel 3",
        "visuel 4 : doublon du visuel 1 (meme mesure taux_resiliation, meme axe) -> retire le visuel 4",
        "visuel 3 : table qui repete le visuel 2 -> retire la table",
        "4 graphiques : au plus 3 -> retire le moins utile "
        "(une mesure et un axe deja montres par un autre visuel)",
    ]


def test_critique_regles_de_revue(dico):
    donnees = ATTENDUE.model_dump(mode="json")
    donnees["visualisations"] = [
        {"type": "bar_chart", "titre": "Taux de resiliation par contrat",
         "mesures": ["taux_resiliation"], "axe": "contrat"},
        {"type": "bar_chart", "titre": "Taux de résiliation par CONTRAT",
         "mesures": ["nb_clients"], "axe": "senior"},
        {"type": "bar_chart", "titre": "arpu et taux_resiliation par contrat",
         "mesures": ["arpu", "taux_resiliation"], "axe": "service_internet"},
        # un combo a un axe par mesure : unites differentes admises
        {"type": "combo", "titre": "Clients et taux par contrat",
         "mesures": ["nb_clients", "taux_resiliation"], "axe": "tranche_anciennete"},
    ]
    assert regles_revue(RapportSpec.model_validate(donnees), dico) == [
        "visuel 2 : meme titre que le visuel 1 ('Taux de résiliation par CONTRAT') "
        "-> donne-lui un titre distinct",
        "visuel 3 : cle technique dans le titre (taux_resiliation) "
        "-> titre en francais avec les libelles (\"<mesure> par <axe>\")",
        "visuel 3 : unites differentes sur un seul axe de valeurs "
        "(montant (EUR), taux (%)) -> un visuel par mesure",
    ]


def test_critique_legende_illisible(dico):
    from nlu.dictionary import load_dictionary

    donnees = ATTENDUE.model_dump(mode="json")
    donnees["visualisations"] = [
        {"type": "line_chart", "titre": "Taux de resiliation par anciennete",
         "mesures": ["taux_resiliation"], "axe": "contrat", "legende": "anciennete_mois"},
        # peu de valeurs : legende lisible
        {"type": "bar_chart", "titre": "Taux de resiliation par contrat et senior",
         "mesures": ["taux_resiliation"], "axe": "service_internet", "legende": "senior"},
    ]
    assert regles_revue(RapportSpec.model_validate(donnees), dico) == [
        "visuel 1 : legende anciennete_mois (numerique_continu) : une serie par valeur, "
        "illisible -> retire la legende, ou mets anciennete_mois en axe d'un autre visuel",
    ]
    # modele a plusieurs tables : la date d'inscription en legende (une ligne par date)
    multi = load_dictionary(Path(__file__).parent / "fixtures" / "dictionnaire_multi_tables.json")
    spec = RapportSpec.model_validate({
        "titre_rapport": "t", "reformulation": "r", "kpis": ["taux_de_resiliation"],
        "dimensions": ["num_dependents", "date_of_registration"], "filtres": [],
        "visualisations": [{"type": "line_chart", "titre": "Taux par personnes a charge",
                            "mesures": ["taux_de_resiliation"], "axe": "num_dependents",
                            "legende": "date_of_registration"}],
    })
    (correctif,) = regles_revue(spec, multi)
    assert correctif.startswith("visuel 1 : legende date_of_registration (date)")


def test_critique_couverture_de_l_analyse(dico):
    analyse = AnalyseBesoin(mesures=["taux_resiliation", "arpu", "nb_clients"],
                            axes=["contrat", "senior"], restrictions=[], ambiguites=[],
                            hypotheses=[])
    assert couverture(ATTENDUE, None) == []
    assert couverture(ATTENDUE, analyse) == [
        "mesure nb_clients attendue par l'analyse, dans aucun visuel "
        "-> ajoute un visuel pour nb_clients",
        "axe senior attendu par l'analyse, dans aucun visuel -> utilise senior en axe d'un visuel",
    ]
    res = critiquer(ATTENDUE, dico, analyse=analyse)
    assert res.controles == ["valider_spec", "couverture", "regles_conception"]
    assert res.origines == ["couverture", "couverture"]


def test_critique_dimension_absente_du_modele(dico):
    sans_contrat = [c for c in CHAMPS if c != "contrat"]
    res = critiquer(ATTENDUE, dico, champs_reels=sans_contrat)
    assert res.correctifs[0] == "binding : la dimension 'contrat' n'existe pas dans le modele cible"
    assert res.correctifs[1].startswith("dimensions presentes dans le modele cible : ")
    assert "generation" not in res.controles  # inutile de generer


def test_critique_spec_invalide_s_arrete_tot(dico):
    donnees = ATTENDUE.model_dump(mode="json")
    donnees["kpis"][0] = "churn_rate"
    res = critiquer(RapportSpec.model_validate(donnees), dico)
    assert res.controles == ["valider_spec"]
    assert res.correctifs[0] == "kpis[0] : mesure inconnue du dictionnaire : 'churn_rate'"


# --------------------------------------------------------------------------- #
# Orchestrateur
# --------------------------------------------------------------------------- #
def test_agent_construit_la_spec_par_les_outils(llm_scripte, dico):
    appels = llm_scripte(RECHERCHES, CONSTRUCTION, TERMINER)
    res = _orch(BESOIN, dico=dico, champs_reels=CHAMPS, settings=_settings())
    assert res.ok and res.boucles == 1 and res.tours_correction == 0
    assert res.appels == 3 and appels == ["groq:m1"] * 3
    assert res.spec.kpis == ATTENDUE.kpis and res.spec.dimensions == ATTENDUE.dimensions
    assert [v.type for v in res.spec.visualisations] == ["bar_chart", "bar_chart"]
    outils_appeles = [e.outil for e in res.etat.evenements if e.agent == "concepteur"]
    assert outils_appeles == [
        "rechercher_dictionnaire('taux de resiliation')",
        "rechercher_dictionnaire('type de contrat')",
        "ajouter_visuel", "ajouter_visuel", "terminer",
    ]


def test_construction_et_terminer_dans_la_meme_reponse(llm_scripte, dico):
    llm_scripte(CONSTRUCTION + TERMINER)
    res = _orch(BESOIN, dico=dico, settings=_settings())
    assert res.ok and res.appels == 1
    assert len(res.spec.visualisations) == 2


def test_le_premier_message_porte_le_besoin(llm_scripte, dico):
    vus = []

    def premiere(messages, info):
        vus.append((messages, info))
        return CONSTRUCTION + TERMINER

    llm_scripte(premiere)
    _orch(BESOIN, dico=dico, settings=_settings())
    messages, info = vus[0]
    assert messages[0].parts[-1].content == prompt_initial(BESOIN)
    assert "INDEX DU DICTIONNAIRE" in messages[0].instructions
    assert {t.name for t in info.function_tools} >= {"rechercher_dictionnaire", "ajouter_visuel"}
    assert [t.name for t in info.output_tools] == ["terminer"]


def test_erreur_d_outil_corrigee_dans_le_meme_run(llm_scripte, dico):
    retours = []

    def apres_erreur(messages, info):
        retours.extend(_retours(messages))
        return [appel("ajouter_visuel", type="bar_chart", titre="Taux",
                      mesures=["taux_resiliation"], axe="contrat"), *TERMINER]

    llm_scripte(
        [appel("ajouter_visuel", type="bar_chart", titre="Taux",
               mesures=["churn_rate"], axe="contrat")],
        apres_erreur,
    )
    res = _orch(BESOIN, dico=dico, settings=_settings())
    assert res.ok and res.appels == 2
    assert any(r.startswith("ERREUR : mesure inconnue du dictionnaire : 'churn_rate'") for r in retours)
    assert res.spec.kpis == ["taux_resiliation"]


def test_terminer_sans_visuel_est_refuse(llm_scripte, dico):
    llm_scripte(TERMINER, CONSTRUCTION + TERMINER)
    res = _orch(BESOIN, dico=dico, settings=_settings())
    assert res.ok and res.appels == 2 and len(res.spec.visualisations) == 2


def test_terminer_porte_titre_et_reformulation(llm_scripte, dico):
    llm_scripte(CONSTRUCTION + TERMINER)
    res = _orch(BESOIN, dico=dico, settings=_settings())
    assert res.spec.titre_rapport == "Resiliation et revenu par type de contrat"
    assert res.spec.reformulation.startswith("Comparer le taux")


def test_terminer_sans_titre_est_refuse(llm_scripte, dico):
    llm_scripte(CONSTRUCTION + [appel("terminer", titre="  ")], TERMINER)
    res = _orch(BESOIN, dico=dico, settings=_settings())
    assert res.ok and res.appels == 2


def test_cartes_kpi_en_un_seul_appel(llm_scripte, dico):
    """Vue d'ensemble : 4 cartes en un appel d'outil, puis terminer."""
    cartes = appel("ajouter_cartes_kpi",
                   mesures=["nb_clients", "taux_resiliation", "arpu", "anciennete_moyenne"])
    appels = llm_scripte([cartes], TERMINER)
    res = _orch("Vue d'ensemble", dico=dico, champs_reels=CHAMPS, settings=_settings())
    assert res.ok and len(appels) == 2
    assert [v.type for v in res.spec.visualisations] == ["carte_kpi"] * 4
    assert res.spec.visualisations[0].titre == dico.get_mesure("nb_clients").nom


def test_ajouter_cartes_kpi_signale_chaque_erreur(dico):
    etat = EtatAgent(besoin=BESOIN)
    resultat = outils.ajouter_cartes_kpi(etat, dico, ["nb_clients", "churn_rate"])
    lignes = resultat.splitlines()
    assert lignes[0].startswith("ok : visuel 1 = carte_kpi(nb_clients)")
    assert lignes[1].startswith("ERREUR : mesure inconnue du dictionnaire : 'churn_rate'")
    assert len(etat.visualisations) == 1
    assert outils.ajouter_cartes_kpi(etat, dico, []).startswith("ERREUR")


#: deux graphiques de plus : 4 graphiques, admis par l'outil, refuses par la Critique
EN_TROP = [
    appel("ajouter_visuel", type="bar_chart", titre="Clients par contrat",
          mesures=["nb_clients"], axe="contrat"),
    appel("ajouter_visuel", type="bar_chart", titre="Revenu total par contrat",
          mesures=["revenu_total"], axe="contrat"),
]


def test_boucle_critique_puis_succes(llm_scripte, dico):
    """4 graphiques : la Critique renvoie le correctif, le Concepteur retire le
    visuel en trop dans la meme conversation."""
    retour_vu = []

    def correction(messages, info):
        retour_vu.append(messages[-1].parts[-1].content)
        return [appel("retirer_visuel", numero=4), *TERMINER]

    llm_scripte(CONSTRUCTION + EN_TROP + TERMINER, correction)
    res = _orch(BESOIN, dico=dico, champs_reels=CHAMPS, settings=_settings())
    assert res.ok and res.boucles == 2 and res.tours_correction == 1 and res.appels == 2
    assert res.etat.boucles[0].correctifs == [
        "4 graphiques : au plus 3 -> retire le moins utile "
        "(une mesure et un axe deja montres par un autre visuel)"]
    assert res.etat.boucles[0].origines == ["regles_conception"]
    assert res.etat.boucles[1].changements == ["kpis : -revenu_total",
                                               "visuels : -bar_chart(revenu_total par contrat)"]
    assert retour_vu[0].startswith("RETOUR DU CRITIQUE")
    assert "visuel 4 : bar_chart(revenu_total par contrat)" in retour_vu[0]


def test_arret_apres_trois_boucles(llm_scripte, dico):
    sans_contrat = [c for c in CHAMPS if c != "contrat"]

    def ajoute_puis_termine(cle):
        return [appel("ajouter_visuel", type="carte_kpi", titre=cle, mesures=[cle]), *TERMINER]

    llm_scripte(CONSTRUCTION + TERMINER, ajoute_puis_termine("nb_clients"),
                ajoute_puis_termine("revenu_total"))
    res = _orch(BESOIN, dico=dico, champs_reels=sans_contrat, settings=_settings())
    assert not res.ok and res.arret == "max_boucles" and res.boucles == 3
    assert "contrat" in res.message_echec()


def test_spec_inchangee_arret(llm_scripte, dico):
    sans_contrat = [c for c in CHAMPS if c != "contrat"]
    llm_scripte(CONSTRUCTION + TERMINER, TERMINER, TERMINER)
    res = _orch(BESOIN, dico=dico, champs_reels=sans_contrat, settings=_settings())
    assert res.arret == "spec_inchangee" and res.appels == 2


def test_budget_epuise_garde_la_derniere_spec(llm_scripte, dico):
    sans_contrat = [c for c in CHAMPS if c != "contrat"]
    llm_scripte(CONSTRUCTION + TERMINER, RECHERCHES, RECHERCHES)
    res = _orch(BESOIN, dico=dico, champs_reels=sans_contrat, settings=_settings(max_appels=2))
    assert res.arret == "budget" and res.appels == 2
    assert len(res.spec.visualisations) == 2
    arrets = [e.resultat for e in res.etat.evenements if e.outil == "arret"]
    assert arrets == ["budget d'appels LLM epuise"]  # note une seule fois


def test_premier_run_en_echec(llm_scripte, dico):
    llm_scripte(ModelHTTPError(503, "groq:m1"))
    with pytest.raises(AgentError):
        _orch(BESOIN, dico=dico, settings=_settings())


def _deux_fournisseurs() -> Settings:
    return Settings(modele="groq:m1", modeles_secours=("google:g2",), tentatives=1,
                    cles={"groq": "cle-de-test", "google": "cle-de-test"})


def test_secours_reprend_la_requete_en_cours(llm_scripte, dico):
    """m1 construit puis tombe en 503 : g2 reprend la requete suivante du meme run."""
    appels = llm_scripte(CONSTRUCTION, ModelHTTPError(503, "groq:m1"), TERMINER)
    res = _orch(BESOIN, dico=dico, settings=_deux_fournisseurs())
    assert res.ok and len(res.spec.visualisations) == 2
    assert appels == ["groq:m1", "groq:m1", "google:g2"]
    assert [b.modele for b in res.etat.boucles] == ["google:g2"]
    assert any(e.outil == "incident" and "503" in e.resultat for e in res.etat.evenements)


def test_run_relance_repart_d_un_etat_propre(llm_scripte, dico):
    """m1 ajoute des visuels puis ne repond plus que du texte : le run est relance
    sur g2 avec un etat neuf (les visuels de m1 ne restent pas)."""
    texte = [TextPart("Voici le rapport.")]
    une_carte = [appel("ajouter_visuel", type="carte_kpi", titre="Clients", mesures=["nb_clients"]),
                 *TERMINER]
    llm_scripte(CONSTRUCTION, texte, texte, texte, une_carte)
    res = _orch(BESOIN, dico=dico, settings=_deux_fournisseurs())
    assert res.ok
    assert [v.type for v in res.spec.visualisations] == ["carte_kpi"]


def test_trace_de_l_agent(llm_scripte, dico):
    llm_scripte(RECHERCHES, CONSTRUCTION + EN_TROP + TERMINER,
                [appel("retirer_visuel", numero=4), *TERMINER])
    res = _orch(BESOIN, dico=dico, settings=_settings(max_appels=8))
    texte = "\n".join(rendre_trace_agent(res))
    assert "## Étapes de l'agent\n1. orchestrateur · plan → concepteur puis critique" in texte
    assert "concepteur · rechercher_dictionnaire('type de contrat') → contrat" in texte
    assert "critique · valider_spec + regles_conception → 1 correctif(s)" in texte
    assert "- Boucles : 2 / 3 au plus  —  arret : succes" in texte
    assert "- Boucle 1 (Groq (m1), 2 appel(s)) : 1 correctif(s)" in texte
    assert "    - change : visuels : -bar_chart(revenu_total par contrat)" in texte
    assert "    - correctif (regles_conception) : 4 graphiques : au plus 3" in texte
    assert "## Budget\n- Appels LLM : 3 / 8\n- Jetons : " in texte
    assert "hors cache\n- Modeles : Groq (m1) x2 boucle(s)" in texte
    assert "## Hypothèses" not in texte  # Phase 5


def test_texte_libre_du_llm_est_refuse_puis_corrige(llm_scripte, dico):
    llm_scripte([TextPart("Voici le rapport.")], CONSTRUCTION + TERMINER)
    res = _orch(BESOIN, dico=dico, settings=_settings())
    assert res.ok and res.appels == 2


# --------------------------------------------------------------------------- #
# charger_skill : le Concepteur lit un SKILL.md en cas de doute
# --------------------------------------------------------------------------- #
def test_instructions_listent_les_skills_de_conception(dico):
    texte = instructions(dico)
    assert "SKILLS DISPONIBLES" in texte
    ligne_visuels = next(l for l in texte.splitlines() if l.startswith("- visuels : "))
    ligne_guides = next(l for l in texte.splitlines() if l.startswith("- guides : "))
    assert "scatter" in ligne_visuels and "choix_visuel" in ligne_guides
    assert "mise_en_page" not in ligne_guides and "theme_branding" not in ligne_guides


def test_charger_skill_outil(dico):
    assert outils.charger_skill("donut").startswith("---\nname: donut\n")
    erreur = outils.charger_skill("mise_en_page")
    assert erreur.startswith("ERREUR : skill inconnu 'mise_en_page'") and "scatter" in erreur


def test_agent_charge_un_skill_puis_construit(llm_scripte, dico):
    retours = []

    def apres_skill(messages, info):
        retours.extend(_retours(messages))
        return CONSTRUCTION + TERMINER

    llm_scripte([ToolCallPart(tool_name="charger_skill", args={"nom": "bar_chart"})], apres_skill)
    res = _orch(BESOIN, dico=dico, settings=_settings())
    assert res.ok and res.appels == 2
    assert any(r.startswith("---\nname: bar_chart\n") for r in retours)
    assert any("charger_skill('bar_chart')" in e.outil for e in res.etat.evenements)
