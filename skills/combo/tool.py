"""Skill combo : visuel PBIR `lineStackedColumnComboChart` (Category = axe ;
Y = premiere mesure en colonnes ; Y2 = mesures suivantes en courbe)."""

from __future__ import annotations

from generator.fields import projection_mesure
from nlu.dictionary import DataDictionary
from nlu.schema import Visualisation
from nlu.validation import ProblemeValidation
from skills import ContexteVisuel
from skills._commun import assembler, avertissement, exiger_axe, mesures_avec_entite, projection_dimension

VISUAL_TYPE = "lineStackedColumnComboChart"
#: roles PBIR -> champ de la spec (relecture : generator.lecture)
ROLES = {"Category": "axe", "Y": "mesures", "Y2": "mesures"}
AXE_OBLIGATOIRE = True
#: mesures d'unites differentes admises (colonnes et courbe ont chacune leur axe)
UNITES_MIXTES = True


def construire(visualisation: Visualisation, contexte: ContexteVisuel) -> dict:
    query_state: dict = {}
    if visualisation.axe:
        query_state["Category"] = {
            "projections": [projection_dimension(visualisation.axe, contexte, active=True)]
        }
    mesures = mesures_avec_entite(visualisation, contexte)
    query_state["Y"] = {"projections": [projection_mesure(*m) for m in mesures[:1]]}
    if len(mesures) > 1:
        query_state["Y2"] = {"projections": [projection_mesure(*m) for m in mesures[1:]]}
    return assembler(__file__, VISUAL_TYPE, visualisation, contexte, query_state)


def valider(visualisation: Visualisation, dico: DataDictionary) -> list[ProblemeValidation]:
    problemes = exiger_axe(visualisation, dico)
    if len(visualisation.mesures) < 2:
        problemes.append(avertissement("mesures", "un combo attend 2 mesures (colonnes puis courbe)"))
    if visualisation.legende:
        problemes.append(avertissement("legende", "un combo n'a pas de legende"))
    return problemes
