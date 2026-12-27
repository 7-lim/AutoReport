"""Mode modification (Phase 6) : outils, Critique et orchestrateur a partir d'un
rapport existant. LLM scripte, aucun reseau."""

from __future__ import annotations

import functools

import pytest

from pydantic_ai.messages import ToolCallPart

from agents import orchestrer
from agents import outils
from agents.concepteur import prompt_modification
from agents.critique import critiquer, empreinte, problemes_connus
from agents.etat import EtatAgent
from nlu.config import Settings
from nlu.schema import Filtre, RapportSpec, Visualisation

#: mode modification tel que le lance generator : sans Analyste ni revue LLM
_modifier = functools.partial(orchestrer, analyser=False, revue=False)

DEPART = RapportSpec(
    titre_rapport="Resiliation par contrat",
    reformulation="Comparer le taux de resiliation et l'ARPU selon le contrat.",
    visualisations=[
        Visualisation(type="bar_chart", titre="Taux de resiliation par contrat",
                      mesures=["taux_resiliation"], axe="contrat"),
        Visualisation(type="bar_chart", titre="Revenu mensuel moyen par contrat",
                      mesures=["arpu"], axe="contrat"),
    ],
)


def _settings() -> Settings:
    return Settings(modele="groq:m1", cles={"groq": "cle-de-test"}, tentatives=1)


def appel(nom: str, **args) -> ToolCallPart:
    return ToolCallPart(nom, args)


TERMINER = [appel("terminer", titre=DEPART.titre_rapport, reformulation=DEPART.reformulation)]


def _etat(spec: RapportSpec = DEPART, besoin: str = "transforme le premier en courbe") -> EtatAgent:
    return EtatAgent(besoin=besoin, titre_rapport=spec.titre_rapport,
                     visualisations=list(spec.visualisations), filtres=list(spec.filtres))


# --------------------------------------------------------------------------- #
# Outil modifier_visuel
# --------------------------------------------------------------------------- #
def test_modifier_visuel_garde_la_place_et_le_reste(dico):
    etat = _etat()
    resultat = outils.modifier_visuel(etat, dico, 1, type="line_chart")
    assert resultat.startswith("ok : visuel 1 = line_chart(taux_resiliation par contrat)")
    assert "(avant : bar_chart(taux_resiliation par contrat))" in resultat
    premier, second = etat.visualisations
    assert premier.type == "line_chart" and premier.titre == "Taux de resiliation par contrat"
    assert second == DEPART.visualisations[1]


def test_modifier_visuel_legende_puis_retrait(dico):
    etat = _etat()
    assert outils.modifier_visuel(etat, dico, 2, legende="senior").startswith("ok")
    assert etat.visualisations[1].legende == "senior"
    assert outils.modifier_visuel(etat, dico, 2, legende="", titre="ARPU").startswith("ok")
    assert etat.visualisations[1].legende is None and etat.visualisations[1].titre == "ARPU"


def test_modifier_visuel_en_erreur_laisse_le_visuel(dico):
    etat = _etat()
    assert outils.modifier_visuel(etat, dico, 3, titre="x").startswith("ERREUR : pas de visuel 3")
    resultat = outils.modifier_visuel(etat, dico, 1, mesures=["marge_xyz"])
    assert resultat.startswith("ERREUR : mesure inconnue")
    # doublon avec le visuel 2 : refuse, ordre et contenu intacts
    assert outils.modifier_visuel(etat, dico, 1, mesures=["arpu"]).startswith("ERREUR : doublon")
    assert etat.visualisations == DEPART.visualisations


def test_type_rare_deja_present_garde_son_type(dico):
    combo = Visualisation(type="combo", titre="Clients et taux", axe="contrat",
                          mesures=["nb_clients", "taux_resiliation"])
    etat = _etat(DEPART.model_copy(update={"visualisations": [combo]}), besoin="renomme le visuel")
    assert outils.modifier_visuel(etat, dico, 1, titre="Clients et resiliation").startswith("ok")
    # passer un autre visuel en type rare reste reserve aux demandes qui le disent
    etat = _etat(besoin="transforme le premier visuel")
    assert "visuel RARE" in outils.modifier_visuel(etat, dico, 1, type="donut")
    etat = _etat(besoin="montre la part du total en donut")
    assert outils.modifier_visuel(etat, dico, 1, type="donut").startswith("ok")


