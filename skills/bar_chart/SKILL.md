---
name: bar_chart
description: Comparer une ou plusieurs mesures entre les categories d'une dimension (barres groupees).
regle: comparer une mesure entre les categories d'une dimension (axe obligatoire) ;
---

# bar_chart (visuel PBIR `barChart`)

## Quand l'utiliser

- Comparer une mesure entre les valeurs d'une dimension sans ordre naturel :
  type de contrat, mode de paiement, service internet, senior / non senior.
- C'est le choix par defaut d'un besoin "X par Y", "X selon Y", "X entre A et B".
- Pour une dimension ordonnee (tranches, nombre de services, anciennete), preferer
  `line_chart`.

## Roles des champs

| Champ de la spec | Role PBIR | Regle |
| --- | --- | --- |
| `axe` | Category | obligatoire : une dimension du dictionnaire |
| `mesures` | Y | une mesure en general ; deux au plus, de meme unite |
| `legende` | Series | optionnelle : une seconde dimension, peu de valeurs |

Les barres sont triees par la premiere mesure, en ordre decroissant.

## Pieges

- Sans `axe`, le visuel n'a pas de sens : la validation le signale.
- Ne pas melanger un taux (%) et un montant (EUR) dans le meme visuel : deux
  echelles differentes se lisent mal. Faire deux visuels.
- Une `legende` a beaucoup de valeurs rend les barres illisibles.
- Pas de doublon : deux visuels ne montrent pas le meme couple (mesure, axe).

## Exemples

Besoin : "Taux de resiliation par type de contrat."

```json
{"type": "bar_chart", "titre": "Taux de resiliation par type de contrat",
 "mesures": ["taux_resiliation"], "axe": "contrat"}
```

Besoin : "Churn par contrat, en distinguant le service internet."

```json
{"type": "bar_chart", "titre": "Taux de resiliation par contrat et service internet",
 "mesures": ["taux_resiliation"], "axe": "contrat", "legende": "service_internet"}
```
