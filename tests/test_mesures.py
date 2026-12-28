"""Agent des mesures (Phase 7) : controles deterministes du DAX propose, boucle de
correction bornee, validation sur le modele (valideur simule), trace, fichier de
propositions et CLI. LLM scripte, aucun reseau, aucun serveur MCP."""

from __future__ import annotations

import functools
import json

import pytest
from pydantic_ai.exceptions import ModelHTTPError
from pydantic_ai.messages import TextPart, ToolCallPart

from agents import orchestrer, rendre_trace_agent
from agents.mesures import (
    STATUT_NON_VALIDEE,
    STATUT_REFUSEE,
    STATUT_VALIDEE,
    PropositionMesure,
    ValidationIndisponible,
    colonnes_utilisees,
    prompt_mesures,
    proposer_mesures,
    rendre_fichier_propositions,
    verifier_lot,
    verifier_proposition,
)
from generator import __main__ as cli
from generator.build import generer_depuis_besoin
from nlu import llm
from nlu.config import Settings

BESOIN = "Part des clients en contrat mensuel selon le mode de paiement"

PART_MENSUELS = {
    "cle": "part_contrats_mensuels",
    "nom": "Part des contrats mensuels",
    "expression_dax": "DIVIDE(CALCULATE([Nombre de clients], 'Clients'[contrat] = \"Mensuel\"), "
                      "[Nombre de clients])",
    "format": "0.0%",
    "description": "Part des clients en contrat mensuel.",
    "notion": "part des clients en contrat mensuel",
}
#: meme mesure, valeur affichee au lieu de la valeur stockee et cle de mesure
PART_FAUSSE = {**PART_MENSUELS,
               "expression_dax": "DIVIDE(CALCULATE([nb_clients], 'Clients'[contrat] = \"mensuel\"),"
                                 " [nb_clients])"}

CONSTRUCTION = [
    ToolCallPart("ajouter_visuel", {"type": "bar_chart", "titre": "Clients par mode de paiement",
                                    "mesures": ["nb_clients"], "axe": "mode_paiement"}),
]
TERMINER = [ToolCallPart("terminer", {"titre": "Contrats mensuels par mode de paiement"})]

_orch = functools.partial(orchestrer, analyser=False, revue=False)


def _settings(**kw) -> Settings:
    return Settings(modele="groq:m1", cles={"groq": "cle-de-test"}, tentatives=1, **kw)


def _reponse(*mesures: dict) -> list:
    return [TextPart(json.dumps({"mesures": list(mesures)}, ensure_ascii=False))]


def _p(**kw) -> PropositionMesure:
    return PropositionMesure(**{**PART_MENSUELS, **kw})


# --------------------------------------------------------------------------- #
# Controles deterministes
# --------------------------------------------------------------------------- #
def test_proposition_valide(dico):
    assert verifier_proposition(_p(), dico) == []
    assert colonnes_utilisees(_p().expression_dax) == ["contrat"]


@pytest.mark.parametrize(("champs", "attendu"), [
    ({"cle": "Part-Mensuels"}, "snake_case"),
    ({"cle": "taux_resiliation"}, "existe deja"),
    ({"nom": "Revenu total"}, "designe deja la mesure revenu_total"),
    ({"expression_dax": "SUM('Ventes'[montant])"}, "table 'Ventes' inconnue"),
    ({"expression_dax": "SUM('Clients'[remise])"}, "'Clients'[remise] inconnue"),
    ({"expression_dax": "SUM([charges_mensuelles])"}, "qualifier la colonne"),
    ({"expression_dax": "DIVIDE([nb_clients_resilies], [nb_clients])"},
     "par son nom d'affichage, [Nombre de clients resilies]"),
    ({"expression_dax": "[Marge brute] * 2"}, "ni une mesure existante"),
    ({"expression_dax": "CALCULATE([Nombre de clients], 'Clients'[contrat] = \"mensuel\")"},
     'valeur stockee : "Mensuel"'),
    ({"expression_dax": "CALCULATE([Nombre de clients], 'Clients'[service_internet] IN "
                        "{\"Fibre\", \"DSL\"})"}, 'valeur "Fibre" inconnue'),
    ({"expression_dax": "DIVIDE([Nombre de clients], 2"}, "parentheses non equilibrees"),
    ({"expression_dax": "Part = DIVIDE([Nombre de clients], 2)"}, "sans 'Nom ='"),
    ({"expression_dax": "EVALUATE ROW(\"x\", [Nombre de clients])"}, "DEFINE / EVALUATE interdits"),
    ({"expression_dax": "1 + 1"}, "ne reference aucune colonne"),
    ({"expression_dax": "  "}, "expression DAX vide"),
    ({"cle": "taux_resiliation_par_contrat", "nom": "Taux de resiliation par contrat"},
     "l'axe contrat n'est pas une mesure"),
    ({"nom": "Part des mensuels par tranche d'anciennete"}, "l'axe tranche_anciennete"),
    ({"nom": "Part selon le mode de paiement"}, "l'axe mode_paiement"),
    ({"expression_dax": "AVERAGE( 'Clients'[charges_mensuelles] )"},
     "meme expression que la mesure existante arpu"),
    ({"expression_dax": "SUM('Clients'[charges_mensuelles]) + " * 200 + "0"}, "trop longue"),
])
def test_erreurs_deterministes(dico, champs, attendu):
    erreurs = verifier_proposition(_p(**champs), dico)
    assert any(attendu in e for e in erreurs), erreurs


