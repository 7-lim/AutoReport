"""Schema de sortie structuree."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from nlu.schema import Filtre, Operateur, RapportSpec, TypeVisuel, Visualisation, json_schema


def test_rapportspec_minimal():
    spec = RapportSpec(
        titre_rapport="T",
        reformulation="R",
        visualisations=[Visualisation(type="carte_kpi", titre="C", mesures=["nb_clients"])],
    )
    assert spec.kpis == []
    assert spec.visualisations[0].type == "carte_kpi"


def test_roundtrip_json():
    spec = RapportSpec(
        titre_rapport="T", reformulation="R",
        kpis=["taux_resiliation"], dimensions=["contrat"],
        filtres=[Filtre(champ="contrat", operateur="egal", valeurs=["Mensuel"])],
        visualisations=[Visualisation(type="bar_chart", titre="V", mesures=["taux_resiliation"], axe="contrat")],
    )
    refait = RapportSpec.model_validate_json(spec.model_dump_json())
    assert refait == spec


def test_type_visuel_invalide():
    with pytest.raises(ValidationError):
        Visualisation(type="camembert", titre="V")


def test_operateur_invalide():
    with pytest.raises(ValidationError):
        Filtre(champ="contrat", operateur="contient", valeurs=["x"])


def test_enum_serialise_en_chaine():
    v = Visualisation(type=TypeVisuel.LINE_CHART, titre="V", axe="anciennete_mois")
    dump = v.model_dump(mode="json")
    assert dump["type"] == "line_chart"
    f = Filtre(champ="contrat", operateur=Operateur.DANS, valeurs=["Mensuel"])
    assert f.model_dump(mode="json")["operateur"] == "dans"


def test_json_schema_exportable():
    sch = json_schema()
    assert sch["type"] == "object"
    assert "titre_rapport" in sch["properties"]
