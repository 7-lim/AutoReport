---
name: scatter
description: Montrer la relation entre deux mesures, un point par valeur d'une dimension (nuage de points).
regle: RARE. Relation entre deux mesures : exactement 2 mesures (X puis Y), un point par valeur de l'axe (axe obligatoire). Seulement si le besoin demande de croiser ou correler deux indicateurs.
declencheurs: correl, relation entre, lien entre, nuage, croiser deux, scatter, relationship between, link between
---

# scatter (visuel PBIR `scatterChart`)

## Quand l'utiliser

- Le besoin demande si deux indicateurs vont ensemble : "lien entre revenu moyen et
  taux de resiliation selon le mode de paiement".
- Chaque point est une valeur de l'axe ; plus l'axe a de valeurs, plus le nuage
  est lisible.

## Roles des champs

| Champ de la spec | Role PBIR | Regle |
| --- | --- | --- |
| `axe` | Category (Details) | obligatoire : un point par valeur |
| `mesures` | X puis Y | exactement 2 mesures, dans cet ordre |
| `legende` | Series | optionnelle : couleur des points |

## Pieges

- Un axe a 2 ou 3 valeurs donne 2 ou 3 points : un `bar_chart` par mesure est
  plus clair.
- L'ordre compte : la premiere mesure est en abscisse (X).

## Exemple

Besoin : "Croiser le revenu mensuel moyen et le taux de resiliation par mode de paiement."

```json
{"type": "scatter", "titre": "Revenu mensuel moyen et taux de resiliation par mode de paiement",
 "mesures": ["arpu", "taux_resiliation"], "axe": "mode_paiement"}
```
