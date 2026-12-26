# `skills/` — registre des skills

Un dossier par savoir-faire. Le registre (`skills/__init__.py`) découvre tout
sous-dossier qui contient un `SKILL.md` ; les autres (ex. `__pycache__`) sont ignorés.

| Fichier | Rôle |
| --- | --- |
| `SKILL.md` | En-tête `name` (= nom du dossier) + `description` (une ligne) + `regle` (skills de visuel : la ligne de choix injectée dans les prompts), puis : quand l'utiliser, rôles des champs, pièges, exemples. C'est ce qu'un agent lit avec `charger_skill(nom)`. |
| `template.json` | Skill de visuel : squelette `visual.json` (mise en forme statique, `queryState` vide). |
| `tool.py` | Skill de visuel : `VISUAL_TYPE`, `AXE_OBLIGATOIRE`, `construire(visualisation, contexte) -> dict` et `valider(visualisation, dico) -> list[ProblemeValidation]`. |

Un skill de visuel est un dossier avec `template.json`. Un skill de connaissance (sans visuel) n'a que son `SKILL.md`. Un skill outillé
qui n'est pas un visuel a un `tool.py` sans `VISUAL_TYPE`, appelé via
`obtenir_skill(nom).outil`.

## Autres skills outillés

| Skill | Rôle |
| --- | --- |
| `choix_visuel` | Assemble la règle « Choix des visuels » des prompts (pipeline et Concepteur) : une ligne par valeur de `TypeVisuel`, tirée de l'en-tête `regle` du skill du visuel. Son `SKILL.md` est un arbre de décision. |
| `mise_en_page` | Répartit les visuels en pages (4 au plus par page, cartes KPI d'abord) et les place sur 1280 × 720 : cartes en haut, grille 2 colonnes. |
| `filtres_pbir` | Filtres de la spec → `filterConfig` de `report.json` (Categorical `In` / `Not In`, Advanced `Comparison` sur les dimensions numériques). Les filtres non traduisibles restent dans la trace. |

## Skills de visuel

| Skill | `visualType` PBIR | Rôles de données |
| --- | --- | --- |
| `carte_kpi` | `card` | `Values` (une mesure) |
| `bar_chart` | `barChart` | `Category` (axe) + `Y` (mesures) + `Series` (légende) optionnel |
| `line_chart` | `lineChart` | `Category` (axe) + `Y` (mesures) + `Series` (légende) optionnel |
| `table` | `tableEx` | `Values` : colonnes (`axe`, `legende`) puis mesures |
| `matrix` | `pivotTable` | `Rows` (axe) + `Columns` (légende) + `Values` (mesures) |
| `slicer` | `slicer` | `Values` (axe), aucune mesure ; visuel compact (rangée du haut) |
| `donut` | `donutChart` | `Category` (axe) + `Y` (une mesure additive) |
| `scatter` | `scatterChart` | `Category` (axe : un point par valeur) + `X` (1re mesure) + `Y` (2e mesure) + `Series` optionnel |
| `combo` | `lineStackedColumnComboChart` | `Category` (axe) + `Y` (1re mesure, colonnes) + `Y2` (mesures suivantes, courbe) |

Rôles et `visualType` vérifiés sur des exports réels de Power BI Desktop.
Attributs optionnels de `tool.py` : `AXE_OBLIGATOIRE`, `MESURES_REQUISES` (faux pour
le slicer), `GRAPHIQUE` (faux pour un visuel compact : carte KPI, slicer, hors de la
limite de graphiques du Critique et placé dans la rangée du haut).

- `generator/visuals.py::construire_visuel()` choisit le skill du type de visuel et
  lui passe un `ContexteVisuel` (dictionnaire, `name`, `position`, binding).
- `nlu/validation.py` ajoute les contrôles de `valider()` à ceux de `valider_spec`
  (chemins relatifs au visuel, préfixés par `visualisations[i]`).
- `agents/outils.py` refuse un visuel que `valider()` signale (le LLM corrige dans le
  même run) et exige une mesure si `MESURES_REQUISES`.
- Lire le registre n'importe aucun `tool.py` : chaque module d'outil est chargé au
  premier usage du skill (`nlu.prompt` lit les règles à l'import).
- Les briques communes (template, query triée par la première mesure, titre) sont
  dans `skills/_commun.py`. Tout champ injecté est un nom **réel** du modèle
  (résolu via le dictionnaire et, si fourni, `nlu.binding`), jamais codé en dur.
- Schéma cible : `visualContainer/2.4.0` (voir `generator/schemas.py`).

## API

```python
from skills import lister_skills, charger_skill, obtenir_skill, skills_visuels

lister_skills()                 # [(nom, description), ...]
charger_skill("bar_chart")      # SKILL.md complet
obtenir_skill("table").visual_type   # "tableEx"
```

## Ajouter un type de visuel

1. Créer `skills/<nom>/` avec `SKILL.md`, `template.json` et `tool.py`.
2. Ajouter `<nom>` à l'enum `TypeVisuel` (`nlu/schema.py`).

Écrire la ligne `regle` dans l'en-tête du `SKILL.md` : elle entre dans la règle
« Choix des visuels » des prompts. Rien d'autre à modifier : `tests/test_skills.py` le vérifie, et
`test_tous_les_types_de_la_spec_sont_generables` garantit que chaque valeur de
`TypeVisuel` a son skill.

## Skills de connaissance (`SKILL.md` seul)

| Skill | Contenu |
| --- | --- |
| `dax_patterns` | Modèles DAX des mesures et colonnes calculées du dictionnaire ; un visuel référence une mesure par son nom d'affichage. |
| `telecom_kpis` | KPIs du modèle (churn, ARPU, ancienneté, adoption) : définitions, vocabulaire du besoin, axes habituels, pièges des données. |
| `theme_branding` | Thème de base `CY24SU10` (couleurs des séries et sémantiques) et règles de couleur ; charte d'entreprise à venir. |
| `revue_rapport` | Grille de relecture : contenu, choix des visuels, titres, accessibilité. Base des contrôles du Critique (Phase 5). |

Un `SKILL.md` ne cite que des clés du dictionnaire (texte entre backticks et
exemples JSON) : `test_skill_md_ne_cite_que_des_cles_du_dictionnaire` le vérifie.
