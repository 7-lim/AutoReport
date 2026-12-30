"""Agent Analyste : comprend le besoin avant la conception.

    besoin -> notions proches (recherche dans le dictionnaire, en Python, gratuite)
           -> un appel LLM (sortie structuree AnalyseBesoin)
           -> cles verifiees contre le dictionnaire
           -> ambiguites : question a l'utilisateur (2 au plus), ou hypothese explicite

Les outils de l'Analyste (`rechercher_dictionnaire`, `valeurs_dimension`) tournent en
Python avant l'appel : chez Groq, chaque appel d'outil serait une requete de plus.
Le LLM ne recoit que le besoin et le dictionnaire (cles, libelles, descriptions,
valeurs), jamais de donnees.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field

from agents import outils
from agents.etat import AnalyseBesoin, Ambiguite, EtatAgent, Hypothese
from nlu import llm
from nlu.config import Settings
from nlu.dictionary import DataDictionary, Mesure, normaliser
from nlu.langue import consigne_langue

AGENT = "analyste"

#: questions posees au plus (le reste devient des hypotheses)
MAX_QUESTIONS = 2
#: options proposees au plus par question
MAX_OPTIONS = 4
#: hypotheses (mots du besoin -> cle) gardees au plus
MAX_HYPOTHESES = 3
#: notions du dictionnaire detaillees dans le prompt
MAX_NOTIONS = 8
#: pertinence minimale d'une notion pour etre detaillee
SEUIL_NOTION = 0.8

#: mots sans contenu, ignores dans les groupes de mots du besoin
_MOTS_VIDES = {
    "a", "au", "aux", "avec", "ce", "ces", "dans", "de", "des", "du", "en", "entre",
    "et", "la", "le", "les", "leur", "leurs", "l", "d", "ou", "par", "pour", "selon",
    "sur", "un", "une", "vs", "versus", "est", "sont", "qui", "que", "quel", "quels",
    "quelle", "quelles", "afficher", "montrer", "voir", "analyse", "analyser",
    "rapport", "suivi", "suivre", "comparer", "comparaison",
    # besoin en anglais
    "the", "of", "and", "by", "per", "for", "with", "in", "our", "their", "what", "which",
    "is", "are", "show", "display", "compare", "each", "across", "how", "from", "to",
    "report", "analysis", "analyze", "between",
}

ROLE = """\
Tu es l'Analyste d'une equipe qui produit des rapports Power BI. Tu ne construis pas
le rapport : tu dis ce qu'il doit montrer, avec les cles du dictionnaire.
"""

CONSIGNES = """\
CONSIGNES
1. mesures : les cles des mesures que le rapport doit montrer, mesures implicites
   comprises : parler des clients eux-memes ("repartition des clients", "suivi des
   clients", "nombre de clients") demande le nombre de clients ; mais "la fidelite /
   le revenu / l'anciennete des clients" mesure cette notion, pas le nombre de
   clients. Une notion large (fidelite, adoption...) peut demander plusieurs mesures.
   Rien qui ne serve pas le besoin.
2. axes : les champs des dimensions d'analyse ("par", "selon", "entre", "versus",
   "evolution"). Pour une dimension continue, prefere sa tranche si elle existe.
   Vide pour une vue d'ensemble sans axe.
3. restrictions : la population retenue, en clair ("clients seniors uniquement") ;
   un "A versus B" est un axe, pas une restriction.
4. ambiguites : seulement si deux lectures du besoin donnent des rapports differents
   ET que le dictionnaire ne tranche pas. 2 au plus, souvent aucune. Chaque option
   est une cle ou un champ de l'INDEX ; hypothese = l'option la plus probable. Si le
   rapport montre deja toutes les options (toutes dans mesures ou axes), ce n'est pas
   une ambiguite.
5. hypotheses : 3 au plus, souvent aucune. Seulement les mots du besoin que le
   dictionnaire ne nomme pas (ni cle, ni nom, ni synonyme) et que tu traduis par une
   cle : terme = ces mots, tels qu'ecrits ; choix = la cle ou le champ retenu, present
   dans mesures ou axes. Jamais de reformulation du besoin ni de supposition metier.
