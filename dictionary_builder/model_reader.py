"""Agent lecteur de modele : TMDL sur disque -> inventaire structure.

Deterministe, sans reseau. Lit un dossier `<Nom>.SemanticModel/` (format PBIP) :
tables, colonnes (avec type et colonnes calculees), mesures (nom + DAX + format),
relations. C'est la matiere premiere que le linguiste habille de libelles FR.

Parseur TMDL volontairement tolerant et cible sur ce dont on a besoin : il ignore
`partition`, `hierarchy`, `lineageTag`, `annotation`, etc. Reference du format :
https://learn.microsoft.com/power-bi/developer/projects/projects-dataset
"""

from __future__ import annotations

import csv
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

_CLOTURE = "```"


@dataclass
class ColonneModele:
    table: str
    nom: str
    type_donnee: str | None = None      # string / int64 / double / dateTime / ...
    resume_par: str | None = None       # summarizeBy
    colonne_source: str | None = None
    calculee: bool = False
    expression: str | None = None       # DAX si calculee
    format: str | None = None
    description: str | None = None      # lignes /// au-dessus de la colonne
    masquee: bool = False               # isHidden


@dataclass
class MesureModele:
    table: str
    nom: str
    expression: str
    format: str | None = None
    description: str | None = None
    masquee: bool = False


@dataclass
class RelationModele:
    table_de: str
    colonne_de: str
    table_vers: str
    colonne_vers: str
    cardinalite: str = "plusieurs-vers-un"
    direction: str = "simple"
    active: bool = True


@dataclass
class TableModele:
    nom: str
    colonnes: list[ColonneModele] = field(default_factory=list)
    mesures: list[MesureModele] = field(default_factory=list)
    description: str | None = None

    def col(self, nom: str) -> ColonneModele | None:
        return next((c for c in self.colonnes if c.nom == nom), None)


@dataclass
class InventaireModele:
    tables: list[TableModele] = field(default_factory=list)
    relations: list[RelationModele] = field(default_factory=list)
    culture: str | None = None
    source: str = ""  # "tmdl" | "csv"
    #: synonymes Q&A (linguisticMetadata des cultures) : (table, colonne ou mesure) -> termes
    synonymes: dict[tuple[str, str], list[str]] = field(default_factory=dict)
    #: nom du modele (dossier <Nom>.SemanticModel)
    nom: str = ""

    def table(self, nom: str) -> TableModele | None:
        return next((t for t in self.tables if t.nom == nom), None)

    def noms_tables(self) -> list[str]:
        return [t.nom for t in self.tables]


# --------------------------------------------------------------------------- #
# Utilitaires bas niveau
# --------------------------------------------------------------------------- #
def _indent(ligne: str) -> int:
    n = 0
    for ch in ligne:
        if ch == "\t":
            n += 1
        elif ch == " ":
            n += 1
        else:
            break
    return n


def _deguillemet(nom: str) -> str:
    nom = nom.strip()
    if len(nom) >= 2 and nom[0] == "'" and nom[-1] == "'":
        return nom[1:-1].replace("''", "'")
    return nom


def _scinder_ref(ref: str) -> tuple[str, str]:
    """'Table'.'Colonne' ou Table.Colonne -> (Table, Colonne)."""
    ref = ref.strip()
    if ref.startswith("'"):
        fin = ref.index("'", 1)
        table = ref[1 : fin].replace("''", "'")
        reste = ref[fin + 1 :].lstrip(".")
    else:
        table, _, reste = ref.partition(".")
    return table.strip(), _deguillemet(reste)


