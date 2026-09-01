"""Placement des visuels sur une page 1280x720.

Regle simple et deterministe : les cartes KPI sur une rangee en haut, les autres
visuels (bar / line / table) dans une grille 2 colonnes en dessous.
"""

from __future__ import annotations

from nlu.schema import Visualisation

PAGE_LARGEUR = 1280
PAGE_HAUTEUR = 720
MARGE = 24
GOUTTIERE = 16
CARTE_HAUTEUR = 120
GRILLE_COLONNES = 2


def _val(x) -> str:
    return x.value if hasattr(x, "value") else str(x)


def _position(x: float, y: float, w: float, h: float, z: int) -> dict:
    return {
        "x": round(x, 2),
        "y": round(y, 2),
        "z": z,
        "width": round(w, 2),
        "height": round(h, 2),
        "tabOrder": z,
    }


def calculer_positions(visuels: list[Visualisation]) -> list[dict]:
    """Renvoie une position (dict PBIR) par visuel, dans l'ordre d'entree."""
    cartes = [i for i, v in enumerate(visuels) if _val(v.type) == "carte_kpi"]
    autres = [i for i, v in enumerate(visuels) if _val(v.type) != "carte_kpi"]

    positions: dict[int, dict] = {}
    z = 0
    y_courant = MARGE

    if cartes:
        n = len(cartes)
        largeur = (PAGE_LARGEUR - 2 * MARGE - (n - 1) * GOUTTIERE) / n
        for k, idx in enumerate(cartes):
            x = MARGE + k * (largeur + GOUTTIERE)
            positions[idx] = _position(x, y_courant, largeur, CARTE_HAUTEUR, z)
            z += 1
        y_courant += CARTE_HAUTEUR + GOUTTIERE

    if autres:
        n = len(autres)
        cols = 1 if n == 1 else GRILLE_COLONNES
        lignes = (n + cols - 1) // cols
        largeur = (PAGE_LARGEUR - 2 * MARGE - (cols - 1) * GOUTTIERE) / cols
        hauteur = max(
            180.0,
            (PAGE_HAUTEUR - y_courant - MARGE - (lignes - 1) * GOUTTIERE) / lignes,
        )
        for k, idx in enumerate(autres):
            ligne, col = divmod(k, cols)
            x = MARGE + col * (largeur + GOUTTIERE)
            y = y_courant + ligne * (hauteur + GOUTTIERE)
            positions[idx] = _position(x, y, largeur, hauteur, z)
            z += 1

    return [positions[i] for i in range(len(visuels))]