6. N'utilise QUE les cles de l'INDEX. Textes en francais.
"""


@dataclass
class ResultatAnalyse:
    analyse: AnalyseBesoin
    #: cles proposees par le LLM et absentes du dictionnaire (ecartees)
    ecartees: list[str] = field(default_factory=list)
    #: mesures du dictionnaire retirees, avec la raison
    retirees: list[str] = field(default_factory=list)
    #: mesures ajoutees par le code, avec la raison
    ajoutees: list[str] = field(default_factory=list)
    #: axes retires par le code, avec la raison
    axes_retires: list[str] = field(default_factory=list)


# --------------------------------------------------------------------------- #
# Recherche gratuite dans le dictionnaire
# --------------------------------------------------------------------------- #
def _groupes_de_mots(besoin: str, longueur_max: int = 4) -> list[str]:
    mots = re.findall(r"[a-z0-9]+", normaliser(besoin))
    groupes = []
    for n in range(longueur_max, 0, -1):
        for i in range(len(mots) - n + 1):
            groupe = mots[i:i + n]
            if groupe[0] in _MOTS_VIDES or groupe[-1] in _MOTS_VIDES:
                continue
            if n == 1 and len(groupe[0]) < 4:
                continue
            groupes.append(" ".join(groupe))
    return groupes


def notions_proches(dico: DataDictionary, besoin: str, limite: int = MAX_NOTIONS) -> list[dict]:
    """Fiches des mesures et dimensions que le besoin evoque (description,
    synonymes, valeurs), les plus pertinentes d'abord. Sans appel LLM."""
    groupes = _groupes_de_mots(besoin)
    notes: list[tuple[float, int, dict]] = []
    for rang, concept in enumerate((*dico.mesures, *dico.dimensions)):
        cle = concept.cle if isinstance(concept, Mesure) else concept.champ
        score = 0.0
        for g in groupes:
            if dico.resolve(g) == cle:
                score = 1.0
                break
            score = max(score, outils.score_concept(g, concept))
        if score >= SEUIL_NOTION:
            notes.append((score, rang, outils.fiche_concept(concept)))
    notes.sort(key=lambda n: (-n[0], n[1]))
    return [fiche for _, _, fiche in notes[:limite]]


def _ligne_fiche(fiche: dict) -> str:
    if fiche["genre"] == "mesure":
        tete = f"- mesure {fiche['cle']} ({fiche['nom']}) : {fiche['description']}"
    else:
        tete = f"- dimension {fiche['champ']} ({fiche['libelle']}) : {fiche['description']}"
    if fiche.get("synonymes"):
        tete += f" Synonymes : {', '.join(fiche['synonymes'])}."
    if fiche.get("valeurs"):
        tete += f" Valeurs : {', '.join(fiche['valeurs'])}."
    return tete


def prompt_analyste(besoin: str, dico: DataDictionary) -> str:
    """Prompt de l'Analyste. Le besoin vient en dernier : le debut du prompt est
    identique d'un besoin a l'autre (cache des jetons chez Groq)."""
    notions = notions_proches(dico, besoin)
    details = "\n".join(_ligne_fiche(f) for f in notions) or "(aucune notion reconnue)"
    return (
        f"{ROLE}\n{CONSIGNES}\n"
        "INDEX DU DICTIONNAIRE (source de verite) :\n"
        f"{outils.index_compact(dico)}\n\n"
        "NOTIONS DU DICTIONNAIRE PROCHES DU BESOIN :\n"
        f"{details}\n\n"
        f"{consigne_langue(besoin)}"
        f'BESOIN METIER :\n"""{besoin.strip()}"""'
    )


# --------------------------------------------------------------------------- #
# Appel LLM et verification
# --------------------------------------------------------------------------- #
def _appeler_llm(
    prompt: str, *, settings: Settings | None, session: llm.SessionLLM | None, trace: dict | None
) -> AnalyseBesoin:
    """Seul appel au LLM de l'Analyste (remplace par les tests)."""
    return llm.generer_structure(prompt, AnalyseBesoin, settings=settings, session=session,
                                 trace=trace)


def _cle(dico: DataDictionary, terme: str, *, mesure: bool) -> str | None:
    cle = dico.resolve(terme.strip())
    if cle is None:
        return None
    ok = dico.get_mesure(cle) is not None if mesure else dico.get_dimension(cle) is not None
    return cle if ok else None


