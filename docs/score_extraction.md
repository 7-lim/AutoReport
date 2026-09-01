# Score de pertinence de l'extraction IA (J8)

## Méthode

`scripts/score_extraction.py` rejoue les 10 besoins métier de `tests/fixtures/`
contre Gemini et compare la spec obtenue à la spec attendue :

- **KPIs** / **dimensions** / **types de visuel** : indice de Jaccard
  (`|attendu ∩ obtenu| / |attendu ∪ obtenu|`), moyenné sur les 10 cas ;
- **specs problématiques** : specs référençant un champ hors dictionnaire, ou
  extraction en échec.

```bash
python scripts/score_extraction.py            # appel réel (10 requêtes)
python scripts/score_extraction.py --offline  # rejeu des fixtures (contrôle : 1.00 partout)
```

## Résultats mesurés (2026-08-31)

| Configuration | KPIs | Dimensions | Types de visuel | Specs problématiques | Latence / besoin |
| --- | --- | --- | --- | --- | --- |
| `gemini-3.6-flash`, réflexion par défaut | 0,84 | 0,85 | 0,42 | 1 / 10 | 11 – 108 s |
| `gemini-3.5-flash`, réflexion désactivée | **0,97** | **0,90** | 0,68 | **0 / 10** | **~7,5 s** |
| + prompt resserré sur les tables | — | — | ↗ (mesure partielle) | — | ~4 s |

Lecture :

- **Aucune hallucination de champ.** Le garde-fou (validation contre le
  dictionnaire) n'a jamais eu à rejeter une spec : le LLM reste dans le
  dictionnaire. C'est le résultat le plus important pour le POC.
- `gemini-3.5-flash` sans réflexion est **~12× plus rapide** que `3.6-flash` pour
  une qualité égale ou meilleure sur cette tâche (extraction guidée par un schéma
  strict : la réflexion n'apporte rien). D'où le choix par défaut.
- Le score « types de visuel » est le plus bas parce que le modèle **ajoute** des
  visuels que les fixtures n'attendent pas (une carte KPI de synthèse, une table de
  détail). Ce n'est pas toujours une erreur — les fixtures sont volontairement
  minimales. Le prompt a été resserré (règles 3 et 4 : table rare, pas de doublon
  mesure × dimension), ce qui a corrigé les cas mesurés avant épuisement du quota.

## Écarts connus, non corrigés

- **Fixture 2** (`churn_selon_anciennete`) : le modèle choisit `anciennete_mois`
  (courbe continue) là où la fixture attend `tranche_anciennete` (4 paliers). Les
  deux sont défendables et le dictionnaire propose explicitement les deux usages ;
  c'est la fixture qui est arbitraire, pas le modèle.

## Contrainte d'exploitation : quota

Le palier gratuit Google AI Studio est limité à **20 requêtes par jour et par
modèle** (`GenerateRequestsPerDayPerProjectPerModel-FreeTier`). Un passage complet
du score consomme 10 requêtes.

Conséquences :

- la chaîne de repli (`GEMINI_MODELES_SECOURS`) donne ~80 requêtes/jour au total,
  puisque le quota est **par modèle** ;
- au-delà, `QuotaEpuiseError` est levée avec un message explicite — le pipeline
  n'insiste jamais sur un modèle déjà à sec ;
- **avant une démo** : vérifier le quota (`python -m nlu --online --fixture 1`) et
  garder `--offline` comme filet (rejeu instantané des 10 besoins de référence).
