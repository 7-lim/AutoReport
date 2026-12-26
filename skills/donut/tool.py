"""Skill donut : visuel PBIR `donutChart` (Category = axe, Y = une mesure)."""

from __future__ import annotations

from nlu.dictionary import DataDictionary
from nlu.schema import Visualisation
from nlu.validation import ProblemeValidation
from skills import ContexteVisuel
from skills._commun import assembler, avertissement, exiger_axe, projection_dimension, projections_mesures

VISUAL_TYPE = "donutChart"
#: roles PBIR -> champ de la spec (relecture : generator.lecture)
ROLES = {"Category": "axe", "Y": "mesures"}
AXE_OBLIGATOIRE = True


def construire(visualisation: Visualisation, contexte: ContexteVisuel) -> dict:
    query_state: dict = {}
    if visualisation.axe:
        query_state["Category"] = {
            "projections": [projection_dimension(visualisation.axe, contexte, active=True)]
        }
    query_state["Y"] = {"projections": projections_mesures(visualisation, contexte)}
    return assembler(__file__, VISUAL_TYPE, visualisation, contexte, query_state)


def valider(visualisation: Visualisation, dico: DataDictionary) -> list[ProblemeValidation]:
    problemes = exiger_axe(visualisation, dico)
    if len(visualisation.mesures) > 1:
        problemes.append(avertissement("mesures", "un donut ne porte qu'une seule mesure"))
    if visualisation.legende:
        problemes.append(avertissement("legende", "un donut n'a pas de legende (l'axe donne les parts)"))
    return problemes
