"""Construction des projections de champs PBIR et resolution des noms reels.

Dans un visual.json, un champ se refere a une entite (table) + une propriete :
- une colonne : {"Column": {"Expression": {"SourceRef": {"Entity": T}}, "Property": C}}
- une mesure  : {"Measure": {"Expression": {"SourceRef": {"Entity": T}}, "Property": M}}
avec queryRef = "T.P" et nativeQueryRef = "P".

Noms reels :
- dimension : le nom de colonne dans le modele (canonique par defaut ; sinon le nom
  rapproche par nlu.binding) ;
- mesure : le NOM d'affichage de la mesure ("Taux de resiliation"), pas la cle
  canonique ("taux_resiliation") — c'est ainsi qu'on reference une mesure en DAX.
"""

from __future__ import annotations

from nlu.binding import Binding
from nlu.dictionary import DataDictionary

TABLE_PAR_DEFAUT = "Clients"


def entite(dico: DataDictionary) -> str:
    modele = dico.modele_semantique
    if modele.get("table"):
        return str(modele["table"]).strip()
    tables = modele.get("tables") or []
    if tables:
        return str(tables[0].get("nom") or TABLE_PAR_DEFAUT).strip()
    return TABLE_PAR_DEFAUT


def entite_dimension(champ: str, dico: DataDictionary) -> str:
    dimension = dico.get_dimension(champ)
    return dimension.table or entite(dico) if dimension else entite(dico)


def entite_mesure(cle: str, dico: DataDictionary) -> str:
    mesure = dico.get_mesure(cle)
    return mesure.table or entite(dico) if mesure else entite(dico)


def nom_reel_dimension(champ: str, binding: Binding | None = None) -> str:
    if binding is not None:
        reel = binding.nom_reel(champ)
        if reel:
            return reel
    return champ


def nom_reel_mesure(cle: str, dico: DataDictionary, binding: Binding | None = None) -> str:
    if binding is not None:
        reel = binding.nom_reel(cle)
        if reel:
            return reel
    m = dico.get_mesure(cle)
    return m.nom if m else cle


def projection_colonne(entity: str, colonne: str, *, active: bool = False) -> dict:
    proj = {
        "field": {
            "Column": {
                "Expression": {"SourceRef": {"Entity": entity}},
                "Property": colonne,
            }
        },
        "queryRef": f"{entity}.{colonne}",
        "nativeQueryRef": colonne,
    }
    if active:
        proj["active"] = True
    return proj


def projection_mesure(entity: str, mesure: str) -> dict:
    return {
        "field": {
            "Measure": {
                "Expression": {"SourceRef": {"Entity": entity}},
                "Property": mesure,
            }
        },
        "queryRef": f"{entity}.{mesure}",
        "nativeQueryRef": mesure,
    }


def tri_par_mesure(entity: str, mesure: str, direction: str = "Descending") -> dict:
    return {
        "sort": [
            {
                "field": {
                    "Measure": {
                        "Expression": {"SourceRef": {"Entity": entity}},
                        "Property": mesure,
                    }
                },
                "direction": direction,
            }
        ],
        "isDefaultSort": True,
    }
