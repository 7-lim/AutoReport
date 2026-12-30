"""Agent des mesures : propose le DAX des mesures que le besoin demande et que le
dictionnaire n'a pas (--mesures).

    besoin (+ rapport produit) -> un appel LLM (sortie structuree PropositionsMesures)
        -> controles deterministes (gratuits) : cle et nom nouveaux, references DAX
           connues du dictionnaire, valeurs comparees connues, syntaxe minimale
        -> validation sur le modele (optionnelle, serveur MCP Power BI Modeling,
           operation Validate : aucune donnee renvoyee)
        -> erreurs ? un appel de correction, tant que le budget le permet

Les mesures proposees ne vont JAMAIS dans le rapport ni dans le modele : elles sont
ecrites dans `<Nom>.mesures_proposees.md` pour relecture par l'equipe Power BI. Le
rapport reste construit avec les seules mesures du dictionnaire (invariant 2).
Le LLM ne recoit que le besoin et le dictionnaire (noms, types, valeurs, DAX des
mesures existantes), jamais de donnees ; il ne voit pas les outils du serveur MCP.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field

from pydantic import BaseModel, Field

from nlu import llm
from nlu.config import Settings
from nlu.dictionary import DataDictionary, normaliser
from nlu.langue import consigne_langue_mesures
from nlu.schema import RapportSpec

AGENT = "mesures"

#: propositions gardees au plus
MAX_PROPOSITIONS = 3
#: longueur maximale d'une expression DAX
MAX_LONGUEUR_DAX = 2000

STATUT_VALIDEE = "validee"
STATUT_NON_VALIDEE = "non_validee"
STATUT_REFUSEE = "refusee"

LIBELLES_STATUT = {
    STATUT_VALIDEE: "validée sur le modèle",
    STATUT_NON_VALIDEE: "non validée sur le modèle (contrôles du dictionnaire passés)",
    STATUT_REFUSEE: "refusée",
}


class PropositionMesure(BaseModel):
    """Une mesure DAX proposee pour relecture humaine."""

    cle: str = Field(description="Cle nouvelle en snake_case, ex. part_contrats_mensuels.")
    nom: str = Field(description="Nom d'affichage nouveau, en francais, ex. Part des "
                     "contrats mensuels.")
    expression_dax: str = Field(description="Expression DAX de la mesure, sans 'Nom ='.")
    format: str = Field(description="Format d'affichage, ex. 0.0% ou #,0.")
    description: str = Field(description="Ce que mesure la mesure, une phrase en francais.")
    notion: str = Field(description="La partie du besoin que la mesure couvre, citee.")
    table: str = Field(default="", description="Modele a plusieurs tables : la table ou "
                       "ranger la mesure (celle des colonnes agregees) ; vide = table "
                       "principale.")


class PropositionsMesures(BaseModel):
    """Sortie de l'agent des mesures."""

    mesures: list[PropositionMesure] = Field(
        description="0 a 3 mesures ; vide si les mesures existantes couvrent le besoin."
    )


@dataclass
class MesureProposee:
    proposition: PropositionMesure
    statut: str
    erreurs: list[str] = field(default_factory=list)


@dataclass
class ResultatMesures:
    mesures: list[MesureProposee] = field(default_factory=list)
    appels: int = 0
    max_appels: int | None = None
    #: modeles ayant repondu, dans l'ordre
    modeles: list[str] = field(default_factory=list)
    #: "non demandee", "ok (<instance>)" ou "indisponible : <raison>"
    validation_modele: str = "non demandee"
    erreur_llm: str | None = None
    jetons: llm.Jetons = field(default_factory=llm.Jetons)
    #: (etape, resultat) pour les etapes de l'agent dans la trace
    evenements: list[tuple[str, str]] = field(default_factory=list)

    @property
    def retenues(self) -> list[MesureProposee]:
        return [m for m in self.mesures if m.statut != STATUT_REFUSEE]


class ValidationIndisponible(Exception):
    """Validation sur le modele impossible (serveur absent, licence, instance)."""


#: valide des propositions sur le modele : cle -> message d'erreur (None = valide).
#: Leve ValidationIndisponible si le modele ne peut pas etre interroge.
ValideurDax = Callable[[list[PropositionMesure]], dict[str, str | None]]