def test_limite_de_visuels_du_mode_modification(dico):
    etat = _etat()
    etat.visualisations += [
        Visualisation(type="bar_chart", titre=f"v{i}", mesures=["nb_clients"], axe=axe)
        for i, axe in enumerate(["senior", "mode_paiement"])
    ]
    nouveau = dict(type="bar_chart", titre="x", mesures=["arpu"], axe="senior")
    assert "maximum atteint" in outils.ajouter_visuel(etat, dico, **nouveau)
    etat.limite_visuels = 6
    assert outils.ajouter_visuel(etat, dico, **nouveau).startswith("ok : visuel 5")


# --------------------------------------------------------------------------- #
# Critique : seulement les problemes nouveaux
# --------------------------------------------------------------------------- #
def test_critique_ignore_les_problemes_deja_presents(dico):
    meme_titre = DEPART.model_copy(update={"visualisations": [
        DEPART.visualisations[0],
        DEPART.visualisations[1].model_copy(update={"titre": DEPART.visualisations[0].titre}),
    ]})
    connus = problemes_connus(meme_titre, dico)
    assert len(connus) == 1
    # visuels renumerotes (carte KPI ajoutee en tete) : le meme probleme reste connu
    apres = meme_titre.model_copy(update={"visualisations": [
        Visualisation(type="carte_kpi", titre="Nombre de clients", mesures=["nb_clients"]),
        *meme_titre.visualisations,
    ]})
    res = critiquer(apres, dico, connus=connus)
    assert res.ok and len(res.anciens) == 1
    assert not critiquer(apres, dico).ok  # hors mode modification : signale


def test_critique_signale_un_probleme_nouveau(dico):
    connus = problemes_connus(DEPART, dico)
    titre_technique = DEPART.model_copy(update={"visualisations": [
        DEPART.visualisations[0].model_copy(update={"titre": "taux_resiliation par contrat"}),
        DEPART.visualisations[1],
    ]})
    res = critiquer(titre_technique, dico, connus=connus)
    assert not res.ok and "cle technique dans le titre" in res.correctifs[0]


def test_critique_sans_limite_de_graphiques_en_modification(dico):
    quatre = DEPART.model_copy(update={"visualisations": [
        *DEPART.visualisations,
        Visualisation(type="bar_chart", titre="Taux par paiement", mesures=["taux_resiliation"],
                      axe="mode_paiement"),
        Visualisation(type="line_chart", titre="Taux par anciennete", mesures=["taux_resiliation"],
                      axe="tranche_anciennete"),
    ]})
    assert not critiquer(quatre, dico).ok
    assert critiquer(quatre, dico, connus=problemes_connus(DEPART, dico)).ok


def test_critique_erreurs_bloquantes_toujours_renvoyees(dico):
    invalide = DEPART.model_copy(update={"filtres": [
        Filtre(champ="region_xyz", operateur="egal", valeurs=["Nord"])]})
    erreurs = critiquer(invalide, dico).correctifs
    # meme si l'erreur etait deja la, elle bloque la generation : toujours renvoyee
    res = critiquer(invalide, dico, connus={empreinte(c) for c in erreurs})
    assert not res.ok and res.correctifs == erreurs and res.origines[0] == "valider_spec"


# --------------------------------------------------------------------------- #
# Orchestrateur
# --------------------------------------------------------------------------- #
def test_modification_appliquee_par_le_concepteur(llm_scripte, dico):
    vus = []

    def concepteur(messages, info):
        vus.append((messages, info))
        return [appel("modifier_visuel", numero=1, type="line_chart"), *TERMINER]

    appels = llm_scripte(concepteur)
    res = _modifier("transforme le premier bar chart en line chart", dico=dico,
                    settings=_settings(), spec_depart=DEPART)
    assert res.ok and res.appels == 1 and appels == ["groq:m1"]
    assert [v.type for v in res.spec.visualisations] == ["line_chart", "bar_chart"]
    assert res.spec.visualisations[1] == DEPART.visualisations[1]
    messages, info = vus[0]
    assert messages[0].parts[-1].content == prompt_modification(
        "transforme le premier bar chart en line chart", DEPART)
    assert "modifier_visuel" in {t.name for t in info.function_tools}
    evenements = [(e.agent, e.outil) for e in res.etat.evenements]
    assert evenements[0] == ("orchestrateur", "rapport de depart")
    assert ("concepteur", "modifier_visuel") in evenements


