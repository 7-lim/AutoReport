---
name: table
description: Lister un detail par categorie (rare : seulement si le besoin demande un detail ou 3 mesures cote a cote).
regle: RARE. Uniquement si le besoin demande explicitement un detail ou une liste, ou si 3 mesures ou plus doivent etre lues cote a cote par categorie. Ne mets JAMAIS une table qui repete ce qu'un graphique montre deja.
---

# table (visuel PBIR `tableEx`)

## Quand l'utiliser

- RARE. Le besoin demande explicitement un detail, une liste ou un tableau.
- Ou 3 mesures ou plus doivent etre lues cote a cote pour chaque categorie.
- Jamais une table qui repete ce qu'un graphique montre deja.

## Roles des champs

Un seul role PBIR, Values, rempli dans cet ordre :

| Champ de la spec | Colonne de la table | Regle |
| --- | --- | --- |
| `axe` | 1re colonne | optionnel : la dimension detaillee |
| `legende` | 2e colonne | optionnelle : une seconde dimension |
| `mesures` | colonnes suivantes | une ou plusieurs mesures |

Les lignes sont triees par la premiere mesure, en ordre decroissant.

## Pieges

- Sans `axe` ni `legende`, la table n'a qu'une ligne : une carte suffit.
- Une table longue (dimension a beaucoup de valeurs) se lit mal sur une page de
  synthese.

## Exemple

Besoin : "Detail par contrat du nombre de clients, du taux de resiliation et du revenu moyen."

```json
{"type": "table", "titre": "Detail par type de contrat",
 "mesures": ["nb_clients", "taux_resiliation", "arpu"], "axe": "contrat"}
```