def _lire_expression(lignes: list[str], i: int, apres_egal: str) -> tuple[str, int]:
    """Lit une expression DAX a partir de la ligne i (contenu deja apres '=').

    Renvoie (expression, index de la ligne suivante a traiter).
    Gere le bloc multi-ligne encadre par ``` .
    """
    apres = apres_egal.strip()
    if apres.startswith(_CLOTURE):
        corps: list[str] = []
        j = i + 1
        while j < len(lignes) and lignes[j].strip() != _CLOTURE:
            corps.append(lignes[j])
            j += 1
        # dedent commun
        non_vides = [l for l in corps if l.strip()]
        base = min((_indent(l) for l in non_vides), default=0)
        texte = "\n".join(l[base:].rstrip() for l in corps).strip()
        return texte, j + 1

    if apres == "":
        # bloc ``` sur la ligne suivante ?
        j = i + 1
        while j < len(lignes) and lignes[j].strip() == "":
            j += 1
        if j < len(lignes) and lignes[j].strip() == _CLOTURE:
            return _lire_expression(lignes, j, _CLOTURE)
        # forme ecrite par Power BI : l'expression suit, plus indentee que les
        # proprietes de l'objet (au moins deux niveaux sous la declaration)
        base = _indent(lignes[i])
        corps = []
        while j < len(lignes) and (lignes[j].strip() == "" or _indent(lignes[j]) >= base + 2):
            corps.append(lignes[j])
            j += 1
        non_vides = [l for l in corps if l.strip()]
        if not non_vides:
            return "", i + 1
        retrait = min(_indent(l) for l in non_vides)
        return "\n".join(l[retrait:].rstrip() for l in corps).strip(), j

    # expression sur une seule ligne (+ eventuelles continuations plus indentees)
    morceaux = [apres]
    base = _indent(lignes[i])
    j = i + 1
    while j < len(lignes):
        l = lignes[j]
        if l.strip() == "":
            j += 1
            continue
        if _indent(l) <= base:
            break
        if re.match(r"\s*(column|measure|partition|hierarchy|annotation|changedProperty)\b", l):
            break
        if re.match(r"\s*[A-Za-z_]+:\s", l):  # propriete (formatString:, lineageTag:, ...)
            break
        if re.match(r"\s*(isHidden|isKey|isDefaultLabel|isDefaultImage|isNameInferred|"
                    r"isDataTypeInferred)\s*$", l):  # propriete booleenne sans valeur
            break
        morceaux.append(l.strip())
        j += 1
    return " ".join(morceaux).strip(), j


# --------------------------------------------------------------------------- #
# Parsing d'un fichier table
# --------------------------------------------------------------------------- #
def _doc(ligne: str, doc: list[str]) -> list[str]:
    """Accumule les lignes de description /// ; toute autre ligne non vide les oublie."""
    strip = ligne.strip()
    if strip.startswith("///"):
        return [*doc, strip[3:].strip()]
    return doc if not strip else []


def _parser_table(texte: str) -> TableModele | None:
    lignes = texte.replace("﻿", "").split("\n")
    nom_table: str | None = None
    doc: list[str] = []
    for l in lignes:
        m = re.match(r"table\s+(.+)$", l.strip())
        if m and _indent(l) == 0:
            nom_table = _deguillemet(m.group(1))
            break
        doc = _doc(l, doc)
    if nom_table is None:
        return None

    tm = TableModele(nom=nom_table, description=" ".join(doc) or None)
    doc = []
    i = 0
    while i < len(lignes):
        l = lignes[i]
        strip = l.strip()
        m = re.match(r"(column|measure)\s+(.+)$", strip)
        if not m:
            doc = _doc(l, doc)
            i += 1
            continue
        description, doc = " ".join(doc) or None, []

        genre = m.group(1)
        reste = m.group(2)
        base = _indent(l)

        if "=" in reste:
            nom_brut, _, apres = reste.partition("=")
            nom = _deguillemet(nom_brut)
            expr, i = _lire_expression(lignes, i, apres)
        else:
            nom = _deguillemet(reste)
            expr = None
            i += 1

        # proprietes enfant (indent > base)
        props: dict[str, str] = {}
        while i < len(lignes):
            e = lignes[i]
            if e.strip() == "":
                i += 1
                continue
            if _indent(e) <= base:
                break
            pm = re.match(r"([A-Za-z_]+):\s*(.*)$", e.strip())
            if pm:
                props[pm.group(1)] = pm.group(2).strip()
            elif e.strip() == "isHidden":  # propriete booleenne sans valeur
                props["isHidden"] = "true"
            i += 1
        masquee = props.get("isHidden", "false").lower() == "true"

        if genre == "measure":
            tm.mesures.append(
                MesureModele(
                    table=nom_table,
                    nom=nom,
                    expression=expr or "",
                    format=props.get("formatString"),
                    description=description,
                    masquee=masquee,
                )
            )
        else:
            tm.colonnes.append(
                ColonneModele(
                    table=nom_table,
                    nom=nom,
                    type_donnee=props.get("dataType"),
                    resume_par=props.get("summarizeBy"),
                    colonne_source=props.get("sourceColumn", nom if expr is None else None),
                    calculee=expr is not None,
                    expression=expr,
                    format=props.get("formatString"),
                    description=description,
                    masquee=masquee,
                )
            )
    return tm


