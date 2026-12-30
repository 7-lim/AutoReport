"""Langue du besoin : les textes affiches du rapport suivent la langue du besoin.

Detection sans appel LLM ni dependance : on compte les mots outils francais et
anglais du texte. Un besoin en francais (le cas par defaut) ne change rien aux
prompts : ils restent identiques, octet pour octet, ce qui garde valides les
reponses enregistrees du harnais. Pour une autre langue, `consigne_langue` donne
une ligne a ajouter au prompt.
"""

from __future__ import annotations

import re

from nlu.dictionary import normaliser

FRANCAIS = "fr"
ANGLAIS = "en"
AUTRE = "autre"

#: mots outils frequents, apres normalisation (minuscules, sans accents)
_MOTS_FR = frozenset({
    "le", "la", "les", "des", "du", "de", "un", "une", "et", "ou", "par", "pour", "avec",
    "sur", "dans", "selon", "nos", "notre", "leur", "leurs", "quel", "quels", "quelle",
    "quelles", "est", "sont", "qui", "que", "ce", "ces", "au", "aux", "entre", "chaque",
    "taux", "nombre", "moyen", "moyenne", "clients", "afficher", "montrer", "comparer",
})
_MOTS_EN = frozenset({
    "the", "of", "and", "or", "by", "per", "for", "with", "in", "our", "their",
    "what", "which", "is", "are", "who", "that", "this", "these", "each", "across",
    "between", "show", "display", "compare", "rate", "number", "average", "customers",
    "how", "over", "from", "to", "an",
})
#: mots outils d'autres langues a ecriture latine (espagnol, allemand, italien...)
_MOTS_AUTRES = frozenset({
    "el", "los", "las", "por", "para", "con", "del", "una", "nuestros", "cada", "tasa",
    "und", "der", "die", "das", "mit", "nach", "pro", "ein", "eine", "kunden",
    "gli", "della", "dei", "di", "nostri", "ogni", "tasso",
})
#: lettres qui ne sont ni francaises ni anglaises (cyrillique, arabe, CJK...)
_RE_AUTRE_ECRITURE = re.compile(r"[^\x00-\u024f\s\d\W]")

#: nom de la langue dans la consigne
_NOMS = {ANGLAIS: ("anglais", "en anglais")}


def detecter_langue(texte: str) -> str:
    """'fr', 'en' ou 'autre'. En cas de doute (texte court, aucun indice), 'fr' :
    c'est le comportement historique du projet."""
    if _RE_AUTRE_ECRITURE.search(texte or ""):
        return AUTRE
    mots = re.findall(r"[a-z]+", normaliser(texte or ""))
    fr = sum(m in _MOTS_FR for m in mots)
    en = sum(m in _MOTS_EN for m in mots)
    autres = sum(m in _MOTS_AUTRES for m in mots)
    if autres and autres >= max(fr, en):
        return AUTRE
    if en > fr:
        return ANGLAIS
    return FRANCAIS


def consigne_langue(texte: str) -> str:
    """Ligne a ajouter au prompt quand `texte` n'est pas en francais ; "" sinon
    (le prompt reste alors inchange)."""
    langue = detecter_langue(texte)
    if langue == FRANCAIS:
        return ""
    nom, en_nom = _NOMS.get(langue, ("celle du besoin", "dans la langue du besoin"))
    return (
        f"LANGUE DU RAPPORT : {nom}. Ecris {en_nom} tous les textes affiches ou lus par "
        "l'utilisateur (titre du rapport, reformulation, titres des visuels, questions, "
        "hypotheses), meme si une consigne ou un outil dit \"en francais\". Les cles et "
        "les noms de champs restent ceux du dictionnaire, sans traduction.\n\n"
    )


def consigne_langue_mesures(noms_mesures: list[str]) -> str:
    """Ligne a ajouter au prompt de l'agent des mesures : les mesures proposees
    vivent dans le modele, a cote des autres, donc leurs noms suivent la langue
    des mesures existantes du modele. "" si elles sont en francais (ou absentes)."""
    langue = detecter_langue(" ; ".join(noms_mesures))
    if langue == FRANCAIS:
        return ""
    nom, en_nom = _NOMS.get(langue, ("celle du modele", "dans la langue du modele"))
    return (
        f"LANGUE DES MESURES : {nom}. Ecris {en_nom} le nom et la description de chaque "
        "mesure proposee, comme les mesures existantes du modele, meme si une consigne "
        "dit \"en francais\".\n\n"
    )
