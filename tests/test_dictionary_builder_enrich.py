"""Milestone 2 : agent Linguiste + assemblage du dictionnaire v3.

Le chemin LLM est teste en remplacant `dictionary_builder.llm._appeler_gemini`.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from dictionary_builder import enrich, llm
from dictionary_builder.critic import critiquer
from dictionary_builder.enrich import (
    ReponseLinguiste,
    _colonnes_sources_dax,
    _snake,
    _type_mesure,
    assembler_dictionnaire,
    enrichir_table,
)
from dictionary_builder.model_reader import (
    ColonneModele,
    InventaireModele,
    MesureModele,
    RelationModele,
    TableModele,
    inventaire_depuis_csv,
    lire_modele,
)
from dictionary_builder.profiler import profiler_tables
from dictionary_builder.schema import DictionnaireDico

REPO = Path(__file__).resolve().parent.parent
CLIENTS = REPO / "data" / "telecom_clients.csv"
OPERATEURS = REPO / "data" / "telecom_operateurs.csv"
USAGE = REPO / "data" / "telecom_usage.csv"
TELECO = REPO / "demo-autoReport" / "Teleco.SemanticModel"
TELCO_CSV = REPO / "data" / "telco_churn_fr.csv"

besoin_telecom = pytest.mark.skipif(not CLIENTS.exists(), reason="lancer scripts/split_telecom.py")
besoin_teleco = pytest.mark.skipif(
    not (TELECO.is_dir() and TELCO_CSV.exists()), reason="modele/CSV de demo absents"
)


# --------------------------------------------------------------------------- #
# Petits outils
# --------------------------------------------------------------------------- #
def test_snake():
    assert _snake("Taux de resiliation") == "taux_de_resiliation"
    assert _snake("MonthlyCharges") == "monthly_charges"
    assert _snake("charges_mensuelles") == "charges_mensuelles"


def test_type_mesure():
    assert _type_mesure("0.0%") == "pourcentage"
    assert _type_mesure("#,0.00 EUR") == "monetaire"
    assert _type_mesure("#,0") == "entier"
    assert _type_mesure("") == "decimal"


def test_colonnes_sources_dax():
    connues = {"resiliation", "charges_mensuelles", "autre"}
    expr = "DIVIDE(CALCULATE(COUNTROWS('Clients'), 'Clients'[resiliation] = \"Oui\"), COUNTROWS('Clients'))"
    assert _colonnes_sources_dax(expr, connues) == ["resiliation"]


# --------------------------------------------------------------------------- #
# Enrichissement et fallback deterministe
# --------------------------------------------------------------------------- #
@besoin_telecom
def test_enrichit_operateurs():
    inv = inventaire_depuis_csv({"operateurs": OPERATEURS})
    profils = profiler_tables({"operateurs": OPERATEURS})
    rep = enrichir_table(inv.table("operateurs"), profils["operateurs"])
    champ = {c.nom: c for c in rep.champs}
    assert champ["telecom_partner"].libelle  # non vide
    assert "telecom_partner" in champ["telecom_partner"].alias
    trad = {v.source: v.libelle for v in champ["operator_status"].valeurs}
    assert set(trad) == {"Private", "Public"}
    assert all(trad.values())


@besoin_telecom
def test_assemblage_telecom_from_scratch_se_valide():
    mapping = {"clients": CLIENTS, "operateurs": OPERATEURS, "usage": USAGE}
    inv = inventaire_depuis_csv(mapping)
    profils = profiler_tables(mapping)
    dico = assembler_dictionnaire(
        inv, profils, nom_modele="TelecomChurn", langue_donnees="en"
    )
    assert isinstance(dico, DictionnaireDico)
    assert dico.version == "3.0.0"
    assert dico.noms_tables() == {"clients", "operateurs", "usage"}
    assert dico.mesures == []  # aucune mesure dans un modele "from scratch"
    # customer_id detecte comme identifiant -> note qualite
    assert any("identifiant technique" in n for n in dico.modele_semantique.notes_qualite)
    # anomalie "valeurs negatives" de data_used remontee
    assert any("negative" in n for n in dico.modele_semantique.notes_qualite)


@besoin_teleco
def test_assemblage_teleco_avec_mesures_et_colonnes_derivees():
    inv = lire_modele(TELECO)
    profils = profiler_tables({"Clients": TELCO_CSV})
    dico = assembler_dictionnaire(
        inv, profils, nom_modele="Teleco", langue_donnees="fr"
    )
    DictionnaireDico.model_validate(dico.model_dump())

    cles = {m.cle for m in dico.mesures}
    assert len(dico.mesures) == 9 and len(cles) == 9  # cles uniques
    # mesure referencant une colonne : source extraite du DAX
    arpu = next(m for m in dico.mesures if m.nom == "Revenu mensuel moyen")
    assert arpu.colonnes_sources == ["charges_mensuelles"]
    # mesure ne referencant que d'autres mesures : DAX present, pas de colonne
    tr = next(m for m in dico.mesures if m.nom == "Taux de resiliation")
    assert tr.definition_dax and tr.colonnes_sources == []

    derivees = {d.champ for d in dico.dimensions if d.derive}
    assert derivees == {"tranche_anciennete", "nombre_services"}
    nb_serv = next(d for d in dico.dimensions if d.champ == "nombre_services")
    assert nb_serv.definition_dax and len(nb_serv.colonnes_sources) >= 5


# --------------------------------------------------------------------------- #
# Role des tables (fait vs dimension) a partir des relations
# --------------------------------------------------------------------------- #
def test_role_dimension_depuis_relation():
    inv = InventaireModele(
        tables=[
            TableModele(
                "clients",
                colonnes=[ColonneModele("clients", "telecom_partner"), ColonneModele("clients", "id")],
                mesures=[MesureModele("clients", "Nb clients", "COUNTROWS('clients')")],
            ),
            TableModele("operateurs", colonnes=[ColonneModele("operateurs", "telecom_partner")]),
        ],
        relations=[
            RelationModele("clients", "telecom_partner", "operateurs", "telecom_partner")
        ],
    )
    dico = assembler_dictionnaire(inv, {})
    roles = {t.nom: t.role for t in dico.modele_semantique.tables}
    assert roles == {"clients": "fait", "operateurs": "dimension"}
    assert len(dico.modele_semantique.relations) == 1


@besoin_telecom
def test_assemblage_multi_tables_telecom_avec_relations():
    mapping = {"clients": CLIENTS, "operateurs": OPERATEURS, "usage": USAGE}
    inv = inventaire_depuis_csv(mapping)
    inv.relations = [
        RelationModele("clients", "telecom_partner", "operateurs", "telecom_partner"),
        RelationModele("usage", "customer_id", "clients", "customer_id", "un-vers-un"),
    ]
    profils = profiler_tables(mapping)

    dico = assembler_dictionnaire(
        inv, profils, nom_modele="TelecomChurn", langue_donnees="en"
    )

    assert dico.noms_tables() == {"clients", "operateurs", "usage"}
    assert len(dico.modele_semantique.relations) == 2
    assert {relation.vers for relation in dico.modele_semantique.relations} == {"clients", "operateurs"}
    assert all(dico.dimensions_de(table) for table in dico.noms_tables())
    erreurs = critiquer(dico, profils).erreurs
    assert not any(probleme.chemin.startswith("relations[") for probleme in erreurs)


# --------------------------------------------------------------------------- #
# Chemin LLM (Gemini remplace)
# --------------------------------------------------------------------------- #
class _Rep:
    def __init__(self, parsed=None, text=None):
        self.parsed = parsed
        self.text = text


def _settings_llm(monkeypatch):
    from nlu.config import Settings

    return Settings(
        gemini_api_key="cle-test",
        gemini_model="m1",
        temperature=0.0,
        modeles_secours=(),
        thinking_budget=0,
        tentatives=1,
    )


def test_enrichir_table_llm_fusionne_et_complete(monkeypatch):
    t = TableModele(
        "clients",
        colonnes=[
            ColonneModele("clients", "gender"),
            ColonneModele("clients", "age"),  # volontairement omis par le "LLM"
        ],
        mesures=[],
    )
    reponse_llm = ReponseLinguiste.model_validate(
        {
            "champs": [
                {
                    "nom": "gender",
                    "libelle": "Genre",
                    "description": "Genre du client.",
                    "alias": ["sexe", "gender"],
                    "synonymes": ["sexe"],
                    "valeurs": [],
                }
            ],
            "mesures": [],
        }
    )

    def faux(client, types, modele, prompt, temperature, schema, thinking):
        return _Rep(parsed=reponse_llm)

    monkeypatch.setattr(llm, "_appeler_gemini", faux)
    rep = enrichir_table(t, None, settings=_settings_llm(monkeypatch))

    champ = {c.nom: c for c in rep.champs}
    assert champ["gender"].libelle == "Genre"
    # colonne omise par le LLM -> completee par le stub
    assert "age" in champ and champ["age"].libelle == "Age"


def test_enrichir_table_retombe_sur_stub_si_llm_echoue(monkeypatch):
    t = TableModele("t", colonnes=[ColonneModele("t", "col_a")], mesures=[])

    def faux(client, types, modele, prompt, temperature, schema, thinking):
        raise RuntimeError("503 UNAVAILABLE: high demand")

    monkeypatch.setattr(llm, "_appeler_gemini", faux)
    monkeypatch.setattr(llm, "_DELAI_REESSAI", 0.0)
    trace: dict = {}
    rep = enrichir_table(
        t, None, settings=_settings_llm(monkeypatch), trace=trace
    )
    assert rep.champs[0].libelle == "Col a"
    assert "stub" in trace["tables"]["t"]["mode"]
