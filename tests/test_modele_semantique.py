"""Modele Power BI lu directement (nlu/modele_semantique.py), sans dictionnaire JSON."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from dictionary_builder.model_reader import lire_modele
from nlu.config import FIXTURES_DIR
from nlu.modele_semantique import charger_modele, cle_de, libelle_de
from nlu.schema import RapportSpec
from nlu.validation import valider_spec

MODELE = FIXTURES_DIR / "modele_tmdl" / "TelecomChurn.SemanticModel"


# --------------------------------------------------------------------------- #
# Modele TelecomChurn (structure seule)
# --------------------------------------------------------------------------- #
def test_tables_relations_et_tables_de_dates_ignorees():
    m = charger_modele(MODELE)
    assert m.nom == "TelecomChurn"
    tables = [t["nom"] for t in m.dico.modele_semantique["tables"]]
    assert tables == ["clients", "operateurs", "usage"]  # LocalDateTable ignoree
    relations = {(r["de"], r["vers"], r["cardinalite"]) for r in m.dico.modele_semantique["relations"]}
    assert relations == {("usage", "clients", "un-vers-un"), ("clients", "operateurs", "plusieurs-vers-un")}


def test_colonnes_types_et_table_du_cote_un():
    dico = charger_modele(MODELE).dico
    types = {d.champ: (d.table, d.type) for d in dico.dimensions}
    assert types["telecom_partner"] == ("operateurs", "categoriel")  # cote 'un'
    assert types["customer_id"] == ("clients", "identifiant")
    assert types["date_of_registration"][1] == "date"
    assert types["churn"][1] == "booleen"
    assert types["pincode"][1] == "identifiant"
    assert types["estimated_salary"][1] == "numerique_continu"
    assert types["num_dependents"][1] == "numerique_discret"
    assert len(types) == 15


def test_mesures_nom_reel_dax_et_alias():
    dico = charger_modele(MODELE).dico
    taux = dico.get_mesure("taux_de_resiliation")
    assert taux.nom == "Taux de resiliation" and taux.table == "clients"
    assert taux.alias == ("Taux de resiliation",) and taux.type == "pourcentage"
    assert "DIVIDE" in taux.definition_dax and "DIVIDE" in taux.description
    assert dico.resolve("Taux de résiliation") == "taux_de_resiliation"
    assert len(dico.mesures) == 8


def test_champs_du_binding_identiques_au_modele_reel():
    attendus = (FIXTURES_DIR / "telecomchurn" / "champs_modele.txt").read_text(encoding="utf-8").split()
    champs = charger_modele(MODELE).champs
    assert set(champs) == {l for l in (FIXTURES_DIR / "telecomchurn" / "champs_modele.txt")
                           .read_text(encoding="utf-8").splitlines() if l.strip()}
    assert len(champs) == 23 and attendus


@pytest.mark.parametrize("chemin", sorted((FIXTURES_DIR / "telecomchurn").glob("[0-9]*.json")),
                         ids=lambda p: p.stem)
def test_specs_attendues_valides_depuis_le_modele(chemin):
    """La comparaison est equitable : les cles attendues existent dans le modele."""
    spec = RapportSpec.model_validate(json.loads(chemin.read_text(encoding="utf-8"))["spec_attendu"])
    res = valider_spec(spec, charger_modele(MODELE).dico)
    assert res.ok, res.erreurs


def test_rapport_genere_pointe_les_vraies_tables(tmp_path):
    from generator import generer_rapport

    m = charger_modele(MODELE)
    spec = RapportSpec.model_validate(json.loads(
        (FIXTURES_DIR / "telecomchurn" / "05_churn_operateur_public_prive.json")
        .read_text(encoding="utf-8"))["spec_attendu"])
    res = generer_rapport(spec, dico=m.dico, sortie=tmp_path, nom_rapport="t", modele_nom=m.nom,
                          champs_modele=m.champs)
    assert res.binding is None or res.binding.ok
    visuel = next(res.dossier.glob("definition/pages/*/visuals/*/visual.json")).read_text(encoding="utf-8")
    assert '"Entity": "operateurs"' in visuel and '"Property": "operator_status"' in visuel
    assert '"Entity": "clients"' in visuel and '"Property": "Taux de resiliation"' in visuel


# --------------------------------------------------------------------------- #
# Ce que l'equipe ecrit dans le modele : descriptions, masques, synonymes
# --------------------------------------------------------------------------- #
CULTURE = """cultureInfo fr-FR

