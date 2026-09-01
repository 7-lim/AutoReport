# Dossier `data/`

Contenu **non versionné** (voir `.gitignore` : `data/*.csv`).

## 1. CSV source (téléchargement Kaggle)

```
data/WA_Fn-UseC_-Telco-Customer-Churn.csv
```
https://www.kaggle.com/datasets/blastchar/telco-customer-churn
(~7043 lignes, un client par ligne, colonnes et valeurs en anglais).

## 2. CSV francisé (généré)

```
python scripts/franciser_dataset.py   →   data/telco_churn_fr.csv
```

Colonnes et valeurs traduites en français, pour refléter les datasets réels de
l'équipe Power BI. C'est **ce fichier** qui sert de dataset du POC ; son en-tête
est le référentiel des colonnes attendues par
`data_dictionary/telco_dictionary.json` (`modele_semantique.source_poc`).

Le mapping anglais → français est documenté dans `scripts/franciser_dataset.py`.
