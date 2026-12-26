"""Skill carte_kpi : visuel PBIR `card` (role Values, une mesure, pas d'axe)."""

from __future__ import annotations

from nlu.dictionary import DataDictionary
from nlu.schema import Visualisation
from nlu.validation import NIVEAU_AVERTISSEMENT, ProblemeValidation
from skills import ContexteVisuel
from skills._commun import assembler, projections_mesures

VISUAL_TYPE = "card"
#: roles PBIR -> champ de la spec (relecture : generator.lecture)
ROLES = {"Values": "mesures"}
AXE_OBLIGATOIRE = False
GRAPHIQUE = False


def construire(visualisation: Visualisation, contexte: ContexteVisuel) -> dict:
    query_state = {"Values": {"projections": projections_mesures(visualisation, contexte)}}
    return assembler(__file__, VISUAL_TYPE, visualisation, contexte, query_state)


def valider(visualisation: Visualisation, dico: DataDictionary) -> list[ProblemeValidation]:
    problemes: list[ProblemeValidation] = []
    if visualisation.axe:
        problemes.append(ProblemeValidation(
            NIVEAU_AVERTISSEMENT, "axe", "une carte_kpi ne devrait pas avoir d'axe"
        ))
    if visualisation.legende:
        problemes.append(ProblemeValidation(
            NIVEAU_AVERTISSEMENT, "legende", "une carte_kpi n'a pas de legende"
        ))
    if len(visualisation.mesures) > 1:
        problemes.append(ProblemeValidation(
            NIVEAU_AVERTISSEMENT, "mesures", "une carte_kpi ne devrait porter qu'une seule mesure"
        ))
    return problemes
