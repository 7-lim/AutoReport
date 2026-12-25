"""Outils deterministes des agents : recherche dans le dictionnaire et construction
de la spec, element par element.

Chaque outil de construction verifie aussitot son entree contre le dictionnaire
(garde-fou anti-hallucination) et renvoie un message lisible par le LLM :
"ok : ..." ou "ERREUR : ..." avec les cles valides les plus proches. Le LLM corrige
dans le meme run, sans attendre le Critique. Le JSON de la spec n'est jamais
ecrit par le LLM : il est assemble ici, en Python.
"""

from __future__ import annotations

from difflib import SequenceMatcher, get_close_matches

from agents.etat import EtatAgent
from nlu.dictionary import DataDictionary, Dimension, Mesure, normaliser
from nlu.schema import Filtre, Operateur, TypeVisuel, Visualisation
from skills import skills_visuels

#: au-dela, un visuel de plus est refuse (la regle d'economie en demande 1 a 3)
MAX_VISUELS = 4

_TYPES = [t.value for t in TypeVisuel]
_OPERATEURS = [o.value for o in Operateur]


# --------------------------------------------------------------------------- #
# Lecture du dictionnaire
# --------------------------------------------------------------------------- #
def index_compact(dico: DataDictionary) -> str:
    """Liste des cles et libelles du dictionnaire, pour les instructions de l'agent.

    Les details (description, synonymes, valeurs) s'obtiennent avec
    `rechercher_dictionnaire` et `valeurs_dimension`.
    """
    lignes = ["MESURES (cle : nom)"]
    lignes += [f"- {m.cle} : {m.nom}" for m in dico.mesures]
    lignes.append("DIMENSIONS (champ : libelle)")
    for d in dico.dimensions:
        ordre = " [ordonnee]" if d.ordre else ""
        lignes.append(f"- {d.champ} : {d.libelle}{ordre}")
    return "\n".join(lignes)


def _textes(concept: Mesure | Dimension) -> list[str]:
    if isinstance(concept, Mesure):
        return [concept.cle, concept.nom, *concept.synonymes]
    return [concept.champ, concept.libelle, *concept.synonymes]


def _score(requete: str, concept: Mesure | Dimension) -> float:
    """Pertinence d'un concept pour une requete libre (0 a 1)."""
    q = normaliser(requete).replace("_", " ")
    mots_q = set(q.split())
    meilleur = 0.0
    for texte in _textes(concept):
        t = normaliser(texte).replace("_", " ")
        if t == q:
            return 1.0
        mots_t = set(t.split())
        commun = len(mots_q & mots_t) / max(1, len(mots_q)) if mots_q else 0.0
        meilleur = max(meilleur, 0.9 * commun, 0.8 * SequenceMatcher(None, q, t).ratio())
    description = set(normaliser(concept.description).split())
    if mots_q and mots_q <= description:
        meilleur = max(meilleur, 0.5)
    return meilleur


def fiche_concept(concept: Mesure | Dimension) -> dict:
    if isinstance(concept, Mesure):
        return {
            "genre": "mesure",
            "cle": concept.cle,
            "nom": concept.nom,
            "description": concept.description,
            "synonymes": list(concept.synonymes),
        }
    fiche = {
        "genre": "dimension",
        "champ": concept.champ,
        "libelle": concept.libelle,
        "description": concept.description,
        "synonymes": list(concept.synonymes),
    }
    if concept.valeurs:
        fiche["valeurs"] = [v.libelle for v in concept.valeurs]
    if concept.ordre:
        fiche["ordonnee"] = True
    return fiche


def rechercher_dictionnaire(dico: DataDictionary, requete: str, limite: int = 5) -> list[dict]:
    """Concepts du dictionnaire les plus proches d'une notion du besoin."""
    if not requete.strip():
        return []
    resolu = dico.resolve(requete)
    notes: list[tuple[float, Mesure | Dimension]] = []
    for concept in (*dico.mesures, *dico.dimensions):
        cle = concept.cle if isinstance(concept, Mesure) else concept.champ
        score = 1.0 if cle == resolu else _score(requete, concept)
        if score >= 0.5:
            notes.append((score, concept))
    notes.sort(key=lambda n: -n[0])
    return [fiche_concept(c) for _, c in notes[:limite]]


def valeurs_dimension(dico: DataDictionary, champ: str) -> dict | str:
    dim = dico.get_dimension(champ)
    if dim is None:
        return _erreur_cle("dimension", champ, dico.dimension_keys())
    return fiche_concept(dim)


def _erreur_cle(genre: str, cle: str | None, valides: set[str]) -> str:
    proches = get_close_matches(cle or "", sorted(valides), n=3, cutoff=0.4)
    suggestion = f" (proches : {', '.join(proches)})" if proches else ""
    return f"ERREUR : {genre} inconnue du dictionnaire : {cle!r}{suggestion}"


# --------------------------------------------------------------------------- #
# Construction de la spec
# --------------------------------------------------------------------------- #
def _resume_visuel(v: Visualisation) -> str:
    axe = f" par {v.axe}" if v.axe else ""
    legende = f" / {v.legende}" if v.legende else ""
    return f"{v.type}({', '.join(v.mesures)}{axe}{legende})"


def definir_rapport(etat: EtatAgent, titre: str, reformulation: str) -> str:
    if not titre.strip():
        return "ERREUR : titre vide"
    etat.titre_rapport = titre.strip()
    etat.reformulation = reformulation.strip()
    return f"ok : titre {etat.titre_rapport!r}"


