"""Skill scatter : visuel PBIR `scatterChart` (Category = axe, un point par valeur ;
X = premiere mesure, Y = deuxieme ; Series = legende)."""

from __future__ import annotations

from generator.fields import projection_mesure
from nlu.dictionary import DataDictionary
from nlu.schema import Visualisation
from nlu.validation import ProblemeValidation
from skills import ContexteVisuel
from skills._commun import assembler, avertissement, exiger_axe, mesures_avec_entite, projection_dimension

VISUAL_TYPE = "scatterChart"
#: roles PBIR -> champ de la spec (relecture : generator.lecture)
ROLES = {"Category": "axe", "Series": "legende", "X": "mesures", "Y": "mesures"}
AXE_OBLIGATOIRE = True
#: mesures d'unites differentes admises (X et Y ont chacun leur axe)
UNITES_MIXTES = True


def construire(visualisation: Visualisation, contexte: ContexteVisuel) -> dict:
    query_state: dict = {}
    if visualisation.axe:
        query_state["Category"] = {
            "projections": [projection_dimension(visualisation.axe, contexte, active=True)]
        }
    if visualisation.legende:
        query_state["Series"] = {"projections": [projection_dimension(visualisation.legende, contexte)]}
    mesures = mesures_avec_entite(visualisation, contexte)
    for role, mesure in zip(("X", "Y"), mesures):
        query_state[role] = {"projections": [projection_mesure(*mesure)]}
    return assembler(__file__, VISUAL_TYPE, visualisation, contexte, query_state)


def valider(visualisation: Visualisation, dico: DataDictionary) -> list[ProblemeValidation]:
    problemes = exiger_axe(visualisation, dico)
    if len(visualisation.mesures) != 2:
        problemes.append(avertissement("mesures", "un scatter attend 2 mesures (X puis Y)"))
    return problemes
