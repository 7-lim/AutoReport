"""Comprehension IA : extraction de KPIs / dimensions / filtres / visualisations
a partir d'un besoin metier en francais, validee contre le dictionnaire de donnees,
puis reconciliee avec les vrais noms de champs du modele Power BI ouvert.

Point d'entree principal :
    from nlu import extraire_et_valider
    spec, resultat = extraire_et_valider("Taux de resiliation par type de contrat ...")

Reconciliation avec un modele reel :
    from nlu import reconcilier_pour_spec, appliquer_binding
    binding = reconcilier_pour_spec(dico, spec, champs_reels)
    spec_reelle = appliquer_binding(spec, binding)
"""

from nlu.schema import Filtre, RapportSpec, Visualisation
from nlu.dictionary import DataDictionary, load_dictionary
from nlu.validation import ResultatValidation, valider_spec
from nlu.extractor import extraire_et_valider, extraire_spec, trace_lisible
from nlu.binding import (
    Binding,
    BindingIncomplet,
    Correspondance,
    appliquer_binding,
    champs_depuis_source,
    reconcilier,
    reconcilier_pour_spec,
    trace_reconciliation,
)

__all__ = [
    "Filtre",
    "RapportSpec",
    "Visualisation",
    "DataDictionary",
    "load_dictionary",
    "ResultatValidation",
    "valider_spec",
    "extraire_spec",
    "extraire_et_valider",
    "trace_lisible",
    "Binding",
    "BindingIncomplet",
    "Correspondance",
    "reconcilier",
    "reconcilier_pour_spec",
    "appliquer_binding",
    "champs_depuis_source",
    "trace_reconciliation",
]
