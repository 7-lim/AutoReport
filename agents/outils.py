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
from nlu.schema import Filtre, Operateur, RapportSpec, TypeVisuel, Visualisation
from skills import SkillInconnu, lister_skills, skills_visuels
from skills import charger_skill as _lire_skill

#: au-dela, un visuel de plus est refuse (la regle d'economie en demande 1 a 3)
MAX_VISUELS = 4

_TYPES = [t.value for t in TypeVisuel]
_OPERATEURS = [o.value for o in Operateur]


# --------------------------------------------------------------------------- #
# Lecture du dictionnaire
# --------------------------------------------------------------------------- #
def est_ordonnee(d: Dimension) -> bool:
    """Dimension a ordre naturel : tranches listees dans l'ordre, ou entier discret
    (nombre de services) ; axe de line_chart (skill choix_visuel)."""
    return bool(d.ordre) or d.type == "numerique_discret"


def index_compact(dico: DataDictionary) -> str:
    """Liste des cles et libelles du dictionnaire, pour les instructions de l'agent.

    Les details (description, synonymes, valeurs) s'obtiennent avec
    `rechercher_dictionnaire` et `valeurs_dimension`.
    """
    lignes = ["MESURES (cle : nom)"]
    lignes += [f"- {m.cle} : {m.nom}" for m in dico.mesures]
    lignes.append("DIMENSIONS (champ : libelle)")
    for d in dico.dimensions:
        ordre = " [ordonnee]" if est_ordonnee(d) else ""
        lignes.append(f"- {d.champ} : {d.libelle}{ordre}")
    return "\n".join(lignes)


def _textes(concept: Mesure | Dimension) -> list[str]:
    if isinstance(concept, Mesure):
        return [concept.cle, concept.nom, *concept.synonymes]
    return [concept.champ, concept.libelle, *concept.synonymes]


def score_concept(requete: str, concept: Mesure | Dimension) -> float:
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
    if est_ordonnee(concept):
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
        score = 1.0 if cle == resolu else score_concept(requete, concept)
        if score >= 0.5:
            notes.append((score, concept))
    notes.sort(key=lambda n: -n[0])
    return [fiche_concept(c) for _, c in notes[:limite]]


#: skills inutiles pour construire la spec (mise en page, theme et DAX sont geres
#: hors de la spec) : absents de la liste montree au Concepteur
SKILLS_HORS_CONCEPTION = {"mise_en_page", "theme_branding", "dax_patterns"}


def skills_concepteur() -> list[tuple[str, str]]:
    """(nom, description) des skills utiles au Concepteur ; tout nouveau visuel en fait partie."""
    return [(n, d) for n, d in lister_skills() if n not in SKILLS_HORS_CONCEPTION]


def liste_skills(skills: list[tuple[str, str]]) -> str:
    """Noms des skills, visuels d'abord (chaque visuel est deja decrit par la regle
    "Choix des visuels") : quelques dizaines de caracteres au lieu des descriptions."""
    visuels = skills_visuels()
    noms_visuels = [n for n, _ in skills if n in visuels]
    guides = [n for n, _ in skills if n not in visuels]
    return f"- visuels : {', '.join(noms_visuels)}\n- guides : {', '.join(guides)}"


def charger_skill(nom: str) -> str:
    """SKILL.md complet d'un skill, ou ERREUR avec les noms valides."""
    noms = [n for n, _ in skills_concepteur()]
    if nom not in noms:
        return f"ERREUR : skill inconnu {nom!r} (skills : {', '.join(noms)})"
    try:
        return _lire_skill(nom)
    except SkillInconnu as exc:  # pragma: no cover - liste et registre concordent
        return f"ERREUR : {exc}"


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
    if not v.mesures:  # ex. slicer : la dimension seule
        return f"{v.type}({v.axe or ''})"
    axe = f" par {v.axe}" if v.axe else ""
    legende = f" / {v.legende}" if v.legende else ""
    return f"{v.type}({', '.join(v.mesures)}{axe}{legende})"


def definir_rapport(etat: EtatAgent, titre: str, reformulation: str) -> str:
    if not titre.strip():
        return "ERREUR : titre vide"
    etat.titre_rapport = titre.strip()
    etat.reformulation = reformulation.strip()
    return f"ok : titre {etat.titre_rapport!r}"


def _demande_par_le_besoin(declencheurs: tuple[str, ...], besoin: str) -> bool:
    """Vrai si le visuel n'a pas de declencheurs, ou si l'un d'eux figure dans le
    besoin (comparaison sans accents ni casse). Garde deterministe des types RARES :
    une regle de prompt seule ne suffit pas a les ecarter."""
    if not declencheurs:
        return True
    texte = normaliser(besoin)
    return any(normaliser(mot) in texte for mot in declencheurs)


