---
name: slicer
description: Selecteur interactif sur une dimension, pour que le lecteur filtre lui-meme le rapport.
regle: RARE. Selecteur interactif sur une dimension (axe obligatoire, aucune mesure). Seulement si le besoin demande de pouvoir choisir ou filtrer soi-meme une valeur ; une restriction fixe est un filtre, pas un slicer.
declencheurs: choisir, selectionner, selecteur, filtrer soi-meme, filtrer lui-meme, interactif, slicer, segment, selector, interactive, pick
---

# slicer (visuel PBIR `slicer`)

## Quand l'utiliser

- Le besoin demande que le lecteur choisisse une valeur : "pouvoir selectionner le
  type de contrat", "filtrer par mode de paiement".
- Une restriction fixe ("seniors seulement") est un filtre de la spec
  (skill `filtres_pbir`), pas un slicer.

## Roles des champs

| Champ de la spec | Role PBIR | Regle |
| --- | --- | --- |
| `axe` | Values | obligatoire : la dimension a choisir |
| `mesures` | - | aucune |
| `legende` | - | interdite |

Le slicer est un visuel compact : il se place dans la rangee du haut, avec les
cartes KPI, et ne compte pas dans la limite de graphiques.

## Pieges

- Une dimension a tres nombreuses valeurs fait un selecteur long a parcourir.
- Un slicer filtre tous les visuels de la page : le titre doit dire ce qu'il filtre.

## Exemple

Besoin : "Churn par mode de paiement, avec un selecteur de type de contrat."

```json
{"type": "slicer", "titre": "Type de contrat", "mesures": [], "axe": "contrat"}
```