@pytest.mark.parametrize("expr", [
    "VAR n = [Nombre de clients] RETURN DIVIDE(CALCULATE(n, Clients[contrat] = \"Mensuel\"), n)",
    "CALCULATE('Clients'[Nombre de clients], 'Clients'[senior] = \"Oui\")",
    "SUMX('Clients', 'Clients'[charges_mensuelles] * 12)",
    "CALCULATE([Nombre de clients], 'Clients'[mode_paiement] = \"Cheque electronique\")",
])
def test_dax_accepte(dico, expr):
    assert verifier_proposition(_p(expression_dax=expr), dico) == []


def test_par_client_n_est_pas_un_axe(dico):
    assert verifier_proposition(_p(cle="nb_services_par_client",
                                   nom="Nombre de services par client"), dico) == []


def test_lot_doublons_et_limite(dico):
    autre = {**PART_MENSUELS, "cle": "part_b", "nom": "Part B"}
    lot = verifier_lot([_p(), _p(nom="Autre nom"), PropositionMesure(**autre),
                        PropositionMesure(**{**autre, "cle": "part_c", "nom": "Part C"}),
                        PropositionMesure(**{**autre, "cle": "part_d", "nom": "Part D"})], dico)
    assert len(lot) == 3  # MAX_PROPOSITIONS
    assert lot[0].statut == STATUT_NON_VALIDEE
    assert lot[1].statut == STATUT_REFUSEE and "proposee deux fois" in lot[1].erreurs[0]


def test_prompt_mesures(dico):
    prompt = prompt_mesures(BESOIN, dico)
    assert "'Clients'[contrat] (categoriel) valeurs : \"Mensuel\", \"Un an\", \"Deux ans\"" in prompt
    assert "- [Taux de resiliation] (cle taux_resiliation) = DIVIDE(" in prompt
    assert prompt.rstrip().endswith(f'"""{BESOIN}"""')
    assert "LE RAPPORT MONTRE DEJA" not in prompt


# --------------------------------------------------------------------------- #
# Boucle de l'agent
# --------------------------------------------------------------------------- #
def test_proposition_valide_un_appel(llm_scripte, dico):
    appels = llm_scripte(_reponse(PART_MENSUELS))
    res = proposer_mesures(BESOIN, dico, settings=_settings())
    assert len(appels) == 1 and res.appels == 1 and res.max_appels == 3
    assert [m.statut for m in res.mesures] == [STATUT_NON_VALIDEE]
    assert res.validation_modele == "non demandee"
    assert res.evenements == [("proposer_mesures", "1 proposition(s) : part_contrats_mensuels ; "
                                                   "controles ok")]


def test_aucune_mesure_manquante(llm_scripte, dico):
    llm_scripte(_reponse())
    res = proposer_mesures("Taux de resiliation par contrat", dico, settings=_settings())
    assert res.mesures == [] and res.appels == 1
    assert res.evenements == [("proposer_mesures", "aucune mesure manquante")]


def test_erreurs_renvoyees_puis_corrigees(llm_scripte, dico):
    prompts: list[str] = []

    def corrige(messages, info):
        prompts.append(llm.prompt_utilisateur(messages))
        return _reponse(PART_MENSUELS)

    llm_scripte(_reponse(PART_FAUSSE), corrige)
    res = proposer_mesures(BESOIN, dico, settings=_settings())
    assert res.appels == 2
    assert [m.statut for m in res.mesures] == [STATUT_NON_VALIDEE]
    assert "ERREURS A CORRIGER" in prompts[0]
    assert 'valeur stockee : "Mensuel"' in prompts[0]
    assert "[Nombre de clients]" in prompts[0]
    assert [e for e, _ in res.evenements] == ["proposer_mesures", "corriger_mesures"]


def test_budget_borne_la_correction(llm_scripte, dico):
    appels = llm_scripte(*[_reponse(PART_FAUSSE)] * 3)
    res = proposer_mesures(BESOIN, dico, settings=_settings())
    assert len(appels) == 3 and res.appels == 3
    assert res.mesures[0].statut == STATUT_REFUSEE and res.mesures[0].erreurs
    assert res.evenements[-1] == ("arret", "budget de l'agent des mesures epuise")


