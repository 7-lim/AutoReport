"""Les 10 specs attendues ne referencent QUE des champs du dictionnaire.

C'est la discipline "jour 1" de CLAUDE.md : le jeu de test et le dictionnaire sont
definis ensemble, et aucune spec de reference ne doit citer un champ code en dur.
"""

from __future__ import annotations

from tests.conftest import spec_depuis_fixture
from nlu.validation import completer_spec, valider_spec


def test_fixture_est_une_spec_valide_pydantic(fixture_metier):
    spec = spec_depuis_fixture(fixture_metier)
    assert spec.titre_rapport
    assert spec.reformulation
    assert spec.visualisations


def test_fixture_ne_reference_que_le_dictionnaire(fixture_metier, dico):
    spec = completer_spec(spec_depuis_fixture(fixture_metier))
    res = valider_spec(spec, dico)
    assert res.ok, f"erreurs : {[str(p) for p in res.erreurs]}"


def test_fixture_sans_avertissement(fixture_metier, dico):
    spec = completer_spec(spec_depuis_fixture(fixture_metier))
    res = valider_spec(spec, dico)
    assert res.avertissements == [], f"avertissements : {[str(p) for p in res.avertissements]}"


def test_fixture_kpis_couvrent_les_visuels(fixture_metier):
    spec = spec_depuis_fixture(fixture_metier)
    mesures_visuels = {m for v in spec.visualisations for m in v.mesures}
    assert mesures_visuels <= set(spec.kpis)


def test_identifiants_fixtures_uniques_et_complets(fixtures_metier):
    ids = sorted(c["id"] for c in fixtures_metier)
    assert ids == list(range(1, 11))
