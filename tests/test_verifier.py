"""scripts/verifier.py : jugement des rejeux, enchainement des etapes, compte rendu."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE / "scripts"))

import evaluer_agent as ea  # noqa: E402
import verifier as v  # noqa: E402


def _ligne(i: int, *, valide: bool = True, pertinence=(1.0, 1.0, 1.0), **kw) -> ea.LigneEvaluation:
    return ea.LigneEvaluation(id=i, nom=f"cas{i}", spec_valide=valide, binding_ok=True,
                              pbir_ok=True, rapport_genere=True, pertinence=pertinence,
                              appels_llm=2, **kw)


def test_juger_au_niveau_de_la_reference():
    ref = v.Reference("agent", valides=2, pertinence=(0.75, 1.0, 1.0))
    ok, detail = v.juger(ref, [_ligne(1), _ligne(2, pertinence=(0.5, 1.0, 1.0))])
    assert ok, detail
    assert "2/2 valides" in detail and "0,75 / 1,00 / 1,00" in detail
    assert "4 reponses rejouees" in detail


@pytest.mark.parametrize("lignes, motif", [
    ([_ligne(1), _ligne(2, pertinence=(0.4, 1.0, 1.0))], "pertinence en baisse"),
    ([_ligne(1), _ligne(2, valide=False)], "specs valides 1 < 2"),
    ([_ligne(1), _ligne(2, statut=ea.STATUT_SANS_ENREGISTREMENT)], "non rejoues : cas2"),
    ([_ligne(1), _ligne(2, appels_reels=1)], "appels reels pendant un rejeu"),
])
def test_juger_detecte_une_baisse(lignes, motif):
    ok, detail = v.juger(v.Reference("agent", valides=2, pertinence=(0.75, 1.0, 1.0)), lignes)
    assert not ok
    assert motif in detail


def test_juger_modification_et_mesures():
    ref = v.Reference("modification", modifications=2)
    lignes = [ea.LigneEvaluation(id=1, nom="a", modification_ok=True, reste_ok=True),
              ea.LigneEvaluation(id=2, nom="b", modification_ok=True, reste_ok=False)]
    assert v.juger(ref, lignes)[0] is False
    ref = v.Reference("mesures", mesures=1)
    lignes = [ea.LigneEvaluation(id=1, nom="a", mesures_attendu_ok=True),
              ea.LigneEvaluation(id=2, nom="b", mesures_attendu_ok=False)]
    ok, detail = v.juger(ref, lignes)
    assert ok and "1/2 cas attendus" in detail


def test_references_couvrent_tous_les_modes():
    modes = {(r.mode, r.jeu) for r in v.REFERENCES}
    assert {(m, ea.JEU_DEFAUT) for m in ea.MODES_DISPONIBLES} <= modes
    assert ("agent", "telecomchurn") in modes


def test_etape_rejeux_continue_apres_un_mode_casse():
    def rejouer(ref, _dossier):
        if ref.mode == "correction":
            raise RuntimeError("boum")
        return [_ligne(i, pertinence=(1.0, 1.0, 1.0), modification_ok=True, reste_ok=True,
                       mesures_attendu_ok=True) for i in range(1, 11)]

    e = v.etape_rejeux(Path("inutilise"), rejouer=rejouer, afficher=lambda _: None)
    assert e.ok is False
    assert e.detail == f"{len(v.REFERENCES) - 1}/{len(v.REFERENCES)} modes au niveau de leur reference"
    assert any("correction" in l and "erreur : boum" in l for l in e.lignes)


def _etapes_simulees(monkeypatch, *, tests_ok: bool = True) -> list[str]:
    appelees: list[str] = []

    def etape(nom, ok=True):
        def fn(*_a, **_k):
            appelees.append(nom)
            return v.Etape(nom, ok, f"{nom} fait")
        return fn

    monkeypatch.setattr(v, "etape_tests", etape("tests", tests_ok))
    monkeypatch.setattr(v, "etape_schemas", etape("schemas"))
    monkeypatch.setattr(v, "etape_rejeux", etape("rejeux"))
    monkeypatch.setattr(v, "etape_live", etape("live"))
    monkeypatch.setattr(v, "etape_desktop", etape("desktop"))
    return appelees


def test_main_ecrit_le_compte_rendu(monkeypatch, tmp_path):
    appelees = _etapes_simulees(monkeypatch)
    assert v.main(["--sortie", str(tmp_path), "--live", "1", "--desktop", "teleco"]) == 0
    assert appelees == ["tests", "schemas", "rejeux", "live", "desktop"]
    (compte_rendu,) = tmp_path.glob("verification_*.md")
    texte = compte_rendu.read_text(encoding="utf-8")
    assert "**Verdict : tout passe**" in texte
    assert "| 4 | live | OK | live fait |" in texte


def test_main_saute_les_etapes_payantes_si_une_gratuite_echoue(monkeypatch, tmp_path):
    appelees = _etapes_simulees(monkeypatch, tests_ok=False)
    assert v.main(["--sortie", str(tmp_path), "--live", "2"]) == 1
    assert "live" not in appelees
    texte = next(tmp_path.glob("verification_*.md")).read_text(encoding="utf-8")
    assert "sautees : une etape gratuite echoue" in texte
    appelees.clear()
    assert v.main(["--sortie", str(tmp_path), "--live", "2", "--forcer"]) == 1
    assert "live" in appelees


def test_main_plafonne_live(monkeypatch, tmp_path):
    _etapes_simulees(monkeypatch)
    with pytest.raises(SystemExit):
        v.main(["--sortie", str(tmp_path), "--live", "11"])


def test_jeu_desktop_deduit_du_nom():
    assert v._jeu_desktop("TelecomChurn") == "telecomchurn"
    assert v._jeu_desktop("teleco") == ea.JEU_DEFAUT


def test_propositions_rejouees_sans_reseau():
    """Les mesures des cas multi-tables, rejouees depuis les enregistrements."""
    noms = [cas for cas, _ in v.propositions_rejouees("telecomchurn")]
    assert noms == ["data_par_appel", "part_operateurs_publics", "deja_couvert_multi"]
    assert len(v.propositions_rejouees(ea.JEU_DEFAUT)) == 4
