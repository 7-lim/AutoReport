"""Agent Critique : controles d'une spec, du moins cher au plus cher, et correctifs
concrets a renvoyer au Concepteur.

Controles deterministes (aucun appel LLM), dans l'ordre :
  1. valider_spec : cles hors dictionnaire (erreurs) et incoherences corrigibles ;
  2. couverture : chaque mesure et chaque axe de l'analyse (Analyste) dans un visuel ;
  3. regles de conception (skill revue_rapport) : doublons, table qui repete un
     graphique, trop de graphiques, titres en double ou avec une cle technique,
     unites melangees sur un seul axe de valeurs ;
  4. binding des dimensions avec le modele cible (si champs reels fournis) ;
  5. generation d'essai du rapport PBIR, et schemas PBIR si un valideur est fourni.
Chaque correctif garde le nom du controle qui l'a produit (`origines`).

Ensuite, quand tout passe, l'orchestrateur peut demander une revue LLM (`revue_llm`,
un appel, une fois par execution) : ce que les controles ne voient pas.
"""

from __future__ import annotations

import re
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from generator.pbir import Valideur as ValideurPbir
from nlu.binding import Binding, reconcilier_dimensions
from nlu.correction import problemes_binding, suggestions
from pydantic import BaseModel, Field

from agents import outils
from agents.etat import AnalyseBesoin
from nlu import llm
from nlu.config import Settings
from nlu.dictionary import DataDictionary, normaliser
from nlu.langue import consigne_langue
from nlu.schema import RapportSpec, TypeVisuel
from nlu.validation import ResultatValidation, valider_spec
from skills import charger_skill, skills_visuels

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

#: familles d'unites : deux familles sur un meme axe de valeurs rendent une mesure illisible
_FAMILLES = {"pourcentage": "taux (%)", "monetaire": "montant (EUR)"}
_FAMILLE_AUTRE = "nombre"

#: dimensions illisibles en legende : une serie par valeur (skill revue_rapport)
_TYPES_LEGENDE_ILLISIBLE = ("date", "identifiant", "numerique_continu")


@dataclass
class ResultatCritique:
    correctifs: list[str]
    validation: ResultatValidation
    binding: Binding | None = None
    #: controles executes, dans l'ordre (pour la trace)
    controles: list[str] = field(default_factory=list)
    #: controle qui a produit chaque correctif (meme ordre que `correctifs`)
    origines: list[str] = field(default_factory=list)
    #: mode modification : empreintes des problemes deja presents avant la demande
    connus: set[str] | None = None
    #: problemes deja presents, non renvoyes au Concepteur
    anciens: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.correctifs

    def ajouter(self, origine: str, correctifs: list[str], *, bloquants: bool = False) -> None:
        """Ajoute des correctifs ; en mode modification, ceux d'un probleme deja
        present sont mis de cote (`anciens`), sauf les erreurs bloquantes."""
        for c in correctifs:
            if not bloquants and self.connus is not None and empreinte(c) in self.connus:
                self.anciens.append(c)
                continue
            self.correctifs.append(c)
            self.origines.append(origine)


def empreinte(correctif: str) -> str:
    """Correctif sans ses nombres : le meme probleme garde la meme empreinte quand
    les visuels sont renumerotes (mode modification)."""
    return re.sub(r"\d+", "#", correctif)


def _num(i: int) -> int:
    return i + 1


def regles_conception(spec: RapportSpec, *, limite_graphiques: bool = True) -> list[str]:
    """Correctifs de conception : doublons, table redondante, trop de graphiques
    (`limite_graphiques` faux en mode modification : l'utilisateur decide du nombre
    de visuels, la mise en page ajoute des pages)."""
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
    if limite_graphiques and len(graphiques) > MAX_GRAPHIQUES:
        correctifs.append(
            f"{len(graphiques)} graphiques : au plus {MAX_GRAPHIQUES} -> retire le moins utile "
            "(une mesure et un axe deja montres par un autre visuel)"
        )
    return correctifs


