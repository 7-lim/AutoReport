"""Skill line_chart : visuel PBIR `lineChart` (roles Category + Y, Series optionnel)."""

from __future__ import annotations

from nlu.dictionary import DataDictionary
from nlu.schema import Visualisation
from nlu.validation import ProblemeValidation
from skills import ContexteVisuel
from skills._commun import assembler, exiger_axe, query_categorie_y

VISUAL_TYPE = "lineChart"
#: roles PBIR -> champ de la spec (relecture : generator.lecture)
ROLES = {"Category": "axe", "Series": "legende", "Y": "mesures"}
AXE_OBLIGATOIRE = True


def construire(visualisation: Visualisation, contexte: ContexteVisuel) -> dict:
    return assembler(
        __file__, VISUAL_TYPE, visualisation, contexte, query_categorie_y(visualisation, contexte)
    )


def valider(visualisation: Visualisation, dico: DataDictionary) -> list[ProblemeValidation]:
    return exiger_axe(visualisation, dico)
