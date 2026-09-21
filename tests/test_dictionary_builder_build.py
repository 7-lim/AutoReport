from pathlib import Path

import pytest

from dictionary_builder.build import construire_dictionnaire


def test_construire_dictionnaire_csv_ecrit_json_et_rapport(tmp_path: Path):
    csv_path = tmp_path / "clients.csv"
    csv_path.write_text(
        "\ufeffid,segment,montant\n1,A,10\n2,B,20\n", encoding="utf-8"
    )

    resultat = construire_dictionnaire(
        csv={"clients": csv_path},
        sortie=tmp_path / "out",
        nom="clients",
    )

    assert resultat.dictionnaire.exists()
    assert resultat.rapport.exists()
    contenu = resultat.dictionnaire.read_text(encoding="utf-8")
    rapport = resultat.rapport.read_text(encoding="utf-8")
    assert '"champ": "id"' in contenu
    assert "## Problemes signales" in rapport
    assert "ï»¿" not in contenu


def test_construire_dictionnaire_refuse_les_sources_ambiguës(tmp_path: Path):
    with pytest.raises(ValueError, match="modele TMDL"):
        construire_dictionnaire(sortie=tmp_path)

    csv_path = tmp_path / "clients.csv"
    csv_path.write_text("id\n1\n", encoding="utf-8")


def test_construire_dictionnaire_accepte_modele_et_csv(tmp_path: Path, monkeypatch):
    model_dir = tmp_path / "model"
    (model_dir / "definition" / "tables").mkdir(parents=True)
    (model_dir / "definition" / "tables" / "clients.tmdl").write_text(
        "table clients\n\tcolumn id\n", encoding="utf-8"
    )
    csv_path = tmp_path / "clients.csv"
    csv_path.write_text("id\n1\n", encoding="utf-8")

    resultat = construire_dictionnaire(
        modele=model_dir,
        csv={"clients": csv_path},
        sortie=tmp_path / "out",
        nom="clients_modele",
    )

    assert resultat.dictionnaire.exists()
    assert "model" in resultat.rapport.read_text(encoding="utf-8")
