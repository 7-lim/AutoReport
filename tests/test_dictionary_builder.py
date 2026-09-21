"""Milestone 1 du constructeur de dictionnaire : agents deterministes.

Profileur (CSV -> stats) et lecteur de modele (TMDL -> inventaire). Les tests qui
dependent de fichiers generes (data/telecom_*.csv, demo-autoReport/) sont ignores
si ces fichiers sont absents.
"""

from __future__ import annotations

import csv
from pathlib import Path

import pytest

from dictionary_builder.model_reader import (
    inventaire_depuis_csv,
    lire_modele,
    _parser_relations,
    _parser_table,
)
from dictionary_builder.profiler import profiler_table
from dictionary_builder.schema import DictionnaireDico, depuis_v2

REPO = Path(__file__).resolve().parent.parent
CLIENTS = REPO / "data" / "telecom_clients.csv"
OPERATEURS = REPO / "data" / "telecom_operateurs.csv"
USAGE = REPO / "data" / "telecom_usage.csv"
TELECO = REPO / "demo-autoReport" / "Teleco.SemanticModel"
TELECOM_CHURN = REPO / "demo-autoReport2" / "TelecomChurn.SemanticModel"
DICO_V2 = REPO / "data_dictionary" / "telco_dictionary.json"

besoin_telecom = pytest.mark.skipif(
    not CLIENTS.exists(), reason="lancer scripts/split_telecom.py"
)
besoin_teleco = pytest.mark.skipif(
    not TELECO.is_dir(), reason="modele de demo absent (docs/powerbi_setup.md)"
)


# --------------------------------------------------------------------------- #
# Profileur
# --------------------------------------------------------------------------- #
@besoin_telecom
def test_profileur_clients_natures():
    p = profiler_table("clients", CLIENTS)
    assert p.n_lignes > 200_000
    c = p.colonnes
    assert c["customer_id"].nature == "identifiant"
    assert c["gender"].nature == "booleen"
    assert set(c["gender"].valeurs_distinctes) == {"F", "M"}
    assert c["telecom_partner"].nature == "categoriel"
    assert c["telecom_partner"].n_distinct == 4
    assert c["churn"].nature == "booleen"
    assert c["age"].nature in {"numerique_continu", "numerique_discret"}
    assert c["num_dependents"].nature == "numerique_discret"
    assert c["date_of_registration"].nature == "date"


@besoin_telecom
def test_profileur_detecte_valeurs_negatives():
    p = profiler_table("usage", USAGE)
    anomalies = " ".join(p.colonnes["data_used"].anomalies)
    assert "negative" in anomalies
    # min reellement negatif dans l'echantillon
    assert p.colonnes["data_used"].minimum is not None
    assert p.colonnes["data_used"].minimum < 0


@besoin_telecom
def test_profileur_operateurs_enumere():
    p = profiler_table("operateurs", OPERATEURS)
    assert p.n_lignes == 4
    assert p.colonnes["operator_status"].valeurs_distinctes == ["Private", "Public"]


def test_profileur_sentinelles(tmp_path: Path):
    csv_path = tmp_path / "t.csv"
    with csv_path.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["service", "montant"])
        for val in ["Oui", "Non", "Pas d'acces internet", "Oui", "N/A"]:
            w.writerow([val, "10"])
    p = profiler_table("t", csv_path)
    anomalies = " ".join(p.colonnes["service"].anomalies).lower()
    assert "sentinelle" in anomalies


# --------------------------------------------------------------------------- #
# Lecteur de modele - TMDL synthetique
# --------------------------------------------------------------------------- #
TMDL_TABLE = "\n".join(
    [
        "table Ventes",
        "\tlineageTag: abc",
        "",
        "\tmeasure 'Chiffre affaires' = SUM('Ventes'[montant])",
        "\t\tformatString: #,0",
        "\t\tlineageTag: def",
        "",
        "\tmeasure 'Panier moyen' = DIVIDE([Chiffre affaires], [Nb commandes])",
        "",
        "\tcolumn montant",
        "\t\tdataType: double",
        "\t\tsummarizeBy: sum",
        "\t\tsourceColumn: montant",
        "",
        "\tcolumn annee = YEAR('Ventes'[date])",
        "\t\tdataType: int64",
        "",
        "\tpartition Ventes = m",
        "\t\tmode: import",
        "\t\tsource = let Source = 1 in Source",
    ]
)

TMDL_REL = "\n".join(
    [
        "relationship 11111111-1111",
        "\tfromColumn: Ventes.client_id",
        "\ttoColumn: Clients.client_id",
        "",
        "relationship 22222222-2222",
        "\tfromColumn: Ventes.date",
        "\ttoColumn: Calendrier.date",
        "\tisActive: false",
        "\tcrossFilteringBehavior: bothDirections",
    ]
)


