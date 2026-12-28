"""Agent des mesures sur un modele a plusieurs tables (dictionnaire v3 : tables,
relations, chaque colonne avec sa table). Aucun reseau."""

from __future__ import annotations

import pytest

from agents.mesures import (
    CONSIGNES_MULTI_TABLES,
    MesureProposee,
    PropositionMesure,
    ResultatMesures,
    STATUT_NON_VALIDEE,
    contexte_dictionnaire,
    prompt_correction,
    prompt_mesures,
    rendre_fichier_propositions,
    structure_modele,
    table_modele,
    table_rangement,
    verifier_proposition,
)
from generator.mcp_powerbi import requete_validation
from nlu.config import FIXTURES_DIR
from nlu.dictionary import load_dictionary

DATA_PAR_APPEL = {
    "cle": "data_par_appel",
    "nom": "Data par appel",
    "expression_dax": "DIVIDE(SUM('usage'[data_used]), SUM('usage'[calls_made]))",
    "format": "#,0.0",
    "description": "Volume de data consomme par appel passe.",
    "notion": "consommation de data par appel",
    "table": "usage",
}


@pytest.fixture(scope="module")
def multi():
    return load_dictionary(FIXTURES_DIR / "dictionnaire_multi_tables.json")


def _p(**kw) -> PropositionMesure:
    return PropositionMesure(**{**DATA_PAR_APPEL, **kw})


# --------------------------------------------------------------------------- #
# Structure du modele
# --------------------------------------------------------------------------- #
def test_structure_une_table(dico):
    s = structure_modele(dico)
    assert not s.multi and s.principale == "Clients" and s.relations == ()
    assert "contrat" in s.tables["Clients"]
    assert table_modele(dico) == "Clients"


def test_structure_plusieurs_tables(multi):
    s = structure_modele(multi)
    assert s.multi and list(s.tables) == ["clients", "usage", "operateurs"]
    # table de la mesure de comptage COUNTROWS('clients')
    assert s.principale == "clients" == table_modele(multi)
    assert {"data_used", "calls_made", "customer_id"} <= s.tables["usage"]
    assert "data_used" not in s.tables["clients"]
    # meme nom de colonne dans deux tables (cles de jointure)
    assert "customer_id" in s.tables["clients"] and "telecom_partner" in s.tables["operateurs"]
    assert s.table_de("customer_id") == "clients"  # la principale d'abord
    assert s.table_de("operator_status") == "operateurs" and s.table_de("inconnue") is None
    assert s.relations == (
        "'usage'[customer_id] -> 'clients'[customer_id] (un-vers-un, bidirectionnelle)",
        "'clients'[telecom_partner] -> 'operateurs'[telecom_partner] (plusieurs-vers-un)",
    )


def test_table_rangement(dico, multi):
    s = structure_modele(multi)
    assert table_rangement(_p(), s) == "usage"
    assert table_rangement(_p(table=""), s) == "clients"
    assert table_rangement(_p(table="factures"), s) == "clients"
    # modele a une table : toujours la seule table
    assert table_rangement(_p(table="usage"), structure_modele(dico)) == "Clients"


# --------------------------------------------------------------------------- #
# Prompt
# --------------------------------------------------------------------------- #
def test_contexte_par_table(multi):
    texte = contexte_dictionnaire(multi)
    assert "TABLE 'clients' (table principale) :" in texte
    assert "TABLE 'usage' :" in texte
    assert "- 'usage'[data_used] (numerique_continu)" in texte
    assert "- 'operateurs'[operator_status] (categoriel) valeurs : \"Private\", \"Public\"" in texte
    assert "RELATIONS (table 'plusieurs' -> table 'un') :" in texte
    assert "- [Moyenne appels] (cle moyenne_appels, table 'clients') = AVERAGE('usage'[calls_made])" in texte
    # chaque colonne sous sa table : data_used n'est pas listee dans clients
    assert texte.index("'usage'[data_used]") > texte.index("TABLE 'usage' :")


def test_consigne_multi_tables_seulement_si_plusieurs_tables(dico, multi):
    assert CONSIGNES_MULTI_TABLES in prompt_mesures("Data par appel", multi)
    assert CONSIGNES_MULTI_TABLES not in prompt_mesures("Data par appel", dico)
    assert "TABLE : 'Clients'" in prompt_mesures("x", dico)  # format une table inchange