def ajouter_visuel(
    etat: EtatAgent,
    dico: DataDictionary,
    type: str,
    titre: str,
    mesures: list[str],
    axe: str | None = None,
    legende: str | None = None,
    *,
    type_existant: str | None = None,
) -> str:
    """`type_existant` : type du visuel remplace (modifier_visuel) ; un visuel RARE
    deja dans le rapport garde son type sans que le besoin le demande."""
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
    skill = skills_visuels()[type]
    if type != type_existant and not _demande_par_le_besoin(skill.declencheurs, etat.besoin):
        return (
            f"ERREUR : {type} est un visuel RARE, reserve aux besoins qui le demandent en "
            f"toutes lettres ({', '.join(skill.declencheurs)}) ; ce besoin ne le demande "
            "pas : choisis un autre type (regle 3), le plus souvent un bar_chart par mesure"
        )
    if not mesures and skill.mesures_requises:
        erreurs.append("ERREUR : au moins une mesure est requise")
    visuel = Visualisation(type=type, titre=titre.strip() or type, mesures=list(mesures),
                           axe=axe, legende=legende)
    # regles du type de visuel (skills/<type>/tool.py) : refusees ici, pas seulement
    # signalees, pour que le LLM corrige dans le meme run
    erreurs += [f"ERREUR : {pb.message}" for pb in skill.valider(visuel, dico)]
    if erreurs:
        return "\n".join(erreurs)

    for i, existant in enumerate(etat.visualisations, start=1):
        doublon = set(existant.mesures) & set(visuel.mesures)
        if doublon and existant.axe == visuel.axe:
            return (
                f"ERREUR : doublon du visuel {i} ({_resume_visuel(existant)}) : meme mesure "
                f"{', '.join(sorted(doublon))} sur le meme axe"
            )
    limite = etat.limite_visuels or MAX_VISUELS
    if len(etat.visualisations) >= limite:
        return f"ERREUR : deja {limite} visuels, maximum atteint (cartes KPI comprises)"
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


def modifier_visuel(
    etat: EtatAgent,
    dico: DataDictionary,
    numero: int,
    type: str | None = None,
    titre: str | None = None,
    mesures: list[str] | None = None,
    axe: str | None = None,
    legende: str | None = None,
) -> str:
    """Remplace le visuel `numero` sur place (mode modification) ; un argument None
    garde la valeur actuelle, "" retire l'axe ou la legende. Memes controles
    qu'ajouter_visuel ; en cas d'erreur le visuel reste inchange."""
    if not 1 <= numero <= len(etat.visualisations):
        return f"ERREUR : pas de visuel {numero} (il y en a {len(etat.visualisations)})"
    ancien = etat.visualisations.pop(numero - 1)
    resultat = ajouter_visuel(
        etat, dico,
        _val(type) if type else _val(ancien.type),
        ancien.titre if titre is None else titre,
        list(ancien.mesures) if mesures is None else list(mesures),
        ancien.axe if axe is None else axe,
        ancien.legende if legende is None else legende,
        type_existant=_val(ancien.type),
    )
    if not resultat.startswith("ok"):
        etat.visualisations.insert(numero - 1, ancien)
        return resultat
    nouveau = etat.visualisations.pop()
    etat.visualisations.insert(numero - 1, nouveau)
    return f"ok : visuel {numero} = {_resume_visuel(nouveau)} - {nouveau.titre!r} (avant : {_resume_visuel(ancien)})"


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
    return _resume(etat.titre_rapport, etat.visualisations, etat.filtres)


def resume_spec(spec: RapportSpec) -> str:
    """Spec terminee, lisible par le LLM (revue du Critique), au meme format."""
    return _resume(spec.titre_rapport, spec.visualisations, spec.filtres)


def _resume(titre: str, visualisations: list[Visualisation], filtres: list[Filtre]) -> str:
    lignes = [f"titre : {titre!r}"]
    for i, v in enumerate(visualisations, start=1):
        lignes.append(f"visuel {i} : {_resume_visuel(v)} - {v.titre!r}")
    for i, f in enumerate(filtres, start=1):
        lignes.append(f"filtre {i} : {f.champ} {_val(f.operateur)} {'/'.join(f.valeurs)}")
    return "\n".join(lignes)


def _val(x: object) -> str:
    return str(getattr(x, "value", x))