# --------------------------------------------------------------------------- #
# Contexte du dictionnaire
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class StructureModele:
    """Tables du modele et leurs colonnes connues, table principale, relations."""

    tables: dict[str, frozenset[str]]
    principale: str
    relations: tuple[str, ...] = ()

    @property
    def multi(self) -> bool:
        return len(self.tables) > 1

    def table_de(self, colonne: str) -> str | None:
        """Table d'une colonne (la principale d'abord), sinon None."""
        if colonne in self.tables.get(self.principale, ()):
            return self.principale
        return next((t for t, cols in self.tables.items() if colonne in cols), None)


_RE_COMPTAGE = re.compile(r"^\s*COUNTROWS\s*\(\s*'([^']+)'\s*\)\s*$", re.IGNORECASE)


def _texte_relation(r: dict) -> str:
    details = [str(r.get("cardinalite") or "plusieurs-vers-un")]
    if r.get("direction") == "bidirectionnelle":
        details.append("bidirectionnelle")
    if r.get("active") is False:
        details.append("inactive")
    return (f"{_quote(str(r['de']))}[{r['colonne_de']}] -> "
            f"{_quote(str(r['vers']))}[{r['colonne_vers']}] ({', '.join(details)})")


def structure_modele(dico: DataDictionary) -> StructureModele:
    """Une table (dictionnaire v2 : `modele_semantique.table`) ou plusieurs (v3 :
    `tables` + `relations`, chaque dimension portant sa table). La table principale
    est celle de la mesure de comptage (COUNTROWS), sinon la premiere table de faits."""
    ms = dico.modele_semantique or {}
    noms = [str(t["nom"]) for t in ms.get("tables", []) if isinstance(t, dict) and t.get("nom")]
    if len(noms) <= 1:
        table = str(ms.get("table") or (noms[0] if noms else "") or "Table")
        return StructureModele({table: frozenset(colonnes_modele(dico))}, table)
    colonnes: dict[str, set[str]] = {n: set() for n in noms}
    for d in dico.dimensions:
        if d.table in colonnes:
            colonnes[d.table].add(d.champ)
            colonnes[d.table].update(d.colonnes_sources)
    comptage = next((m.table for m in dico.mesures
                     if m.table in colonnes and _RE_COMPTAGE.match(m.definition_dax)), None)
    faits = next((str(t["nom"]) for t in ms["tables"]
                  if isinstance(t, dict) and t.get("role") == "fait" and t.get("nom")), None)
    relations = tuple(_texte_relation(r) for r in ms.get("relations", [])
                      if isinstance(r, dict) and {"de", "colonne_de", "vers", "colonne_vers"} <= set(r))
    return StructureModele({n: frozenset(c) for n, c in colonnes.items()},
                           comptage or faits or noms[0], relations)


def table_modele(dico: DataDictionary) -> str:
    """Table principale du modele (la seule d'un modele a une table)."""
    return structure_modele(dico).principale


def table_rangement(p: PropositionMesure, structure: StructureModele) -> str:
    """Table ou creer la mesure : celle proposee si le modele la connait, sinon la
    table principale."""
    t = p.table.strip()
    return t if structure.multi and t in structure.tables else structure.principale


def colonnes_modele(dico: DataDictionary) -> set[str]:
    """Colonnes connues : champs des dimensions (colonnes calculees comprises) et
    colonnes sources des mesures et dimensions."""
    colonnes = {d.champ for d in dico.dimensions}
    for concept in (*dico.dimensions, *dico.mesures):
        colonnes.update(concept.colonnes_sources)
    return colonnes


def _quote(table: str) -> str:
    return "'" + table.replace("'", "''") + "'"


def _ligne_colonne(table: str, d) -> str:
    ligne = f"- {table}[{d.champ}] ({d.type}{', colonne calculee' if d.derive else ''})"
    if d.valeurs:
        ligne += " valeurs : " + ", ".join(f'"{v.source}"' for v in d.valeurs)
    return ligne


