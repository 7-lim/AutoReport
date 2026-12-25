---
name: carte_kpi
description: Afficher une valeur globale unique (une carte par mesure, sans axe).
regle: une valeur unique, sans axe (une carte par mesure) ;
---

# carte_kpi (visuel PBIR `card`)

## Quand l'utiliser

- Le besoin demande des chiffres cles ou une vue d'ensemble, sans axe d'analyse :
  "nombre total de clients", "taux de churn global", "revenu mensuel moyen".
- Pas pour un besoin "X par Y" : la valeur globale n'y repond pas, c'est un
  graphique qui le fait.

## Roles des champs

| Champ de la spec | Role PBIR | Regle |
| --- | --- | --- |
| `mesures` | Values | exactement une mesure |
| `axe`, `legende` | - | interdits |

## Pieges

- Une carte avec plusieurs mesures ou avec un axe : la validation le signale.
  Faire une carte par mesure.
- Une carte qui repete la mesure d'un graphique voisin n'apporte rien si le besoin
  ne demande pas la valeur globale.

## Exemple

Besoin : "Vue d'ensemble : nombre total de clients et taux de churn global."

```json
[{"type": "carte_kpi", "titre": "Nombre de clients", "mesures": ["nb_clients"]},
 {"type": "carte_kpi", "titre": "Taux de resiliation", "mesures": ["taux_resiliation"]}]
```
