---
name: line_chart
description: Montrer l'evolution d'une mesure le long d'une dimension ordonnee (courbe).
regle: evolution d'une mesure le long d'une dimension ordonnee (ex. tranche_anciennete, nombre_services, anciennete_mois) (axe obligatoire) ;
---

# line_chart (visuel PBIR `lineChart`)

## Quand l'utiliser

- Le besoin parle d'evolution, de tendance ou d'impact le long d'une dimension
  ordonnee : `tranche_anciennete`, `nombre_services`, `anciennete_mois`, une date.
- Pour des categories sans ordre (contrat, mode de paiement), preferer `bar_chart`.

## Roles des champs

| Champ de la spec | Role PBIR | Regle |
| --- | --- | --- |
| `axe` | Category | obligatoire : une dimension ordonnee |
| `mesures` | Y | une mesure en general ; deux au plus, de meme unite |
| `legende` | Series | optionnelle : une courbe par valeur, peu de valeurs |

## Pieges

- Sans `axe`, la validation le signale.
- Une courbe sur une dimension sans ordre suggere une tendance qui n'existe pas.
- Ne pas melanger un taux (%) et un montant (EUR) sur le meme axe Y.

## Exemples

Besoin : "Evolution du taux de resiliation selon l'anciennete des clients."

```json
{"type": "line_chart", "titre": "Taux de resiliation par tranche d'anciennete",
 "mesures": ["taux_resiliation"], "axe": "tranche_anciennete"}
```

Besoin : "Impact du nombre de services souscrits sur la fidelite."

```json
{"type": "line_chart", "titre": "Taux de resiliation selon le nombre de services",
 "mesures": ["taux_resiliation"], "axe": "nombre_services"}
```
