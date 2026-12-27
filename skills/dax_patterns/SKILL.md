---
name: dax_patterns
description: Modeles DAX des mesures et colonnes calculees du modele, et comment le rapport les reference.
---

# dax_patterns (connaissance, pas d'outil)

AutoReport n'ecrit pas de DAX dans le rapport : les mesures vivent dans le modele
semantique, creees par l'equipe Power BI (voir `docs/powerbi_setup.md`). Un visuel
reference une mesure par son **nom d'affichage** (`Taux de resiliation`), jamais par
sa cle (`taux_resiliation`). La definition DAX de chaque concept est dans le
dictionnaire (`definition_dax`) ; ce skill en donne les modeles.
L'agent des mesures (`--mesures`, `agents/mesures.py`) suit ces modeles pour proposer
le DAX d'un KPI absent du dictionnaire, dans `<Nom>.mesures_proposees.md`, a relire
avant creation dans le modele.

## Modeles utilises par le dictionnaire

| Besoin | Modele DAX | Exemple du dictionnaire |
| --- | --- | --- |
| Compter des lignes | `COUNTROWS('Table')` | `nb_clients` |
| Compter un sous-ensemble | `CALCULATE(COUNTROWS('Table'), 'Table'[col] = "Oui")` | `nb_clients_resilies` |
| Taux / part | `DIVIDE([Numerateur], [Denominateur])` | `taux_resiliation` |
| Moyenne d'une colonne | `AVERAGE('Table'[col])` | `arpu`, `anciennete_moyenne` |
| Somme d'une colonne | `SUM('Table'[col])` | `revenu_total` |
| Tranches (colonne calculee) | `SWITCH(TRUE(), [col] <= 12, "0-12 mois", ...)` | `tranche_anciennete` |
| Comptage d'options (colonne calculee) | `VAR a = IF(...,1,0) ... RETURN a + b + ...` | `nombre_services` |

## Pieges

- Toujours `DIVIDE` pour un taux : pas d'erreur quand le denominateur vaut 0.
- Un taux se calcule a partir de mesures (`DIVIDE([A], [B])`), pas en faisant la
  moyenne d'une colonne de taux : la moyenne de taux par categorie est fausse.
- Une mesure qui reutilise une autre mesure la reference par son nom d'affichage
  entre crochets : `[Nombre de clients]`.
- Une tranche ou un comptage par ligne est une **colonne calculee** (utilisable en
  axe ou en filtre), pas une mesure.
- Les valeurs comparees (`"Oui"`) sont celles stockees dans le modele
  (`valeurs[].source` du dictionnaire), pas forcement les libelles affiches.
