"""Agent Analyste (Phase 5) : recherche gratuite, verification des cles, questions
et hypotheses, passage au Concepteur. LLM scripte, aucun reseau."""

from __future__ import annotations

import json

from pydantic_ai.exceptions import ModelHTTPError
from pydantic_ai.messages import ToolCallPart

import functools

from agents import analyste, rendre_entete_agent, rendre_trace_agent
from agents import orchestrer as _orchestrer
from agents.etat import AnalyseBesoin, Ambiguite, EtatAgent
from nlu.config import FIXTURES_DIR, Settings

FIXTURE_4 = json.loads((FIXTURES_DIR / "04_revenu_par_type_internet.json").read_text("utf-8"))
BESOIN_1 = "Taux de resiliation par type de contrat, avec le revenu mensuel moyen associe."

AMBIGUITE_REVENU = Ambiguite(question="Quel revenu montrer ?", options=["arpu", "revenu_total"],
                             hypothese="arpu")


#: sans la revue LLM du Critique (tests/test_revue.py)
orchestrer = functools.partial(_orchestrer, revue=False)


def _settings(**kw) -> Settings:
    return Settings(modele="groq:m1", cles={"groq": "cle-de-test"}, tentatives=1, **kw)


def _analyse(**kw) -> AnalyseBesoin:
    donnees = {"mesures": [], "axes": [], "restrictions": [], "ambiguites": [], "hypotheses": []}
    donnees.update(kw)
    return AnalyseBesoin.model_validate(donnees)


CONSTRUCTION = [
    ToolCallPart("ajouter_visuel", {"type": "bar_chart", "titre": "Taux de resiliation par contrat",
                                    "mesures": ["taux_resiliation"], "axe": "contrat"}),
    ToolCallPart("ajouter_visuel", {"type": "bar_chart", "titre": "Revenu mensuel moyen par contrat",
                                    "mesures": ["arpu"], "axe": "contrat"}),
    ToolCallPart("terminer", {"titre": "Resiliation et revenu par contrat"}),
]


# --------------------------------------------------------------------------- #
# Recherche gratuite et prompt
# --------------------------------------------------------------------------- #
def test_notions_proches_trouve_les_notions_du_besoin(dico):
    cles = [f.get("cle") or f.get("champ")
            for f in analyste.notions_proches(dico, FIXTURE_4["description_metier"])]
    assert {"revenu_total", "arpu", "service_internet"} <= set(cles)
    assert len(cles) <= analyste.MAX_NOTIONS


def test_prompt_analyste(dico):
    prompt = analyste.prompt_analyste(FIXTURE_4["description_metier"], dico)
    assert "INDEX DU DICTIONNAIRE" in prompt
    assert "- mesure arpu (Revenu mensuel moyen) :" in prompt
    # le besoin en dernier : le debut du prompt reste identique (cache des jetons)
    assert prompt.endswith(f'"""{FIXTURE_4["description_metier"]}"""')
    autre = analyste.prompt_analyste("Vue d'ensemble", dico)
    debut = prompt.index("NOTIONS DU DICTIONNAIRE")
    assert autre[:debut] == prompt[:debut]


# --------------------------------------------------------------------------- #
# Verification des cles
# --------------------------------------------------------------------------- #
def test_verifier_analyse_garde_les_cles_du_dictionnaire(dico):
    brute = _analyse(
        mesures=["taux_resiliation", "Revenu mensuel moyen", "churn_rate", "clients_perdus_xyz",
                 "contrat", "arpu"],
        axes=["contrat", "arpu", "region"],
        restrictions=["  ", "clients seniors uniquement"],
    )
    res = analyste.verifier_analyse(brute, dico)
    # libelle et alias technique (churn_rate) ramenes a la cle, sans doublon
    assert res.analyse.mesures == ["taux_resiliation", "arpu"]
    assert res.analyse.axes == ["contrat"]
    assert res.analyse.restrictions == ["clients seniors uniquement"]
    assert res.ecartees == ["clients_perdus_xyz", "contrat", "arpu", "region"]


def test_verifier_analyse_borne_les_ambiguites(dico):
    brute = _analyse(ambiguites=[
        {"question": "Q1 ?", "options": ["arpu", "revenu_total"], "hypothese": "autre"},
        {"question": "Q2 ?", "options": ["contrat"], "hypothese": "contrat"},  # une seule option
        {"question": "Q3 ?", "options": ["a", "b", "c", "d", "e"], "hypothese": "b"},
    ])
    ambiguites = analyste.verifier_analyse(brute, dico).analyse.ambiguites
    # les 2 premieres seulement ; Q2 n'a qu'une option
    assert [a.question for a in ambiguites] == ["Q1 ?"]
    assert ambiguites[0].hypothese == "arpu"  # hypothese hors options -> premiere option


