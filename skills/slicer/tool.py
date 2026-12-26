"""Skill slicer : visuel PBIR `slicer` (role Values : la dimension a choisir, sans mesure)."""

from __future__ import annotations

from nlu.dictionary import DataDictionary
from nlu.schema import Visualisation
from nlu.validation import ProblemeValidation
from skills import ContexteVisuel
from skills._commun import assembler, avertissement, exiger_axe, projection_dimension

VISUAL_TYPE = "slicer"
#: roles PBIR -> champ de la spec (relecture : generator.lecture)
ROLES = {"Values": "axe"}
AXE_OBLIGATOIRE = True
MESURES_REQUISES = False
GRAPHIQUE = False


def construire(visualisation: Visualisation, contexte: ContexteVisuel) -> dict:
    projections = (
        [projection_dimension(visualisation.axe, contexte, active=True)] if visualisation.axe else []
    )
    # sans mesure : pas de tri (assembler n'en pose que s'il y a une mesure)
    sans_mesure = visualisation.model_copy(update={"mesures": []})
    return assembler(
        __file__, VISUAL_TYPE, sans_mesure, contexte, {"Values": {"projections": projections}}
    )


def valider(visualisation: Visualisation, dico: DataDictionary) -> list[ProblemeValidation]:
    problemes = exiger_axe(visualisation, dico)
    if visualisation.mesures:
        problemes.append(avertissement("mesures", "un slicer ne porte pas de mesure"))
    if visualisation.legende:
        problemes.append(avertissement("legende", "un slicer n'a pas de legende"))
    return problemes
