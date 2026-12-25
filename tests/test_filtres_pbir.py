"""Skill filtres_pbir : filtres de la spec -> filterConfig de report.json."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

from generator import generer_rapport
from nlu.dictionary import Dimension, Valeur
from nlu.schema import Filtre, RapportSpec, Visualisation
from skills import obtenir_skill

outil = obtenir_skill("filtres_pbir").outil


def _filtre(champ: str, operateur: str, *valeurs: str) -> Filtre:
    return Filtre(champ=champ, operateur=operateur, valeurs=list(valeurs))


def _condition(entree: dict) -> dict:
    return entree["filter"]["Where"][0]["Condition"]


def _valeurs_in(condition: dict) -> list[str]:
    return [ligne[0]["Literal"]["Value"] for ligne in condition["In"]["Values"]]


def test_egal_categoriel(dico):
    entree = outil.construire_filtre(_filtre("senior", "egal", "Oui"), 1, dico=dico)
    assert entree["name"] == "filtre_01_senior"
    assert entree["type"] == "Categorical"
    assert entree["howCreated"] == "User"
    assert entree["field"] == {
        "Column": {"Expression": {"SourceRef": {"Entity": "Clients"}}, "Property": "senior"}
    }
    assert entree["filter"]["From"] == [{"Name": "t", "Entity": "Clients", "Type": 0}]
    condition = _condition(entree)
    assert condition["In"]["Expressions"] == [
        {"Column": {"Expression": {"SourceRef": {"Source": "t"}}, "Property": "senior"}}
    ]
    assert _valeurs_in(condition) == ["'Oui'"]


def test_dans_plusieurs_valeurs_et_quote_doublee(dico):
    f = _filtre("securite_en_ligne", "dans", "Oui", "Pas d'acces internet")
    condition = _condition(outil.construire_filtre(f, 2, dico=dico))
    assert _valeurs_in(condition) == ["'Oui'", "'Pas d''acces internet'"]


def test_different_negation(dico):
    entree = outil.construire_filtre(_filtre("contrat", "different", "Mensuel"), 1, dico=dico)
    assert entree["type"] == "Categorical"
    assert _valeurs_in(_condition(entree)["Not"]["Expression"]) == ["'Mensuel'"]


def test_egal_sur_dimension_numerique_litteral_entier(dico):
    condition = _condition(outil.construire_filtre(_filtre("nombre_services", "egal", "3"), 1, dico=dico))
    assert _valeurs_in(condition) == ["3L"]


@pytest.mark.parametrize(("operateur", "genre"), [("superieur", 1), ("inferieur", 3)])
def test_comparaison_numerique(operateur, genre, dico):
    entree = outil.construire_filtre(_filtre("anciennete_mois", operateur, "12"), 1, dico=dico)
    assert entree["type"] == "Advanced"
    comparaison = _condition(entree)["Comparison"]
    assert comparaison["ComparisonKind"] == genre
    assert comparaison["Left"]["Column"]["Property"] == "anciennete_mois"
    assert comparaison["Right"] == {"Literal": {"Value": "12L"}}


def test_entre_bornes_incluses_et_decimal(dico):
    f = _filtre("charges_mensuelles", "entre", "20,5", "70")
    condition = _condition(outil.construire_filtre(f, 1, dico=dico))
    bas, haut = condition["And"]["Left"]["Comparison"], condition["And"]["Right"]["Comparison"]
    assert (bas["ComparisonKind"], bas["Right"]["Literal"]["Value"]) == (2, "20.5D")
    assert (haut["ComparisonKind"], haut["Right"]["Literal"]["Value"]) == (4, "70L")


@pytest.mark.parametrize(
    ("filtre", "raison"),
    [
        (Filtre(champ="tranche_anciennete", operateur="superieur", valeurs=["13-24 mois"]),
         "non numerique"),
        (Filtre(champ="anciennete_mois", operateur="superieur", valeurs=["douze"]),
         "valeur non numerique"),
        (Filtre(champ="anciennete_mois", operateur="entre", valeurs=["12"]), "2 valeurs"),
        (Filtre(champ="anciennete_mois", operateur="inferieur", valeurs=["1", "2"]), "1 valeur"),
        (Filtre(champ="senior", operateur="egal", valeurs=[]), "aucune valeur"),
        (Filtre(champ="inconnu", operateur="egal", valeurs=["x"]), "dimension inconnue"),
    ],
)
def test_filtre_non_traduisible_reste_manuel(filtre, raison, dico):
    resultat = outil.construire_filtres([filtre], dico=dico)
    assert resultat.filtres == [] and resultat.ecrits == []
    assert len(resultat.manuels) == 1 and raison in resultat.manuels[0].raison


def test_valeur_du_modele_depuis_le_libelle():
    dim = Dimension(
        champ="senior", libelle="Senior", description="", type="booleen", derive=False,
        valeurs=(Valeur(source="Yes", libelle="Oui"), Valeur(source="No", libelle="Non")),
    )
    assert outil._valeur_modele(dim, "oui") == "Yes"
    assert outil._valeur_modele(dim, "No") == "No"
    assert outil._valeur_modele(dim, "Peut-etre") == "Peut-etre"


def test_nom_reel_de_la_colonne_via_binding(dico):
    from nlu.binding import reconcilier_dimensions

    spec = RapportSpec(titre_rapport="T", reformulation="R", dimensions=["senior"],
                       filtres=[_filtre("senior", "egal", "Oui")])
    binding = reconcilier_dimensions(dico, spec, ["SeniorCitizen"])
    entree = outil.construire_filtre(spec.filtres[0], 1, dico=dico, binding=binding)
    assert entree["field"]["Column"]["Property"] == "SeniorCitizen"


def _spec_filtree() -> RapportSpec:
    return RapportSpec(
        titre_rapport="Filtres", reformulation="R", kpis=["taux_resiliation"],
        dimensions=["contrat"],
        filtres=[
            _filtre("senior", "egal", "Oui"),
            _filtre("contrat", "different", "Mensuel"),
            _filtre("anciennete_mois", "entre", "12", "48"),
            _filtre("tranche_anciennete", "superieur", "13-24 mois"),
        ],
        visualisations=[Visualisation(type="bar_chart", titre="Churn par contrat",
                                      mesures=["taux_resiliation"], axe="contrat")],
    )


def test_report_json_et_trace(dico, tmp_path):
    res = generer_rapport(_spec_filtree(), dico=dico, sortie=tmp_path, nom_rapport="F")
    report = json.loads((res.dossier / "definition" / "report.json").read_text(encoding="utf-8"))
    filtres = report["filterConfig"]["filters"]
    assert [f["name"] for f in filtres] == [
        "filtre_01_senior", "filtre_02_contrat", "filtre_03_anciennete_mois"
    ]
    assert len({f["name"] for f in filtres}) == len(filtres)
    trace = res.trace.read_text(encoding="utf-8")
    assert "Client senior  egal  Oui  ->  ecrit dans le rapport" in trace
    assert "A AJOUTER MANUELLEMENT dans Power BI Desktop ('superieur' sur une dimension non numerique)" in trace


@pytest.mark.pbir_schema
@pytest.mark.skipif(not os.environ.get("PBIR_SCHEMA_VALIDATION"),
                    reason="PBIR_SCHEMA_VALIDATION non defini : validation de schema PBIR ignoree.")
def test_report_json_filtre_conforme_au_schema(dico, tmp_path):
    pytest.importorskip("jsonschema")
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
    import valider_pbir

    res = generer_rapport(_spec_filtree(), dico=dico, sortie=tmp_path, nom_rapport="F")
    erreurs = valider_pbir.valider_dossier(res.dossier)
    assert erreurs and not any(erreurs.values()), erreurs