_RE_COLONNE = re.compile(r"'[^']+'\[([^\]]+)\]")
#: "repartition des clients" : le nombre de clients, meme si le LLM l'oublie
_RE_REPARTITION = re.compile(
    r"\b(repartition|distribution) (des |de nos |de )?clients?\b"
    r"|\b(breakdown|distribution|split) of (our |the )?customers?\b"
)
#: mots qui situent le besoin dans le temps (texte normalise) ; sans eux, "evolution
#: selon X" decrit X et un axe de type date n'est pas demande
_RE_TEMPS = re.compile(
    r"\b(dates?|jours?|quotidien\w*|semaines?|hebdomadaires?|mois|mensuel\w*|trimestr\w*|"
    r"annees?|ans|annuel\w*|periodes?|temps|historique|tendances?|chronologi\w*|depuis|"
    r"inscriptions?|(19|20)\d\d|"
    # besoin en anglais
    r"days?|daily|weeks?|weekly|months?|monthly|quarters?|quarterly|years?|yearly|"
    r"annual\w*|period\w*|time|trends?|since|history|signups?|over time)\b"
)
_RE_COMPTAGE = re.compile(r"^\s*COUNTROWS\s*\(\s*'[^']+'\s*\)\s*$", re.IGNORECASE)


def mesure_comptage(dico: DataDictionary) -> str | None:
    """La mesure qui compte les lignes de la table (COUNTROWS('Table')), sinon None."""
    return next((m.cle for m in dico.mesures if _RE_COMPTAGE.match(m.definition_dax)), None)


def _moyenne_de_l_axe(dico: DataDictionary, cle: str, axes: list[str]) -> str | None:
    """L'axe dont la mesure n'agrege que la colonne (moyenne de X par X : chaque
    point vaut sa propre valeur), sinon None."""
    mesure = dico.get_mesure(cle)
    if mesure is None:
        return None
    colonnes = set(_RE_COLONNE.findall(mesure.definition_dax))
    return next((a for a in axes if colonnes == {a}), None)


def _est_date(dico: DataDictionary, cle: str) -> bool:
    d = dico.get_dimension(cle)
    return d is not None and d.type == "date"


def _cle_quelconque(dico: DataDictionary, terme: str) -> str | None:
    return _cle(dico, terme, mesure=True) or _cle(dico, terme, mesure=False)


