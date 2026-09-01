"""Coherence dictionnaire <-> CSV francise reel.

Ignore si data/telco_churn_fr.csv n'est pas present. Le generer avec :
    python scripts/franciser_dataset.py
"""

from __future__ import annotations

import csv

import pytest

from nlu.config import REPO_ROOT
from nlu.dictionary import normaliser

CSV_PATH = REPO_ROOT / "data" / "telco_churn_fr.csv"

pytestmark = pytest.mark.skipif(
    not CSV_PATH.exists(),
    reason=f"CSV francise absent : {CSV_PATH} (lancer scripts/franciser_dataset.py)",
)


@pytest.fixture(scope="module")
def entete() -> list[str]:
    with CSV_PATH.open(encoding="utf-8-sig", newline="") as f:
        return next(csv.reader(f))


@pytest.fixture(scope="module")
def lignes() -> list[dict]:
    with CSV_PATH.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def test_entete_est_en_francais(entete):
    assert "contrat" in entete
    assert "charges_mensuelles" in entete
    assert "resiliation" in entete
    assert not any(c in entete for c in ("Contract", "Churn", "MonthlyCharges"))


def test_colonnes_du_dictionnaire_existent_dans_le_csv(entete, dico):
    cols = set(entete)
    derivees = {d.champ for d in dico.dimensions if d.derive}
    for d in dico.dimensions:
        if not d.derive:
            assert d.champ in cols, f"dimension {d.champ!r} absente du CSV"
    for m in dico.mesures:
        for src in m.colonnes_sources:
            assert src in cols or src in derivees, f"{m.cle}: source {src!r} absente du CSV"


def test_valeurs_sources_du_dictionnaire_apparaissent_dans_le_csv(lignes, dico):
    a_verifier = {"contrat", "service_internet", "mode_paiement", "lignes_multiples", "resiliation"}
    for d in dico.dimensions:
        if d.champ not in a_verifier:
            continue
        presentes = {normaliser(row[d.champ]) for row in lignes}
        for v in d.valeurs:
            assert normaliser(v.source) in presentes, \
                f"{d.champ}: valeur source {v.source!r} absente du CSV"


def test_volume_attendu(lignes):
    assert 7000 <= len(lignes) <= 7100  # ~7043 clients