def contexte_dictionnaire(dico: DataDictionary) -> str:
    """Colonnes (type, valeurs stockees) et mesures existantes (nom, DAX) ; avec
    plusieurs tables : les colonnes par table et les relations."""
    structure = structure_modele(dico)
    if not structure.multi:
        table = _quote(structure.principale)
        lignes = [f"TABLE : {table}", "COLONNES :"]
        lignes += [_ligne_colonne(table, d) for d in dico.dimensions]
        autres = sorted(colonnes_modele(dico) - {d.champ for d in dico.dimensions})
        for c in autres:
            lignes.append(f"- {table}[{c}] (technique)")
        lignes.append("MESURES EXISTANTES (a reutiliser par leur nom entre crochets) :")
        for m in dico.mesures:
            lignes.append(f"- [{m.nom}] (cle {m.cle}) = {m.definition_dax}")
        return "\n".join(lignes)
    lignes = ["TABLES ET COLONNES (chaque colonne avec SA table) :"]
    for t, cols in structure.tables.items():
        q = _quote(t)
        principale = " (table principale)" if t == structure.principale else ""
        lignes.append(f"TABLE {q}{principale} :")
        dims = [d for d in dico.dimensions if d.table == t]
        lignes += [_ligne_colonne(q, d) for d in dims]
        for c in sorted(cols - {d.champ for d in dims}):
            lignes.append(f"- {q}[{c}] (technique)")
    if structure.relations:
        lignes.append("RELATIONS (table 'plusieurs' -> table 'un') :")
        lignes += [f"- {r}" for r in structure.relations]
    lignes.append("MESURES EXISTANTES (a reutiliser par leur nom entre crochets) :")
    for m in dico.mesures:
        rangee = f", table {_quote(m.table)}" if m.table else ""
        lignes.append(f"- [{m.nom}] (cle {m.cle}{rangee}) = {m.definition_dax}")
    return "\n".join(lignes)


# --------------------------------------------------------------------------- #
# Prompts
# --------------------------------------------------------------------------- #
ROLE = """\
Tu es l'agent des mesures d'une equipe qui produit des rapports Power BI. Tu proposes
le DAX des mesures que le besoin demande et que le modele n'a pas encore. L'equipe
Power BI relira chaque proposition avant de la creer : tu ne modifies rien.
"""

CONSIGNES = """\
CONSIGNES
1. Propose une mesure seulement pour une notion du besoin qu'AUCUNE mesure existante ne
   couvre (meme sous un autre nom). Si tout est couvert, renvoie une liste vide.
   3 mesures au plus.
   Un axe d'analyse ("par contrat", "selon l'anciennete") ne fait pas une nouvelle
   mesure : le visuel decoupe deja la mesure existante. "Taux de resiliation par
   contrat" = [Taux de resiliation] decoupe par contrat : rien a proposer. Le nom et
   la cle d'une mesure ne citent jamais d'axe.
   "X et Y" cite deux notions : si chacune a sa mesure, rien a proposer. Ne fusionne
   jamais deux mesures existantes en une nouvelle.
2. Une mesure, pas une colonne calculee : un resultat agrege (compte, somme, moyenne,
   taux, part). Une tranche ou une categorie n'est pas une mesure.
3. Colonnes toujours qualifiees par la table : 'Table'[colonne]. Une mesure existante
   se reutilise par son nom d'affichage entre crochets : [Nombre de clients].
   N'utilise que les colonnes et mesures listees ci-dessous.
4. Pour un taux ou une part : DIVIDE(numerateur, denominateur), jamais "/".
5. Les valeurs comparees sont les valeurs stockees listees ("Oui", "Mensuel"...).
6. cle : snake_case, nouvelle. nom : nom d'affichage en francais, nouveau.
   format : 0.0% pour un taux, #,0 pour un compte, #,0.00 EUR pour un montant.
7. Expression seule, sans "Nom =", sans DEFINE ni EVALUATE.
"""

#: ajoutee seulement pour un modele a plusieurs tables (un modele a une table garde
#: le meme prompt : memes enregistrements, meme cache de jetons)
CONSIGNES_MULTI_TABLES = """\
8. Plusieurs tables : qualifie chaque colonne par SA table, celle listee ci-dessous.
   table = la table ou ranger la mesure : celle des colonnes agregees, sinon la table
   principale. Une mesure peut agreger une autre table : les relations listees
   propagent les filtres (une mesure sur une table se decoupe par les colonnes d'une
   table reliee). RELATED seulement dans un iterateur (SUMX...), du cote 'plusieurs'
   vers le cote 'un'.
"""