\tlinguisticMetadata =
\t\t\t{
\t\t\t  "Version": "1.0.0",
\t\t\t  "Language": "fr-FR",
\t\t\t  "Entities": {
\t\t\t    "ventes.region": {
\t\t\t      "Definition": {"Binding": {"ConceptualEntity": "ventes", "ConceptualProperty": "region"}},
\t\t\t      "Terms": [{"region": {"State": "Generated"}}, {"zone": {}},
\t\t\t                {"secteur {nord}": {"State": "Suggested", "Weight": 0.6}}]
\t\t\t    },
\t\t\t    "ventes.Chiffre d'affaires": {
\t\t\t      "Definition": {"Binding": {"ConceptualEntity": "ventes", "ConceptualProperty": "Chiffre d'affaires"}},
\t\t\t      "Terms": [{"CA": {"State": "Authored"}}, {"revenus": {}}]
\t\t\t    }
\t\t\t  }
\t\t\t}
\t\tcontentType: json
"""

TABLE = """/// Une ligne par vente.
table ventes

\t/// Montant hors taxes des ventes.
\tmeasure 'Chiffre d''affaires' = SUM(ventes[montant])
\t\tformatString: #,0.00 €

\tmeasure 'Brouillon' = 1
\t\tisHidden

\t/// Region commerciale du magasin.
\tcolumn region
\t\tdataType: string
\t\tsummarizeBy: none
\t\tsourceColumn: region

\tcolumn montant
\t\tdataType: double
\t\tisHidden
\t\tsourceColumn: montant

\tcolumn date_vente
\t\tdataType: dateTime
\t\tsourceColumn: date_vente

