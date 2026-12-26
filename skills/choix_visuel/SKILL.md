---
name: choix_visuel
description: Choisir le type de visuel d'apres le besoin (valeur globale, comparaison, evolution, detail).
---

# choix_visuel

La regle courte de chaque type est dans l'en-tete `regle` de son skill ; les
prompts l'assemblent (regle 3, "Choix des visuels"). Ce guide aide a trancher.

## Arbre de decision

1. Le besoin demande une valeur globale, sans axe d'analyse ("vue d'ensemble",
   "chiffres cles", "nombre total") -> `carte_kpi`, une carte par mesure.
2. Le besoin a un axe d'analyse ("par", "selon", "entre", "versus") :
   - la dimension a un ordre naturel (tranches, nombre de services, anciennete) ou
     le besoin parle d'evolution -> `line_chart` ;
   - sinon -> `bar_chart`.
3. Le besoin demande explicitement un detail, une liste, un tableau, ou 3 mesures
   ou plus cote a cote par categorie -> `table`.
4. En cas de doute entre deux types, prendre le plus simple (barres).

## Pieges

- Un besoin "X par Y" ne demande pas de carte KPI en plus du graphique.
- "Evolution" sans dimension temporelle : le modele n'a pas d'historique, l'axe est
  une dimension ordonnee (anciennete, nombre de services).
- Une mesure par visuel en general ; deux mesures dans le meme visuel seulement si
  elles ont la meme unite.

## Exemples

- "Vue d'ensemble : nombre de clients et taux de churn" -> 2 `carte_kpi`.
- "Taux de resiliation par mode de paiement" -> `bar_chart`, axe `mode_paiement`.
- "Evolution du churn selon l'anciennete" -> `line_chart`, axe `tranche_anciennete`.