def regles_revue(spec: RapportSpec, dico: DataDictionary) -> list[str]:
    """Regles de relecture (skill revue_rapport) : titres en double, cle technique
    dans un titre, mesures d'unites differentes sur un seul axe de valeurs, legende
    qui donne une serie par valeur (date, identifiant, nombre continu)."""
    correctifs = []
    visuels = spec.visualisations
    titres: dict[str, int] = {}
    cles = dico.mesure_keys() | dico.dimension_keys()
    skills = skills_visuels()
    for i, v in enumerate(visuels):
        titre = normaliser(v.titre)
        if titre in titres:
            correctifs.append(
                f"visuel {_num(i)} : meme titre que le visuel {_num(titres[titre])} "
                f"({v.titre!r}) -> donne-lui un titre distinct"
            )
        titres.setdefault(titre, i)
        techniques = [t for t in re.findall(r"[a-z0-9_]+", v.titre.lower())
                      if "_" in t and t in cles]
        if techniques:
            correctifs.append(
                f"visuel {_num(i)} : cle technique dans le titre ({', '.join(techniques)}) "
                "-> titre lisible avec les libelles (\"<mesure> par <axe>\")"
            )
        if v.type in skills and not skills[v.type].unites_mixtes and len(v.mesures) > 1:
            familles = {_famille(dico, m) for m in v.mesures}
            if len(familles) > 1:
                correctifs.append(
                    f"visuel {_num(i)} : unites differentes sur un seul axe de valeurs "
                    f"({', '.join(sorted(familles))}) -> un visuel par mesure"
                )
        legende = dico.get_dimension(v.legende) if v.legende else None
        if legende is not None and legende.type in _TYPES_LEGENDE_ILLISIBLE:
            correctifs.append(
                f"visuel {_num(i)} : legende {v.legende} ({legende.type}) : une serie par "
                f"valeur, illisible -> retire la legende, ou mets {v.legende} en axe d'un "
                "autre visuel"
            )
    return correctifs


def _famille(dico: DataDictionary, cle: str) -> str:
    m = dico.get_mesure(cle)
    return _FAMILLES.get(m.type, _FAMILLE_AUTRE) if m else _FAMILLE_AUTRE


def couverture(spec: RapportSpec, analyse: AnalyseBesoin | None) -> list[str]:
    """Correctifs pour les mesures et axes de l'analyse qu'aucun visuel ne montre."""
    if analyse is None:
        return []
    montrees = {m for v in spec.visualisations for m in v.mesures}
    axes = {d for v in spec.visualisations for d in (v.axe, v.legende) if d}
    correctifs = [
        f"mesure {m} attendue par l'analyse, dans aucun visuel -> ajoute un visuel pour {m}"
        for m in analyse.mesures if m not in montrees
    ]
    correctifs += [
        f"axe {a} attendu par l'analyse, dans aucun visuel -> utilise {a} en axe d'un visuel"
        for a in analyse.axes if a not in axes
    ]
    return correctifs