def test_echec_llm_ne_leve_pas(llm_scripte, dico):
    llm_scripte(ModelHTTPError(status_code=503, model_name="m1"))
    res = proposer_mesures(BESOIN, dico, settings=_settings())
    assert res.mesures == [] and res.erreur_llm
    assert res.evenements[0][0] == "proposer_mesures" and "indisponible" in res.evenements[0][1]


class _Valideur:
    """Valideur simule : erreurs du modele par expression, appels enregistres."""

    description = "modele simule"

    def __init__(self, erreurs: dict[str, str] | None = None, indisponible: bool = False):
        self.erreurs = erreurs or {}
        self.indisponible = indisponible
        self.appels: list[list[str]] = []

    def __call__(self, propositions):
        self.appels.append([p.cle for p in propositions])
        if self.indisponible:
            raise ValidationIndisponible("aucun Power BI Desktop ouvert")
        return {p.cle: self.erreurs.get(p.expression_dax) for p in propositions}


def test_validation_sur_le_modele(llm_scripte, dico):
    llm_scripte(_reponse(PART_MENSUELS))
    valideur = _Valideur()
    res = proposer_mesures(BESOIN, dico, settings=_settings(), valideur=valideur)
    assert valideur.appels == [["part_contrats_mensuels"]]
    assert res.mesures[0].statut == STATUT_VALIDEE
    assert res.validation_modele == "ok (modele simule)"


def test_erreur_du_modele_renvoyee_au_llm(llm_scripte, dico):
    autre = {**PART_MENSUELS, "cle": "part_deux_ans", "nom": "Part des contrats deux ans",
             "expression_dax": PART_MENSUELS["expression_dax"].replace("Mensuel", "Deux ans")}
    casse = {**autre, "expression_dax": "DIVIDE(SUM('Clients'[charges_mensuelles]), "
                                        "[Nombre de clients], \"x\")"}
    prompts: list[str] = []

    def corrige(messages, info):
        prompts.append(llm.prompt_utilisateur(messages))
        return _reponse(PART_MENSUELS, autre)

    llm_scripte(_reponse(PART_MENSUELS, casse), corrige)
    valideur = _Valideur({casse["expression_dax"]: "DIVIDE attend 2 ou 3 arguments numeriques"})
    res = proposer_mesures(BESOIN, dico, settings=_settings(), valideur=valideur)
    assert "erreur du modele : DIVIDE attend" in prompts[0]
    # la mesure deja validee n'est pas revalidee
    assert valideur.appels == [["part_contrats_mensuels", "part_deux_ans"], ["part_deux_ans"]]
    assert [m.statut for m in res.mesures] == [STATUT_VALIDEE, STATUT_VALIDEE]


def test_modele_indisponible(llm_scripte, dico):
    llm_scripte(_reponse(PART_MENSUELS))
    valideur = _Valideur(indisponible=True)
    res = proposer_mesures(BESOIN, dico, settings=_settings(), valideur=valideur)
    assert res.appels == 1
    assert res.mesures[0].statut == STATUT_NON_VALIDEE
    assert res.validation_modele == "indisponible : aucun Power BI Desktop ouvert"


def test_refusees_non_envoyees_au_modele(llm_scripte, dico):
    llm_scripte(*[_reponse(PART_FAUSSE)] * 3)
    valideur = _Valideur()
    res = proposer_mesures(BESOIN, dico, settings=_settings(), valideur=valideur)
    assert valideur.appels == []
    assert res.validation_modele == "non faite (aucune mesure a valider)"


# --------------------------------------------------------------------------- #
# Orchestrateur, trace, fichier, CLI
# --------------------------------------------------------------------------- #
def test_orchestrateur_sans_mesures_inchange(llm_scripte, dico):
    llm_scripte(CONSTRUCTION, TERMINER)
    res = _orch(BESOIN, dico=dico, settings=_settings())
    assert res.mesures is None
    trace = "\n".join(rendre_trace_agent(res))
    assert "Mesures proposées" not in trace and "Agent des mesures" not in trace