def prompt_mesures(besoin: str, dico: DataDictionary, spec: RapportSpec | None = None) -> str:
    """Prompt de l'agent. Le besoin vient en dernier (debut identique d'un besoin a
    l'autre : cache des jetons chez Groq)."""
    rapport = ""
    if spec is not None and spec.kpis:
        noms = [dico.get_mesure(k).nom if dico.get_mesure(k) else k for k in spec.kpis]
        rapport = ("LE RAPPORT MONTRE DEJA (mesures existantes) : "
                   + ", ".join(noms) + "\n\n")
    multi = CONSIGNES_MULTI_TABLES if structure_modele(dico).multi else ""
    return (
        f"{ROLE}\n{CONSIGNES}{multi}\n"
        "MODELE (source de verite) :\n"
        f"{contexte_dictionnaire(dico)}\n\n"
        f"{rapport}"
        f"{consigne_langue_mesures([m.nom for m in dico.mesures])}"
        f'BESOIN METIER :\n"""{besoin.strip()}"""'
    )


def _dump(p: PropositionMesure) -> dict:
    """Proposition pour le prompt de correction, sans `table` quand elle est vide."""
    d = p.model_dump()
    if not d.get("table"):
        d.pop("table", None)
    return d


def prompt_correction(prompt: str, mesures: list[MesureProposee]) -> str:
    """Le prompt initial, les propositions precedentes et leurs erreurs."""
    precedentes = json.dumps(
        {"mesures": [_dump(m.proposition) for m in mesures]}, ensure_ascii=False, indent=1
    )
    erreurs = []
    for m in mesures:
        for e in m.erreurs:
            erreurs.append(f"- {m.proposition.cle} : {e}")
    return (
        f"{prompt}\n\n"
        "TES PROPOSITIONS PRECEDENTES :\n"
        f"{precedentes}\n\n"
        "ERREURS A CORRIGER :\n"
        + "\n".join(erreurs)
        + "\n\nRenvoie toutes les mesures : les valides telles quelles, les autres "
        "corrigees, ou retirees si la notion est deja couverte."
    )


# --------------------------------------------------------------------------- #
# Controles deterministes
# --------------------------------------------------------------------------- #
_RE_CLE = re.compile(r"^[a-z][a-z0-9_]*$")
_RE_CHAINE = re.compile(r'"(?:[^"]|"")*"')
#: table quotee (espaces permis avant le crochet) ou nom nu colle au crochet
_TABLE = r"(?:'(?:[^']|'')+'\s*|\b[A-Za-z_][A-Za-z0-9_]*)"
_RE_QUALIFIEE = re.compile(rf"({_TABLE})\[([^\]]+)\]")
_RE_NUE = re.compile(r"\[([^\]]+)\]")
_RE_COMPARAISON = re.compile(rf'({_TABLE})\[([^\]]+)\]\s*(?:=|<>)\s*"((?:[^"]|"")*)"')
_RE_DANS = re.compile(rf"({_TABLE})\[([^\]]+)\]\s+IN\s*\{{([^}}]*)\}}", re.I)
_RE_NOM_EGAL = re.compile(r"^\s*(?:\[[^\]]+\]|[A-Za-z0-9_ \u00c0-\u00ff]+)\s*:?=(?!=)")
_RE_INTERDITS = re.compile(r"\b(DEFINE|EVALUATE)\b", re.I)


def _nom_table(brut: str) -> str:
    brut = brut.strip()
    if brut.startswith("'") and brut.endswith("'"):
        return brut[1:-1].replace("''", "'")
    return brut


def _sans_chaines(expr: str) -> str:
    return _RE_CHAINE.sub('""', expr)


_RE_RELATED = re.compile(r"\bRELATED\s*\(", re.IGNORECASE)
#: fonctions qui creent un contexte de ligne (RELATED y est permis)
_RE_ITERATEUR = re.compile(
    r"\b(?:SUMX|AVERAGEX|MINX|MAXX|COUNTX|COUNTAX|PRODUCTX|CONCATENATEX|RANKX|FILTER|"
    r"ADDCOLUMNS|SELECTCOLUMNS|GENERATE|GENERATEALL)\s*\(", re.IGNORECASE)