def critiquer(
    spec: RapportSpec,
    dico: DataDictionary,
    *,
    champs_reels: list[str] | None = None,
    valideur_pbir: ValideurPbir | None = None,
    analyse: AnalyseBesoin | None = None,
    connus: set[str] | None = None,
) -> ResultatCritique:
    """Controle `spec`, du moins cher au plus cher. S'arrete au premier niveau en
    echec : inutile de generer un rapport a partir d'une spec invalide.

    `connus` (mode modification, voir `problemes_connus`) : les problemes deja
    presents dans le rapport de depart ne sont pas renvoyes, sauf les erreurs
    bloquantes, et la limite de graphiques ne s'applique pas."""
    validation = valider_spec(spec, dico)
    res = ResultatCritique([], validation, controles=["valider_spec"], connus=connus)
    res.ajouter("valider_spec", [f"{p.chemin} : {p.message}" for p in validation.erreurs],
                bloquants=True)
    if res.correctifs:
        res.ajouter("valider_spec",
                    [f"cles valides proches : {s}" for s in suggestions(spec, dico, None, None)],
                    bloquants=True)
        return res
    res.ajouter("valider_spec", _avertissements_corrigibles(validation))

    if analyse is not None:
        res.controles.append("couverture")
        res.ajouter("couverture", couverture(spec, analyse))

    res.controles.append("regles_conception")
    res.ajouter("regles_conception",
                regles_conception(spec, limite_graphiques=connus is None) + regles_revue(spec, dico))

    if champs_reels:
        res.controles.append("binding")
        res.binding = reconcilier_dimensions(dico, spec, champs_reels)
        problemes = problemes_binding(res.binding)
        if problemes:
            res.ajouter("binding", problemes)
            res.ajouter("binding", [s for s in suggestions(spec, dico, res.binding, champs_reels)
                                    if s.startswith("dimensions presentes")])
    if res.correctifs:
        return res

    res.controles.append("generation")
    _generation_d_essai(spec, dico, champs_reels, valideur_pbir, res)
    return res


def _avertissements_corrigibles(validation: ResultatValidation) -> list[str]:
    return [
        f"{p.chemin} : {p.message}" for p in validation.avertissements
        if any(motif in p.message for motif in _AVERTISSEMENTS_CORRIGIBLES)
    ]


def problemes_connus(
    spec: RapportSpec, dico: DataDictionary, *, champs_reels: list[str] | None = None
) -> set[str]:
    """Empreintes des problemes deterministes deja presents dans `spec` (rapport
    de depart du mode modification), tous niveaux confondus : le Critique ne les
    renvoie pas, pour que le Concepteur ne change que ce qui est demande."""
    correctifs = _avertissements_corrigibles(valider_spec(spec, dico))
    correctifs += regles_conception(spec, limite_graphiques=False) + regles_revue(spec, dico)
    if champs_reels:
        correctifs += problemes_binding(reconcilier_dimensions(dico, spec, champs_reels))
    return {empreinte(c) for c in correctifs}


def _generation_d_essai(
    spec: RapportSpec,
    dico: DataDictionary,
    champs_reels: list[str] | None,
    valideur_pbir: ValideurPbir | None,
    res: ResultatCritique,
) -> None:
    from generator import GenerationError, generer_rapport

    with tempfile.TemporaryDirectory(prefix="autoreport_critique_") as dossier:
        try:
            rapport = generer_rapport(
                spec, dico=dico, sortie=dossier, nom_rapport="essai", champs_modele=champs_reels
            )
        except GenerationError as exc:
            res.ajouter("generation", [f"generation impossible : {exc}"], bloquants=True)
            return
        if valideur_pbir is None:
            return
        res.controles.append("schemas_pbir")
        ok, detail = valideur_pbir(rapport.dossier)
        if ok is False:
            res.ajouter("schemas_pbir", [f"schema PBIR non respecte : {detail}"], bloquants=True)


# --------------------------------------------------------------------------- #
# Revue LLM (une par execution, apres les controles deterministes)
# --------------------------------------------------------------------------- #
#: correctifs de la revue LLM au plus
MAX_CORRECTIFS_REVUE = 3

#: noms techniques admis dans un correctif, en plus des cles du dictionnaire
_NOMS_OUTILS = {"ajouter_visuel", "retirer_visuel", "modifier_visuel", "ajouter_cartes_kpi",
                "ajouter_filtre", "retirer_filtre"}


class RevueLLM(BaseModel):
    """Sortie de la revue LLM du Critique."""

    correctifs: list[str] = Field(
        description="Au plus 3 correctifs concrets, une phrase chacun (quoi changer, avec "
        "quelles cles) ; liste vide si le rapport repond au besoin."
    )