def test_correction_sans_table_vide(multi):
    vide = MesureProposee(_p(table=""), STATUT_NON_VALIDEE, ["erreur"])
    rangee = MesureProposee(_p(), STATUT_NON_VALIDEE, ["erreur"])
    assert '"table"' not in prompt_correction("P", [vide])
    assert '"table": "usage"' in prompt_correction("P", [rangee])


# --------------------------------------------------------------------------- #
# Controles deterministes
# --------------------------------------------------------------------------- #
def test_proposition_multi_tables_valide(multi):
    assert verifier_proposition(_p(), multi) == []
    # une colonne d'une table reliee, filtree dans CALCULATE
    part = _p(cle="part_operateurs_publics", nom="Part des operateurs publics", table="clients",
              expression_dax="DIVIDE(CALCULATE(COUNTROWS('clients'), "
                             "'operateurs'[operator_status] = \"Public\"), [Nombre de clients])")
    assert verifier_proposition(part, multi) == []


@pytest.mark.parametrize(("champs", "attendu"), [
    ({"expression_dax": "SUM('clients'[data_used])"},
     "colonne 'clients'[data_used] inconnue du dictionnaire ; elle est dans la table 'usage'"),
    ({"expression_dax": "SUM('factures'[montant])"},
     "table 'factures' inconnue ; tables du modele : 'clients', 'usage', 'operateurs'"),
    ({"expression_dax": "SUM([data_used])"}, "qualifier la colonne, 'usage'[data_used]"),
    ({"table": "factures"}, "table 'factures' inconnue ; tables du modele"),
    ({"expression_dax": "CALCULATE(COUNTROWS('clients'), 'operateurs'[operator_status] = \"Prive\")"},
     'valeur "Prive" inconnue pour operator_status (valeur stockee : "Private")'),
])
def test_erreurs_multi_tables(multi, champs, attendu):
    erreurs = verifier_proposition(_p(**champs), multi)
    assert any(attendu in e for e in erreurs), erreurs


def test_related_sans_iterateur_refuse(multi):
    # cas 07 enregistre : RELATED dans un filtre de CALCULATE, refuse par Power BI
    filtre = _p(table="clients", expression_dax=(
        "DIVIDE(CALCULATE(COUNTROWS('clients'), RELATED('operateurs'[operator_status]) = "
        "\"Public\"), [Nombre de clients])"))
    assert any("RELATED demande un contexte de ligne" in e
               for e in verifier_proposition(filtre, multi))
    # dans un iterateur, RELATED est permis
    iterateur = _p(table="clients", expression_dax=(
        "SUMX(FILTER('clients', RELATED('operateurs'[operator_status]) = \"Public\"), 1)"))
    assert not any("RELATED" in e for e in verifier_proposition(iterateur, multi))


def test_valeurs_controlees_dans_la_bonne_table(multi):
    # telecom_partner existe dans clients et operateurs : les deux ont des valeurs
    ok = _p(expression_dax="CALCULATE(SUM('usage'[data_used]), 'operateurs'[telecom_partner] = \"BSNL\")")
    assert verifier_proposition(ok, multi) == []


def test_une_table_refuse_une_autre_table_de_rangement(dico):
    p = PropositionMesure(
        cle="part_contrats_mensuels", nom="Part des contrats mensuels", format="0.0%",
        expression_dax="DIVIDE(CALCULATE(COUNTROWS('Clients'), 'Clients'[contrat] = \"Mensuel\"), "
                       "[Nombre de clients])",
        description="d", notion="n", table="usage")
    assert any("la seule table est 'Clients'" in e for e in verifier_proposition(p, dico))
    assert verifier_proposition(p.model_copy(update={"table": "Clients"}), dico) == []


# --------------------------------------------------------------------------- #
# Validation Desktop et fichier de propositions
# --------------------------------------------------------------------------- #
def test_requete_validation_dans_la_table_de_rangement():
    assert "MEASURE 'usage'[Data par appel] =" in requete_validation(_p(), "clients")
    assert "MEASURE 'clients'[Data par appel] =" in requete_validation(_p(table=""), "clients")


def test_fichier_indique_la_table(multi):
    res = ResultatMesures(mesures=[MesureProposee(_p(), STATUT_NON_VALIDEE)], appels=1,
                          max_appels=3, modeles=["groq:m1"])
    texte = rendre_fichier_propositions(res, besoin="Data par appel", dico=multi,
                                        titre="Data", date_jour="2026-12-28")
    assert "dans la table indiquée pour chaque mesure" in texte
    assert "- Table : `usage`" in texte
