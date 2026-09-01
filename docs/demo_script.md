# Script de démo (brouillon)

Durée cible : ~8 min. Public : manager + (idéalement) un membre de l'équipe Power BI.

## 0. Preuve que tout tourne (30 s, optionnel)

```bash
python scripts/verifier.py --online
```

Tableau OK/NON : suite de tests, extraction (hors-ligne + Gemini réel),
génération PBIR, conformité aux schémas Microsoft. Bon écran d'ouverture.

## 1. Le problème (1 min)

La première ébauche d'un rapport Power BI (choisir KPIs, axes d'analyse, poser 2-3
visuels) est faite à la main à partir d'une demande métier écrite. AutoReport
automatise cette première passe ; l'équipe Power BI relit et publie.

## 2. Entrée : un besoin métier en français (1 min)

> « Taux de résiliation par type de contrat, avec le revenu mensuel moyen associé. »

## 3. Compréhension IA (2 min)

`python -m nlu "<besoin>"`

Montrer :
- la **trace lisible** : KPIs, dimensions, filtres, visuels identifiés, en français ;
- la **spec JSON** structurée ;
- la **validation** : chaque champ est vérifié contre le dictionnaire — pas
  d'hallucination possible.

## 4. Découplage du dataset (2 min) — le point clé pour l'équipe Power BI

- Le **dictionnaire de données** est le *seul* fichier lié au dataset. Sur un
  dataset réel, on remplace ce fichier, pas le code.
- Les noms de colonnes changent d'une table à l'autre ? Démo :
  `python -m nlu --fixture 1 --champs-modele "type_contrat,churn_rate,arpu_mensuel"`
  → l'outil retrouve `contrat → type_contrat`, `taux_resiliation → churn_rate`, etc.
  et ré-exprime la spec avec les vrais noms du modèle.
- Le pipeline **ne touche jamais** aux données ni aux connexions (SharePoint,
  Oracle, lakehouse). Le modèle est ouvert manuellement, comme aujourd'hui.

## 5. Génération du rapport (2 min)

`python -m generator --fixture 1 --sortie out/`

Montrer :
- le dossier `out/<Nom>.Report/` généré (format PBIR : un fichier JSON par visuel) ;
- la trace `out/<Nom>.trace.md` : mesures, colonnes, fichiers, étapes suivantes ;
- `python scripts/valider_pbir.py out/<Nom>.Report` → conforme aux schémas Microsoft ;
- ouvrir `out/<Nom>.Report/definition.pbir` dans Power BI Desktop (à côté du modèle
  `Telco.SemanticModel/`) : page, cartes KPI, bar/line charts, titres en français.

## 6. Limites et suite (1 min)

- Pas de publication auto vers Power BI Service (licence Pro/Fabric requise).
- Templates PBIR limités à 3 pour le POC ; PBIR encore en préversion.
- Prochaine étape : test sur un dataset réel par l'équipe Power BI (remplacer le
  dictionnaire).

## Filet de sécurité pour la démo

**Avant de démarrer** (la veille et 5 min avant) :

```bash
python -m nlu --online --fixture 1     # vérifie clé + quota + modèle disponible
```

Le palier gratuit Google AI Studio est limité à **20 requêtes/jour et par modèle**
(≈80 avec la chaîne de repli). Si le quota est épuisé, le pipeline lève une erreur
explicite — pas un plantage — mais la démo en direct ne passera pas.

**Repli** : `--offline` rejoue instantanément les 10 besoins de référence, sans
réseau ni quota. Fixtures 1, 6 et 10 sont les plus lisibles :

```bash
python -m nlu --offline --fixture 10
python -m generator --offline --fixture 1 --sortie out/
```

Voir [score_extraction.md](score_extraction.md) pour les chiffres de pertinence.
