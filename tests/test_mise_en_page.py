"""Skill mise_en_page : pages et placement des visuels."""

from __future__ import annotations

import json

from generator import generer_rapport
from nlu.schema import RapportSpec, Visualisation
from skills import obtenir_skill

outil = obtenir_skill("mise_en_page").outil


def _carte(n: int) -> Visualisation:
    return Visualisation(type="carte_kpi", titre=f"carte {n}", mesures=["nb_clients"])


def _barres(n: int) -> Visualisation:
    return Visualisation(type="bar_chart", titre=f"barres {n}", mesures=["nb_clients"], axe="contrat")


def _chevauchent(a: dict, b: dict) -> bool:
    return not (a["x"] + a["width"] <= b["x"] or b["x"] + b["width"] <= a["x"]
                or a["y"] + a["height"] <= b["y"] or b["y"] + b["height"] <= a["y"])


def test_quatre_visuels_une_page_ordre_de_la_spec():
    visuels = [_barres(1), _carte(1), _barres(2), _carte(2)]
    pages = outil.paginer(visuels)
    assert len(pages) == 1
    assert pages[0].indices == [0, 1, 2, 3]
    positions = dict(pages[0].placements)
    # cartes en haut, sur une rangee ; graphiques dessous
    assert positions[1]["y"] == positions[3]["y"] < positions[0]["y"] == positions[2]["y"]
    assert positions[1]["height"] == outil.CARTE_HAUTEUR


def test_plus_de_quatre_visuels_plusieurs_pages_cartes_d_abord():
    visuels = [_barres(1), _carte(1), _barres(2), _barres(3), _carte(2), _barres(4)]
    pages = outil.paginer(visuels)
    assert [p.numero for p in pages] == [1, 2]
    assert pages[0].indices == [0, 1, 2, 4]  # 2 cartes + 2 premiers graphiques
    assert pages[1].indices == [3, 5]


def test_plus_de_quatre_cartes():
    visuels = [_carte(i) for i in range(5)] + [_barres(1)]
    pages = outil.paginer(visuels)
    assert [p.indices for p in pages] == [[0, 1, 2, 3], [4, 5]]


def test_aucun_chevauchement_et_dans_la_page():
    visuels = [_carte(1), _carte(2), _carte(3)] + [_barres(i) for i in range(6)]
    for page in outil.paginer(visuels):
        positions = [pos for _, pos in page.placements]
        assert len(positions) <= outil.VISUELS_PAR_PAGE
        for pos in positions:
            assert pos["x"] >= 0 and pos["x"] + pos["width"] <= outil.PAGE_LARGEUR
            assert pos["y"] >= 0 and pos["y"] + pos["height"] <= outil.PAGE_HAUTEUR
        for i, a in enumerate(positions):
            for b in positions[i + 1:]:
                assert not _chevauchent(a, b)


def test_rapport_sur_deux_pages(dico, tmp_path):
    visuels = [_carte(1), _barres(1)] + [
        Visualisation(type="bar_chart", titre=f"axe {axe}", mesures=["taux_resiliation"], axe=axe)
        for axe in ("mode_paiement", "service_internet", "senior")
    ]
    spec = RapportSpec(titre_rapport="T", reformulation="R", visualisations=visuels)
    res = generer_rapport(spec, dico=dico, sortie=tmp_path, nom_rapport="Deux pages")
    pages = res.dossier / "definition" / "pages"
    meta = json.loads((pages / "pages.json").read_text(encoding="utf-8"))
    assert meta["pageOrder"] == ["deux_pages", "deux_pages_p2"]
    assert meta["activePageName"] == "deux_pages"
    for nom, affiche, n in (("deux_pages", "Deux pages (1/2)", 4), ("deux_pages_p2", "Deux pages (2/2)", 1)):
        page = json.loads((pages / nom / "page.json").read_text(encoding="utf-8"))
        assert page["name"] == nom and page["displayName"] == affiche
        assert len(list((pages / nom / "visuals").iterdir())) == n
    assert "- 2 pages (4 visuels au plus par page) : deux_pages, deux_pages_p2" in res.trace.read_text(
        encoding="utf-8"
    )