def test_creation_sans_outil_de_modification(llm_scripte, dico):
    """Le Concepteur de creation garde ses outils : empreintes des enregistrements."""
    outils_vus = []

    def concepteur(messages, info):
        outils_vus.extend(t.name for t in info.function_tools)
        return [appel("ajouter_visuel", type="bar_chart", titre="Taux par contrat",
                      mesures=["taux_resiliation"], axe="contrat"), *TERMINER]

    llm_scripte(concepteur)
    assert _modifier("Taux de resiliation par contrat", dico=dico, settings=_settings()).ok
    assert "modifier_visuel" not in outils_vus


def test_prompt_de_modification_montre_le_rapport():
    texte = prompt_modification("ajoute un filtre seniors", DEPART)
    assert "visuel 1 : bar_chart(taux_resiliation par contrat) - 'Taux de resiliation par contrat'" in texte
    assert "reformulation : " in texte and "ajoute un filtre seniors" in texte
    assert "Ne touche pas au reste" in texte


def test_correctif_nouveau_renvoye_avec_les_outils_de_modification(llm_scripte, dico):
    retours = []

    def correction(messages, info):
        retours.append(messages[-1].parts[-1].content)
        return [appel("modifier_visuel", numero=1, titre="Taux de resiliation (%)"), *TERMINER]

    llm_scripte([appel("modifier_visuel", numero=1, titre="taux_resiliation"), *TERMINER], correction)
    res = _modifier("renomme le premier visuel", dico=dico, settings=_settings(), spec_depart=DEPART)
    assert res.ok and res.boucles == 2
    assert res.etat.boucles[0].origines == ["regles_conception"]
    assert "modifier_visuel" in retours[0]
    assert res.spec.visualisations[0].titre == "Taux de resiliation (%)"


# --------------------------------------------------------------------------- #
# Resume des modifications (trace)
# --------------------------------------------------------------------------- #
def test_decrire_modifications(dico):
    from generator import decrire_modifications

    assert decrire_modifications(DEPART, DEPART) == []
    apres = DEPART.model_copy(update={
        "titre_rapport": "Resiliation et revenu",
        "visualisations": [
            DEPART.visualisations[0].model_copy(update={"type": "line_chart", "legende": "senior"}),
            Visualisation(type="carte_kpi", titre="Nombre de clients", mesures=["nb_clients"]),
        ],
        "filtres": [Filtre(champ="senior", operateur="egal", valeurs=["Oui"])],
    })
    assert decrire_modifications(DEPART, apres) == [
        "titre du rapport : 'Resiliation par contrat' -> 'Resiliation et revenu'",
        "visuel 1 modifie : type bar_chart -> line_chart ; legende - -> senior",
        "visuel 2 modifie : type bar_chart -> carte_kpi ; titre 'Revenu mensuel moyen par "
        "contrat' -> 'Nombre de clients' ; mesures arpu -> nb_clients ; axe contrat -> -",
        "filtre ajoute : senior egal Oui",
    ]
    retrait = DEPART.model_copy(update={"visualisations": DEPART.visualisations[1:]})
    assert decrire_modifications(DEPART, retrait) == [
        "visuel retire : bar_chart(taux_resiliation par contrat) 'Taux de resiliation par contrat'"]
    ajout = DEPART.model_copy(update={"visualisations": [
        *DEPART.visualisations,
        Visualisation(type="bar_chart", titre="Taux par paiement", mesures=["taux_resiliation"],
                      axe="mode_paiement")]})
    assert decrire_modifications(DEPART, ajout) == [
        "visuel 3 ajoute : bar_chart(taux_resiliation par mode_paiement) 'Taux par paiement'"]


# --------------------------------------------------------------------------- #
# modifier_rapport et CLI --modifier
# --------------------------------------------------------------------------- #
DEMANDE = "transforme le premier bar chart en line chart"
EN_COURBE = [appel("modifier_visuel", numero=1, type="line_chart"), *TERMINER]


def _rapport_de_depart(tmp_path, dico, spec: RapportSpec = DEPART):
    from generator import generer_rapport

    return generer_rapport(spec, dico=dico, sortie=tmp_path, nom_rapport="Churn contrat")


@pytest.fixture
def env_agent(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "cle-de-test")
    monkeypatch.setenv("AUTOREPORT_MODELE", "groq:m1")
    monkeypatch.setenv("AUTOREPORT_MAX_APPELS", "8")