def _syntaxe(expr: str) -> list[str]:
    erreurs = []
    if expr.count('"') % 2:
        erreurs.append("guillemets non fermes")
    code = _sans_chaines(expr)
    profondeur = 0
    for c in code:
        profondeur += {"(": 1, ")": -1}.get(c, 0)
        if profondeur < 0:
            break
    if profondeur != 0:
        erreurs.append("parentheses non equilibrees")
    if code.count("[") != code.count("]"):
        erreurs.append("crochets non equilibres")
    if _RE_INTERDITS.search(code):
        erreurs.append("DEFINE / EVALUATE interdits : donner l'expression de la mesure seule")
    if _RE_NOM_EGAL.match(code) and not re.match(r"^\s*VAR\b", code, re.I):
        erreurs.append("donner l'expression seule, sans 'Nom ='")
    if _RE_RELATED.search(code) and not _RE_ITERATEUR.search(code):
        erreurs.append("RELATED demande un contexte de ligne (SUMX, FILTER...) : dans "
                       "CALCULATE, filtre directement la colonne de la table reliee, "
                       "ex. 'Table'[colonne] = \"valeur\"")
    return erreurs


def references_dax(expr: str) -> tuple[list[tuple[str, str]], list[str]]:
    """(colonnes qualifiees (table, colonne), references nues [X]) hors chaines."""
    code = _sans_chaines(expr)
    qualifiees = [(_nom_table(t), c.strip()) for t, c in _RE_QUALIFIEE.findall(code)]
    reste = _RE_QUALIFIEE.sub(" ", code)
    nues = [r.strip() for r in _RE_NUE.findall(reste)]
    return qualifiees, nues


def colonnes_utilisees(expr: str) -> list[str]:
    """Colonnes referencees par l'expression, dans l'ordre, sans doublon."""
    return list(dict.fromkeys(c for _, c in references_dax(expr)[0]))


def _valeurs(dico: DataDictionary, expr: str, structure: StructureModele) -> list[str]:
    erreurs = []
    comparees: list[tuple[str, str, str]] = []
    for t, col, val in _RE_COMPARAISON.findall(expr):
        comparees.append((_nom_table(t), col.strip(), val.replace('""', '"')))
    for t, col, liste in _RE_DANS.findall(expr):
        for val in re.findall(r'"((?:[^"]|"")*)"', liste):
            comparees.append((_nom_table(t), col.strip(), val.replace('""', '"')))
    for t, col, val in comparees:
        if structure.multi:
            d = next((x for x in dico.dimensions if x.champ == col and x.table == t), None)
        else:
            d = dico.get_dimension(col) if t == structure.principale else None
        if d is None or not d.valeurs:
            continue
        sources = [v.source for v in d.valeurs]
        if val in sources:
            continue
        par_libelle = next((v.source for v in d.valeurs if normaliser(v.libelle) == normaliser(val)), None)
        conseil = f' (valeur stockee : "{par_libelle}")' if par_libelle else ""
        erreurs.append(f'valeur "{val}" inconnue pour {col}{conseil} ; valeurs : '
                       + ", ".join(f'"{s}"' for s in sources))
    return erreurs


_RE_AXE = re.compile(r"\b(?:par|selon|suivant|by|per)\s+((?:[\w']+\s*){1,5})")


def _axe_cite(texte: str, dico: DataDictionary) -> str | None:
    """Dimension du dictionnaire citee comme axe ("par contrat") dans un nom ou une cle."""
    mots_brut = normaliser(texte.replace("_", " "))
    for m in _RE_AXE.finditer(mots_brut):
        mots = m.group(1).split()
        # "par type de contrat" : on essaie les suites de mots, puis chaque mot
        candidats = [" ".join(mots[:n]) for n in range(len(mots), 0, -1)]
        candidats += [" ".join(mots[i:]) for i in range(1, len(mots))]
        candidats += [re.sub(r"^(?:l|d|du|de|des|la|le|les)'?\s*", "", c) for c in candidats]
        for c in candidats:
            cle = dico.resolve(c)
            if cle is not None and dico.get_dimension(cle) is not None:
                return cle
    return None


def _dax_normalise(expr: str) -> str:
    return "".join(_sans_chaines(expr).split()).lower() + "|" + "|".join(
        _RE_CHAINE.findall(expr))