def test_verifier_analyse_retire_l_ambiguite_deja_tranchee(dico):
    # besoin 07 : les deux options sont deja des mesures attendues -> pas de question
    # (sinon l'hypothese par defaut retirait taux_resiliation des mesures)
    brute = _analyse(
        mesures=["anciennete_moyenne", "taux_resiliation"], axes=["nombre_services"],
        ambiguites=[{"question": "Quelle mesure pour la fidelite ?",
                     "options": ["anciennete_moyenne", "Taux de resiliation"],
                     "hypothese": "anciennete_moyenne"},
                    {"question": "Quel revenu ?", "options": ["arpu", "revenu_total"],
                     "hypothese": "arpu"}],
    )
    ambiguites = analyste.verifier_analyse(brute, dico).analyse.ambiguites
    assert [a.question for a in ambiguites] == ["Quel revenu ?"]


def test_verifier_analyse_filtre_les_hypotheses(dico):
    brute = _analyse(
        mesures=["anciennete_moyenne", "taux_resiliation", "arpu"], axes=["contrat"],
        hypotheses=[
            {"terme": "fidelite", "choix": "Anciennete moyenne"},   # gardee, cle canonique
            {"terme": "type de contrat", "choix": "contrat"},        # le dictionnaire tranche
            {"terme": "valeur client", "choix": "revenu_total"},     # cle absente du rapport
            {"terme": "attrition", "choix": "cle_inventee"},         # cle inconnue
            {"terme": "  ", "choix": "arpu"},                        # terme vide
            {"terme": "fidelite", "choix": "taux_resiliation"},      # meme terme
            {"terme": "depart", "choix": "taux_resiliation"},
            {"terme": "panier", "choix": "arpu"},
            {"terme": "engagement", "choix": "contrat"},             # au-dela de 3
        ],
    )
    res = analyste.verifier_analyse(brute, dico)
    assert [(h.terme, h.choix) for h in res.analyse.hypotheses] == [
        ("fidelite", "anciennete_moyenne"), ("depart", "taux_resiliation"), ("panier", "arpu")]
    assert "cle_inventee" in res.ecartees


def test_verifier_analyse_retire_la_moyenne_de_l_axe(dico):
    # besoin 07 : nb_moyen_services = AVERAGE(nombre_services), par nombre_services
    brute = _analyse(mesures=["nb_moyen_services", "taux_resiliation", "nb_clients"],
                     axes=["nombre_services"])
    res = analyste.verifier_analyse(brute, dico)
    assert res.analyse.mesures == ["taux_resiliation", "nb_clients"]
    assert res.retirees == ["nb_moyen_services (n'agrege que l'axe nombre_services)"]
    # sans cet axe, la mesure reste
    sans_axe = analyste.verifier_analyse(_analyse(mesures=["nb_moyen_services"],
                                                  axes=["contrat"]), dico)
    assert sans_axe.analyse.mesures == ["nb_moyen_services"] and sans_axe.retirees == []


def test_repartition_des_clients_ajoute_le_comptage(dico):
    assert analyste.mesure_comptage(dico) == "nb_clients"
    besoin_9 = ("Repartition des clients avec personnes a charge ou partenaire, et leur "
                "revenu mensuel moyen.")
    res = analyste.verifier_analyse(_analyse(mesures=["arpu"], axes=["partenaire"]), dico,
                                    besoin_9)
    assert res.analyse.mesures == ["arpu", "nb_clients"]
    assert res.ajoutees == ["nb_clients (« repartition des clients »)"]
    # deja la, ou besoin sans "repartition des clients" : rien d'ajoute
    deja = analyste.verifier_analyse(_analyse(mesures=["nb_clients", "arpu"]), dico, besoin_9)
    assert deja.analyse.mesures == ["nb_clients", "arpu"] and deja.ajoutees == []
    autre = analyste.verifier_analyse(_analyse(mesures=["arpu"]), dico,
                                      "Repartition du revenu par contrat")
    assert autre.analyse.mesures == ["arpu"]


