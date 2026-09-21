"""Milestone 3 : agent Critique + boucle de correction Linguiste <-> Critique."""

from __future__ import annotations

from pathlib import Path

import pytest

from dictionary_builder import critic as critic_mod
from dictionary_builder import llm
from dictionary_builder.critic import boucle_correction, critiquer
from dictionary_builder.enrich import ReponseLinguiste, assembler_dictionnaire
from dictionary_builder.model_reader import (
    ColonneModele,
    InventaireModele,
    MesureModele,
    RelationModele,
    TableModele,
    inventaire_depuis_csv,
    lire_modele,
)
from dictionary_builder.profiler import ProfilColonne, ProfilTable, profiler_tables
from dictionary_builder.schema import DictionnaireDico

REPO = Path(__file__).resolve().parent.parent
CLIENTS = REPO / "data" / "telecom_clients.csv"
TELECO = REPO / "demo-autoReport" / "Teleco.SemanticModel"
TELCO_CSV = REPO / "data" / "telco_churn_fr.csv"

besoin_telecom = pytest.mark.skipif(not CLIENTS.exists(), reason="lancer scripts/split_telecom.py")
besoin_teleco = pytest.mark.skipif(
    not (TELECO.is_dir() and TELCO_CSV.exists()), reason="modele/CSV de demo absents"
)


def _dico_minimal(**overrides) -> dict:
    base = {
        "modele_semantique": {
            "tables": [{"nom": "clients", "role": "fait", "cle": "id"}],
            "relations": [],
        },
        "dimensions": [
            {
                "table": "clients", "champ": "genre", "libelle": "Genre",
                "description": "Genre du client.", "type": "categoriel",
                "valeurs": [{"source": "F", "libelle": "Femme"}],
            }
        ],
        "mesures": [],
    }
    base.update(overrides)
    return base


# --------------------------------------------------------------------------- #
# Controles individuels (dictionnaires synthetiques)
# --------------------------------------------------------------------------- #
def test_alias_ambigu_detecte():
    dico = DictionnaireDico.model_validate({
        "modele_semantique": {"tables": [
            {"nom": "clients"}, {"nom": "operateurs"},
        ], "relations": []},
        "dimensions": [
            {"table": "clients", "champ": "partner", "libelle": "P", "alias": ["partner", "op"]},
            {"table": "operateurs", "champ": "nom_op", "libelle": "N", "alias": ["nom_op", "op"]},
        ],
        "mesures": [],
    })
    res = critiquer(dico)
    assert any("ambigu" in p.message for p in res.erreurs)


def test_alias_identique_accepte_pour_un_meme_concept_sur_deux_tables():
    dico = DictionnaireDico.model_validate({
        "modele_semantique": {"tables": [
            {"nom": "clients"}, {"nom": "usage"},
        ], "relations": []},
        "dimensions": [
            {"table": "clients", "champ": "customer_id", "libelle": "Client", "alias": ["customer_id"]},
            {"table": "usage", "champ": "customer_id", "libelle": "Client", "alias": ["customer_id"]},
        ],
        "mesures": [],
    })
    res = critiquer(dico)
    assert not any("alias" in p.chemin and "ambigu" in p.message for p in res.erreurs)


def test_completude_marque_corrigible():
    dico = DictionnaireDico.model_validate(_dico_minimal(dimensions=[
        {"table": "clients", "champ": "ville", "libelle": "", "description": "", "type": "categoriel"},
    ]))
    res = critiquer(dico)
    assert res.avertissements and res.avertissements[0].corrigible
    assert res.corrigibles_par_table() == {"clients": {"ville"}}


def test_categoriel_sans_valeurs_avertit():
    dico = DictionnaireDico.model_validate(_dico_minimal(dimensions=[
        {"table": "clients", "champ": "ville", "libelle": "Ville", "description": "d", "type": "categoriel"},
    ]))
    res = critiquer(dico)
    assert any("sans aucune valeur" in p.message for p in res.avertissements)


def test_derive_sans_dax_est_une_erreur():
    dico = DictionnaireDico.model_validate(_dico_minimal(dimensions=[
        {"table": "clients", "champ": "tranche", "libelle": "T", "description": "d",
         "type": "categoriel", "derive": True, "valeurs": [{"source": "A", "libelle": "A"}]},
    ]))
    res = critiquer(dico)
    assert any("sans definition_dax" in p.message for p in res.erreurs)


def test_dax_reference_inconnue_est_une_erreur():
    dico = DictionnaireDico.model_validate(_dico_minimal(mesures=[
        {"table": "clients", "cle": "m1", "nom": "M1", "definition_dax": "SUM('clients'[colonne_fantome])"},
    ]))
    res = critiquer(dico)
    assert any("colonne_fantome" in p.message for p in res.erreurs)


def test_dax_valide_ne_leve_rien():
    dico = DictionnaireDico.model_validate(_dico_minimal(mesures=[
        {"table": "clients", "cle": "m1", "nom": "M1",
         "definition_dax": "CALCULATE(COUNTROWS('clients'), 'clients'[genre] = \"F\")"},
    ]))
    res = critiquer(dico)
    assert not any("references DAX" in p.message for p in res.erreurs)


