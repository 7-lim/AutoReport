"""Schema de sortie du constructeur : le dictionnaire de donnees v3 (multi-tables).

Difference avec le format v2 (`data_dictionary/telco_dictionary.json`, une seule
table) : `modele_semantique.tables[]` + `modele_semantique.relations[]`, et chaque
dimension / mesure porte son `table` d'origine.

Retro-compatibilite : un dictionnaire v2 (`modele_semantique.table` en chaine, pas
de `relations`) se lit comme un modele a une table sans relation - voir
`depuis_v2()`.

Ces modeles Pydantic servent de contrat de validation cote Python. Le sous-ensemble
reellement produit par le LLM (libelles, descriptions, alias, synonymes, libelles
de valeurs) est defini a part dans `enrich.py`.
"""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, ConfigDict, Field

VERSION_DICO = "3.0.0"


class RoleTable(str, Enum):
    FAIT = "fait"
    DIMENSION = "dimension"
    PONT = "pont"  # table de liaison plusieurs-a-plusieurs


class Cardinalite(str, Enum):
    PLUSIEURS_VERS_UN = "plusieurs-vers-un"
    UN_VERS_UN = "un-vers-un"
    UN_VERS_PLUSIEURS = "un-vers-plusieurs"


class Direction(str, Enum):
    SIMPLE = "simple"
    BIDIRECTIONNELLE = "bidirectionnelle"


class ValeurDico(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: str = Field(description="Valeur telle qu'elle apparait dans les donnees.")
    libelle: str = Field(description="Libelle FR affiche dans le rapport.")


class DimensionDico(BaseModel):
    model_config = ConfigDict(extra="forbid", use_enum_values=True)

    table: str = Field(description="Table du modele a laquelle appartient ce champ.")
    champ: str = Field(description="Nom canonique (nom de colonne reel, ou cle derivee).")
    libelle: str = Field(description="Libelle metier FR.")
    description: str = Field(default="", description="Description courte FR.")
    type: str = Field(
        default="categoriel",
        description="categoriel | booleen | numerique_continu | numerique_discret | "
        "date | identifiant | texte_libre",
    )
    derive: bool = Field(default=False, description="True = colonne calculee a creer (DAX fourni).")
    unite: str | None = Field(default=None, description="Unite (mois, EUR, Mo...) pour un champ numerique.")
    alias: list[str] = Field(
        default_factory=list,
        description="Noms techniques alternatifs pour ce concept (reconciliation). "
        "Contient toujours le nom de colonne reel.",
    )
    synonymes: list[str] = Field(
        default_factory=list, description="Termes en langage naturel (aide extraction / matching)."
    )
    valeurs: list[ValeurDico] = Field(default_factory=list)
    colonnes_sources: list[str] = Field(
        default_factory=list, description="Colonnes d'origine (pour un champ derive)."
    )
    ordre: list[str] = Field(default_factory=list, description="Ordre d'affichage des valeurs.")
    definition_dax: str | None = Field(default=None, description="DAX si derive=true.")


class MesureDico(BaseModel):
    model_config = ConfigDict(extra="forbid")

    table: str = Field(description="Table d'origine de la mesure.")
    cle: str = Field(description="Cle canonique (snake_case).")
    nom: str = Field(description="Nom affiche = nom de la mesure DAX dans le modele.")
    description: str = Field(default="", description="Description courte FR.")
    type: str = Field(
        default="decimal",
        description="entier | decimal | pourcentage | monetaire | duree",
    )
    format: str = Field(default="", description="Chaine de format d'affichage.")
    unite: str | None = Field(default=None)
    definition_dax: str = Field(default="", description="Expression DAX de reference.")
    colonnes_sources: list[str] = Field(default_factory=list)
    alias: list[str] = Field(default_factory=list)
    synonymes: list[str] = Field(default_factory=list)


class TableDico(BaseModel):
    model_config = ConfigDict(extra="forbid", use_enum_values=True)

    nom: str
    role: RoleTable = Field(default=RoleTable.FAIT)
    grain: str = Field(default="", description="Ce que represente une ligne.")
    cle: str | None = Field(default=None, description="Colonne cle (identifiant de ligne).")
    source_poc: str | None = Field(default=None, description="Chemin de l'echantillon CSV.")


class RelationDico(BaseModel):
    model_config = ConfigDict(extra="forbid", use_enum_values=True)

    de: str = Field(description="Table cote 'plusieurs' (ou source).")
    colonne_de: str
    vers: str = Field(description="Table cote 'un' (ou cible).")
    colonne_vers: str
    cardinalite: Cardinalite = Field(default=Cardinalite.PLUSIEURS_VERS_UN)
    direction: Direction = Field(default=Direction.SIMPLE)
    active: bool = Field(default=True)


class ModeleSemantiqueDico(BaseModel):
    model_config = ConfigDict(extra="forbid")

    nom: str = Field(default="")
    tables: list[TableDico] = Field(default_factory=list)
    relations: list[RelationDico] = Field(default_factory=list)
    notes_qualite: list[str] = Field(default_factory=list)


class DictionnaireDico(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: str = Field(default=VERSION_DICO)
    langue_libelles: str = Field(default="fr")
    langue_donnees: str = Field(default="fr", description="Langue des donnees source.")
    modele_semantique: ModeleSemantiqueDico = Field(default_factory=ModeleSemantiqueDico)
    dimensions: list[DimensionDico] = Field(default_factory=list)
    mesures: list[MesureDico] = Field(default_factory=list)

    # -- acces pratiques --------------------------------------------------
    def noms_tables(self) -> set[str]:
        return {t.nom for t in self.modele_semantique.tables}

    def dimensions_de(self, table: str) -> list[DimensionDico]:
        return [d for d in self.dimensions if d.table == table]

    def mesures_de(self, table: str) -> list[MesureDico]:
        return [m for m in self.mesures if m.table == table]


def depuis_v2(brut: dict) -> dict:
    """Convertit un dictionnaire v2 (une table) en structure v3, sans perte.

    Utile pour rejouer / scorer l'ancien `telco_dictionary.json` avec les memes
    outils que la sortie du constructeur.
    """
    ms = dict(brut.get("modele_semantique") or brut.get("dataset") or {})
    table = ms.get("table") or "Table"
    if "tables" not in ms:
        ms["tables"] = [
            {
                "nom": table,
                "role": "fait",
                "grain": ms.get("grain", ""),
                "source_poc": ms.get("source_poc"),
            }
        ]
    ms.setdefault("relations", [])
    ms.pop("table", None)
    ms.pop("grain", None)
    ms.pop("source_poc", None)
    ms.pop("sources_reelles", None)
    ms.pop("description", None)

    dims = [{**d, "table": d.get("table", table)} for d in brut.get("dimensions", [])]
    mes = [{**m, "table": m.get("table", table)} for m in brut.get("mesures", [])]
    return {
        "version": brut.get("version", "2.0.0"),
        "langue_libelles": brut.get("langue_libelles", "fr"),
        "langue_donnees": brut.get("langue_donnees", "fr"),
        "modele_semantique": ms,
        "dimensions": dims,
        "mesures": mes,
    }
