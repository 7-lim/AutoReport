"""Chargement et acces au dictionnaire de donnees.

Le dictionnaire (`data_dictionary/telco_dictionary.json`) est le SEUL artefact
couple au dataset. Il decrit, en francais, les dimensions et mesures disponibles
et sert de garde-fou anti-hallucination pour le LLM : tout champ produit par
l'extraction doit exister ici.
"""

from __future__ import annotations

import json
import unicodedata
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from nlu.config import DICTIONARY_PATH


def normaliser(texte: str) -> str:
    """Minuscule, sans accents, espaces reduits : pour comparer des libelles."""
    sans_accents = "".join(
        c for c in unicodedata.normalize("NFKD", texte) if not unicodedata.combining(c)
    )
    return " ".join(sans_accents.lower().split())


@dataclass(frozen=True)
class Valeur:
    source: str
    libelle: str


@dataclass(frozen=True)
class Dimension:
    champ: str
    libelle: str
    description: str
    type: str
    derive: bool
    table: str = ""
    synonymes: tuple[str, ...] = ()
    alias: tuple[str, ...] = ()
    valeurs: tuple[Valeur, ...] = ()
    colonnes_sources: tuple[str, ...] = ()
    ordre: tuple[str, ...] = ()
    definition_dax: str | None = None

    def valeurs_connues(self) -> set[str]:
        """Ensemble normalise des valeurs acceptables (source ET libelle)."""
        connues: set[str] = set()
        for v in self.valeurs:
            connues.add(normaliser(v.source))
            connues.add(normaliser(v.libelle))
        return connues

    def noms_techniques(self) -> tuple[str, ...]:
        """Nom canonique + alias : tous les noms sous lesquels ce concept peut
        apparaitre comme colonne dans un modele reel."""
        return (self.champ, *self.alias)


@dataclass(frozen=True)
class Mesure:
    cle: str
    nom: str
    description: str
    type: str
    format: str
    definition_dax: str
    table: str = ""
    colonnes_sources: tuple[str, ...] = ()
    synonymes: tuple[str, ...] = ()
    alias: tuple[str, ...] = ()
    unite: str | None = None

    def noms_techniques(self) -> tuple[str, ...]:
        """Nom canonique + alias : tous les noms sous lesquels cette mesure peut
        apparaitre dans un modele reel."""
        return (self.cle, *self.alias)


@dataclass(frozen=True)
class DataDictionary:
    version: str
    modele_semantique: dict
    dimensions: tuple[Dimension, ...]
    mesures: tuple[Mesure, ...]
    _dim_par_champ: dict[str, Dimension] = field(default_factory=dict, repr=False)
    _mes_par_cle: dict[str, Mesure] = field(default_factory=dict, repr=False)
    _resolveur: dict[str, str] = field(default_factory=dict, repr=False)

    # -- ensembles de cles ------------------------------------------------
    def dimension_keys(self) -> set[str]:
        return set(self._dim_par_champ)

    def mesure_keys(self) -> set[str]:
        return set(self._mes_par_cle)

    def colonnes_dataset(self) -> set[str]:
        """Colonnes reellement presentes dans le CSV source (hors colonnes derivees)."""
        cols: set[str] = set()
        for d in self.dimensions:
            if not d.derive:
                cols.add(d.champ)
        for d in self.dimensions:
            cols.update(d.colonnes_sources)
        for m in self.mesures:
            cols.update(m.colonnes_sources)
        # les colonnes derivees ne sont pas des colonnes source
        cols -= {d.champ for d in self.dimensions if d.derive}
        return cols

    # -- acces unitaire -------------------------------------------------
    def get_dimension(self, champ: str) -> Dimension | None:
        return self._dim_par_champ.get(champ)

    def get_mesure(self, cle: str) -> Mesure | None:
        return self._mes_par_cle.get(cle)

    def resolve(self, terme: str) -> str | None:
        """Retrouve une cle de mesure ou un champ de dimension a partir d'un terme
        libre (cle exacte, libelle, synonyme ou alias technique), insensible
        casse/accents.

        Renvoie la cle canonique ("contrat", "taux_resiliation", ...) ou None.
        """
        if terme in self._dim_par_champ or terme in self._mes_par_cle:
            return terme
        return self._resolveur.get(normaliser(terme))

    # -- serialisation pour le prompt ---------------------------------
    def to_prompt_dict(self) -> dict:
        """Version allegee du dictionnaire injectee dans le prompt du LLM.

        Les alias techniques ne sont PAS envoyes au LLM : il raisonne sur les
        libelles/descriptions et produit des cles canoniques. Les alias servent
        seulement a la reconciliation (nlu/binding.py) contre un modele reel.
        """
        return {
            "table": self.modele_semantique.get("table"),
            "grain": self.modele_semantique.get("grain"),
            "dimensions": [
                {
                    "champ": d.champ,
                    "libelle": d.libelle,
                    "description": d.description,
                    "type": d.type,
                    "derive": d.derive,
                    "valeurs": [v.libelle for v in d.valeurs] or None,
                    "synonymes": list(d.synonymes) or None,
                }
                for d in self.dimensions
            ],
            "mesures": [
                {
                    "cle": m.cle,
                    "nom": m.nom,
                    "description": m.description,
                    "type": m.type,
                    "synonymes": list(m.synonymes) or None,
                }
                for m in self.mesures
            ],
        }

    def to_prompt_json(self) -> str:
        return json.dumps(self.to_prompt_dict(), ensure_ascii=False, indent=2)


