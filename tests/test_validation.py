"""Garde-fou : validation d'une spec contre le dictionnaire."""

from __future__ import annotations

from nlu.schema import Filtre, RapportSpec, Visualisation
from nlu.validation import NIVEAU_AVERTISSEMENT, NIVEAU_ERREUR, completer_spec, valider_spec


def _spec(**kw) -> RapportSpec:
    base = dict(titre_rapport="T", reformulation="R", kpis=[], dimensions=[],
                filtres=[], visualisations=[])
    base.update(kw)
    return RapportSpec.model_validate(base)


def test_spec_correcte_passe(dico):
    spec = completer_spec(_spec(
        kpis=["taux_resiliation"], dimensions=["contrat"],
        visualisations=[Visualisation(type="bar_chart", titre="V", mesures=["taux_resiliation"], axe="contrat")],
    ))
    res = valider_spec(spec, dico)
    assert res.ok
    assert res.avertissements == []


def test_mesure_inconnue_est_une_erreur(dico):
    spec = _spec(kpis=["taux_de_bonheur"],
                 visualisations=[Visualisation(type="carte_kpi", titre="V", mesures=["taux_de_bonheur"])])
    res = valider_spec(spec, dico)
    assert not res.ok
    assert any(p.niveau == NIVEAU_ERREUR and "kpis[0]" in p.chemin for p in res.problemes)


def test_dimension_inconnue_est_une_erreur(dico):
    spec = _spec(dimensions=["couleur_preferee"],
                 visualisations=[Visualisation(type="bar_chart", titre="V", mesures=["nb_clients"], axe="couleur_preferee")])
    res = valider_spec(spec, dico)
    assert not res.ok
    chemins = {p.chemin for p in res.erreurs}
    assert "dimensions[0]" in chemins
    assert "visualisations[0].axe" in chemins


def test_bar_chart_sans_axe_avertit(dico):
    spec = completer_spec(_spec(
        visualisations=[Visualisation(type="bar_chart", titre="V", mesures=["nb_clients"])]))
    res = valider_spec(spec, dico)
    assert res.ok
    assert any(p.niveau == NIVEAU_AVERTISSEMENT and p.chemin == "visualisations[0].axe"
               for p in res.problemes)


def test_carte_kpi_avec_axe_avertit(dico):
    spec = completer_spec(_spec(
        visualisations=[Visualisation(type="carte_kpi", titre="V", mesures=["nb_clients"], axe="contrat")]))
    res = valider_spec(spec, dico)
    assert any("carte_kpi ne devrait pas avoir d'axe" in p.message for p in res.avertissements)


def test_filtre_entre_mauvais_nombre_de_valeurs(dico):
    spec = completer_spec(_spec(
        filtres=[Filtre(champ="anciennete_mois", operateur="entre", valeurs=["12"])],
        visualisations=[Visualisation(type="carte_kpi", titre="V", mesures=["nb_clients"])]))
    res = valider_spec(spec, dico)
    assert any("attend 2 valeurs" in p.message for p in res.avertissements)


def test_filtre_valeur_hors_dictionnaire_avertit(dico):
    spec = completer_spec(_spec(
        filtres=[Filtre(champ="contrat", operateur="egal", valeurs=["Hebdomadaire"])],
        visualisations=[Visualisation(type="carte_kpi", titre="V", mesures=["nb_clients"])]))
    res = valider_spec(spec, dico)
    assert any("hors des valeurs connues" in p.message for p in res.avertissements)


def test_filtre_valeur_acceptee_source_ou_casse(dico):
    for valeur in ("Mensuel", "mensuel", "MENSUEL"):
        spec = completer_spec(_spec(
            filtres=[Filtre(champ="contrat", operateur="egal", valeurs=[valeur])],
            visualisations=[Visualisation(type="carte_kpi", titre="V", mesures=["nb_clients"])]))
        res = valider_spec(spec, dico)
        assert not any("hors des valeurs connues" in p.message for p in res.avertissements), valeur


def test_completer_spec_remonte_mesures_et_dimensions_des_visuels(dico):
    spec = _spec(visualisations=[
        Visualisation(type="bar_chart", titre="V", mesures=["arpu"], axe="contrat", legende="partenaire")])
    complete = completer_spec(spec)
    assert complete.kpis == ["arpu"]
    assert complete.dimensions == ["contrat", "partenaire"]