def verifier_analyse(analyse: AnalyseBesoin, dico: DataDictionary,
                     besoin: str = "") -> ResultatAnalyse:
    """Garde-fou : cles ramenees a leur forme canonique, cles inconnues ecartees,
    2 ambiguites au plus, hypothese toujours parmi les options ; une ambiguite dont le
    rapport montre deja toutes les options est retiree ; 3 hypotheses au plus, chacune
    vers une cle montree, et seulement si le dictionnaire ne tranche pas deja ;
    "repartition des clients" dans `besoin` ajoute la mesure de comptage ; un axe de
    type date est retire quand `besoin` ne cite aucune periode et qu'un autre axe porte
    l'analyse ("evolution du taux selon X" decrit X)."""
    ecartees: list[str] = []

    def cles(termes: list[str], *, mesure: bool) -> list[str]:
        retenues: list[str] = []
        for t in termes:
            cle = _cle(dico, t, mesure=mesure)
            if cle is None:
                ecartees.append(t)
            elif cle not in retenues:
                retenues.append(cle)
        return retenues

    proposees = cles(analyse.mesures, mesure=True)
    axes = cles(analyse.axes, mesure=False)
    axes_retires = []
    if besoin and not _RE_TEMPS.search(normaliser(besoin)) \
            and any(not _est_date(dico, a) for a in axes):
        axes_retires = [f"{a} (date : le besoin ne cite aucune periode)"
                        for a in axes if _est_date(dico, a)]
        axes = [a for a in axes if not _est_date(dico, a)]
    mesures, retirees = [], []
    for cle in proposees:
        axe = _moyenne_de_l_axe(dico, cle, axes)
        if axe is None:
            mesures.append(cle)
        else:
            retirees.append(f"{cle} (n'agrege que l'axe {axe})")
    ajoutees = []
    comptage = mesure_comptage(dico)
    if comptage and comptage not in mesures and _RE_REPARTITION.search(normaliser(besoin)):
        mesures.append(comptage)
        ajoutees.append(f"{comptage} (« repartition des clients »)")
    montrees = set(mesures) | set(axes)
    ambiguites = []
    for a in analyse.ambiguites[:MAX_QUESTIONS]:
        options = [o.strip() for o in a.options if o.strip()][:MAX_OPTIONS]
        if len(options) < 2 or not a.question.strip():
            continue
        if all(_cle_quelconque(dico, o) in montrees for o in options):
            continue  # le rapport montre deja chaque option : rien a choisir
        hypothese = a.hypothese.strip()
        if hypothese not in options:
            hypothese = options[0]
        ambiguites.append(Ambiguite(question=a.question.strip(), options=options,
                                    hypothese=hypothese))
    hypotheses: list[Hypothese] = []
    for h in analyse.hypotheses:
        terme, choix = h.terme.strip(), _cle_quelconque(dico, h.choix)
        if not terme or choix is None:
            if h.choix.strip():
                ecartees.append(h.choix.strip())
            continue
        if choix not in montrees or dico.resolve(terme) == choix:
            continue  # cle absente du rapport, ou mots deja nommes par le dictionnaire
        if any(x.terme == terme for x in hypotheses):
            continue
        hypotheses.append(Hypothese(terme=terme, choix=choix))
    propre = AnalyseBesoin(
        mesures=mesures,
        axes=axes,
        restrictions=[r.strip() for r in analyse.restrictions if r.strip()],
        ambiguites=ambiguites,
        hypotheses=hypotheses[:MAX_HYPOTHESES],
    )
    return ResultatAnalyse(propre, ecartees, retirees, ajoutees, axes_retires)


def analyser(
    besoin: str,
    dico: DataDictionary,
    *,
    settings: Settings | None = None,
    session: llm.SessionLLM | None = None,
    trace: dict | None = None,
) -> ResultatAnalyse:
    """Analyse le besoin (un appel LLM). Leve llm.AppelLLMError en cas d'echec."""
    brute = _appeler_llm(prompt_analyste(besoin, dico), settings=settings, session=session,
                         trace=trace)
    return verifier_analyse(brute, dico, besoin)


# --------------------------------------------------------------------------- #
# Questions / hypotheses
# --------------------------------------------------------------------------- #
#: (ambiguite, dictionnaire) -> option choisie ou texte libre ; "" = hypothese par defaut
Demander = Callable[[Ambiguite, DataDictionary], str]


def libelle_option(option: str, dico: DataDictionary) -> str:
    """Option lisible : la cle et son nom ("arpu (Revenu mensuel moyen)")."""
    m, d = dico.get_mesure(option), dico.get_dimension(option)
    if m is not None:
        return f"{option} ({m.nom})"
    if d is not None:
        return f"{option} ({d.libelle})"
    return option


def demander_terminal(ambiguite: Ambiguite, dico: DataDictionary) -> str:
    """Pose la question dans le terminal : numero d'option, texte libre, ou Entree
    pour l'hypothese par defaut."""
    print(f"\nQuestion de l'Analyste : {ambiguite.question}")
    for i, o in enumerate(ambiguite.options, start=1):
        defaut = "  (par defaut)" if o == ambiguite.hypothese else ""
        print(f"  {i}. {libelle_option(o, dico)}{defaut}")
    try:
        saisie = input("Votre choix (numero, texte, ou Entree) : ").strip()
    except EOFError:
        return ""
    if saisie.isdigit() and 1 <= int(saisie) <= len(ambiguite.options):
        return ambiguite.options[int(saisie) - 1]
    return saisie


def _ajuster(analyse: AnalyseBesoin, ambiguite: Ambiguite, choix: str, dico: DataDictionary) -> None:
    """Le choix fixe les cles : les options ecartees qui sont des cles sortent des
    mesures / axes attendus, l'option retenue y entre si c'est une cle."""
    for o in ambiguite.options:
        if o == choix:
            continue
        if o in analyse.mesures:
            analyse.mesures.remove(o)
        if o in analyse.axes:
            analyse.axes.remove(o)
    if dico.get_mesure(choix) is not None and choix not in analyse.mesures:
        analyse.mesures.append(choix)
    if dico.get_dimension(choix) is not None and choix not in analyse.axes:
        analyse.axes.append(choix)