def verifier_proposition(
    p: PropositionMesure, dico: DataDictionary, *, deja: set[str] | None = None
) -> list[str]:
    """Erreurs deterministes d'une proposition ([] = elle passe). `deja` : cles et
    noms normalises des propositions precedentes du meme lot."""
    deja = deja if deja is not None else set()
    erreurs: list[str] = []
    structure = structure_modele(dico)
    table = structure.principale
    noms_tables = ", ".join(f"'{t}'" for t in structure.tables)
    noms_mesures = {m.nom: m.cle for m in dico.mesures}

    cle = p.cle.strip()
    if not _RE_CLE.match(cle):
        erreurs.append(f"cle {cle!r} : snake_case attendu (ex. part_contrats_mensuels)")
    elif dico.get_mesure(cle) is not None or dico.get_dimension(cle) is not None:
        erreurs.append(f"cle {cle!r} : existe deja dans le dictionnaire")
    elif cle in deja:
        erreurs.append(f"cle {cle!r} : proposee deux fois")
    nom = p.nom.strip()
    existante = dico.resolve(nom) if nom else None
    if not nom:
        erreurs.append("nom d'affichage vide")
    elif existante is not None:
        genre = "mesure" if dico.get_mesure(existante) else "dimension"
        erreurs.append(f"nom {nom!r} : designe deja la {genre} {existante} du dictionnaire ; "
                       "si elle couvre la notion, retire la proposition")
    elif normaliser(nom) in deja:
        erreurs.append(f"nom {nom!r} : propose deux fois")
    rangement = p.table.strip()
    if rangement and rangement not in structure.tables:
        if structure.multi:
            erreurs.append(f"table {rangement!r} inconnue ; tables du modele : {noms_tables}")
        else:
            erreurs.append(f"table {rangement!r} : la seule table est '{table}'")
    axe = _axe_cite(nom, dico) or _axe_cite(cle, dico)
    if axe is not None:
        erreurs.append(f"l'axe {axe} n'est pas une mesure : le visuel decoupe deja la mesure "
                       "par cet axe ; retire la proposition si une mesure existante couvre la "
                       "notion, sinon enleve l'axe du nom et de la cle")

    expr = p.expression_dax.strip()
    if not expr:
        return erreurs + ["expression DAX vide"]
    if len(expr) > MAX_LONGUEUR_DAX:
        return erreurs + [f"expression DAX trop longue ({len(expr)} caracteres, "
                          f"{MAX_LONGUEUR_DAX} au plus)"]
    erreurs += _syntaxe(expr)
    for m in dico.mesures:
        if m.definition_dax and _dax_normalise(m.definition_dax) == _dax_normalise(expr):
            erreurs.append(f"meme expression que la mesure existante {m.cle} ([{m.nom}]) : "
                           "retire la proposition")
    qualifiees, nues = references_dax(expr)
    for t, col in qualifiees:
        if t not in structure.tables:
            if structure.multi:
                erreurs.append(f"table '{t}' inconnue ; tables du modele : {noms_tables}")
            else:
                erreurs.append(f"table '{t}' inconnue : la seule table est '{table}'")
        elif col not in structure.tables[t] and col not in noms_mesures:
            ailleurs = structure.table_de(col)
            conseil = f" ; elle est dans la table '{ailleurs}'" if ailleurs else ""
            erreurs.append(f"colonne '{t}'[{col}] inconnue du dictionnaire{conseil}")
    for ref in nues:
        if ref in noms_mesures:
            continue
        sa_table = structure.table_de(ref)
        if sa_table is not None:
            erreurs.append(f"[{ref}] : qualifier la colonne, '{sa_table}'[{ref}]")
        elif dico.get_mesure(ref) is not None:
            erreurs.append(f"[{ref}] : une mesure se reference par son nom d'affichage, "
                           f"[{dico.get_mesure(ref).nom}]")
        else:
            erreurs.append(f"[{ref}] : ni une mesure existante ni une colonne du dictionnaire")
    erreurs += _valeurs(dico, expr, structure)
    if not qualifiees and not nues:
        erreurs.append("l'expression ne reference aucune colonne ni mesure du modele")
    return list(dict.fromkeys(erreurs))


def verifier_lot(propositions: list[PropositionMesure], dico: DataDictionary) -> list[MesureProposee]:
    """Controle deterministe d'un lot (MAX_PROPOSITIONS gardees au plus)."""
    deja: set[str] = set()
    resultat = []
    for p in propositions[:MAX_PROPOSITIONS]:
        erreurs = verifier_proposition(p, dico, deja=deja)
        deja.update({p.cle.strip(), normaliser(p.nom)})
        resultat.append(MesureProposee(p, STATUT_REFUSEE if erreurs else STATUT_NON_VALIDEE,
                                       erreurs))
    return resultat


