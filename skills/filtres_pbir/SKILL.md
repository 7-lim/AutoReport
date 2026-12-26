---
name: filtres_pbir
description: Ecrire les filtres de la spec dans le rapport PBIR (filtres de niveau rapport).
---

# filtres_pbir (filterConfig de report.json)

## Quand l'utiliser

- Le besoin restreint la population etudiee : "seniors seulement", "clients en
  contrat mensuel", "anciennete superieure a 12 mois".
- Le filtre s'applique a tout le rapport (toutes les pages, tous les visuels).
- Pas pour comparer des groupes : "seniors versus non-seniors" est un axe
  d'analyse (`axe` d'un graphique), pas un filtre.

## Traduction des operateurs

| Operateur de la spec | Filtre PBIR | Dimensions |
| --- | --- | --- |
| `egal`, `dans` | Categorical : `In` (valeurs) | toutes |
| `different` | Categorical : `Not` + `In` | toutes |
| `superieur`, `inferieur` | Advanced : `Comparison` (> ou <) | numeriques seulement |
| `entre` | Advanced : `And` de deux comparaisons (>= et <=, bornes incluses) | numeriques seulement |

- Les valeurs de la spec sont les libelles francais du dictionnaire ; le filtre
  ecrit la valeur stockee dans le modele (`valeurs[].source`).
- Dimension numerique (`numerique_continu`, `numerique_discret`) : `12` devient
  `12L` (entier), `12,5` devient `12.5D` (decimal). Sinon, texte entre quotes.

## Pieges

- Une comparaison (`superieur`, `inferieur`, `entre`) sur une dimension non
  numerique (ex. `tranche_anciennete`) n'est pas ecrite : elle reste dans la trace,
  a ajouter a la main, avec la raison. Preferer `dans` avec les tranches voulues.
- `egal` / `different` attendent 1 valeur, `entre` exactement 2.
- Les valeurs hors du dictionnaire sont signalees par `valider_spec` : le filtre
  ne filtrerait rien.

## Exemples

Besoin : "Taux de resiliation par contrat, pour les clients seniors."

```json
{"champ": "senior", "operateur": "egal", "valeurs": ["Oui"]}
```

Besoin : "... pour les clients presents depuis plus de 12 mois."

```json
{"champ": "anciennete_mois", "operateur": "superieur", "valeurs": ["12"]}
```
