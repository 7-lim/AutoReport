"""Reconciliation concepts canoniques <-> champs reels d'un modele."""

from __future__ import annotations

import pytest

from tests.conftest import spec_depuis_fixture
from nlu.binding import (
    METHODE_ALIAS,
    METHODE_APPROCHE,
    METHODE_EXACT,
    METHODE_NORMALISE,
    BindingIncomplet,
    Correspondance,
    _detecter_collisions,
    _norme_technique,
    appliquer_binding,
    champs_depuis_source,
    reconcilier,
    reconcilier_pour_spec,
)


def _noms_canoniques(dico) -> list[str]:
    return [d.champ for d in dico.dimensions] + [m.cle for m in dico.mesures]


def test_norme_technique():
    assert _norme_technique("Prix_EUR") == "prixeur"
    assert _norme_technique("type-de.contrat") == "typedecontrat"
    assert _norme_technique("Anciennete") == "anciennete"


def test_tous_les_noms_canoniques_se_reconcilient(dico):
    binding = reconcilier(dico, _noms_canoniques(dico))
    assert binding.ok
    assert binding.non_resolues() == []
    assert not binding.collisions
    for c in binding.correspondances.values():
        assert c.methode == METHODE_EXACT
        assert c.score == 1.0


def test_alias_technique_prix_eur(dico):
    binding = reconcilier(
        dico, ["prix_eur", "contrat", "resiliation"],
        concepts={"charges_mensuelles", "contrat", "resiliation"},
    )
    c = binding.correspondances["charges_mensuelles"]
    assert c.nom_reel == "prix_eur"
    assert c.methode == METHODE_ALIAS
    assert c.score == 1.0
    assert binding.ok


def test_rapprochement_normalise_casse_et_separateurs(dico):
    binding = reconcilier(dico, ["Type_De_Contrat"], concepts={"contrat"})
    c = binding.correspondances["contrat"]
    assert c.nom_reel == "Type_De_Contrat"
    assert c.methode == METHODE_NORMALISE


def test_rapprochement_approche(dico):
    binding = reconcilier(dico, ["contrats"], concepts={"contrat"})
    c = binding.correspondances["contrat"]
    assert c.nom_reel == "contrats"
    assert c.methode == METHODE_APPROCHE
    assert 0.84 <= c.score < 1.0


def test_concept_absent_du_modele(dico):
    binding = reconcilier(dico, ["contrat", "resiliation"], concepts={"mode_paiement"})
    c = binding.correspondances["mode_paiement"]
    assert not c.resolue
    assert c.methode == "absent"
    assert not binding.ok
    assert [x.cle for x in binding.non_resolues()] == ["mode_paiement"]


def test_ambiguite_remonte_les_candidats(dico):
    binding = reconcilier(dico, ["contrat", "type_contrat"], concepts={"contrat"})
    c = binding.correspondances["contrat"]
    assert c.nom_reel == "contrat"
    assert c.ambigue
    assert "type_contrat" in c.candidats
    assert c in binding.ambigues()


def test_champs_non_utilises(dico):
    binding = reconcilier(dico, [*_noms_canoniques(dico), "colonne_bidon"])
    assert "colonne_bidon" in binding.champs_non_utilises


def test_detecter_collisions():
    corr = {
        "a": Correspondance("a", "dimension", "champ_x", METHODE_APPROCHE, 0.9),
        "b": Correspondance("b", "mesure", "champ_x", METHODE_APPROCHE, 0.88),
        "c": Correspondance("c", "dimension", "champ_y", METHODE_EXACT, 1.0),
    }
    collisions = _detecter_collisions(corr)
    assert collisions == {"champ_x": ("a", "b")}


def test_reconcilier_pour_spec_et_appliquer_binding(dico):
    spec = spec_depuis_fixture(
        {"spec_attendu": {
            "titre_rapport": "T", "reformulation": "R",
            "kpis": ["taux_resiliation", "arpu"], "dimensions": ["contrat"],
            "filtres": [{"champ": "contrat", "operateur": "egal", "valeurs": ["Mensuel"]}],
            "visualisations": [
                {"type": "bar_chart", "titre": "V", "mesures": ["taux_resiliation"], "axe": "contrat", "legende": None}
            ],
        }}
    )
    # modele : la colonne s'appelle 'type_contrat', la mesure 'churn_rate' et 'arpu'
    champs = ["type_contrat", "churn_rate", "arpu"]
    binding = reconcilier_pour_spec(dico, spec, champs)
    assert binding.ok
    reelle = appliquer_binding(spec, binding)
    assert reelle.dimensions == ["type_contrat"]
    assert reelle.kpis == ["churn_rate", "arpu"]
    assert reelle.filtres[0].champ == "type_contrat"
    assert reelle.visualisations[0].axe == "type_contrat"
    assert reelle.visualisations[0].mesures == ["churn_rate"]


def test_appliquer_binding_incomplet_leve(dico):
    spec = spec_depuis_fixture(
        {"spec_attendu": {
            "titre_rapport": "T", "reformulation": "R",
            "kpis": ["taux_resiliation"], "dimensions": ["mode_paiement"],
            "filtres": [],
            "visualisations": [
                {"type": "bar_chart", "titre": "V", "mesures": ["taux_resiliation"], "axe": "mode_paiement", "legende": None}
            ],
        }}
    )
    binding = reconcilier_pour_spec(dico, spec, ["contrat", "churn_rate"])
    with pytest.raises(BindingIncomplet):
        appliquer_binding(spec, binding)


def test_champs_depuis_source_liste():
    assert champs_depuis_source("a, b ,c") == ["a", "b", "c"]