def test_parser_table_synthetique():
    tm = _parser_table(TMDL_TABLE)
    assert tm.nom == "Ventes"
    assert {m.nom for m in tm.mesures} == {"Chiffre affaires", "Panier moyen"}
    ca = next(m for m in tm.mesures if m.nom == "Chiffre affaires")
    assert ca.expression == "SUM('Ventes'[montant])"
    assert ca.format == "#,0"
    montant = tm.col("montant")
    assert montant.type_donnee == "double" and not montant.calculee
    annee = tm.col("annee")
    assert annee.calculee and annee.expression == "YEAR('Ventes'[date])"


def test_parser_relations_synthetique():
    rels = _parser_relations(TMDL_REL)
    assert len(rels) == 2
    r0 = rels[0]
    assert (r0.table_de, r0.colonne_de) == ("Ventes", "client_id")
    assert (r0.table_vers, r0.colonne_vers) == ("Clients", "client_id")
    assert r0.cardinalite == "plusieurs-vers-un" and r0.active
    r1 = rels[1]
    assert not r1.active and r1.direction == "bidirectionnelle"


def test_parser_measure_bloc_multiligne():
    texte = "\n".join(
        [
            "table T",
            "\tcolumn n = ```",
            "\t\t\tVAR a = 1",
            "\t\t\tRETURN a",
            "\t\t\t```",
            "\t\tformatString: 0",
        ]
    )
    tm = _parser_table(texte)
    col = tm.col("n")
    assert col.calculee
    assert "VAR a = 1" in col.expression and "RETURN a" in col.expression


# --------------------------------------------------------------------------- #
# Lecteur de modele - vrai modele Teleco
# --------------------------------------------------------------------------- #
@besoin_teleco
def test_lire_modele_teleco():
    inv = lire_modele(TELECO)
    assert inv.source == "tmdl"
    assert inv.noms_tables() == ["Clients"]
    clients = inv.table("Clients")
    noms_mesures = {m.nom for m in clients.mesures}
    assert "Taux de resiliation" in noms_mesures
    assert "Revenu mensuel moyen" in noms_mesures
    assert len(noms_mesures) == 9
    derivees = {c.nom for c in clients.colonnes if c.calculee}
    assert derivees == {"tranche_anciennete", "nombre_services"}
    assert inv.relations == []


@pytest.mark.skipif(not TELECOM_CHURN.is_dir(), reason="modele TelecomChurn absent")
def test_lire_modele_ignore_tables_systeme_power_bi():
    inv = lire_modele(TELECOM_CHURN)
    assert set(inv.noms_tables()) == {"clients", "operateurs", "usage"}
    assert {
        (r.table_de, r.colonne_de, r.table_vers, r.colonne_vers)
        for r in inv.relations
    } == {
        ("usage", "customer_id", "clients", "customer_id"),
        ("clients", "telecom_partner", "operateurs", "telecom_partner"),
    }


# --------------------------------------------------------------------------- #
# Inventaire depuis CSV (cas "from scratch")
# --------------------------------------------------------------------------- #
@besoin_telecom
def test_inventaire_depuis_csv():
    inv = inventaire_depuis_csv({"clients": CLIENTS, "operateurs": OPERATEURS})
    assert inv.source == "csv"
    assert set(inv.noms_tables()) == {"clients", "operateurs"}
    assert inv.table("operateurs").col("operator_status") is not None
    assert inv.table("clients").mesures == []


# --------------------------------------------------------------------------- #
# Schema v3 + retro-compat v2
# --------------------------------------------------------------------------- #
def test_schema_v3_minimal():
    d = DictionnaireDico.model_validate(
        {
            "langue_donnees": "en",
            "modele_semantique": {
                "nom": "demo",
                "tables": [{"nom": "clients", "role": "fait", "cle": "id"}],
                "relations": [],
            },
            "dimensions": [{"table": "clients", "champ": "genre", "libelle": "Genre"}],
            "mesures": [],
        }
    )
    assert d.version == "3.0.0"
    assert d.dimensions_de("clients")[0].champ == "genre"


@pytest.mark.skipif(not DICO_V2.exists(), reason="dictionnaire v2 absent")
def test_depuis_v2_se_valide_en_v3():
    import json

    brut = json.loads(DICO_V2.read_text(encoding="utf-8"))
    d = DictionnaireDico.model_validate(depuis_v2(brut))
    assert d.noms_tables() == {"Clients"}
    assert all(dim.table == "Clients" for dim in d.dimensions)
    assert any(m.cle == "taux_resiliation" for m in d.mesures)
