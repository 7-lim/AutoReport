---
name: matrix
description: Croiser deux dimensions dans un tableau croise (lignes x colonnes) pour une ou plusieurs mesures.
regle: RARE. Tableau croise : axe en lignes, legende en colonnes, une ou plusieurs mesures. Seulement si le besoin demande explicitement un tableau croise ; sinon prefere bar_chart avec legende.
declencheurs: tableau croise, matrice, matrix, pivot
---

# matrix (visuel PBIR `pivotTable`)

## Quand l'utiliser

- Le besoin demande un tableau croise : "taux de resiliation par contrat et par
  service internet, en tableau".
- Plusieurs mesures a lire pour chaque croisement de deux dimensions.
- Pour une comparaison visuelle, un `bar_chart` avec legende se lit plus vite.

## Roles des champs

| Champ de la spec | Role PBIR | Regle |
| --- | --- | --- |
| `axe` | Rows | obligatoire : la dimension en lignes |
| `legende` | Columns | optionnelle : la dimension en colonnes |
| `mesures` | Values | une ou plusieurs mesures |

## Pieges

- Deux dimensions a beaucoup de valeurs donnent une grille illisible.
- Sans `legende`, une matrix n'est qu'une `table` : preferer la table.

## Exemple

Besoin : "Tableau croise du taux de resiliation par contrat et service internet."

```json
{"type": "matrix", "titre": "Taux de resiliation par contrat et service internet",
 "mesures": ["taux_resiliation"], "axe": "contrat", "legende": "service_internet"}
```