def _construire(brut: dict) -> DataDictionary:
    dimensions: list[Dimension] = []
    for d in brut.get("dimensions", []):
        dimensions.append(
            Dimension(
                champ=d["champ"],
                libelle=d["libelle"],
                description=d.get("description", ""),
                type=d.get("type", "categoriel"),
                derive=bool(d.get("derive", False)),
                table=d.get("table", ""),
                synonymes=tuple(d.get("synonymes", [])),
                alias=tuple(d.get("alias", [])),
                valeurs=tuple(
                    Valeur(source=str(v["source"]), libelle=str(v["libelle"]))
                    for v in d.get("valeurs", [])
                ),
                colonnes_sources=tuple(d.get("colonnes_sources", [])),
                ordre=tuple(d.get("ordre", [])),
                definition_dax=d.get("definition_dax"),
            )
        )

    mesures: list[Mesure] = []
    for m in brut.get("mesures", []):
        mesures.append(
            Mesure(
                cle=m["cle"],
                nom=m["nom"],
                description=m.get("description", ""),
                type=m.get("type", "decimal"),
                format=m.get("format", ""),
                definition_dax=m.get("definition_dax", ""),
                table=m.get("table", ""),
                colonnes_sources=tuple(m.get("colonnes_sources", [])),
                synonymes=tuple(m.get("synonymes", [])),
                alias=tuple(m.get("alias", [])),
                unite=m.get("unite"),
            )
        )

    dim_par_champ = {d.champ: d for d in dimensions}
    mes_par_cle = {m.cle: m for m in mesures}

    resolveur: dict[str, str] = {}

    def _enregistrer(terme: str, cible: str) -> None:
        cle = normaliser(terme)
        if cle and cle not in resolveur:
            resolveur[cle] = cible

    for d in dimensions:
        _enregistrer(d.champ, d.champ)
        _enregistrer(d.libelle, d.champ)
        for s in (*d.synonymes, *d.alias):
            _enregistrer(s, d.champ)
    for m in mesures:
        _enregistrer(m.cle, m.cle)
        _enregistrer(m.nom, m.cle)
        for s in (*m.synonymes, *m.alias):
            _enregistrer(s, m.cle)

    return DataDictionary(
        version=brut.get("version", "0"),
        modele_semantique=brut.get("modele_semantique") or brut.get("dataset", {}),
        dimensions=tuple(dimensions),
        mesures=tuple(mesures),
        _dim_par_champ=dim_par_champ,
        _mes_par_cle=mes_par_cle,
        _resolveur=resolveur,
    )


@lru_cache(maxsize=4)
def _load_cache(chemin: str) -> DataDictionary:
    brut = json.loads(Path(chemin).read_text(encoding="utf-8"))
    return _construire(brut)


def load_dictionary(chemin: str | Path | None = None) -> DataDictionary:
    """Charge le dictionnaire de donnees (avec cache par chemin)."""
    p = Path(chemin) if chemin is not None else DICTIONARY_PATH
    return _load_cache(str(p.resolve()))
