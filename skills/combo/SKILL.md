---
name: combo
description: Lire deux mesures d'unites differentes sur le meme axe (colonnes + courbe).
regle: RARE. Deux mesures d'unites differentes sur le meme axe : mesures = colonnes puis courbe (axe obligatoire). Seulement si le besoin le dit en toutes lettres ("dans le meme graphique", "combine", "double axe") ; "avec", "et", "associe" ne suffisent pas : un bar_chart par mesure.
declencheurs: meme graphique, combin, double axe, superpos, combo, same chart, dual axis, two axes
---

# combo (visuel PBIR `lineStackedColumnComboChart`)

## Quand l'utiliser

- Le besoin demande explicitement de voir ensemble un volume et un taux sur le meme
  axe : "nombre de clients et taux de resiliation par contrat, sur le meme graphique".
- C'est la seule facon propre de melanger deux unites (nombre et %) : deux axes Y.

## Roles des champs

| Champ de la spec | Role PBIR | Regle |
| --- | --- | --- |
| `axe` | Category | obligatoire |
| `mesures[0]` | Y (colonnes) | le volume, en general |
| `mesures[1]` | Y2 (courbe) | le taux ou la moyenne |
| `legende` | - | interdite |

## Pieges

- Deux mesures de meme unite : un `bar_chart` a deux mesures suffit.
- Plus de deux mesures rend le graphique difficile a lire.

## Exemple

Besoin : "Nombre de clients et taux de resiliation par type de contrat, sur un seul graphique."

```json
{"type": "combo", "titre": "Clients et taux de resiliation par type de contrat",
 "mesures": ["nb_clients", "taux_resiliation"], "axe": "contrat"}
```
