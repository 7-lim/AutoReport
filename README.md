# AutoReport (POC)

Transformer un **besoin métier écrit en français** en une **première ébauche de
rapport Power BI** (couche PBIR), relue ensuite par l'équipe Power BI.

Voir [CLAUDE.md](CLAUDE.md) pour le cadrage complet et [docs/cadrage.md](docs/cadrage.md).
Pour comprendre le flux, les dossiers et le rôle des fichiers, voir
[docs/architecture.md](docs/architecture.md) et [RECAP_PROJET_AutoReport.txt](RECAP_PROJET_AutoReport.txt).

## État d'avancement

| Brique | État |
| --- | --- |
| Dataset Telco francisé (`scripts/franciser_dataset.py` → `data/telco_churn_fr.csv`) | fait |
| Dictionnaire de données FR : concepts + `alias` + `synonymes` + DAX (`data_dictionary/`) | fait |
| Jeu de test : 10 besoins métier + specs attendues (`tests/fixtures/`) | fait |
| Compréhension IA : prompt FR + schéma strict + validation (`nlu/`) | fait |
| Extraction Gemini (Google AI Studio) | fait |
| Réconciliation concept ↔ nom de colonne réel (`nlu/binding.py`) | fait |
| Templates PBIR + génération du dossier `<Nom>.Report/` (`generator/`) | fait |
| Conformité aux schémas PBIR Microsoft (`scripts/valider_pbir.py`) | vérifiée |
| Ouverture dans Power BI Desktop (fixture 1, 2 visuels, vraies valeurs) | vérifiée le 2026-09-01 |
| Modèle sémantique de démo complet (9 mesures + 2 colonnes calculées) | en cours |

## Installation

```bash
python -m venv .venv
.venv\Scripts\Activate.ps1        # Windows PowerShell
pip install -r requirements.txt
copy .env.example .env            # puis coller la clé GEMINI_API_KEY
python scripts/franciser_dataset.py   # génère data/telco_churn_fr.csv
```

Clé Gemini : https://aistudio.google.com/apikey

## Utilisation

```bash
# Appel Gemini sur une fixture (clé GEMINI_API_KEY requise) :
python -m nlu --fixture 1

# Appel réel à Gemini (nécessite GEMINI_API_KEY dans .env) :
python -m nlu "Taux de résiliation par type de contrat, avec le revenu mensuel moyen."

# Réconciliation avec les vrais noms de colonnes du modèle ouvert :
python -m nlu --fixture 1 --champs-modele data/telco_churn_fr.csv
python -m nlu --fixture 1 --champs-modele "type_contrat,churn_rate,arpu_mensuel"
```

Sortie : trace lisible (KPIs / dimensions / filtres / visuels), spec JSON,
réconciliation éventuelle, rapport de validation.

### Tout vérifier en une commande

```bash
python scripts/verifier.py            # tests + Gemini + génération + schémas PBIR
```

Imprime un tableau OK/NON par étape et un verdict global.

### Générer le rapport PBIR

```bash
python -m generator --fixture 1 --sortie out/
python -m generator "Taux de résiliation par type de contrat" --sortie out/ --nom "Churn contrat"
```

Produit `out/<Nom>.Report/` (couche rapport PBIR) + `out/<Nom>.trace.md`. Placer ce
dossier à côté de `<modèle>.SemanticModel/`, puis ouvrir
`out/<Nom>.Report/definition.pbir` dans Power BI Desktop.

### Construire un dictionnaire depuis un modèle ou des CSV

Le constructeur lit un modèle sémantique TMDL (et ses CSV facultatifs) ou un jeu
de CSV sans modèle. Il produit un brouillon JSON et un rapport de contrôle :

```bash
python -m dictionary_builder --modele demo-autoReport/Teleco.SemanticModel `
  --sortie out/ --nom telco

python -m dictionary_builder --csv clients=data/clients.csv `
  --sortie out/ --nom clients --langue-donnees en
```

Les fichiers `*_dictionary.draft.json` et `*_dictionary.rapport.md` sont destinés
à une relecture humaine avant utilisation dans le pipeline NLU.

### Evaluer la qualité du dictionnaire généré

Le scoreur compare un dictionnaire généré à une référence de référence (par défaut
`data_dictionary/telco_dictionary.json`) et mesure la couverture des dimensions,
des mesures et des tables :

```bash
python scripts/score_dictionnaire.py --draft out/telco_dictionary.draft.json
python scripts/score_dictionnaire.py --draft out/telco_dictionary.draft.json --reference data_dictionary/telco_dictionary.json --json
```

Le script retourne un score global entre 0 et 1 et signale les concepts manquants
ou en trop. Il sert de garde-fou avant de passer à l'étape suivante du pipeline.

Vérifier la conformité aux schémas Microsoft (optionnel, réseau + `jsonschema`) :

```bash
python scripts/valider_pbir.py out/<Nom>.Report
```

## Tests

```bash
pytest                 # suite de tests (les appels Gemini sont simulés)
pytest -m live         # score de pertinence sur un vrai appel Gemini (clé requise)
PBIR_SCHEMA_VALIDATION=1 pytest -m pbir_schema   # conformité PBIR (réseau + jsonschema)

python scripts/score_extraction.py            # score détaillé (10 requêtes Gemini)
python scripts/score_extraction.py            # 10 appels Gemini
```

Résultats mesurés et pièges de l'API Gemini (modèles retirés, 503, quota gratuit de
**20 requêtes/jour et par modèle**) : [docs/score_extraction.md](docs/score_extraction.md).

## Principe de conception

Le **dictionnaire de données** (`data_dictionary/telco_dictionary.json`) est le
seul artefact couplé au dataset. Changer de dataset = remplacer ce fichier.

- Le LLM raisonne sur des **clés canoniques** et ne peut produire que des champs du
  dictionnaire (garde-fou anti-hallucination).
- Les **noms techniques réels varient** d'une table à l'autre (`prix` vs `prix_eur`…).
  Chaque concept liste ses `alias` ; `nlu/binding.py` rapproche les colonnes du
  modèle ouvert des concepts (exact → normalisé → approché) et signale les
  non-trouvés, ambiguïtés et collisions.
- Le pipeline **ne télécharge aucune donnée** et **ne gère aucune connexion** : le
  modèle sémantique est ouvert manuellement dans Power BI Desktop.