def ajouter_visuel(
    etat: EtatAgent,
    dico: DataDictionary,
    type: str,
    titre: str,
    mesures: list[str],
    axe: str | None = None,
    legende: str | None = None,
) -> str:
    axe = axe or None
    legende = legende or None
    if type not in _TYPES:
        return f"ERREUR : type de visuel inconnu {type!r} (types : {', '.join(_TYPES)})"
    erreurs = [
        _erreur_cle("mesure", m, dico.mesure_keys()) for m in mesures if dico.get_mesure(m) is None
    ]
    erreurs += [
        _erreur_cle("dimension", d, dico.dimension_keys())
        for d in (axe, legende) if d is not None and dico.get_dimension(d) is None
    ]
    if not mesures:
        erreurs.append("ERREUR : au moins une mesure est requise")
    skill = skills_visuels().get(type)
    if skill is not None and skill.axe_obligatoire and axe is None:
        erreurs.append(f"ERREUR : un {type} a besoin d'un axe (dimension)")
    if type == TypeVisuel.CARTE_KPI.value:
        if axe or legende:
            erreurs.append("ERREUR : une carte_kpi n'a ni axe ni legende")
        if len(mesures) > 1:
            erreurs.append("ERREUR : une carte_kpi porte une seule mesure (une carte par mesure)")
    if erreurs:
        return "\n".join(erreurs)

    visuel = Visualisation(type=type, titre=titre.strip() or type, mesures=list(mesures),
                           axe=axe, legende=legende)
    for i, existant in enumerate(etat.visualisations, start=1):
        doublon = set(existant.mesures) & set(visuel.mesures)
        if doublon and existant.axe == visuel.axe:
            return (
                f"ERREUR : doublon du visuel {i} ({_resume_visuel(existant)}) : meme mesure "
                f"{', '.join(sorted(doublon))} sur le meme axe"
            )
    if len(etat.visualisations) >= MAX_VISUELS:
        return f"ERREUR : deja {MAX_VISUELS} visuels, maximum atteint (cartes KPI comprises)"
    etat.visualisations.append(visuel)
    return f"ok : visuel {len(etat.visualisations)} = {_resume_visuel(visuel)}"


def ajouter_cartes_kpi(etat: EtatAgent, dico: DataDictionary, mesures: list[str]) -> str:
    """Une carte KPI par mesure ; une ligne de resultat par carte."""
    if not mesures:
        return "ERREUR : au moins une mesure est requise"
    lignes = []
    for cle in mesures:
        mesure = dico.get_mesure(cle)
        titre = mesure.nom if mesure is not None else cle
        lignes.append(ajouter_visuel(etat, dico, TypeVisuel.CARTE_KPI.value, titre, [cle]))
    return "\n".join(lignes)


def retirer_visuel(etat: EtatAgent, numero: int) -> str:
    if not 1 <= numero <= len(etat.visualisations):
        return f"ERREUR : pas de visuel {numero} (il y en a {len(etat.visualisations)})"
    visuel = etat.visualisations.pop(numero - 1)
    return f"ok : visuel {numero} retire ({_resume_visuel(visuel)}) ; les suivants sont renumerotes"


def ajouter_filtre(
    etat: EtatAgent, dico: DataDictionary, champ: str, operateur: str, valeurs: list[str]
) -> str:
    dim = dico.get_dimension(champ)
    if dim is None:
        return _erreur_cle("dimension", champ, dico.dimension_keys())
    if operateur not in _OPERATEURS:
        return f"ERREUR : operateur inconnu {operateur!r} ({', '.join(_OPERATEURS)})"
    attendu = {"egal": 1, "different": 1, "entre": 2}.get(operateur)
    if attendu is not None and len(valeurs) != attendu:
        return f"ERREUR : l'operateur {operateur!r} attend {attendu} valeur(s), {len(valeurs)} fournie(s)"
    if operateur == "dans" and not valeurs:
        return "ERREUR : l'operateur 'dans' attend au moins 1 valeur"
    connues = dim.valeurs_connues()
    inconnues = [v for v in valeurs if connues and normaliser(v) not in connues]
    if inconnues:
        attendues = ", ".join(v.libelle for v in dim.valeurs)
        return f"ERREUR : valeur(s) {inconnues} inconnue(s) pour {champ!r} (valeurs : {attendues})"
    etat.filtres.append(Filtre(champ=champ, operateur=operateur, valeurs=list(valeurs)))
    return f"ok : filtre {len(etat.filtres)} = {champ} {operateur} {'/'.join(valeurs)}"


def retirer_filtre(etat: EtatAgent, numero: int) -> str:
    if not 1 <= numero <= len(etat.filtres):
        return f"ERREUR : pas de filtre {numero} (il y en a {len(etat.filtres)})"
    etat.filtres.pop(numero - 1)
    return f"ok : filtre {numero} retire"


def resume_brouillon(etat: EtatAgent) -> str:
    """Etat courant du brouillon, lisible par le LLM (retour du Critique)."""
    lignes = [f"titre : {etat.titre_rapport!r}"]
    for i, v in enumerate(etat.visualisations, start=1):
        lignes.append(f"visuel {i} : {_resume_visuel(v)} - {v.titre!r}")
    for i, f in enumerate(etat.filtres, start=1):
        lignes.append(f"filtre {i} : {f.champ} {f.operateur} {'/'.join(f.valeurs)}")
    return "\n".join(lignes)
