"""Skill matrix : visuel PBIR `pivotTable` (Rows = axe, Columns = legende, Values = mesures)."""

from __future__ import annotations

from nlu.dictionary import DataDictionary
from nlu.schema import Visualisation
from nlu.validation import ProblemeValidation
from skills import ContexteVisuel
from skills._commun import assembler, exiger_axe, projection_dimension, projections_mesures

VISUAL_TYPE = "pivotTable"
#: roles PBIR -> champ de la spec (relecture : generator.lecture)
ROLES = {"Rows": "axe", "Columns": "legende", "Values": "mesures"}
AXE_OBLIGATOIRE = True
#: mesures d'unites differentes admises (une colonne par mesure)
UNITES_MIXTES = True


def construire(visualisation: Visualisation, contexte: ContexteVisuel) -> dict:
    query_state: dict = {}
    if visualisation.axe:
        query_state["Rows"] = {"projections": [projection_dimension(visualisation.axe, contexte, active=True)]}
    if visualisation.legende:
        query_state["Columns"] = {
            "projections": [projection_dimension(visualisation.legende, contexte, active=True)]
        }
    query_state["Values"] = {"projections": projections_mesures(visualisation, contexte)}
    return assembler(__file__, VISUAL_TYPE, visualisation, contexte, query_state)


def valider(visualisation: Visualisation, dico: DataDictionary) -> list[ProblemeValidation]:
    return exiger_axe(visualisation, dico)