def test_axe_date_retire_sans_periode_dans_le_besoin():
    from nlu.dictionary import load_dictionary

    multi = load_dictionary(FIXTURES_DIR / "dictionnaire_multi_tables.json")
    brute = _analyse(mesures=["taux_de_resiliation"], axes=["date_of_registration",
                                                            "num_dependents"])
    # "evolution selon X" decrit X : la date d'inscription n'est pas demandee
    res = analyste.verifier_analyse(
        brute, multi, "Evolution du taux de resiliation selon le nombre de personnes a charge.")
    assert res.analyse.axes == ["num_dependents"]
    assert res.axes_retires == ["date_of_registration (date : le besoin ne cite aucune periode)"]
    # une periode citee, ou la date seule axe de l'analyse : la date reste
    for besoin, axes in [
        ("Evolution mensuelle du taux de resiliation selon le nombre de personnes a charge.",
         ["date_of_registration", "num_dependents"]),
        ("Taux de resiliation selon la date d'inscription et les personnes a charge.",
         ["date_of_registration", "num_dependents"]),
    ]:
        assert analyste.verifier_analyse(brute, multi, besoin).analyse.axes == axes
    seule = analyste.verifier_analyse(_analyse(mesures=["taux_de_resiliation"],
                                               axes=["date_of_registration"]),
                                      multi, "Evolution du taux de resiliation.")
    assert seule.analyse.axes == ["date_of_registration"] and seule.axes_retires == []


def test_texte_pour_concepteur_signale_les_axes_ordonnes(dico):
    etat = _etat(mesures=["taux_resiliation"], axes=["nombre_services", "contrat"])
    texte = analyste.texte_pour_concepteur(etat, dico)
    assert "- axes ordonnes : nombre_services -> line_chart (skill choix_visuel)" in texte
    assert "axes ordonnes" not in analyste.texte_pour_concepteur(etat)
    # deux axes : axe ordonne en abscisse, l'autre en legende
    assert ("- deux axes : un seul visuel par mesure, axe nombre_services et legende "
            "contrat (pas un visuel par axe)") in texte
    un_axe = analyste.texte_pour_concepteur(_etat(axes=["contrat"]), dico)
    assert "deux axes" not in un_axe


# --------------------------------------------------------------------------- #
# Questions et hypotheses
# --------------------------------------------------------------------------- #
def _etat(**kw) -> EtatAgent:
    return EtatAgent(besoin=BESOIN_1, analyse=_analyse(**kw))


AMBIGUITE_AXE = Ambiguite(question="Quel decoupage ?", options=["contrat", "mode_paiement"],
                          hypothese="contrat")


def test_sans_questions_un_choix_entre_mesures_les_montre_toutes(dico):
    # besoin 07 : "fidelite" -> anciennete_moyenne ou taux_resiliation ? sans question,
    # les deux (l'hypothese par defaut retirait taux_resiliation)
    etat = _etat(mesures=["anciennete_moyenne"], axes=["nombre_services"],
                 ambiguites=[{"question": "Quelle mesure pour la fidelite ?",
                              "options": ["anciennete_moyenne", "taux_resiliation"],
                              "hypothese": "anciennete_moyenne"}],
                 hypotheses=[{"terme": "fidelite", "choix": "anciennete_moyenne"}])
    analyste.resoudre_ambiguites(etat, dico)
    assert etat.hypotheses == [
        "«fidelite» -> anciennete_moyenne (Anciennete moyenne)",
        "Quelle mesure pour la fidelite ? -> anciennete_moyenne (Anciennete moyenne), "
        "taux_resiliation (Taux de resiliation) (sans question : toutes les mesures "
        "proposees sont montrees)",
    ]
    assert etat.analyse.mesures == ["anciennete_moyenne", "taux_resiliation"]
    assert etat.questions_reponses == []


def test_sans_questions_un_choix_d_axe_prend_l_hypothese(dico):
    etat = _etat(mesures=["taux_resiliation"], axes=["contrat", "mode_paiement"],
                 ambiguites=[AMBIGUITE_AXE.model_dump()])
    analyste.resoudre_ambiguites(etat, dico)
    assert etat.hypotheses == [
        "Quel decoupage ? -> contrat (Type de contrat) (sans question, hypothese par defaut)"]
    # l'option ecartee sort des axes attendus
    assert etat.analyse.axes == ["contrat"]


def test_reponse_de_l_utilisateur(dico):
    etat = _etat(mesures=["taux_resiliation", "arpu"], ambiguites=[AMBIGUITE_REVENU.model_dump()])
    analyste.resoudre_ambiguites(etat, dico, lambda a, d: "revenu_total")
    assert etat.questions_reponses == [("Quel revenu montrer ?", "revenu_total (Revenu total)")]
    assert etat.analyse.mesures == ["taux_resiliation", "revenu_total"]
    assert any(e.outil == "demander_utilisateur" for e in etat.evenements)


