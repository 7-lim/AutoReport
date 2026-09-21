"""Construction d'un visual.json a partir d'une Visualisation et d'un template."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from nlu.binding import Binding
from nlu.dictionary import DataDictionary
from nlu.schema import Visualisation

from generator.errors import GenerationVisuelError
from generator.fields import (
    entite,
    entite_dimension,
    entite_mesure,
    nom_reel_dimension,
    nom_reel_mesure,
    projection_colonne,
    projection_mesure,
    tri_par_mesure,
)

TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "templates"

# type de visuel de la spec -> (fichier template, visualType PBIR)
_MAPPING = {
    "carte_kpi": ("carte_kpi.json", "card"),
    "bar_chart": ("bar_chart.json", "barChart"),
    "line_chart": ("line_chart.json", "lineChart"),
    "table": ("table.json", "tableEx"),
}

#: types dont les donnees passent par le role unique "Values"
_ROLE_VALUES = {"carte_kpi", "table"}

VISUAL_TYPES_PBIR = {v[1] for v in _MAPPING.values()}


def _val(x) -> str:
    return x.value if hasattr(x, "value") else str(x)


@lru_cache(maxsize=8)
def charger_template(fichier: str) -> str:
    chemin = TEMPLATES_DIR / fichier
    try:
        return chemin.read_text(encoding="utf-8")
    except OSError as exc:
        raise GenerationVisuelError(f"template introuvable ou illisible : {chemin} ({exc})") from exc


def _template_pour(type_spec: str) -> tuple[dict, str]:
    if type_spec not in _MAPPING:
        raise GenerationVisuelError(
            f"type de visuel non supporte par la generation v1 : {type_spec!r} "
            f"(supportes : {', '.join(sorted(_MAPPING))})"
        )
    fichier, visual_type = _MAPPING[type_spec]
    try:
        return json.loads(charger_template(fichier)), visual_type
    except json.JSONDecodeError as exc:
        raise GenerationVisuelError(f"template JSON invalide : {fichier} ({exc})") from exc


def _litteral_texte(valeur: str) -> str:
    """Litteral chaine PBIR : entoure de quotes simples, quotes internes doublees."""
    return "'" + valeur.replace("'", "''") + "'"


def _poser_titre(visuel: dict, titre: str) -> None:
    try:
        props = visuel["visual"]["visualContainerObjects"]["title"][0]["properties"]
        props["text"]["expr"]["Literal"]["Value"] = _litteral_texte(titre)
    except (KeyError, IndexError, TypeError):  # pragma: no cover - template maison
        raise GenerationVisuelError("template sans emplacement de titre exploitable")


def construire_visuel(
    v: Visualisation,
    *,
    dico: DataDictionary,
    name: str,
    position: dict,
    binding: Binding | None = None,
) -> dict:
    """Rend le dict visual.json complet pour une Visualisation."""
    type_spec = _val(v.type)
    visuel, visual_type = _template_pour(type_spec)
    entity = entite(dico)

    visuel["name"] = name
    visuel["position"] = position
    visuel["visual"]["visualType"] = visual_type

    mesures = [nom_reel_mesure(m, dico, binding) for m in v.mesures]
    mesures_avec_entite = [
        (entite_mesure(m, dico), nom_reel_mesure(m, dico, binding))
        for m in v.mesures
    ]

    if type_spec == "carte_kpi":
        query_state = {
            "Values": {
                "projections": [projection_mesure(table, m) for table, m in mesures_avec_entite]
            }
        }
    elif type_spec == "table":
        # tableEx : un seul role "Values", colonnes d'abord puis mesures.
        projections = [
            projection_colonne(entite_dimension(champ, dico), nom_reel_dimension(champ, binding))
            for champ in (v.axe, v.legende)
            if champ
        ]
        projections += [projection_mesure(table, m) for table, m in mesures_avec_entite]
        query_state = {"Values": {"projections": projections}}
    else:
        query_state = {}
        if v.axe:
            colonne = nom_reel_dimension(v.axe, binding)
            query_state["Category"] = {
                "projections": [projection_colonne(entite_dimension(v.axe, dico), colonne, active=True)]
            }
        if v.legende:
            query_state["Series"] = {
                "projections": [projection_colonne(entite_dimension(v.legende, dico), nom_reel_dimension(v.legende, binding))]
            }
        query_state["Y"] = {
            "projections": [projection_mesure(table, m) for table, m in mesures_avec_entite]
        }

    query: dict = {"queryState": query_state}
    if mesures:
        query["sortDefinition"] = tri_par_mesure(mesures_avec_entite[0][0], mesures[0])
    visuel["visual"]["query"] = query

    _poser_titre(visuel, v.titre)
    return visuel
