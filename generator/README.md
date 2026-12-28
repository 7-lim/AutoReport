# `generator/` — assemblage de la couche rapport PBIR

Entrée : une `RapportSpec` validée (ou un besoin métier via `generer_depuis_besoin`).
Sortie : un dossier `<Nom>.Report/` au format **PBIR** + une trace `<Nom>.trace.md`.

Le générateur produit **uniquement la couche rapport**. Le modèle sémantique est
ouvert manuellement dans Power BI Desktop ; `definition.pbir` y fait référence par
chemin relatif `../<modèle>.SemanticModel`.

## Utilisation

```bash
python -m generator --fixture 1 --sortie out/                   # mode agent (defaut)
python -m generator --fixture 1 --sortie out/ --mode pipeline   # une extraction, un appel
python -m generator "Taux de résiliation par type de contrat" --sortie out/ --nom "Churn contrat"
python -m generator --fixture 2 --sortie out/ --modele Telco --champs-modele data/telco_churn_fr.csv
python -m generator --modifier out/churn_contrat.Report "transforme le bar chart en line chart"
python -m generator "Part des contrats mensuels par mode de paiement" --sortie out/ --mesures --modele-desktop auto
```

Puis : placer `out/<Nom>.Report/` à côté de `<modèle>.SemanticModel/`, et ouvrir
`out/<Nom>.Report/definition.pbir` dans Power BI Desktop (Fichier > Ouvrir).

## Structure produite

```
<Nom>.Report/
  definition.pbir                     # référence byPath au modèle
  .platform                           # métadonnées Fabric/Git (logicalId neuf)
  StaticResources/SharedResources/BaseThemes/CY24SU10.json
  definition/
    version.json  report.json
    pages/
      pages.json
      <page>/
        page.json
        visuals/<v01_…>/visual.json   # 1 dossier par visuel
```

## Modules

| Module | Rôle |
| --- | --- |
| `schemas.py` | URLs + versions de schéma PBIR (jeu cohérent d'un export réel) |
| `names.py` | slugs conformes `[a-zA-Z0-9_-]`, uniques ; nom == nom de dossier |
| `fields.py` | projections PBIR (Column / Measure) + résolution des noms réels |
| `visuals.py` | `construire_visuel()` : délègue au skill du type de visuel (`skills/<type>/`) |
| `report_files.py` | `definition.pbir`, `version.json`, `report.json`, `pages.json`, `page.json`, `.platform` |
| `build.py` | orchestration : `generer_rapport()`, `generer_depuis_besoin()`, trace |
| `lecture.py` | `lire_rapport()` : dossier `<Nom>.Report/` -> `RapportSpec` (rôles `ROLES` des skills) |
| `modification.py` | `modifier_rapport()` : relecture, agents, sauvegarde `.bak`, section « Modifications » |
| `mcp_powerbi.py` | Validation DAX de l'agent des mesures sur Power BI Desktop (serveur MCP en lecture seule, opération `Validate`) |

## Résolution des noms

- **dimension** `contrat` → nom de colonne réel (canonique par défaut ; sinon
  rapproché par `nlu.binding` via `--champs-modele`).
- **mesure** `taux_resiliation` → **nom d'affichage** de la mesure
  (`Taux de resiliation`), tel qu'il doit être créé dans le modèle
  (voir `docs/powerbi_setup.md`).
- **table** : `modele_semantique.table` du dictionnaire (`Clients`) sert d'entité
  pour les colonnes **et** les mesures (simplification POC : mesures sur `Clients`).

## Limites v1

- Les **filtres** de la spec sont écrits dans `report.json` par le skill
  `filtres_pbir` ; ceux qu'il ne sait pas traduire restent dans la trace.
- Pages et placement : skill `mise_en_page` (cartes en haut, grille 2 colonnes,
  4 visuels au plus par page, pages suivantes `<nom>_p2`...).

Les 9 types de `TypeVisuel` sont générables (`carte_kpi`, `bar_chart`, `line_chart`,
`table`, `matrix`, `slicer`, `donut`, `scatter`, `combo`), un skill chacun ; un test garde-fou vérifie que l'ensemble reste couvert, pour qu'un type
produit par le LLM ne fasse jamais planter la génération.

## Validation

Structure JSON vérifiée par `pytest` (suite par défaut). Conformité aux schémas
Microsoft : `python scripts/valider_pbir.py out/<Nom>.Report` (ou
`PBIR_SCHEMA_VALIDATION=1 pytest -m pbir_schema`). Test final : ouverture sans
erreur dans Power BI Desktop.