def test_reponse_vide_garde_l_hypothese(dico):
    etat = _etat(mesures=["arpu"], ambiguites=[AMBIGUITE_REVENU.model_dump()])
    analyste.resoudre_ambiguites(etat, dico, lambda a, d: "  ")
    assert etat.hypotheses == [
        "Quel revenu montrer ? -> arpu (Revenu mensuel moyen) (sans reponse, hypothese par defaut)"]


def test_demander_terminal(dico, monkeypatch, capsys):
    saisies = iter(["2", "", "facture moyenne"])
    monkeypatch.setattr("builtins.input", lambda invite: next(saisies))
    assert analyste.demander_terminal(AMBIGUITE_REVENU, dico) == "revenu_total"
    sortie = capsys.readouterr().out
    assert "Question de l'Analyste : Quel revenu montrer ?" in sortie
    assert "1. arpu (Revenu mensuel moyen)  (par defaut)" in sortie
    assert analyste.demander_terminal(AMBIGUITE_REVENU, dico) == ""
    assert analyste.demander_terminal(AMBIGUITE_REVENU, dico) == "facture moyenne"

    def fin(invite):
        raise EOFError

    monkeypatch.setattr("builtins.input", fin)
    assert analyste.demander_terminal(AMBIGUITE_REVENU, dico) == ""


def test_texte_pour_concepteur(dico):
    assert analyste.texte_pour_concepteur(EtatAgent(besoin="b")) == ""
    etat = _etat(mesures=["taux_resiliation", "arpu"], axes=["contrat"],
                 restrictions=["clients seniors uniquement"])
    etat.questions_reponses.append(("Q ?", "R"))
    etat.hypotheses.append("H.")
    texte = analyste.texte_pour_concepteur(etat)
    assert texte.startswith("ANALYSE DU BESOIN")
    assert "- mesures attendues : taux_resiliation, arpu" in texte
    assert "- axes d'analyse : contrat" in texte
    assert "- restrictions : clients seniors uniquement" in texte
    assert "- reponse de l'utilisateur : Q ? -> R" in texte
    assert "- hypothese : H." in texte


# --------------------------------------------------------------------------- #
# Dans l'orchestrateur
# --------------------------------------------------------------------------- #
def test_l_analyse_est_transmise_au_concepteur(llm_scripte, reponse_analyste, dico):
    vus = []

    def concepteur(messages, info):
        vus.append(messages[0].parts[-1].content)
        return CONSTRUCTION

    appels = llm_scripte(reponse_analyste(mesures=["taux_resiliation", "arpu"], axes=["contrat"]),
                         concepteur)
    res = orchestrer(BESOIN_1, dico=dico, settings=_settings())
    assert res.ok and len(appels) == 2 and res.appels == 2
    assert res.etat.analyse.mesures == ["taux_resiliation", "arpu"]
    assert "- mesures attendues : taux_resiliation, arpu" in vus[0]
    assert res.autres_appels == [("analyste", "groq:m1")]
    texte = "\n".join(rendre_trace_agent(res))
    assert "1. orchestrateur · plan → analyste, puis concepteur et critique" in texte
    assert "2. analyste · analyser_besoin → mesures : taux_resiliation, arpu ; axes : contrat" in texte
    assert "analyste : Groq (m1)" in texte


def test_questions_posees_par_l_orchestrateur(llm_scripte, reponse_analyste, dico):
    llm_scripte(reponse_analyste(mesures=["taux_resiliation", "arpu"], axes=["contrat"],
                                 ambiguites=[AMBIGUITE_REVENU.model_dump()]), CONSTRUCTION)
    questions = []

    def demander(a, d):
        questions.append(a.question)
        return "1"  # texte libre : ni cle ni libelle connu

    res = orchestrer(BESOIN_1, dico=dico, settings=_settings(), demander=demander)
    assert questions == ["Quel revenu montrer ?"]
    assert res.etat.questions_reponses == [("Quel revenu montrer ?", "1")]
    entete = "\n".join(rendre_entete_agent(res))
    assert "## Questions / réponses\n- Q : Quel revenu montrer ?\n  R : 1" in entete
    assert "## Questions" not in "\n".join(rendre_trace_agent(res))


def test_analyste_indisponible_le_concepteur_continue(llm_scripte, dico):
    appels = llm_scripte(ModelHTTPError(503, "groq:m1"), CONSTRUCTION)
    res = orchestrer(BESOIN_1, dico=dico, settings=_settings())
    assert res.ok and len(appels) == 2
    assert res.etat.analyse is None and res.autres_appels == []
    assert any(e.agent == "analyste" and "indisponible" in e.resultat for e in res.etat.evenements)
