"""Skill table : visuel PBIR `tableEx` (role unique Values : colonnes puis mesures)."""

from __future__ import annotations

from nlu.dictionary import DataDictionary
from nlu.schema import Visualisation
from nlu.validation import ProblemeValidation
from skills import ContexteVisuel
from skills._commun import assembler, projection_dimension, projections_mesures

VISUAL_TYPE = "tableEx"
#: roles PBIR -> champ de la spec (relecture : generator.lecture)
ROLES = {"Values": "champs"}
AXE_OBLIGATOIRE = False
#: mesures d'unites differentes admises (une colonne par mesure)
UNITES_MIXTES = True


def construire(visualisation: Visualisation, contexte: ContexteVisuel) -> dict:
    projections = [
        projection_dimension(champ, contexte)
        for champ in (visualisation.axe, visualisation.legende)
        if champ
    ]
    projections += projections_mesures(visualisation, contexte)
    query_state = {"Values": {"projections": projections}}
    return assembler(__file__, VISUAL_TYPE, visualisation, contexte, query_state)


def valider(visualisation: Visualisation, dico: DataDictionary) -> list[ProblemeValidation]:
    return []