CONSIGNES_REVUE = """Tu es le Critique d'une equipe qui produit des rapports Power BI. Tu relis le brouillon
avant qu'il parte a l'equipe. Les controles automatiques sont deja passes : cles du
dictionnaire, doublons, nombre de graphiques, mesures et axes de l'analyse presents,
titres en double ou techniques, unites melangees.
Relis seulement ce qu'ils ne voient pas :
- le rapport repond-il au besoin ? un visuel ne le sert-il pas ?
- le type de visuel convient-il (barres pour des categories, courbe pour une dimension
  ordonnee, cartes KPI seulement sans axe d'analyse) ?
- un filtre manque-t-il, ou un "A versus B" est-il filtre au lieu d'etre un axe ?
- un titre est-il peu clair ?
Rends au plus 3 correctifs, chacun une phrase qui dit quoi faire, avec le numero du
visuel et les cles de l'INDEX (ex. "visuel 2 : remplace bar_chart par line_chart, l'axe
tranche_anciennete est ordonne"). N'ajoute jamais un visuel que le besoin ne demande
pas. Si le rapport repond au besoin, rends une liste vide : c'est le cas le plus frequent.
"""


def _grille_revue() -> str:
    """Corps du SKILL.md revue_rapport (sans l'en-tete)."""
    texte = charger_skill("revue_rapport")
    return texte.split("---", 2)[-1].strip() if texte.startswith("---") else texte


def prompt_revue(besoin: str, analyse: str, spec: RapportSpec, dico: DataDictionary) -> str:
    """Prompt de la revue. Partie fixe d'abord (cache des jetons), puis le besoin,
    l'analyse et le brouillon."""
    return (
        f"{CONSIGNES_REVUE}\n"
        f"GRILLE DE RELECTURE :\n{_grille_revue()}\n\n"
        f"INDEX DU DICTIONNAIRE :\n{outils.index_compact(dico)}\n\n"
        f"{consigne_langue(besoin)}"
        f'BESOIN METIER :\n"""{besoin.strip()}"""\n\n'
        + (f"{analyse}\n\n" if analyse else "")
        + f"BROUILLON A RELIRE :\n{outils.resume_spec(spec)}"
    )


def _appeler_llm(
    prompt: str, *, settings: Settings | None, session: llm.SessionLLM | None, trace: dict | None
) -> RevueLLM:
    """Seul appel au LLM du Critique (remplace par les tests)."""
    return llm.generer_structure(prompt, RevueLLM, settings=settings, session=session, trace=trace)


def filtrer_correctifs(correctifs: list[str], dico: DataDictionary) -> tuple[list[str], list[str]]:
    """(retenus, ecartes) : un correctif qui cite un nom technique absent du
    dictionnaire (ni cle, ni type de visuel, ni outil) est ecarte ; 3 au plus."""
    admis = dico.mesure_keys() | dico.dimension_keys() | set(skills_visuels()) | _NOMS_OUTILS
    retenus, ecartes = [], []
    for c in (c.strip() for c in correctifs):
        if not c:
            continue
        techniques = re.findall(r"\b[a-z0-9]+(?:_[a-z0-9]+)+\b", c.lower())
        (ecartes if any(t not in admis for t in techniques) else retenus).append(c)
    return retenus[:MAX_CORRECTIFS_REVUE], ecartes + retenus[MAX_CORRECTIFS_REVUE:]


def revue_llm(
    spec: RapportSpec,
    dico: DataDictionary,
    *,
    besoin: str,
    analyse: str = "",
    settings: Settings | None = None,
    session: llm.SessionLLM | None = None,
    trace: dict | None = None,
) -> tuple[list[str], list[str]]:
    """Revue LLM du brouillon : (correctifs retenus, correctifs ecartes).
    Leve llm.AppelLLMError en cas d'echec."""
    revue = _appeler_llm(prompt_revue(besoin, analyse, spec, dico), settings=settings,
                         session=session, trace=trace)
    return filtrer_correctifs(revue.correctifs, dico)