# --------------------------------------------------------------------------- #
# Appel LLM et boucle
# --------------------------------------------------------------------------- #
def _appeler_llm(
    prompt: str, *, settings: Settings | None, session: llm.SessionLLM | None, trace: dict | None
) -> PropositionsMesures:
    """Seul appel au LLM de l'agent des mesures (remplace par les tests)."""
    return llm.generer_structure(prompt, PropositionsMesures, settings=settings,
                                 session=session, trace=trace)


def _nom_modele(trace_appel: dict) -> str | None:
    if not trace_appel.get("modele"):
        return None
    return f"{trace_appel.get('fournisseur')}:{trace_appel['modele']}"


def _bilan(mesures: list[MesureProposee]) -> str:
    if not mesures:
        return "aucune mesure manquante"
    refusees = [m for m in mesures if m.statut == STATUT_REFUSEE]
    texte = f"{len(mesures)} proposition(s) : " + ", ".join(m.proposition.cle for m in mesures)
    if not refusees:
        return texte + " ; controles ok"
    details = " ; ".join(f"{m.proposition.cle} : {m.erreurs[0][:120]}" for m in refusees)
    return f"{texte} ; {len(refusees)} avec erreurs ({details})"


def _valider_sur_modele(
    mesures: list[MesureProposee],
    valideur: ValideurDax,
    validees: dict[str, str | None],
    res: ResultatMesures,
) -> bool:
    """Valide sur le modele les propositions qui passent les controles et ne l'ont
    pas encore ete. Renvoie False si le modele est devenu indisponible."""
    a_valider = [m for m in mesures if m.statut != STATUT_REFUSEE
                 and m.proposition.expression_dax.strip() not in validees]
    if not a_valider:
        return True
    try:
        retours = valideur([m.proposition for m in a_valider])
    except ValidationIndisponible as exc:
        res.validation_modele = f"indisponible : {exc}"
        res.evenements.append(("valider_dax", res.validation_modele))
        return False
    for m in a_valider:
        validees[m.proposition.expression_dax.strip()] = retours.get(m.proposition.cle)
    erreurs = sum(1 for m in a_valider if retours.get(m.proposition.cle))
    res.validation_modele = f"ok ({getattr(valideur, 'description', 'modele')})"
    res.evenements.append(("valider_dax", f"{len(a_valider)} mesure(s) validee(s) sur le "
                           f"modele, {erreurs} en erreur"))
    return True


def proposer_mesures(
    besoin: str,
    dico: DataDictionary,
    *,
    spec: RapportSpec | None = None,
    settings: Settings | None = None,
    session: llm.SessionLLM | None = None,
    valideur: ValideurDax | None = None,
) -> ResultatMesures:
    """Propose les mesures manquantes du besoin. Ne leve pas : un echec LLM est
    rendu dans `erreur_llm` (les propositions deja faites sont gardees)."""
    from nlu.config import load_settings

    settings = settings or load_settings()
    session = session if session is not None else llm.SessionLLM(
        max_appels=settings.max_appels_mesures
    )
    res = ResultatMesures(max_appels=session.max_appels)
    if valideur is not None:
        res.validation_modele = "non faite (aucune mesure a valider)"
    prompt_initial = prompt_mesures(besoin, dico, spec)
    prompt = prompt_initial
    mesures: list[MesureProposee] = []
    #: expression -> erreur du modele (None = valide sur le modele)
    validees: dict[str, str | None] = {}
    modele_dispo = valideur is not None
    tour = 0

    while True:
        tour += 1
        trace_appel: dict = {}
        try:
            sortie = _appeler_llm(prompt, settings=settings, session=session, trace=trace_appel)
        except llm.AppelLLMError as exc:
            res.erreur_llm = str(exc)
            res.evenements.append(("proposer_mesures" if tour == 1 else "corriger_mesures",
                                   f"indisponible ({str(exc).splitlines()[0]})"))
            break
        modele = _nom_modele(trace_appel)
        if modele:
            res.modeles.append(modele)
        mesures = verifier_lot(sortie.mesures, dico)
        res.evenements.append(("proposer_mesures" if tour == 1 else "corriger_mesures",
                               _bilan(mesures)))
        if modele_dispo and valideur is not None:
            modele_dispo = _valider_sur_modele(mesures, valideur, validees, res)
        for m in mesures:
            cle_expr = m.proposition.expression_dax.strip()
            if m.statut == STATUT_REFUSEE or cle_expr not in validees:
                continue
            if validees[cle_expr]:
                m.statut = STATUT_REFUSEE
                m.erreurs.append(f"erreur du modele : {validees[cle_expr]}")
            else:
                m.statut = STATUT_VALIDEE

        if not any(m.erreurs for m in mesures):
            break
        if session.max_appels is not None and session.appels >= session.max_appels:
            res.evenements.append(("arret", "budget de l'agent des mesures epuise"))
            break
        prompt = prompt_correction(prompt_initial, mesures)

    res.mesures = mesures
    res.appels = session.appels
    res.jetons = session.jetons
    return res