def test_modifier_rapport_sur_place_avec_sauvegarde(llm_scripte, env_agent, dico, tmp_path):
    from generator import lire_rapport, modifier_rapport

    depart = _rapport_de_depart(tmp_path, dico)
    llm_scripte(EN_COURBE)
    res = modifier_rapport(depart.dossier, DEMANDE, dico=dico)

    assert res.dossier == depart.dossier and res.trace == depart.trace
    sauvegarde = tmp_path / "churn_contrat.Report.bak"
    assert (sauvegarde / "definition" / "report.json").exists()
    assert (tmp_path / "churn_contrat.trace.bak.md").exists()
    assert [v.type for v in lire_rapport(sauvegarde, dico).spec.visualisations] == ["bar_chart"] * 2
    relu = lire_rapport(res.dossier, dico).spec
    assert [v.type for v in relu.visualisations] == ["line_chart", "bar_chart"]
    assert relu.titre_rapport == DEPART.titre_rapport

    trace = res.trace.read_text(encoding="utf-8")
    assert trace.index("## Modifications") < trace.index("## KPIs")
    assert f"- Demande : {DEMANDE}" in trace
    assert "- Version precedente : `churn_contrat.Report.bak/` (trace : `churn_contrat.trace.bak.md`)" in trace
    assert "- visuel 1 modifie : type bar_chart -> line_chart" in trace
    assert "orchestrateur · rapport de depart" in trace and "## Budget" in trace


def test_modifier_rapport_deux_fois_remplace_la_sauvegarde(llm_scripte, env_agent, dico, tmp_path):
    from generator import lire_rapport, modifier_rapport

    depart = _rapport_de_depart(tmp_path, dico)
    llm_scripte(EN_COURBE, [appel("modifier_visuel", numero=2, type="line_chart"), *TERMINER])
    modifier_rapport(depart.dossier, DEMANDE, dico=dico)
    modifier_rapport(depart.dossier, "le second aussi en courbe", dico=dico)
    sauvegarde = lire_rapport(tmp_path / "churn_contrat.Report.bak", dico).spec
    assert [v.type for v in sauvegarde.visualisations] == ["line_chart", "bar_chart"]


def test_modifier_rapport_refuse_ce_qui_serait_perdu(llm_scripte, env_agent, dico, tmp_path):
    from generator import GenerationError, modifier_rapport

    depart = _rapport_de_depart(tmp_path, dico)
    visuel = sorted((depart.dossier / "definition").rglob("visual.json"))[1]
    visuel.write_text(visuel.read_text(encoding="utf-8").replace('"barChart"', '"gauge"'),
                      encoding="utf-8")
    appels = llm_scripte(EN_COURBE)
    with pytest.raises(GenerationError, match="--forcer") as erreur:
        modifier_rapport(depart.dossier, DEMANDE, dico=dico)
    assert "'gauge' non gere" in str(erreur.value)
    assert appels == [] and not (tmp_path / "churn_contrat.Report.bak").exists()

    res = modifier_rapport(depart.dossier, DEMANDE, dico=dico, forcer=True)
    trace = res.trace.read_text(encoding="utf-8")
    assert "- PERDU a la relecture (--forcer) : visuel " in trace
    assert "visuel retire" not in trace  # le visuel ignore n'etait pas dans la spec relue


def test_modifier_rapport_dossier_invalide(env_agent, dico, tmp_path):
    from generator import GenerationError, modifier_rapport

    with pytest.raises(GenerationError, match="pas un dossier de rapport"):
        modifier_rapport(tmp_path, DEMANDE, dico=dico)
    with pytest.raises(GenerationError, match="vide"):
        modifier_rapport(tmp_path, "  ", dico=dico)


def test_cli_modifier(llm_scripte, env_agent, dico, tmp_path, capsys):
    from generator.__main__ import main

    depart = _rapport_de_depart(tmp_path, dico)
    llm_scripte(EN_COURBE)
    code = main(["--modifier", str(depart.dossier), DEMANDE, "--sans-schemas-pbir"])
    sortie = capsys.readouterr().out
    assert code == 0
    assert sortie.startswith(f"Rapport modifie : {depart.dossier}")
    assert "## Modifications" in sortie


@pytest.mark.parametrize(("arguments", "message"), [
    (["--modifier", "x.Report", DEMANDE, "--sortie", "out"], "--sortie sans objet"),
    (["--modifier", "x.Report", DEMANDE, "--mode", "agent"], "--mode sans objet"),
    (["--modifier", "x.Report"], "donner la modification demandee"),
    (["Taux de resiliation par contrat"], "--sortie est obligatoire"),
    (["Taux de resiliation par contrat", "--sortie", "out", "--forcer"], "--forcer accompagne"),
])
def test_cli_modifier_arguments(arguments, message, capsys):
    from generator.__main__ import main

    with pytest.raises(SystemExit):
        main(arguments)
    assert message in capsys.readouterr().err
