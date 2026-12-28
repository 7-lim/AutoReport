"""Le modele semantique Power BI comme source de verite, sans dictionnaire JSON.

    charger_modele("demo-autoReport2/TelecomChurn.SemanticModel")

Lit le dossier <Nom>.SemanticModel/ (TMDL, format PBIP) et produit le meme
`DataDictionary` que les agents utilisent avec un dictionnaire JSON. Deterministe,
aucun appel LLM, aucun acces aux donnees : seule la structure du modele est lue.

Ce que le modele donne : tables, colonnes et leur type, mesures (nom reel, DAX,
format), relations, et ce que l'equipe y a ecrit : descriptions (///) et synonymes
Q&A. Ce qu'il ne donne pas : les valeurs des colonnes (le modele ne contient pas de
donnees). Si l'utilisateur passe les CSV source, ils sont profiles localement pour
les types et les valeurs (jamais envoyes au LLM ; seules les valeurs distinctes des
colonnes categorielles entrent dans le dictionnaire, comme avant).

Les objets masques (isHidden) et les tables de dates automatiques de Power BI sont
ignores.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from nlu.dictionary import DataDictionary, _construire, normaliser

#: une colonne categorielle au-dela de ce nombre de valeurs n'en liste aucune
MAX_VALEURS = 50
#: longueur maximale du DAX recopie dans la description d'une mesure
MAX_DAX_DESCRIPTION = 200

_RE_IDENTIFIANT = re.compile(
    r"(^|_)(id|ids|key|cle|code_postal|postal_code|zip|zipcode|zip_code|pincode|"
    r"identifiant|numero|num_client)($|_)"
)
_RE_BOOLEEN = re.compile(r"^(is|has|est|a|flag)_|(^|_)(churn|flag|resilie)($|_)")
_RE_MONTANT = re.compile(
    r"(salary|salaire|amount|montant|revenue|revenu|price|prix|cost|cout|charges?|"
    r"total|sales|ventes|profit|marge|margin|duree|duration|data_used|ratio)"
)
_RE_POURCENTAGE = re.compile(r"^(taux|part|pourcentage|ratio|proportion|%)\b|%")


@dataclass(frozen=True)
class ModeleCharge:
    """Le modele lu : dictionnaire pour les agents, champs reels pour le binding."""

    dico: DataDictionary
    champs: list[str]
    nom: str
    source: Path


# --------------------------------------------------------------------------- #
# Noms
# --------------------------------------------------------------------------- #
def _sans_accents(texte: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", texte) if not unicodedata.combining(c))


def cle_de(nom: str) -> str:
    """Cle technique d'une mesure : 'Taux de resiliation' -> 'taux_de_resiliation'."""
    nom = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", _sans_accents(nom))
    return re.sub(r"[^0-9A-Za-z]+", "_", nom).strip("_").lower() or "mesure"