# --------------------------------------------------------------------------- #
# Rendus
# --------------------------------------------------------------------------- #
def rendre_section_trace(res: ResultatMesures, fichier: str | None = None) -> list[str]:
    """Section "Mesures proposées" de la trace."""
    L = ["## Mesures proposées"]
    retenues = res.retenues
    L.append(f"- Agent des mesures : {len(res.mesures)} proposition(s), {len(retenues)} "
             f"retenue(s) ; validation sur le modèle : {res.validation_modele}")
    for m in res.mesures:
        p = m.proposition
        L.append(f"- `{p.nom}` ({p.cle}) : {LIBELLES_STATUT[m.statut]}")
        L.append(f"    - DAX : `{' '.join(p.expression_dax.split())}`")
        for e in m.erreurs:
            L.append(f"    - erreur : {e}")
    if res.erreur_llm:
        L.append(f"- Erreur LLM : {res.erreur_llm.splitlines()[0]}")
    if fichier and res.mesures:
        L.append(f"- À relire avant création dans le modèle : `{fichier}`")
    L.append("- Ces mesures ne sont pas utilisées par le rapport : il n'emploie que les "
             "mesures du dictionnaire.")
    L.append("")
    return L


def rendre_fichier_propositions(
    res: ResultatMesures, *, besoin: str, dico: DataDictionary, titre: str, date_jour: str
) -> str:
    """Contenu de `<Nom>.mesures_proposees.md`, pour l'equipe Power BI."""
    structure = structure_modele(dico)
    ou = ("dans la table indiquée pour chaque mesure" if structure.multi
          else f"table `{structure.principale}`")
    L = [f"# Mesures proposées - {titre}", ""]
    L.append(f"- Généré le : {date_jour}")
    L.append(f"- Besoin : {besoin.strip()}")
    L.append(f"- Validation sur le modèle : {res.validation_modele}")
    L.append("")
    L.append("> Propositions de l'agent des mesures, à relire. AutoReport ne crée ni ne "
             "modifie aucune mesure : après relecture, créez-les dans Power BI Desktop "
             f"({ou}, *Nouvelle mesure*), puis ajoutez-les au dictionnaire "
             "pour que les prochains rapports puissent les utiliser.")
    L.append("")
    for titre_section, groupe in (
        ("Propositions", res.retenues),
        ("Propositions refusées", [m for m in res.mesures if m.statut == STATUT_REFUSEE]),
    ):
        if not groupe:
            continue
        L.append(f"## {titre_section}")
        L.append("")
        for m in groupe:
            p = m.proposition
            L.append(f"### {p.nom}")
            L.append("")
            L.append(f"- Clé proposée : `{p.cle}`")
            if structure.multi:
                L.append(f"- Table : `{table_rangement(p, structure)}`")
            L.append(f"- Statut : {LIBELLES_STATUT[m.statut]}")
            L.append(f"- Notion du besoin : {p.notion}")
            L.append(f"- Description : {p.description}")
            L.append(f"- Format : `{p.format}`")
            cols = colonnes_utilisees(p.expression_dax)
            if cols:
                L.append(f"- Colonnes utilisées : {', '.join(cols)}")
            for e in m.erreurs:
                L.append(f"- Erreur : {e}")
            L.append("")
            L.append("```dax")
            L.append(f"{p.nom} =")
            L.append(p.expression_dax.strip())
            L.append("```")
            L.append("")
    return "\n".join(L).rstrip() + "\n"
