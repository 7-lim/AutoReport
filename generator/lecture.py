"""Relecture d'un dossier <Nom>.Report/ en RapportSpec (mode modification).

Chemin inverse de la generation :
- chaque `visual.json` est rattache au skill de son `visualType`, et les roles de sa
  query redeviennent axe / legende / mesures d'apres les `ROLES` du skill ;
- un champ PBIR (nom reel du modele) redevient une cle du dictionnaire : champ de
  dimension, nom ou cle de mesure, nom rapproche des champs du modele
  (`champs_modele`), puis `dico.resolve` ;
- les filtres de niveau rapport (report.json) redeviennent des `Filtre`, a l'inverse
  du skill `filtres_pbir` ;
- titre du rapport : `.platform` ; reformulation : la trace voisine, si elle existe.

Ce que la relecture ne comprend pas (type de visuel inconnu, champ absent du
dictionnaire, filtre d'un autre format, filtre manuel de l'ancienne trace) est
liste dans `ignores` : la regeneration le perdrait, l'appelant decide.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from nlu.binding import reconcilier
from nlu.dictionary import DataDictionary, Dimension, normaliser
from nlu.schema import Filtre, Operateur, RapportSpec, Visualisation
from nlu.validation import completer_spec
from skills import skills_visuels

from generator.errors import GenerationError

__all__ = ["LectureError", "ResultatLecture", "lire_rapport"]

#: nom de visuel genere : v01_..., v02_... (ordre de la spec)
_NOM_GENERE = re.compile(r"^v(\d{2,})(?:_|$)")
_MANUEL = "A AJOUTER MANUELLEMENT"


class LectureError(GenerationError):
    """Dossier illisible : ce n'est pas un rapport PBIR."""


@dataclass
class ResultatLecture:
    spec: RapportSpec
    #: elements non relus (perdus si le rapport est regenere)
    ignores: list[str] = field(default_factory=list)
    #: nom affiche du rapport (.platform)
    nom_rapport: str = ""
    #: modele semantique reference par definition.pbir
    modele_nom: str = "Telco"


