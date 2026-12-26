"""Skill mise_en_page : pages et placement des visuels (pages 1280x720).

Regle simple et deterministe, par page : les visuels compacts (cartes KPI, slicers)
sur une rangee en haut, les autres (graphiques, tables) dans une grille 2 colonnes en
dessous. Au-dela de VISUELS_PAR_PAGE visuels, le rapport a plusieurs pages : visuels
compacts d'abord, puis les autres visuels dans l'ordre de la spec, VISUELS_PAR_PAGE par page.
"""

from __future__ import annotations

from dataclasses import dataclass

from nlu.schema import Visualisation
from skills import skills_visuels

PAGE_LARGEUR = 1280
PAGE_HAUTEUR = 720
MARGE = 24
GOUTTIERE = 16
CARTE_HAUTEUR = 120
GRILLE_COLONNES = 2
VISUELS_PAR_PAGE = 4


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


@dataclass(frozen=True)
class PagePlacee:
    """Une page du rapport : indices des visuels de la spec et leurs positions."""

    numero: int
    placements: tuple[tuple[int, dict], ...]  # (indice dans la spec, position PBIR)

    @property
    def indices(self) -> list[int]:
        return [i for i, _ in self.placements]


def _est_compact(v: Visualisation) -> bool:
    """Carte KPI, slicer... : rangee du haut (skill du visuel, GRAPHIQUE = False)."""
    skill = skills_visuels().get(_val(v.type))
    return skill is not None and not skill.est_graphique


def paginer(visuels: list[Visualisation]) -> list[PagePlacee]:
    """Repartit les visuels en pages et les place ; placements dans l'ordre de la spec."""
    if len(visuels) <= VISUELS_PAR_PAGE:
        groupes = [list(range(len(visuels)))]
    else:
        ordre = [i for i, v in enumerate(visuels) if _est_compact(v)]
        ordre += [i for i, v in enumerate(visuels) if not _est_compact(v)]
        groupes = [
            sorted(ordre[k:k + VISUELS_PAR_PAGE]) for k in range(0, len(ordre), VISUELS_PAR_PAGE)
        ]
    pages = []
    for numero, indices in enumerate(groupes, start=1):
        positions = calculer_positions([visuels[i] for i in indices])
        pages.append(PagePlacee(numero, tuple(zip(indices, positions))))
    return pages


def calculer_positions(visuels: list[Visualisation]) -> list[dict]:
    """Renvoie une position (dict PBIR) par visuel d'une page, dans l'ordre d'entree."""
    cartes = [i for i, v in enumerate(visuels) if _est_compact(v)]
    autres = [i for i, v in enumerate(visuels) if not _est_compact(v)]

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