def texte_hypothese(h: Hypothese, dico: DataDictionary) -> str:
    """Hypothese lisible : «fidelite» -> anciennete_moyenne (Anciennete moyenne)."""
    return f"«{h.terme}» -> {libelle_option(h.choix, dico)}"


def resoudre_ambiguites(
    etat: EtatAgent, dico: DataDictionary, demander: Demander | None = None
) -> None:
    """Pour chaque ambiguite de `etat.analyse` : question a l'utilisateur si
    `demander` est fourni, sinon hypothese explicite. Sans question, un choix entre
    mesures les montre toutes (le brouillon est relu : une mesure en trop se retire,
    une mesure manquante fausse le rapport). Met a jour l'etat."""
    analyse = etat.analyse
    if analyse is None:
        return
    etat.hypotheses.extend(texte_hypothese(h, dico) for h in analyse.hypotheses)
    for a in analyse.ambiguites:
        reponse = demander(a, dico).strip() if demander is not None else ""
        if reponse:
            etat.questions_reponses.append((a.question, libelle_option(reponse, dico)))
            choix = _cle(dico, reponse, mesure=True) or _cle(dico, reponse, mesure=False) or reponse
            etat.noter(AGENT, "demander_utilisateur", f"{a.question} -> {reponse}")
        elif demander is None and all(_cle(dico, o, mesure=True) for o in a.options):
            toutes = [_cle(dico, o, mesure=True) for o in a.options]
            for cle in toutes:
                if cle not in analyse.mesures:
                    analyse.mesures.append(cle)
            etat.hypotheses.append(
                f"{a.question} -> {', '.join(libelle_option(c, dico) for c in toutes)} "
                "(sans question : toutes les mesures proposees sont montrees)"
            )
            etat.noter(AGENT, "hypothese", f"{a.question} -> toutes : {', '.join(toutes)}")
            continue
        else:
            choix = a.hypothese
            prefixe = "sans reponse" if demander is not None else "sans question"
            etat.hypotheses.append(
                f"{a.question} -> {libelle_option(choix, dico)} ({prefixe}, hypothese par defaut)"
            )
            etat.noter(AGENT, "hypothese", f"{a.question} -> {choix}")
        _ajuster(analyse, a, choix, dico)


def texte_pour_concepteur(etat: EtatAgent, dico: DataDictionary | None = None) -> str:
    """Bloc ajoute au premier message du Concepteur ("" sans analyse). Avec `dico`,
    les axes ordonnes sont signales (line_chart)."""
    analyse = etat.analyse
    if analyse is None:
        return ""
    lignes = ["ANALYSE DU BESOIN (Analyste ; cles verifiees dans le dictionnaire) :"]
    lignes.append(f"- mesures attendues : {', '.join(analyse.mesures) or '(aucune)'}")
    lignes.append(f"- axes d'analyse : {', '.join(analyse.axes) or '(aucun : vue d ensemble)'}")
    ordonnes = [a for a in analyse.axes if dico is not None
                and (dim := dico.get_dimension(a)) is not None and outils.est_ordonnee(dim)]
    if ordonnes:
        lignes.append(f"- axes ordonnes : {', '.join(ordonnes)} -> line_chart (skill choix_visuel)")
    if len(analyse.axes) == 2:
        premier, second = sorted(analyse.axes, key=lambda a: a not in ordonnes)
        lignes.append(f"- deux axes : un seul visuel par mesure, axe {premier} et legende "
                      f"{second} (pas un visuel par axe)")
    if analyse.restrictions:
        lignes.append(f"- restrictions : {'; '.join(analyse.restrictions)}")
    for q, r in etat.questions_reponses:
        lignes.append(f"- reponse de l'utilisateur : {q} -> {r}")
    for h in etat.hypotheses:
        lignes.append(f"- hypothese : {h}")
    lignes.append("Chaque mesure attendue doit apparaitre dans un visuel, et chaque axe "
                  "dans au moins un visuel.")
    return "\n".join(lignes)
