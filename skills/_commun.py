"""Briques communes aux skills de visuel : template, query PBIR, titre, controles.

Les modules `skills/<nom>/tool.py` les assemblent ; les noms de champs passent
toujours par `generator.fields` (noms reels du modele, jamais codes en dur).
"""

from __future__ import annotations

import copy
import json
from functools import lru_cache
from pathlib import Path

from generator.errors import GenerationVisuelError
from generator.fields import (
    entite_dimension,
    entite_mesure,
    nom_reel_dimension,
    nom_reel_mesure,
    projection_colonne,
    projection_mesure,
    tri_par_mesure,
)
from nlu.dictionary import DataDictionary
from nlu.schema import Visualisation
from nlu.validation import NIVEAU_AVERTISSEMENT, ProblemeValidation
from skills import FICHIER_TEMPLATE, ContexteVisuel


@lru_cache(maxsize=16)
def _lire_template(chemin: Path) -> dict:
    try:
        texte = chemin.read_text(encoding="utf-8")
    except OSError as exc:
        raise GenerationVisuelError(f"template introuvable ou illisible : {chemin} ({exc})") from exc
    try:
        return json.loads(texte)
    except json.JSONDecodeError as exc:
        raise GenerationVisuelError(f"template JSON invalide : {chemin} ({exc})") from exc


def charger_template(fichier_outil: str) -> dict:
    """Copie du template.json voisin d'un tool.py (`__file__` du skill)."""
    return copy.deepcopy(_lire_template(Path(fichier_outil).resolve().with_name(FICHIER_TEMPLATE)))


def mesures_avec_entite(v: Visualisation, ctx: ContexteVisuel) -> list[tuple[str, str]]:
    """(entite, nom reel) de chaque mesure du visuel."""
    return [
        (entite_mesure(m, ctx.dico), nom_reel_mesure(m, ctx.dico, ctx.binding))
        for m in v.mesures
    ]


def projections_mesures(v: Visualisation, ctx: ContexteVisuel) -> list[dict]:
    return [projection_mesure(table, m) for table, m in mesures_avec_entite(v, ctx)]


def projection_dimension(champ: str, ctx: ContexteVisuel, *, active: bool = False) -> dict:
    return projection_colonne(
        entite_dimension(champ, ctx.dico), nom_reel_dimension(champ, ctx.binding), active=active
    )


def _litteral_texte(valeur: str) -> str:
    """Litteral chaine PBIR : entoure de quotes simples, quotes internes doublees."""
    return "'" + valeur.replace("'", "''") + "'"


def _poser_titre(visuel: dict, titre: str) -> None:
    try:
        props = visuel["visual"]["visualContainerObjects"]["title"][0]["properties"]
        props["text"]["expr"]["Literal"]["Value"] = _litteral_texte(titre)
    except (KeyError, IndexError, TypeError):  # pragma: no cover - template maison
        raise GenerationVisuelError("template sans emplacement de titre exploitable")


def assembler(
    fichier_outil: str,
    visual_type: str,
    v: Visualisation,
    ctx: ContexteVisuel,
    query_state: dict,
) -> dict:
    """visual.json complet : template du skill + name, position, query, titre.

    La query est triee par la premiere mesure, en ordre decroissant."""
    visuel = charger_template(fichier_outil)
    visuel["name"] = ctx.name
    visuel["position"] = ctx.position
    visuel["visual"]["visualType"] = visual_type

    query: dict = {"queryState": query_state}
    mesures = mesures_avec_entite(v, ctx)
    if mesures:
        query["sortDefinition"] = tri_par_mesure(*mesures[0])
    visuel["visual"]["query"] = query

    _poser_titre(visuel, v.titre)
    return visuel


def query_categorie_y(v: Visualisation, ctx: ContexteVisuel) -> dict:
    """Roles Category (axe) + Series (legende) + Y (mesures) : barres, courbes."""
    query_state: dict = {}
    if v.axe:
        query_state["Category"] = {"projections": [projection_dimension(v.axe, ctx, active=True)]}
    if v.legende:
        query_state["Series"] = {"projections": [projection_dimension(v.legende, ctx)]}
    query_state["Y"] = {"projections": projections_mesures(v, ctx)}
    return query_state


def avertissement(chemin: str, message: str) -> ProblemeValidation:
    return ProblemeValidation(NIVEAU_AVERTISSEMENT, chemin, message)


def type_de(v: Visualisation) -> str:
    return v.type.value if hasattr(v.type, "value") else str(v.type)


def exiger_axe(v: Visualisation, dico: DataDictionary) -> list[ProblemeValidation]:
    """Controle des visuels a axe obligatoire (chemins relatifs au visuel)."""
    if v.axe:
        return []
    return [ProblemeValidation(
        NIVEAU_AVERTISSEMENT, "axe", f"un visuel {type_de(v)} devrait avoir un axe"
    )]