\tpartition ventes = m
\t\tmode: import
\t\tsource = let Source = Csv.Document(File.Contents("C:\\\\x.csv")) in Source
"""


def _modele(tmp_path: Path) -> Path:
    racine = tmp_path / "Ventes.SemanticModel" / "definition"
    (racine / "tables").mkdir(parents=True)
    (racine / "cultures").mkdir()
    (racine / "tables" / "ventes.tmdl").write_text(TABLE, encoding="utf-8")
    (racine / "cultures" / "fr-FR.tmdl").write_text(CULTURE, encoding="utf-8")
    (racine / "model.tmdl").write_text("model Model\n\tculture: fr-FR\n", encoding="utf-8")
    return racine.parent


def test_lecteur_descriptions_masques_et_synonymes(tmp_path):
    inv = lire_modele(_modele(tmp_path))
    (t,) = inv.tables
    assert t.description == "Une ligne par vente."
    ca, brouillon = t.mesures
    assert ca.description == "Montant hors taxes des ventes." and not ca.masquee
    assert brouillon.masquee
    region = t.col("region")
    assert region.description == "Region commerciale du magasin."
    assert t.col("montant").masquee and t.col("date_vente").description is None
    assert inv.synonymes[("ventes", "region")] == ["region", "zone"]  # Suggested ignore
    assert inv.synonymes[("ventes", "Chiffre d'affaires")] == ["CA", "revenus"]
    assert inv.nom == "Ventes"


def test_dictionnaire_reprend_le_travail_de_l_equipe(tmp_path):
    m = charger_modele(_modele(tmp_path))
    dico = m.dico
    assert [d.champ for d in dico.dimensions] == ["region", "date_vente"]  # montant masque
    region = dico.get_dimension("region")
    assert region.description == "Region commerciale du magasin."
    assert region.synonymes == ("zone",)
    assert [x.cle for x in dico.mesures] == ["chiffre_d_affaires"]  # Brouillon masquee
    ca = dico.get_mesure("chiffre_d_affaires")
    assert ca.description == "Montant hors taxes des ventes." and ca.type == "monetaire"
    assert dico.resolve("CA") == "chiffre_d_affaires" and dico.resolve("zone") == "region"
    assert m.champs == ["region", "date_vente", "Chiffre d'affaires"]
    assert dico.modele_semantique["tables"][0]["description"] == "Une ligne par vente."


def test_csv_donnent_types_et_valeurs(tmp_path):
    racine = _modele(tmp_path)
    csv = tmp_path / "ventes.csv"
    csv.write_text("region,montant,date_vente\nNord,10.5,2026-01-02\nSud,3.0,2026-01-03\n"
                   "Nord,1.0,2026-02-01\n", encoding="utf-8")
    dico = charger_modele(racine, csv={"ventes": csv}).dico
    region = dico.get_dimension("region")
    assert {v.libelle for v in region.valeurs} == {"Nord", "Sud"}
    with pytest.raises(ValueError, match="absentes du modele : clients"):
        charger_modele(racine, csv={"clients": csv})


def test_modele_vide_ou_introuvable(tmp_path):
    (tmp_path / "Vide.SemanticModel" / "definition").mkdir(parents=True)
    with pytest.raises(ValueError, match="Aucune table"):
        charger_modele(tmp_path / "Vide.SemanticModel")
    with pytest.raises(FileNotFoundError):
        charger_modele(tmp_path / "Absent.SemanticModel")


def test_noms():
    assert cle_de("Taux de résiliation") == "taux_de_resiliation"
    assert cle_de("CustomerID") == "customer_id"
    assert libelle_de("telecom_partner") == "Telecom partner"


# --------------------------------------------------------------------------- #
# Ligne de commande
# --------------------------------------------------------------------------- #
def _capturer(monkeypatch) -> dict:
    import generator.__main__ as cli
    from generator.build import RapportGenere

    vu: dict = {}

    def faux(description, **kw):
        vu.update(kw, description=description)
        trace = Path(kw["sortie"]) / "t.trace.md"
        trace.parent.mkdir(parents=True, exist_ok=True)
        trace.write_text("# trace", encoding="utf-8")
        return RapportGenere(dossier=Path(kw["sortie"]) / "t.Report", trace=trace)

    monkeypatch.setattr(cli, "generer_depuis_besoin", faux)
    return vu


def test_cli_modele_semantique(monkeypatch, tmp_path, capsys):
    import generator.__main__ as cli

    vu = _capturer(monkeypatch)
    assert cli.main(["Taux de resiliation par operateur", "--sortie", str(tmp_path),
                     "--modele-semantique", str(MODELE), "--sans-questions"]) == 0
    assert vu["modele_nom"] == "TelecomChurn"
    assert len(vu["champs_modele"]) == 23
    assert vu["dico"].get_dimension("telecom_partner").table == "operateurs"
    cli.main(["x", "--sortie", str(tmp_path), "--modele-semantique", str(MODELE), "--modele", "Autre"])
    assert vu["modele_nom"] == "Autre"


def test_cli_sans_modele_garde_telco(monkeypatch, tmp_path):
    import generator.__main__ as cli

    vu = _capturer(monkeypatch)
    cli.main(["x", "--sortie", str(tmp_path)])
    assert vu["modele_nom"] == "Telco" and vu["dico"] is None


@pytest.mark.parametrize("args, motif", [
    (["--modele-semantique", str(MODELE), "--dictionnaire", "d.json"], "remplace --dictionnaire"),
    (["--csv", "clients=c.csv"], "--csv accompagne --modele-semantique"),
    (["--modele-semantique", str(MODELE), "--csv", "clients"], "TABLE=CHEMIN"),
    (["--modele-semantique", "absent.SemanticModel"], "introuvable"),
])
def test_cli_erreurs(monkeypatch, tmp_path, capsys, args, motif):
    import generator.__main__ as cli

    _capturer(monkeypatch)
    with pytest.raises(SystemExit):
        cli.main(["x", "--sortie", str(tmp_path), *args])
    assert motif in capsys.readouterr().err
