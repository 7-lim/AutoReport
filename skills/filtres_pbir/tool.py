"""Skill filtres_pbir : filtres de la spec -> filterConfig PBIR de niveau rapport.

Un filtre de la spec restreint la population etudiee (ex. seniors seulement) :
il s'applique a toutes les pages, donc au niveau rapport (report.json). Format
repris d'un export reel de Power BI Desktop : `field` reference la table par son
nom, `filter.Where` par l'alias declare dans `From`.

Un filtre que ce skill ne sait pas traduire (comparaison sur une dimension non
numerique, valeur non numerique...) n'est pas ecrit : il reste dans la trace, a
ajouter a la main, avec la raison.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from generator.fields import entite_dimension, nom_reel_dimension
from generator.names import slugifier
from nlu.binding import Binding
from nlu.dictionary import DataDictionary, Dimension, normaliser
from nlu.schema import Filtre, Operateur

#: types de dimension (dictionnaire) dont les valeurs sont des nombres
TYPES_NUMERIQUES = {"numerique_continu", "numerique_discret"}

#: QueryComparisonKind du schema semanticQuery
_PLUS_GRAND = 1
_PLUS_GRAND_OU_EGAL = 2
_PLUS_PETIT = 3
_PLUS_PETIT_OU_EGAL = 4

_ALIAS = "t"


class FiltreNonTraduisible(ValueError):
    """Filtre a laisser dans la trace (le message dit pourquoi)."""


@dataclass(frozen=True)
class FiltreManuel:
    filtre: Filtre
    raison: str


@dataclass
class ResultatFiltres:
    filtres: list[dict] = field(default_factory=list)  # entrees de filterConfig.filters
    ecrits: list[Filtre] = field(default_factory=list)
    manuels: list[FiltreManuel] = field(default_factory=list)


def _val(x) -> str:
    return x.value if hasattr(x, "value") else str(x)


def _litteral_texte(valeur: str) -> str:
    return "'" + valeur.replace("'", "''") + "'"


def _litteral_nombre(valeur: str) -> str:
    """'12' -> 12L (entier), '12,5' / '12.5' -> 12.5D (decimal)."""
    texte = valeur.strip().replace(",", ".")
    try:
        nombre = float(texte)
    except ValueError:
        raise FiltreNonTraduisible(f"valeur non numerique {valeur!r}") from None
    if nombre.is_integer() and "." not in texte:
        return f"{int(nombre)}L"
    return f"{nombre!r}D"


def _valeur_modele(dim: Dimension, valeur: str) -> str:
    """Libelle francais de la spec -> valeur stockee dans le modele (Valeur.source)."""
    cible = normaliser(valeur)
    for v in dim.valeurs:
        if cible in (normaliser(v.libelle), normaliser(v.source)):
            return v.source
    return valeur


def _litteral(dim: Dimension, valeur: str) -> dict:
    if dim.type in TYPES_NUMERIQUES:
        return {"Literal": {"Value": _litteral_nombre(valeur)}}
    return {"Literal": {"Value": _litteral_texte(_valeur_modele(dim, valeur))}}


def _comparaison(colonne: dict, genre: int, litteral: dict) -> dict:
    return {"Comparison": {"ComparisonKind": genre, "Left": colonne, "Right": litteral}}


def _condition(f: Filtre, dim: Dimension, colonne: dict) -> tuple[str, dict]:
    """(type de filtre PBIR, condition) pour un filtre de la spec."""
    op = _val(f.operateur)
    valeurs = list(f.valeurs)
    if not valeurs:
        raise FiltreNonTraduisible("aucune valeur")

    if op in (Operateur.EGAL.value, Operateur.DANS.value, Operateur.DIFFERENT.value):
        dans = {"In": {"Expressions": [colonne], "Values": [[_litteral(dim, v)] for v in valeurs]}}
        if op == Operateur.DIFFERENT.value:
            return "Categorical", {"Not": {"Expression": dans}}
        return "Categorical", dans

    if dim.type not in TYPES_NUMERIQUES:
        raise FiltreNonTraduisible(f"'{op}' sur une dimension non numerique")
    if op == Operateur.ENTRE.value:
        if len(valeurs) != 2:
            raise FiltreNonTraduisible(f"'entre' attend 2 valeurs, {len(valeurs)} fournie(s)")
        bas, haut = (_litteral(dim, v) for v in valeurs)
        return "Advanced", {"And": {
            "Left": _comparaison(colonne, _PLUS_GRAND_OU_EGAL, bas),
            "Right": _comparaison(colonne, _PLUS_PETIT_OU_EGAL, haut),
        }}
    if len(valeurs) != 1:
        raise FiltreNonTraduisible(f"'{op}' attend 1 valeur, {len(valeurs)} fournie(s)")
    genre = _PLUS_GRAND if op == Operateur.SUPERIEUR.value else _PLUS_PETIT
    return "Advanced", _comparaison(colonne, genre, _litteral(dim, valeurs[0]))


def construire_filtre(f: Filtre, numero: int, *, dico: DataDictionary,
                      binding: Binding | None = None) -> dict:
    """Entree de filterConfig.filters pour un filtre de la spec ; leve
    FiltreNonTraduisible si le filtre doit rester manuel."""
    dim = dico.get_dimension(f.champ)
    if dim is None:
        raise FiltreNonTraduisible(f"dimension inconnue du dictionnaire : {f.champ!r}")
    entite = entite_dimension(f.champ, dico)
    propriete = nom_reel_dimension(f.champ, binding)
    colonne = {"Column": {"Expression": {"SourceRef": {"Source": _ALIAS}}, "Property": propriete}}
    type_filtre, condition = _condition(f, dim, colonne)
    return {
        "name": f"filtre_{numero:02d}_{slugifier(f.champ, defaut='champ', max_len=32)}",
        "field": {"Column": {"Expression": {"SourceRef": {"Entity": entite}}, "Property": propriete}},
        "type": type_filtre,
        "filter": {
            "Version": 2,
            "From": [{"Name": _ALIAS, "Entity": entite, "Type": 0}],
            "Where": [{"Condition": condition}],
        },
        "howCreated": "User",
    }


def construire_filtres(filtres: list[Filtre], *, dico: DataDictionary,
                       binding: Binding | None = None) -> ResultatFiltres:
    resultat = ResultatFiltres()
    for numero, f in enumerate(filtres, start=1):
        try:
            resultat.filtres.append(construire_filtre(f, numero, dico=dico, binding=binding))
        except FiltreNonTraduisible as exc:
            resultat.manuels.append(FiltreManuel(f, str(exc)))
        else:
            resultat.ecrits.append(f)
    return resultat
