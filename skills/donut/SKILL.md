---
name: donut
description: Montrer les parts d'un total entre quelques categories (anneau).
regle: RARE. Parts d'un total entre quelques categories (axe obligatoire, une seule mesure additive : nombre ou somme, jamais un taux ni une moyenne). Seulement si le besoin demande explicitement une part du total ; sinon bar_chart.
declencheurs: part du total, parts, proportion, pourcentage du total, donut, camembert, anneau, share of total, shares, pie chart
---

# donut (visuel PBIR `donutChart`)

## Quand l'utiliser

- Le besoin demande explicitement la part de chaque categorie dans un total :
  "part des clients par type de contrat", "repartition en pourcentage du total".
- Peu de categories (2 a 5).

## Roles des champs

| Champ de la spec | Role PBIR | Regle |
| --- | --- | --- |
| `axe` | Category | obligatoire : les parts |
| `mesures` | Y | une seule mesure additive (`nb_clients`, `revenu_total`) |
| `legende` | - | interdite |

## Pieges

- Jamais un taux ou une moyenne (`taux_resiliation`, `arpu`) : leurs valeurs par
  categorie ne s'additionnent pas en un total.
- Au-dela de 5 categories, les parts se comparent mal : `bar_chart`.
- Comparer des valeurs entre categories (et non des parts) : `bar_chart`.

## Exemple

Besoin : "Part des clients par type de contrat."

```json
{"type": "donut", "titre": "Part des clients par type de contrat",
 "mesures": ["nb_clients"], "axe": "contrat"}
```
