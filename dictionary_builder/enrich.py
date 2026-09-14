"""Agent Linguiste + assemblage du dictionnaire.

- `enrichir_table` : une table (inventaire + profil) -> couche linguistique FR,
  via Gemini (`llm.generer_structure`) ou, hors-ligne, via un stub deterministe
  qui humanise les noms (le constructeur produit toujours une ebauche).
- `assembler_dictionnaire` : inventaire complet + profils -> `DictionnaireDico`
  (structure v3, sans la passe du Critique).
"""

from __future__ import annotations

import re
import unicodedata
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from nlu.config import REPO_ROOT, Settings, load_settings
from dictionary_builder.llm import AppelLLMError, generer_structure
from dictionary_builder.model_reader import InventaireModele, MesureModele, TableModele
from dictionary_builder.profiler import ProfilColonne, ProfilTable
from dictionary_builder.prompt import construire_prompt_table
from dictionary_builder.schema import (
    Cardinalite,
    DictionnaireDico,
    DimensionDico,
    MesureDico,
    ModeleSemantiqueDico,
    RelationDico,
    RoleTable,
    TableDico,
    ValeurDico,
)


# --------------------------------------------------------------------------- #
# Schema de reponse du Linguiste (sous-ensemble produit par le LLM)
# --------------------------------------------------------------------------- #
class _ValeurTraduite(BaseModel):
    model_config = ConfigDict(extra="ignore")
    source: str
    libelle: str


class _ChampEnrichi(BaseModel):
    model_config = ConfigDict(extra="ignore")
    nom: str
    libelle: str = ""
    description: str = ""
    alias: list[str] = Field(default_factory=list)
    synonymes: list[str] = Field(default_factory=list)
    valeurs: list[_ValeurTraduite] = Field(default_factory=list)


class _MesureEnrichie(BaseModel):
    model_config = ConfigDict(extra="ignore")
    nom: str
    cle: str = ""
    description: str = ""
    type: str = "decimal"
    format: str = ""
    unite: str | None = None
    alias: list[str] = Field(default_factory=list)
    synonymes: list[str] = Field(default_factory=list)


class ReponseLinguiste(BaseModel):
    model_config = ConfigDict(extra="ignore")
    champs: list[_ChampEnrichi] = Field(default_factory=list)
    mesures: list[_MesureEnrichie] = Field(default_factory=list)


# --------------------------------------------------------------------------- #
# Outils
# --------------------------------------------------------------------------- #
def _sans_accents(texte: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFKD", texte) if not unicodedata.combining(c)
    )


def _snake(nom: str) -> str:
    nom = _sans_accents(nom)
    nom = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", nom)
    nom = re.sub(r"[^0-9A-Za-z]+", "_", nom).strip("_").lower()
    return nom or "champ"


