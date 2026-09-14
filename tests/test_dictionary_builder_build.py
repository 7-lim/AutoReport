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
        offline=True,
    )

    assert resultat.dictionnaire.exists()
    assert resultat.rapport.exists()
    contenu = resultat.dictionnaire.read_text(encoding="utf-8")
    rapport = resultat.rapport.read_text(encoding="utf-8")
    assert '"champ": "id"' in contenu
    assert "## Problemes signales" in rapport
    assert "ï»¿" not in contenu


def test_construire_dictionnaire_refuse_les_sources_ambiguës(tmp_path: Path):
    with pytest.raises(ValueError, match="exactement un"):
        construire_dictionnaire(sortie=tmp_path)

    csv_path = tmp_path / "clients.csv"
    csv_path.write_text("id\n1\n", encoding="utf-8")
    with pytest.raises(ValueError, match="exactement un"):
        construire_dictionnaire(modele=tmp_path, csv={"clients": csv_path})
