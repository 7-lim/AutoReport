# `templates/` — templates PBIR paramétrables

Un fichier `visual.json` squelette par type de visuel supporté :

| Fichier | `visualType` PBIR | Rôles de données |
| --- | --- | --- |
| `carte_kpi.json` | `card` | `Values` (mesures) |
| `bar_chart.json` | `barChart` | `Category` (colonne) + `Y` (mesures) + `Series` optionnel |
| `line_chart.json` | `lineChart` | `Category` (colonne) + `Y` (mesures) + `Series` optionnel |
| `table.json` | `tableEx` | `Values` : colonnes (`axe`, `legende`) puis mesures |

Chaque valeur de `TypeVisuel` (schéma NLU) **doit** avoir son template ici : un test
(`test_tous_les_types_de_la_spec_sont_generables`) le garantit.

Chaque template contient la mise en forme statique (titre affiché, bordure) et un
`queryState` vide. `generator/visuals.py::construire_visuel()` le charge, y injecte
le `name`, la `position`, le `visualType`, les projections de champs et le titre.

Schéma cible : `visualContainer/2.4.0` (voir `generator/schemas.py`). Tout champ
injecté est un nom **réel** du modèle (résolu via le dictionnaire et, si fourni,
`nlu.binding`) — jamais de champ codé en dur sans validation.