def _json(chemin: Path) -> dict:
    try:
        return json.loads(chemin.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise LectureError(f"fichier illisible : {chemin} ({exc})") from exc


def _texte_litteral(valeur: str) -> str:
    """'texte' (quotes doublees) -> texte."""
    if len(valeur) >= 2 and valeur[0] == valeur[-1] == "'":
        return valeur[1:-1].replace("''", "'")
    return valeur


# --------------------------------------------------------------------------- #
# Champs PBIR -> cles du dictionnaire

class _Noms:
    """Nom reel d'un champ PBIR -> cle du dictionnaire."""

    def __init__(self, dico: DataDictionary, champs_modele: list[str] | None) -> None:
        self.dico = dico
        self.dimensions: dict[str, str] = {d.champ: d.champ for d in dico.dimensions}
        self.mesures: dict[str, str] = {}
        for m in dico.mesures:
            self.mesures.setdefault(m.nom, m.cle)
            self.mesures.setdefault(m.cle, m.cle)
        if champs_modele:
            binding = reconcilier(dico, champs_modele)
            for c in binding.correspondances.values():
                if not c.nom_reel or c.nom_reel in binding.collisions:
                    continue
                cible = self.dimensions if c.genre == "dimension" else self.mesures
                cible.setdefault(c.nom_reel, c.cle)

    def cle(self, genre: str, nom: str) -> str | None:
        connus = self.dimensions if genre == "dimension" else self.mesures
        if nom in connus:
            return connus[nom]
        cle = self.dico.resolve(nom)
        if cle is None:
            return None
        trouve = self.dico.get_dimension(cle) if genre == "dimension" else self.dico.get_mesure(cle)
        return cle if trouve else None


def _champ(projection: dict) -> tuple[str, str] | None:
    """("dimension" | "mesure", nom reel) d'une projection PBIR."""
    f = projection.get("field") or {}
    if "Column" in f:
        return "dimension", str(f["Column"].get("Property", ""))
    if "Measure" in f:
        return "mesure", str(f["Measure"].get("Property", ""))
    return None


# --------------------------------------------------------------------------- #
# Visuels

def _titre(visuel: dict) -> str:
    try:
        props = visuel["visual"]["visualContainerObjects"]["title"][0]["properties"]
        return _texte_litteral(str(props["text"]["expr"]["Literal"]["Value"]))
    except (KeyError, IndexError, TypeError):
        return ""


def _lire_visuel(visuel: dict, rel: str, noms: _Noms, types: dict[str, str]) -> tuple[Visualisation | None, str]:
    """(Visualisation, "") ou (None, raison)."""
    corps = visuel.get("visual")
    if not isinstance(corps, dict):
        return None, f"{rel} : pas un visuel (groupe ou forme)"
    visual_type = str(corps.get("visualType", ""))
    type_spec = types.get(visual_type)
    if type_spec is None:
        return None, f"{rel} : type de visuel {visual_type!r} non gere"
    roles = skills_visuels()[type_spec].roles
    query_state = (corps.get("query") or {}).get("queryState") or {}

    axe: str | None = None
    legende: str | None = None
    mesures: list[str] = []
    for role in query_state:
        if role not in roles:
            return None, f"{rel} : role {role!r} non gere pour {type_spec}"
    for role, cible in roles.items():
        for projection in (query_state.get(role) or {}).get("projections", []):
            champ = _champ(projection)
            if champ is None:
                return None, f"{rel} : champ de role {role} illisible"
            genre, nom = champ
            cle = noms.cle(genre, nom)
            if cle is None:
                return None, f"{rel} : {genre} {nom!r} absente du dictionnaire"
            if genre == "mesure":
                if cible not in ("mesures", "champs"):
                    return None, f"{rel} : mesure {nom!r} dans le role {role}"
                mesures.append(cle)
                continue
            place = ("axe" if axe is None else "legende") if cible == "champs" else cible
            if place == "axe" and axe is None:
                axe = cle
            elif place == "legende" and legende is None:
                legende = cle
            else:
                return None, f"{rel} : colonne {nom!r} en trop dans le role {role}"
    return Visualisation(type=type_spec, titre=_titre(visuel), mesures=mesures,
                         axe=axe, legende=legende), ""


def _visuels(definition: Path) -> list[tuple[Path, dict]]:
    """(chemin, visual.json) dans l'ordre de la spec : numero vNN des visuels generes,
    sinon page puis position (haut en bas, gauche a droite)."""
    pages_dir = definition / "pages"
    ordre_pages: list[str] = []
    meta = pages_dir / "pages.json"
    if meta.exists():
        ordre_pages = list(_json(meta).get("pageOrder") or [])
    pages = sorted(
        (p for p in pages_dir.iterdir() if p.is_dir()) if pages_dir.exists() else [],
        key=lambda p: (ordre_pages.index(p.name) if p.name in ordre_pages else len(ordre_pages), p.name),
    )
    cles: list[tuple[tuple, Path, dict]] = []
    for i_page, page in enumerate(pages):
        for chemin in sorted(page.glob("visuals/*/visual.json")):
            visuel = _json(chemin)
            nom = chemin.parent.name
            m = _NOM_GENERE.match(nom)
            pos = visuel.get("position") or {}
            cles.append((
                (int(m.group(1)) if m else 10**6, i_page, float(pos.get("y", 0)),
                 float(pos.get("x", 0)), nom),
                chemin, visuel,
            ))
    return [(c, v) for _, c, v in sorted(cles, key=lambda t: t[0])]


# --------------------------------------------------------------------------- #
# Filtres

_COMPARAISONS = {1: Operateur.SUPERIEUR, 3: Operateur.INFERIEUR}


def _valeur(litteral: Any, dim: Dimension) -> str:
    brut = str(((litteral or {}).get("Literal") or {}).get("Value", ""))
    if brut.startswith("'"):
        texte = _texte_litteral(brut)
        for v in dim.valeurs:  # valeur du modele -> libelle de la spec
            if normaliser(v.source) == normaliser(texte):
                return v.libelle
        return texte
    nombre = re.fullmatch(r"(-?\d+(?:\.\d+)?)[LD]", brut)
    if nombre is None:
        raise ValueError(f"litteral {brut!r} non gere")
    return nombre.group(1)


def _colonne(expression: Any) -> str | None:
    col = (expression or {}).get("Column") if isinstance(expression, dict) else None
    return str(col.get("Property")) if col else None


def _lire_condition(condition: dict, dim: Dimension) -> tuple[Operateur, list[str]]:
    if "Not" in condition:
        op, valeurs = _lire_condition(condition["Not"].get("Expression") or {}, dim)
        if op not in (Operateur.EGAL, Operateur.DANS):
            raise ValueError("negation non geree")
        return Operateur.DIFFERENT, valeurs
    if "In" in condition:
        valeurs = [_valeur(ligne[0], dim) for ligne in condition["In"].get("Values", []) if ligne]
        return (Operateur.EGAL if len(valeurs) == 1 else Operateur.DANS), valeurs
    if "And" in condition:
        bas = condition["And"].get("Left", {}).get("Comparison") or {}
        haut = condition["And"].get("Right", {}).get("Comparison") or {}
        if bas.get("ComparisonKind") != 2 or haut.get("ComparisonKind") != 4:
            raise ValueError("intervalle non gere")
        return Operateur.ENTRE, [_valeur(bas.get("Right"), dim), _valeur(haut.get("Right"), dim)]
    if "Comparison" in condition:
        comp = condition["Comparison"]
        op = _COMPARAISONS.get(comp.get("ComparisonKind"))
        if op is None:
            raise ValueError(f"comparaison {comp.get('ComparisonKind')!r} non geree")
        return op, [_valeur(comp.get("Right"), dim)]
    raise ValueError("condition non geree")


def _lire_filtre(entree: dict, noms: _Noms) -> Filtre:
    nom = _colonne(entree.get("field"))
    if nom is None:
        raise ValueError("filtre sans colonne")
    champ = noms.cle("dimension", nom)
    dim = noms.dico.get_dimension(champ) if champ else None
    if dim is None:
        raise ValueError(f"dimension {nom!r} absente du dictionnaire")
    where = ((entree.get("filter") or {}).get("Where")) or []
    if len(where) != 1:
        raise ValueError("filtre sans condition unique")
    op, valeurs = _lire_condition(where[0].get("Condition") or {}, dim)
    return Filtre(champ=dim.champ, operateur=op, valeurs=valeurs)


# --------------------------------------------------------------------------- #
# Trace voisine

def _trace(dossier: Path) -> tuple[str, list[str]]:
    """(reformulation, filtres manuels) lus dans <Nom>.trace.md, s'il existe."""
    chemin = dossier.parent / f"{dossier.stem}.trace.md"
    if not chemin.exists():
        return "", []
    reformulation = ""
    manuels: list[str] = []
    for ligne in chemin.read_text(encoding="utf-8").splitlines():
        if ligne.startswith("- Besoin reformule : ") and not reformulation:
            reformulation = ligne.removeprefix("- Besoin reformule : ").strip()
        elif _MANUEL in ligne:
            manuels.append(ligne.removeprefix("- ").split("  ->  ")[0].strip())
    return reformulation, manuels


# --------------------------------------------------------------------------- #

def lire_rapport(
    dossier: str | Path,
    dico: DataDictionary,
    *,
    champs_modele: list[str] | None = None,
) -> ResultatLecture:
    """Relit `<Nom>.Report/` en RapportSpec ; leve LectureError si le dossier n'est
    pas un rapport PBIR ou s'il n'a aucun visuel relisible."""
    dossier = Path(dossier)
    definition = dossier / "definition"
    if not definition.is_dir():
        raise LectureError(f"{dossier} n'est pas un dossier de rapport PBIR (pas de definition/)")
    noms = _Noms(dico, champs_modele)
    types = {s.visual_type: nom for nom, s in skills_visuels().items()}
    ignores: list[str] = []

    visualisations: list[Visualisation] = []
    for chemin, visuel in _visuels(definition):
        rel = chemin.relative_to(dossier).as_posix()
        v, raison = _lire_visuel(visuel, rel, noms, types)
        if v is None:
            ignores.append(f"visuel {raison}")
        else:
            visualisations.append(v)
    if not visualisations:
        raise LectureError(f"aucun visuel relisible dans {dossier}"
                           + (f" ({'; '.join(ignores)})" if ignores else ""))

    filtres: list[Filtre] = []
    report = definition / "report.json"
    entrees = (_json(report).get("filterConfig") or {}).get("filters", []) if report.exists() else []
    for entree in entrees:
        try:
            filtres.append(_lire_filtre(entree, noms))
        except ValueError as exc:
            ignores.append(f"filtre {entree.get('name', '?')} : {exc}")

    nom_rapport = dossier.name.removesuffix(".Report")
    platform = dossier / ".platform"
    if platform.exists():
        nom_rapport = str((_json(platform).get("metadata") or {}).get("displayName") or nom_rapport)
    modele_nom = "Telco"
    pbir = dossier / "definition.pbir"
    if pbir.exists():
        chemin_modele = str(((_json(pbir).get("datasetReference") or {}).get("byPath") or {}).get("path", ""))
        nom = chemin_modele.rsplit("/", 1)[-1].removesuffix(".SemanticModel")
        modele_nom = nom or modele_nom

    reformulation, manuels = _trace(dossier)
    ignores += [f"filtre manuel de l'ancienne trace : {m}" for m in manuels]
    spec = completer_spec(RapportSpec(
        titre_rapport=nom_rapport,
        reformulation=reformulation or nom_rapport,
        filtres=filtres,
        visualisations=visualisations,
    ))
    return ResultatLecture(spec=spec, ignores=ignores, nom_rapport=nom_rapport, modele_nom=modele_nom)