def _humaniser(nom: str) -> str:
    mots = re.split(r"[_\s]+", re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", nom))
    mots = [m for m in mots if m]
    if not mots:
        return nom
    return " ".join([mots[0].capitalize(), *[m.lower() for m in mots[1:]]])


_TRAD_VALEURS = {
    "yes": "Oui", "no": "Non", "true": "Oui", "false": "Non",
    "male": "Homme", "female": "Femme", "m": "Homme", "f": "Femme",
    "private": "Prive", "public": "Public", "unknown": "Inconnu",
    "none": "Aucun", "other": "Autre",
}

_MOTS_MESURE_TYPE = (
    ("%", "pourcentage"),
    ("EUR", "monetaire"), ("€", "monetaire"), ("$", "monetaire"),
)


def _type_mesure(fmt: str | None) -> str:
    f = (fmt or "").strip()
    for motif, t in _MOTS_MESURE_TYPE:
        if motif in f:
            return t
    if f in {"0", "#,0", "#0"}:
        return "entier"
    return "decimal"


def _colonnes_sources_dax(expr: str, connues: set[str]) -> list[str]:
    refs = re.findall(r"\[([^\]]+)\]", expr or "")
    vues: list[str] = []
    for r in refs:
        if r in connues and r not in vues:
            vues.append(r)
    return vues


def _chemin_relatif(p: Path) -> str:
    try:
        return str(p.resolve().relative_to(REPO_ROOT)).replace("\\", "/")
    except ValueError:
        return str(p)


# --------------------------------------------------------------------------- #
# Stub deterministe (mode hors-ligne)
# --------------------------------------------------------------------------- #
def _stub_champ(col_nom: str, profil: ProfilColonne | None) -> _ChampEnrichi:
    alias = [col_nom]
    s = _snake(col_nom)
    if s != col_nom:
        alias.append(s)
    valeurs: list[_ValeurTraduite] = []
    if profil and profil.valeurs_distinctes:
        for v in profil.valeurs_distinctes:
            valeurs.append(
                _ValeurTraduite(source=v, libelle=_TRAD_VALEURS.get(v.strip().lower(), v))
            )
    return _ChampEnrichi(
        nom=col_nom,
        libelle=_humaniser(col_nom),
        description="",
        alias=alias,
        synonymes=[],
        valeurs=valeurs,
    )


def _stub_mesure(m: MesureModele) -> _MesureEnrichie:
    cle = _snake(m.nom)
    return _MesureEnrichie(
        nom=m.nom,
        cle=cle,
        description="",
        type=_type_mesure(m.format),
        format=m.format or "",
        unite="EUR" if "EUR" in (m.format or "") else None,
        alias=[cle],
        synonymes=[],
    )


def _stub_table(t: TableModele, p: ProfilTable | None) -> ReponseLinguiste:
    profils = p.colonnes if p else {}
    return ReponseLinguiste(
        champs=[_stub_champ(c.nom, profils.get(c.nom)) for c in t.colonnes],
        mesures=[_stub_mesure(m) for m in t.mesures],
    )


# --------------------------------------------------------------------------- #
# Linguiste
# --------------------------------------------------------------------------- #
def _payload_table(
    t: TableModele,
    p: ProfilTable | None,
    role: str,
    langue_donnees: str,
    retour_critique: list[str] | None = None,
) -> dict:
    profils = p.colonnes if p else {}
    colonnes = []
    for c in t.colonnes:
        pc = profils.get(c.nom)
        colonnes.append(
            {
                "nom": c.nom,
                "nature": pc.nature if pc else (c.type_donnee or "inconnu"),
                "calculee": c.calculee,
                "exemples": pc.exemples if pc else [],
                "valeurs_distinctes": pc.valeurs_distinctes if pc else [],
                **(
                    {"min": pc.minimum, "max": pc.maximum, "moyenne": round(pc.moyenne, 2)}
                    if pc and pc.moyenne is not None
                    else {}
                ),
            }
        )
    mesures = [{"nom": m.nom, "dax": m.expression, "format": m.format} for m in t.mesures]
    payload = {
        "table": t.nom,
        "role": role,
        "grain": p.nom if p else t.nom,
        "langue_donnees": langue_donnees,
        "colonnes": colonnes,
        "mesures": mesures,
    }
    if retour_critique:
        payload["retour_critique"] = retour_critique
    return payload


def enrichir_table(
    t: TableModele,
    p: ProfilTable | None,
    *,
    role: str = "fait",
    langue_donnees: str = "fr",
    settings: Settings | None = None,
    offline: bool | None = None,
    trace: dict | None = None,
    retour_critique: list[str] | None = None,
) -> ReponseLinguiste:
    """Couche linguistique FR d'une table. Retombe sur le stub si hors-ligne ou si
    l'appel LLM echoue (le constructeur produit toujours une ebauche).

    `retour_critique` : messages de l'agent Critique a corriger en priorite (tour
    de correction, cf. `critic.boucle_correction`)."""
    settings = settings or load_settings()
    hors_ligne = settings.offline if offline is None else offline

    if hors_ligne:
        if trace is not None:
            trace.setdefault("tables", {})[t.nom] = {"mode": "hors-ligne"}
        return _stub_table(t, p)

    prompt = construire_prompt_table(_payload_table(t, p, role, langue_donnees, retour_critique))
    tr: dict = {}
    try:
        rep = generer_structure(prompt, ReponseLinguiste, settings=settings, trace=tr)
    except AppelLLMError as exc:
        if trace is not None:
            trace.setdefault("tables", {})[t.nom] = {"mode": "stub (echec LLM)", "erreur": str(exc)}
        return _stub_table(t, p)

    if trace is not None:
        trace.setdefault("tables", {})[t.nom] = {"mode": "llm", **tr}
    return _fusion_stub(rep, _stub_table(t, p))


def _fusion_stub(rep: ReponseLinguiste, stub: ReponseLinguiste) -> ReponseLinguiste:
    """Complete la reponse LLM par le stub pour toute colonne / mesure omise ou
    laissee vide (robustesse : on n'ecrit jamais un champ sans libelle)."""
    par_nom = {c.nom: c for c in rep.champs}
    for sc in stub.champs:
        c = par_nom.get(sc.nom)
        if c is None:
            rep.champs.append(sc)
            continue
        if not c.libelle:
            c.libelle = sc.libelle
        if not c.alias:
            c.alias = sc.alias
        elif sc.nom not in c.alias:
            c.alias.insert(0, sc.nom)
        if not c.valeurs and sc.valeurs:
            c.valeurs = sc.valeurs

    par_nom_m = {m.nom: m for m in rep.mesures}
    for sm in stub.mesures:
        m = par_nom_m.get(sm.nom)
        if m is None:
            rep.mesures.append(sm)
            continue
        if not m.cle:
            m.cle = sm.cle
        if not m.format:
            m.format = sm.format
        if not m.alias:
            m.alias = sm.alias
    return rep


# --------------------------------------------------------------------------- #
# Assemblage du dictionnaire v3
# --------------------------------------------------------------------------- #
def _roles(inv: InventaireModele) -> dict[str, str]:
    cotes_un = {
        r.table_vers
        for r in inv.relations
        if r.cardinalite in (Cardinalite.PLUSIEURS_VERS_UN.value, "plusieurs-vers-un")
    }
    roles: dict[str, str] = {}
    for t in inv.tables:
        if t.nom in cotes_un and not t.mesures:
            roles[t.nom] = RoleTable.DIMENSION.value
        else:
            roles[t.nom] = RoleTable.FAIT.value
    return roles


def _cle_table(t: TableModele, p: ProfilTable | None) -> str | None:
    if p:
        for nom, pc in p.colonnes.items():
            if pc.nature == "identifiant":
                return nom
    for c in t.colonnes:
        if c.nom.lower().endswith("_id") or c.nom.lower() in {"id", "customer_id"}:
            return c.nom
    return None


def assembler_dictionnaire(
    inv: InventaireModele,
    profils: dict[str, ProfilTable],
    *,
    nom_modele: str = "",
    langue_donnees: str = "fr",
    settings: Settings | None = None,
    offline: bool | None = None,
    trace: dict | None = None,
) -> DictionnaireDico:
    settings = settings or load_settings()
    roles = _roles(inv)
    noms_colonnes = {c.nom for t in inv.tables for c in t.colonnes}

    tables_dico: list[TableDico] = []
    dimensions: list[DimensionDico] = []
    mesures: list[MesureDico] = []
    cles_vues: set[str] = set()

    for t in inv.tables:
        p = profils.get(t.nom)
        role = roles[t.nom]
        cle = _cle_table(t, p)
        tables_dico.append(
            TableDico(
                nom=t.nom,
                role=role,
                grain=f"Une ligne = {(_humaniser(cle).lower() if cle else 'un enregistrement')}.",
                cle=cle,
                source_poc=_chemin_relatif(p.chemin) if p else None,
            )
        )

        enr = enrichir_table(
            t, p, role=role, langue_donnees=langue_donnees,
            settings=settings, offline=offline, trace=trace,
        )
        enr_champ = {c.nom: c for c in enr.champs}
        enr_mes = {m.nom: m for m in enr.mesures}

        for c in t.colonnes:
            e = enr_champ.get(c.nom) or _stub_champ(c.nom, (p.colonnes.get(c.nom) if p else None))
            pc = p.colonnes.get(c.nom) if p else None
            nature = pc.nature if pc else "categoriel"
            alias = list(dict.fromkeys([c.nom, *e.alias]))
            dimensions.append(
                DimensionDico(
                    table=t.nom,
                    champ=c.nom,
                    libelle=e.libelle or _humaniser(c.nom),
                    description=e.description,
                    type=nature,
                    derive=c.calculee,
                    unite=None,
                    alias=alias,
                    synonymes=e.synonymes,
                    valeurs=[ValeurDico(source=v.source, libelle=v.libelle) for v in e.valeurs],
                    colonnes_sources=(
                        _colonnes_sources_dax(c.expression or "", noms_colonnes)
                        if c.calculee
                        else []
                    ),
                    definition_dax=c.expression if c.calculee else None,
                )
            )

        for m in t.mesures:
            e = enr_mes.get(m.nom) or _stub_mesure(m)
            cle_m = e.cle or _snake(m.nom)
            while cle_m in cles_vues:
                cle_m += "_2"
            cles_vues.add(cle_m)
            mesures.append(
                MesureDico(
                    table=t.nom,
                    cle=cle_m,
                    nom=m.nom,
                    description=e.description,
                    type=e.type or _type_mesure(m.format),
                    format=e.format or m.format or "",
                    unite=e.unite,
                    definition_dax=m.expression,
                    colonnes_sources=_colonnes_sources_dax(m.expression, noms_colonnes),
                    alias=list(dict.fromkeys([cle_m, *e.alias])),
                    synonymes=e.synonymes,
                )
            )

    relations = [
        RelationDico(
            de=r.table_de,
            colonne_de=r.colonne_de,
            vers=r.table_vers,
            colonne_vers=r.colonne_vers,
            cardinalite=r.cardinalite,
            direction=r.direction,
            active=r.active,
        )
        for r in inv.relations
    ]

    notes: list[str] = []
    for nom in inv.noms_tables():
        p = profils.get(nom)
        if p:
            notes.extend(p.notes_qualite())
    for d in dimensions:
        if d.type == "identifiant":
            notes.append(f"{d.table}.{d.champ} : identifiant technique, pas une dimension d'analyse.")

    return DictionnaireDico(
        langue_donnees=langue_donnees,
        modele_semantique=ModeleSemantiqueDico(
            nom=nom_modele,
            tables=tables_dico,
            relations=relations,
            notes_qualite=sorted(dict.fromkeys(notes)),
        ),
        dimensions=dimensions,
        mesures=mesures,
    )