# --------------------------------------------------------------------------- #
# Parsing des relations (dans n'importe quel .tmdl)
# --------------------------------------------------------------------------- #
def _parser_relations(texte: str) -> list[RelationModele]:
    lignes = texte.replace("﻿", "").split("\n")
    relations: list[RelationModele] = []
    i = 0
    while i < len(lignes):
        if not re.match(r"relationship\s+\S+", lignes[i].strip()) or _indent(lignes[i]) != 0:
            i += 1
            continue
        props: dict[str, str] = {}
        i += 1
        while i < len(lignes):
            l = lignes[i]
            if l.strip() == "":
                i += 1
                continue
            if _indent(l) == 0:
                break
            pm = re.match(r"([A-Za-z]+):\s*(.*)$", l.strip())
            if pm:
                props[pm.group(1)] = pm.group(2).strip()
            i += 1

        if "fromColumn" not in props or "toColumn" not in props:
            continue
        t_de, c_de = _scinder_ref(props["fromColumn"])
        t_vers, c_vers = _scinder_ref(props["toColumn"])
        to_card = props.get("toCardinality", "one").lower()
        from_card = props.get("fromCardinality", "many").lower()
        if to_card == "one":
            cardinalite = "plusieurs-vers-un"
        elif from_card == "one":
            cardinalite = "un-vers-plusieurs"
        else:
            cardinalite = "plusieurs-vers-un"
        if to_card == "one" and from_card == "one":
            cardinalite = "un-vers-un"
        direction = (
            "bidirectionnelle"
            if props.get("crossFilteringBehavior", "").lower() == "bothdirections"
            else "simple"
        )
        active = props.get("isActive", "true").lower() != "false"
        relations.append(
            RelationModele(
                table_de=t_de,
                colonne_de=c_de,
                table_vers=t_vers,
                colonne_vers=c_vers,
                cardinalite=cardinalite,
                direction=direction,
                active=active,
            )
        )
    return relations


# --------------------------------------------------------------------------- #
# API
# --------------------------------------------------------------------------- #
def _dossier_definition(chemin: Path) -> Path:
    chemin = Path(chemin)
    if chemin.name.endswith(".SemanticModel"):
        return chemin / "definition"
    if chemin.name == "definition":
        return chemin
    if (chemin / "definition").is_dir():
        return chemin / "definition"
    return chemin


def _est_table_systeme(texte: str) -> bool:
    """Ignore les tables internes generees par Power BI (notamment les dates)."""
    return (
        "annotation __PBI_TemplateDateTable = true" in texte
        or "annotation __PBI_LocalDateTable = true" in texte
    )