def test_table_sans_cle_avertit():
    dico = DictionnaireDico.model_validate({
        "modele_semantique": {"tables": [{"nom": "clients"}], "relations": []},
        "dimensions": [{"table": "clients", "champ": "genre", "libelle": "G", "description": "d",
                        "type": "categoriel", "valeurs": [{"source": "F", "libelle": "F"}]}],
        "mesures": [],
    })
    res = critiquer(dico)
    assert any("aucune cle identifiee" in p.message for p in res.avertissements)


def test_relation_colonne_absente_est_une_erreur():
    dico = DictionnaireDico.model_validate({
        "modele_semantique": {
            "tables": [{"nom": "clients", "cle": "id"}, {"nom": "operateurs", "cle": "nom_op"}],
            "relations": [{"de": "clients", "colonne_de": "partner_manquant",
                           "vers": "operateurs", "colonne_vers": "nom_op"}],
        },
        "dimensions": [], "mesures": [],
    })
    res = critiquer(dico)
    assert any("colonne_de" in p.message for p in res.erreurs)


def test_relation_cote_un_non_unique_avertit():
    dico = DictionnaireDico.model_validate({
        "modele_semantique": {
            "tables": [{"nom": "clients", "cle": "id"}, {"nom": "operateurs", "cle": "nom_op"}],
            "relations": [{"de": "clients", "colonne_de": "partner",
                           "vers": "operateurs", "colonne_vers": "nom_op"}],
        },
        "dimensions": [
            {"table": "clients", "champ": "partner", "libelle": "P", "description": "d",
             "type": "categoriel", "valeurs": [{"source": "A", "libelle": "A"}]},
        ],
        "mesures": [],
    })
    profil_operateurs = ProfilTable(
        nom="operateurs", chemin=Path("x.csv"), n_lignes=4,
        colonnes={"nom_op": ProfilColonne("operateurs", "nom_op", 4, 0, 3, "categoriel")},
    )
    res = critiquer(dico, {"operateurs": profil_operateurs})
    assert any("n'est pas unique" in p.message for p in res.avertissements)


def test_type_incoherent_avec_profil_avertit():
    dico = DictionnaireDico.model_validate(_dico_minimal(dimensions=[
        {"table": "clients", "champ": "age", "libelle": "Age", "description": "d", "type": "categoriel"},
    ]))
    profil = ProfilTable(
        nom="clients", chemin=Path("x.csv"), n_lignes=10,
        colonnes={"age": ProfilColonne("clients", "age", 10, 0, 8, "numerique_continu")},
    )
    res = critiquer(dico, {"clients": profil})
    assert any("incoherent avec le profil" in p.message for p in res.avertissements)


# --------------------------------------------------------------------------- #
# Sur le vrai modele Teleco / le dataset telecom : pas d'erreur structurelle
# --------------------------------------------------------------------------- #
@besoin_teleco
def test_critique_teleco_sans_erreur():
    inv = lire_modele(TELECO)
    profils = profiler_tables({"Clients": TELCO_CSV})
    dico = assembler_dictionnaire(inv, profils, nom_modele="Teleco", langue_donnees="fr")
    res = critiquer(dico, profils)
    assert not any(probleme.chemin.startswith("relations[") for probleme in res.problemes)


# --------------------------------------------------------------------------- #
# Boucle de correction
# --------------------------------------------------------------------------- #
@besoin_telecom
def test_boucle_correction_s_arrete_quand_le_dictionnaire_est_complet():
    mapping = {"clients": CLIENTS}
    inv = inventaire_depuis_csv(mapping)
    profils = profiler_tables(mapping)
    res = boucle_correction(inv, profils, langue_donnees="en", max_tours=3)
    assert res.tours >= 1


class _Rep:
    def __init__(self, parsed=None, text=None):
        self.parsed = parsed
        self.text = text


def _settings_llm():
    from nlu.config import Settings

    return Settings(
        gemini_api_key="cle-test", gemini_model="m1", temperature=0.0,
        modeles_secours=(), thinking_budget=0, tentatives=1,
    )


def test_boucle_llm_comble_apres_retour_du_critique(monkeypatch):
    t = TableModele("clients", colonnes=[ColonneModele("clients", "ville")], mesures=[])
    inv = InventaireModele(tables=[t], relations=[])

    incomplet = ReponseLinguiste.model_validate({
        "champs": [{"nom": "ville", "libelle": "Ville", "description": "",
                    "alias": ["ville"], "synonymes": [], "valeurs": []}],
        "mesures": [],
    })
    complet = ReponseLinguiste.model_validate({
        "champs": [{"nom": "ville", "libelle": "Ville", "description": "Ville de residence.",
                    "alias": ["ville"], "synonymes": ["localite"], "valeurs": []}],
        "mesures": [],
    })

    def faux(client, types, modele, prompt, temperature, schema, thinking):
        if "RETOUR DE L'AGENT CRITIQUE" in prompt:
            return _Rep(parsed=complet)
        return _Rep(parsed=incomplet)

    monkeypatch.setattr(llm, "_appeler_gemini", faux)
    res = boucle_correction(inv, {}, settings=_settings_llm(), max_tours=3)

    assert res.tours == 2
    dim = next(d for d in res.dico.dimensions if d.champ == "ville")
    assert dim.description == "Ville de residence."
    assert not res.corrigibles_par_table()