def test_orchestrateur_avec_mesures(llm_scripte, dico):
    prompts: list[str] = []

    def mesures(messages, info):
        prompts.append(llm.prompt_utilisateur(messages))
        return _reponse(PART_MENSUELS)

    appels = llm_scripte(CONSTRUCTION, TERMINER, mesures)
    res = _orch(BESOIN, dico=dico, settings=_settings(max_appels=2), mesures=True)
    assert len(appels) == 3
    assert res.appels == 2 and res.max_appels == 2  # budget principal intact
    assert res.mesures is not None and res.mesures.appels == 1
    assert "LE RAPPORT MONTRE DEJA (mesures existantes) : Nombre de clients" in prompts[0]
    # le rapport reste construit avec les seules mesures du dictionnaire
    assert res.spec.kpis == ["nb_clients"]
    trace = "\n".join(rendre_trace_agent(res, fichier_mesures="x.mesures_proposees.md"))
    assert "mesures · proposer_mesures → 1 proposition(s) : part_contrats_mensuels" in trace
    assert "## Mesures proposées" in trace
    assert "- `Part des contrats mensuels` (part_contrats_mensuels) : non validée" in trace
    assert "`x.mesures_proposees.md`" in trace
    assert "- Agent des mesures : 1 / 3 appel(s), budget a part" in trace
    assert trace.index("## Mesures proposées") < trace.index("## Budget")


def test_fichier_propositions(dico, llm_scripte):
    llm_scripte(_reponse(PART_MENSUELS, {**PART_FAUSSE, "cle": "autre", "nom": "Autre"}),
                _reponse(PART_MENSUELS, {**PART_FAUSSE, "cle": "autre", "nom": "Autre"}),
                _reponse(PART_MENSUELS, {**PART_FAUSSE, "cle": "autre", "nom": "Autre"}))
    res = proposer_mesures(BESOIN, dico, settings=_settings())
    texte = rendre_fichier_propositions(res, besoin=BESOIN, dico=dico, titre="Contrats",
                                        date_jour="2026-12-27")
    assert texte.startswith("# Mesures proposées - Contrats\n")
    assert "AutoReport ne crée ni ne modifie aucune mesure" in texte
    assert "## Propositions\n\n### Part des contrats mensuels" in texte
    assert "```dax\nPart des contrats mensuels =\nDIVIDE(" in texte
    assert "- Colonnes utilisées : contrat" in texte
    assert "## Propositions refusées\n\n### Autre" in texte
    assert texte.index("## Propositions\n") < texte.index("## Propositions refusées")


def test_generation_ecrit_le_fichier(llm_scripte, reponse_analyste, dico, tmp_path, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "cle-de-test")
    monkeypatch.setenv("AUTOREPORT_MODELE", "groq:m1")
    monkeypatch.setenv("AUTOREPORT_MODELES_SECOURS", "groq:m1")
    analyse = reponse_analyste(mesures=["nb_clients"], axes=["mode_paiement"])
    llm_scripte(analyse, CONSTRUCTION, TERMINER, _reponse(PART_MENSUELS))
    res = generer_depuis_besoin(BESOIN, sortie=tmp_path, mode="agent", dico=dico, mesures=True,
                                revue_llm=False, nom_rapport="Contrats mensuels")
    assert res.mesures == tmp_path / "contrats_mensuels.mesures_proposees.md"
    assert "### Part des contrats mensuels" in res.mesures.read_text(encoding="utf-8")
    trace = res.trace.read_text(encoding="utf-8")
    assert "`contrats_mensuels.mesures_proposees.md`" in trace
    # le visuel n'utilise que la mesure du dictionnaire
    visuels = "".join(p.read_text(encoding="utf-8") for p in res.fichiers if p.name == "visual.json")
    assert "Part des contrats mensuels" not in visuels

    # nouvelle execution sans proposition : l'ancien fichier disparait
    llm_scripte(analyse, CONSTRUCTION, TERMINER, _reponse())
    res = generer_depuis_besoin(BESOIN, sortie=tmp_path, mode="agent", dico=dico, mesures=True,
                                revue_llm=False, nom_rapport="Contrats mensuels")
    assert res.mesures is None
    assert not (tmp_path / "contrats_mensuels.mesures_proposees.md").exists()


@pytest.mark.parametrize(("args", "message"), [
    (["x", "--sortie", "o", "--mode", "pipeline", "--mesures"], "--mesures demande le mode agent"),
    (["x", "--sortie", "o", "--corriger", "--mesures"], "--mesures demande le mode agent"),
    (["x", "--sortie", "o", "--mode", "agent", "--modele-desktop", "telco"],
     "--modele-desktop accompagne --mesures"),
    (["--modifier", "o/r.Report", "x", "--mesures"], "--mesures sans objet"),
])
def test_cli_options_incompatibles(args, message, capsys):
    with pytest.raises(SystemExit):
        cli.main(args)
    assert message in capsys.readouterr().err


def test_cli_valideur_desktop(dico):
    import argparse

    args = argparse.Namespace(modele_desktop="telco")
    valideur = cli._valideur_dax(args, dico)
    assert valideur.table == "Clients" and valideur.instance == "telco"
    assert "--readonly" in valideur.commande
    assert cli._valideur_dax(argparse.Namespace(modele_desktop=None), dico) is None