def libelle_de(nom: str) -> str:
    """Libelle lisible d'une colonne : 'telecom_partner' -> 'Telecom partner'."""
    mots = [m for m in re.split(r"[_\s]+", re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", nom)) if m]
    if not mots:
        return nom
    return " ".join([mots[0].capitalize(), *(m.lower() for m in mots[1:])])


# --------------------------------------------------------------------------- #
# Types
# --------------------------------------------------------------------------- #
def type_colonne(col, profil=None) -> str:
    """Type du dictionnaire (date, booleen, identifiant, categoriel, numerique_discret,
    numerique_continu) d'une colonne du modele, avec son profil CSV s'il existe."""
    type_donnee = (col.type_donnee or "").lower()
    nom = cle_de(col.nom)
    if type_donnee in ("datetime", "date"):
        return "date"
    if type_donnee == "boolean":
        return "booleen"
    if _RE_IDENTIFIANT.search(nom):
        return "identifiant"
    if profil is not None and profil.nature:
        return profil.nature
    if _RE_BOOLEEN.search(nom):
        return "booleen"
    if type_donnee == "string":
        return "categoriel"
    if type_donnee in ("double", "decimal"):
        return "numerique_continu"
    if type_donnee == "int64":
        return "numerique_continu" if _RE_MONTANT.search(nom) else "numerique_discret"
    return "categoriel"


def type_mesure(nom: str, format_: str | None) -> str:
    f = (format_ or "").strip()
    if "%" in f or _RE_POURCENTAGE.search(normaliser(nom)):
        return "pourcentage"
    if any(s in f for s in ("€", "$", "£")):
        return "monetaire"
    if f in {"0", "#,0", "#0"}:
        return "entier"
    return "decimal"


def _dax_compact(expression: str) -> str:
    dax = " ".join(expression.split())
    return dax if len(dax) <= MAX_DAX_DESCRIPTION else dax[:MAX_DAX_DESCRIPTION - 1] + "…"


# --------------------------------------------------------------------------- #
# Conversion
# --------------------------------------------------------------------------- #
def _cote_un(inv) -> dict[str, str]:
    """Colonne de jointure -> table du cote 'un' de sa relation (la table de
    dimension), pour ne garder qu'une colonne quand le nom existe dans deux tables."""
    cote: dict[str, str] = {}
    for r in inv.relations:
        if r.colonne_de != r.colonne_vers:
            continue
        if r.cardinalite == "plusieurs-vers-un":
            cote.setdefault(r.colonne_vers, r.table_vers)
        elif r.cardinalite == "un-vers-plusieurs":
            cote.setdefault(r.colonne_de, r.table_de)
        else:  # un-vers-un : la table qui porte les mesures, sinon la cible
            cote.setdefault(r.colonne_vers, r.table_vers)
    return cote


def brut_depuis_inventaire(inv, profils: dict | None = None) -> dict:
    """Dictionnaire au format JSON (version 3) construit depuis l'inventaire du modele."""
    profils = profils or {}
    cote_un = _cote_un(inv)
    tables_mesures = {t.nom for t in inv.tables if t.mesures}

    dimensions: list[dict] = []
    vues: set[str] = set()
    colonnes = [(t, c) for t in inv.tables for c in t.colonnes if not c.masquee]
    for t, c in colonnes:
        doublon = sum(1 for _, c2 in colonnes if c2.nom == c.nom) > 1
        if doublon and cote_un.get(c.nom, t.nom) != t.nom:
            continue  # gardee dans la table du cote 'un'
        if c.nom in vues:
            continue
        vues.add(c.nom)
        profil = (profils.get(t.nom).colonnes.get(c.nom) if profils.get(t.nom) else None)
        type_ = type_colonne(c, profil)
        d: dict = {
            "table": t.nom,
            "champ": c.nom,
            "libelle": libelle_de(c.nom),
            "type": type_,
            "description": c.description or f"Colonne {c.nom} de la table {t.nom}.",
            "derive": c.calculee,
        }
        if c.calculee and c.expression:
            d["definition_dax"] = c.expression
        synonymes = inv.synonymes.get((t.nom, c.nom))
        if synonymes:
            d["synonymes"] = [s for s in synonymes if normaliser(s) != normaliser(c.nom)]
        if profil is not None and type_ in ("categoriel", "booleen") \
                and 0 < len(profil.valeurs_distinctes) <= MAX_VALEURS:
            d["valeurs"] = [{"source": v, "libelle": v} for v in profil.valeurs_distinctes]
        dimensions.append(d)

    mesures: list[dict] = []
    cles: set[str] = {d["champ"] for d in dimensions}
    for t in inv.tables:
        for m in t.mesures:
            if m.masquee:
                continue
            cle = cle_de(m.nom)
            if cle in cles:
                cle = f"{cle}_mesure"
            cles.add(cle)
            entree: dict = {
                "table": t.nom,
                "cle": cle,
                "nom": m.nom,
                "type": type_mesure(m.nom, m.format),
                "format": m.format or "",
                "description": m.description or f"Mesure du modele : {_dax_compact(m.expression)}",
                "definition_dax": m.expression,
                "alias": [m.nom],
            }
            synonymes = inv.synonymes.get((t.nom, m.nom))
            if synonymes:
                entree["synonymes"] = [s for s in synonymes if normaliser(s) != normaliser(m.nom)]
            mesures.append(entree)

    cote_many = {r.table_de for r in inv.relations if r.cardinalite != "un-vers-un"}
    return {
        "version": "3.0.0",
        "source": "modele_semantique",
        "modele_semantique": {
            "nom": inv.nom,
            "source": "tmdl",
            "tables": [
                {"nom": t.nom,
                 "role": "fait" if (t.nom in tables_mesures or t.nom in cote_many) else "dimension",
                 **({"description": t.description} if t.description else {})}
                for t in inv.tables
            ],
            "relations": [
                {"de": r.table_de, "colonne_de": r.colonne_de, "vers": r.table_vers,
                 "colonne_vers": r.colonne_vers, "cardinalite": r.cardinalite,
                 "direction": r.direction, "active": r.active}
                for r in inv.relations
            ],
        },
        "dimensions": dimensions,
        "mesures": mesures,
    }


def champs_du_modele(inv) -> list[str]:
    """Champs reels pour le binding : colonnes visibles et noms reels des mesures."""
    champs: list[str] = []
    for t in inv.tables:
        champs += [c.nom for c in t.colonnes if not c.masquee and c.nom not in champs]
        champs += [m.nom for m in t.mesures if not m.masquee and m.nom not in champs]
    return champs


def charger_modele(chemin: str | Path, *, csv: dict[str, str | Path] | None = None) -> ModeleCharge:
    """Lit le modele (dossier <Nom>.SemanticModel) ; `csv` : table -> CSV source,
    facultatif, profile localement pour les types et les valeurs."""
    from dictionary_builder.model_reader import lire_modele

    chemin = Path(chemin)
    inv = lire_modele(chemin)
    if not inv.tables:
        raise ValueError(f"Aucune table lisible dans le modele : {chemin}")
    profils = None
    if csv:
        from dictionary_builder.profiler import profiler_tables

        inconnues = sorted(set(csv) - set(inv.noms_tables()))
        if inconnues:
            raise ValueError(f"CSV pour des tables absentes du modele : {', '.join(inconnues)} "
                             f"(tables : {', '.join(inv.noms_tables())})")
        profils = profiler_tables(csv)
    nom = inv.nom or chemin.name.removesuffix(".SemanticModel")
    return ModeleCharge(dico=_construire(brut_depuis_inventaire(inv, profils)),
                        champs=champs_du_modele(inv), nom=nom, source=chemin)
