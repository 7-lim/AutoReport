"""Agent Critique : controles d'une spec, du moins cher au plus cher, et correctifs
concrets a renvoyer au Concepteur.

Phase 2 : controles deterministes seulement (pas d'appel LLM).
  1. valider_spec : cles hors dictionnaire (erreurs) et incoherences corrigibles ;
  2. regles de conception : doublons, table qui repete un graphique, trop de graphiques ;
  3. binding des dimensions avec le modele cible (si champs reels fournis) ;
  4. generation d'essai du rapport PBIR, et schemas PBIR si un valideur est fourni.
"""

from __future__ import annotations

import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from generator.pbir import Valideur as ValideurPbir
from nlu.binding import Binding, reconcilier_dimensions
from nlu.correction import problemes_binding, suggestions
from nlu.dictionary import DataDictionary
from nlu.schema import RapportSpec, TypeVisuel
from nlu.validation import ResultatValidation, valider_spec
from skills import skills_visuels

AGENT = "critique"

#: graphiques au plus (hors cartes KPI : une carte par mesure)
MAX_GRAPHIQUES = 3

#: avertissements de valider_spec que le Concepteur peut corriger
_AVERTISSEMENTS_CORRIGIBLES = (
    "devrait avoir un axe",
    "ne devrait pas avoir d'axe",
    "qu'une seule mesure",
    "aucune mesure",
    "aucune visualisation",
    "hors des valeurs connues",
    "attend",
)

#: (dossier du rapport) -> (ok ou None si indisponible, detail)


@dataclass
class ResultatCritique:
    correctifs: list[str]
    validation: ResultatValidation
    binding: Binding | None = None
    #: controles executes, dans l'ordre (pour la trace)
    controles: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.correctifs


def _num(i: int) -> int:
    return i + 1


def regles_conception(spec: RapportSpec) -> list[str]:
    """Correctifs de conception : doublons, table redondante, trop de graphiques."""
    correctifs = []
    visuels = spec.visualisations
    for i, v in enumerate(visuels):
        for j in range(i):
            w = visuels[j]
            commun = set(v.mesures) & set(w.mesures)
            if commun and v.axe == w.axe:
                correctifs.append(
                    f"visuel {_num(i)} : doublon du visuel {_num(j)} (meme mesure "
                    f"{', '.join(sorted(commun))}, meme axe) -> retire le visuel {_num(i)}"
                )
    for i, v in enumerate(visuels):
        if v.type != TypeVisuel.TABLE.value:
            continue
        for j, w in enumerate(visuels):
            if j != i and w.type != TypeVisuel.TABLE.value and w.axe == v.axe \
                    and set(v.mesures) <= set(w.mesures):
                correctifs.append(
                    f"visuel {_num(i)} : table qui repete le visuel {_num(j)} -> retire la table"
                )
                break
    skills = skills_visuels()
    # les visuels compacts (cartes KPI, slicers) ne comptent pas
    graphiques = [v for v in visuels if v.type not in skills or skills[v.type].est_graphique]
    if len(graphiques) > MAX_GRAPHIQUES:
        correctifs.append(
            f"{len(graphiques)} graphiques : au plus {MAX_GRAPHIQUES} -> retire le moins utile"
        )
    return correctifs


def critiquer(
    spec: RapportSpec,
    dico: DataDictionary,
    *,
    champs_reels: list[str] | None = None,
    valideur_pbir: ValideurPbir | None = None,
) -> ResultatCritique:
    """Controle `spec`, du moins cher au plus cher. S'arrete au premier niveau en
    echec : inutile de generer un rapport a partir d'une spec invalide."""
    controles = ["valider_spec"]
    validation = valider_spec(spec, dico)
    correctifs = [f"{p.chemin} : {p.message}" for p in validation.erreurs]
    if correctifs:
        correctifs += [f"cles valides proches : {s}" for s in suggestions(spec, dico, None, None)]
        return ResultatCritique(correctifs, validation, controles=controles)
    correctifs += [
        f"{p.chemin} : {p.message}" for p in validation.avertissements
        if any(motif in p.message for motif in _AVERTISSEMENTS_CORRIGIBLES)
    ]

    controles.append("regles_conception")
    correctifs += regles_conception(spec)

    binding = None
    if champs_reels:
        controles.append("binding")
        binding = reconcilier_dimensions(dico, spec, champs_reels)
        problemes = problemes_binding(binding)
        if problemes:
            correctifs += problemes
            correctifs += [s for s in suggestions(spec, dico, binding, champs_reels)
                           if s.startswith("dimensions presentes")]
    if correctifs:
        return ResultatCritique(correctifs, validation, binding, controles)

    controles.append("generation")
    correctifs += _generation_d_essai(spec, dico, champs_reels, valideur_pbir, controles)
    return ResultatCritique(correctifs, validation, binding, controles)


def _generation_d_essai(
    spec: RapportSpec,
    dico: DataDictionary,
    champs_reels: list[str] | None,
    valideur_pbir: ValideurPbir | None,
    controles: list[str],
) -> list[str]:
    from generator import GenerationError, generer_rapport

    with tempfile.TemporaryDirectory(prefix="autoreport_critique_") as dossier:
        try:
            rapport = generer_rapport(
                spec, dico=dico, sortie=dossier, nom_rapport="essai", champs_modele=champs_reels
            )
        except GenerationError as exc:
            return [f"generation impossible : {exc}"]
        if valideur_pbir is None:
            return []
        controles.append("schemas_pbir")
        ok, detail = valideur_pbir(rapport.dossier)
        if ok is False:
            return [f"schema PBIR non respecte : {detail}"]
    return []
