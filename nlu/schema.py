"""Schema de sortie structuree de l'extraction IA.

Ces modeles Pydantic servent a la fois :
- de schema JSON strict passe au LLM (sortie structuree) ;
- de contrat valide cote Python avant la generation du rapport.

Tous les libelles produits (titre_rapport, reformulation, titres de visuels) sont
en francais. Les references de champs (`kpis`, `dimensions`, `axe`, `legende`,
`champ` de filtre) sont des cles techniques du dictionnaire de donnees.
"""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, ConfigDict, Field


class TypeVisuel(str, Enum):
    CARTE_KPI = "carte_kpi"
    BAR_CHART = "bar_chart"
    LINE_CHART = "line_chart"
    TABLE = "table"
    MATRIX = "matrix"
    SLICER = "slicer"
    DONUT = "donut"
    SCATTER = "scatter"
    COMBO = "combo"


class Operateur(str, Enum):
    EGAL = "egal"
    DIFFERENT = "different"
    DANS = "dans"
    SUPERIEUR = "superieur"
    INFERIEUR = "inferieur"
    ENTRE = "entre"


class Filtre(BaseModel):
    model_config = ConfigDict(use_enum_values=True)

    champ: str = Field(description="Nom technique d'une dimension du dictionnaire.")
    operateur: Operateur = Field(description="Operateur de comparaison.")
    valeurs: list[str] = Field(
        default_factory=list,
        description="Valeurs comparees, en libelle francais du dictionnaire.",
    )


class Visualisation(BaseModel):
    model_config = ConfigDict(use_enum_values=True)

    type: TypeVisuel = Field(description="Type de visuel.")
    titre: str = Field(description="Titre affiche sur le visuel, en francais.")
    mesures: list[str] = Field(
        default_factory=list,
        description="Cles de mesures du dictionnaire representees par le visuel "
        "(scatter : X puis Y ; combo : colonnes puis courbe ; slicer : aucune).",
    )
    axe: str | None = Field(
        default=None,
        description="Dimension en axe (obligatoire sauf pour carte_kpi et table, "
        "interdite pour carte_kpi ; lignes d'une matrix).",
    )
    legende: str | None = Field(
        default=None,
        description="Dimension secondaire optionnelle (serie / couleur ; colonnes "
        "d'une matrix).",
    )


class RapportSpec(BaseModel):
    model_config = ConfigDict(use_enum_values=True)

    titre_rapport: str = Field(description="Titre du rapport, en francais.")
    reformulation: str = Field(
        description="Reformulation courte du besoin metier, en francais (1 phrase)."
    )
    kpis: list[str] = Field(
        default_factory=list,
        description="Cles de mesures du dictionnaire (union des mesures des visuels).",
    )
    dimensions: list[str] = Field(
        default_factory=list,
        description="Champs de dimensions du dictionnaire (union des axes / legendes / filtres).",
    )
    filtres: list[Filtre] = Field(default_factory=list)
    visualisations: list[Visualisation] = Field(
        default_factory=list,
        description="1 a 3 visualisations proposees.",
    )


def json_schema() -> dict:
    """Schema JSON de RapportSpec (pour inspection / documentation)."""
    return RapportSpec.model_json_schema()