def lire_modele(chemin: str | Path) -> InventaireModele:
    definition = _dossier_definition(Path(chemin))
    if not definition.is_dir():
        raise FileNotFoundError(f"Dossier definition introuvable : {definition}")

    inv = InventaireModele(source="tmdl")

    dossier_tables = definition / "tables"
    fichiers_tables = sorted(dossier_tables.glob("*.tmdl")) if dossier_tables.is_dir() else []
    textes_tables = {
        f: f.read_text(encoding="utf-8")
        for f in fichiers_tables
    }
    tables_systeme = {
        table.nom
        for f, texte in textes_tables.items()
        if _est_table_systeme(texte)
        for table in [_parser_table(texte)]
        if table is not None
    }
    for f in fichiers_tables:
        if f in textes_tables and _est_table_systeme(textes_tables[f]):
            continue
        tm = _parser_table(textes_tables[f])
        if tm and tm.nom not in tables_systeme:
            inv.tables.append(tm)

    for f in sorted(definition.rglob("*.tmdl")):
        for relation in _parser_relations(f.read_text(encoding="utf-8")):
            if relation.table_de not in tables_systeme and relation.table_vers not in tables_systeme:
                inv.relations.append(relation)

    inv.synonymes = lire_synonymes(definition)
    inv.nom = definition.parent.name.removesuffix(".SemanticModel") if definition.name == "definition" else ""

    modele = definition / "model.tmdl"
    if modele.is_file():
        m = re.search(r"^\s*culture:\s*(\S+)", modele.read_text(encoding="utf-8"), re.MULTILINE)
        if m:
            inv.culture = m.group(1)

    return inv


# --------------------------------------------------------------------------- #
# Synonymes Q&A (cultures/*.tmdl, linguisticMetadata)
# --------------------------------------------------------------------------- #
#: etats des termes ignores : propositions automatiques non retenues, termes supprimes
_ETATS_IGNORES = {"suggested", "deleted"}


def _objet_json(texte: str, debut: int) -> str | None:
    """Premier objet JSON {...} a partir de `debut` (accolades equilibrees, chaines
    comprises)."""
    i = texte.find("{", debut)
    if i < 0:
        return None
    profondeur, dans_chaine, echappe = 0, False, False
    for j in range(i, len(texte)):
        c = texte[j]
        if dans_chaine:
            if echappe:
                echappe = False
            elif c == "\\":
                echappe = True
            elif c == '"':
                dans_chaine = False
        elif c == '"':
            dans_chaine = True
        elif c == "{":
            profondeur += 1
        elif c == "}":
            profondeur -= 1
            if profondeur == 0:
                return texte[i:j + 1]
    return None


def lire_synonymes(definition: Path) -> dict[tuple[str, str], list[str]]:
    """Synonymes Q&A du modele : (table, colonne ou mesure) -> termes. Tolerant : un
    schema linguistique illisible est ignore."""
    synonymes: dict[tuple[str, str], list[str]] = {}
    dossier = definition / "cultures"
    for f in sorted(dossier.glob("*.tmdl")) if dossier.is_dir() else []:
        texte = f.read_text(encoding="utf-8")
        m = re.search(r"linguisticMetadata\s*=", texte)
        brut = _objet_json(texte, m.end()) if m else None
        try:
            schema = json.loads(brut) if brut else {}
        except json.JSONDecodeError:
            continue
        for entite in (schema.get("Entities") or {}).values():
            liaison = ((entite or {}).get("Definition") or {}).get("Binding") or {}
            table, propriete = liaison.get("ConceptualEntity"), liaison.get("ConceptualProperty")
            if not table or not propriete:
                continue
            termes = synonymes.setdefault((table, propriete), [])
            for terme in entite.get("Terms") or []:
                for mot, infos in (terme or {}).items():
                    etat = str((infos or {}).get("State", "")).lower()
                    if etat not in _ETATS_IGNORES and mot not in termes:
                        termes.append(mot)
    return {cle: termes for cle, termes in synonymes.items() if termes}


def inventaire_depuis_csv(mapping: dict[str, str | Path], *, encoding: str = "utf-8-sig") -> InventaireModele:
    """Inventaire minimal quand il n'y a pas (encore) de modele : tables = CSV,
    colonnes = entetes, aucune mesure, aucune relation."""
    inv = InventaireModele(source="csv")
    for nom, chemin in mapping.items():
        with Path(chemin).open(encoding=encoding, newline="") as fh:
            entetes = next(csv.reader(fh))
        tm = TableModele(nom=nom)
        for col in entetes:
            tm.colonnes.append(ColonneModele(table=nom, nom=col, colonne_source=col))
        inv.tables.append(tm)
    return inv
