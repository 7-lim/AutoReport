# Power BI Desktop — modèle sémantique

## Rôle dans le pipeline

Le pipeline AutoReport ne produit **que la couche rapport** (`<Nom>.Report/`). Le
**modèle sémantique** (tables, mesures, connexion aux sources) est **ouvert
manuellement** dans Power BI Desktop et n'est jamais géré par le pipeline.

- **En réel** : l'équipe Power BI ouvre son modèle existant (SharePoint, dossiers
  partagés, base Oracle, lakehouse — import / DirectQuery / Direct Lake). Aucune
  donnée n'est téléchargée par l'outil. Il suffit ensuite d'un dictionnaire
  décrivant ce modèle, et la réconciliation (`nlu/binding.py`) rapproche les noms
  de colonnes réels des concepts du dictionnaire.
- **Pour la démo POC** : on construit une fois un petit modèle jetable à partir du
  CSV Telco francisé. C'est l'objet de ce document.

## 0. Prérequis : activer le format PBIR

Fichier > Options et paramètres > Options > **Fonctionnalités en préversion** >
cocher **« Store reports using enhanced metadata format (PBIR) »** > OK >
redémarrer Power BI Desktop. (Déjà vérifié comme activable.)

## 1. Générer le CSV francisé

```bash
python scripts/franciser_dataset.py
```

Produit `data/telco_churn_fr.csv` (colonnes + valeurs en français) à partir de
`data/WA_Fn-UseC_-Telco-Customer-Churn.csv` (téléchargement Kaggle).

## 2. Charger le CSV

1. Accueil > **Obtenir les données** > **Texte/CSV** > `data/telco_churn_fr.csv`.
2. Apreçu : origine **65001 : Unicode (UTF-8)**, délimiteur **Virgule**.
3. **Transformer les données**.

> ⚠️ **Noms exacts, sans accents.** Le rapport généré référence les tables,
> colonnes et mesures par leur nom littéral, tel qu'écrit dans
> `data_dictionary/telco_dictionary.json` — **sans accents** (`resiliation`,
> `Taux de resiliation`, `Anciennete moyenne`…). Copier-coller depuis ce document ;
> ne pas « corriger » les accents, sinon les visuels ne se lieront pas.

## 3. Nettoyage minimal dans Power Query

1. Renommer la table en **`Clients`** (exactement, sans accent).
2. Colonne **`charges_totales`** : type **Nombre décimal**. Les lignes
   `anciennete_mois = 0` ont une valeur vide → **Remplacer les valeurs** : vide par
   `0` (ou filtrer ces 11 lignes ; le noter).
3. Vérifier les types : `anciennete_mois`, `charges_mensuelles` = nombres ; le
   reste = texte. Les booléens valent `Oui` / `Non`.
4. **Fermer et appliquer**.

> Les valeurs restent telles quelles (`Mensuel`, `Fibre optique`, `Oui`…). Le
> dictionnaire fait le lien `source → libellé` ; pas de renommage de valeurs ici.

## 4. Colonnes calculées (DAX)

Modélisation > **Nouvelle colonne**. Définitions dans
`data_dictionary/telco_dictionary.json` (dimensions `derive: true`).

**tranche_anciennete**
```DAX
tranche_anciennete =
SWITCH (
    TRUE (),
    'Clients'[anciennete_mois] <= 12, "0-12 mois",
    'Clients'[anciennete_mois] <= 24, "13-24 mois",
    'Clients'[anciennete_mois] <= 48, "25-48 mois",
    "49-72 mois"
)
```
(Créer `tranche_anciennete_ordre` 1..4 puis « Trier par colonne » pour l'ordre.)

**nombre_services**
```DAX
nombre_services =
VAR Tel  = IF ( 'Clients'[service_telephonique] = "Oui", 1, 0 )
VAR Mul  = IF ( 'Clients'[lignes_multiples]     = "Oui", 1, 0 )
VAR Net  = IF ( 'Clients'[service_internet]    <> "Aucun", 1, 0 )
VAR Sec  = IF ( 'Clients'[securite_en_ligne]    = "Oui", 1, 0 )
VAR Bak  = IF ( 'Clients'[sauvegarde_en_ligne]  = "Oui", 1, 0 )
VAR Dev  = IF ( 'Clients'[protection_appareil]  = "Oui", 1, 0 )
VAR Sup  = IF ( 'Clients'[support_technique]    = "Oui", 1, 0 )
VAR STV  = IF ( 'Clients'[streaming_tv]         = "Oui", 1, 0 )
VAR SMo  = IF ( 'Clients'[streaming_films]      = "Oui", 1, 0 )
RETURN Tel + Mul + Net + Sec + Bak + Dev + Sup + STV + SMo
```

## 5. Mesures de base (DAX)

Modélisation > **Nouvelle mesure**, **sur la table `Clients`** (le générateur v1
référence les mesures via la table `Clients` ; une table `_Mesures` dédiée viendra
plus tard). Le `nom` doit correspondre **exactement** à la colonne `nom` du
dictionnaire (sans accents) :

| Nom de la mesure | DAX |
| --- | --- |
| `Nombre de clients` | `COUNTROWS ( 'Clients' )` |
| `Nombre de clients resilies` | `CALCULATE ( COUNTROWS ( 'Clients' ), 'Clients'[resiliation] = "Oui" )` |
| `Taux de resiliation` | `DIVIDE ( [Nombre de clients resilies], [Nombre de clients] )` |
| `Revenu mensuel moyen` | `AVERAGE ( 'Clients'[charges_mensuelles] )` |
| `Revenu total` | `SUM ( 'Clients'[charges_totales] )` |
| `Anciennete moyenne` | `AVERAGE ( 'Clients'[anciennete_mois] )` |
| `Nombre moyen de services souscrits` | `AVERAGE ( 'Clients'[nombre_services] )` |
| `Taux d'abonnes a la securite en ligne` | `DIVIDE ( CALCULATE ( COUNTROWS ( 'Clients' ), 'Clients'[securite_en_ligne] = "Oui" ), COUNTROWS ( 'Clients' ) )` |
| `Taux d'abonnes a la sauvegarde en ligne` | `DIVIDE ( CALCULATE ( COUNTROWS ( 'Clients' ), 'Clients'[sauvegarde_en_ligne] = "Oui" ), COUNTROWS ( 'Clients' ) )` |

Formats : `Taux …` en **Pourcentage (1 décimale)** ; `Revenu …` en **Monétaire** ;
`Anciennete moyenne`, `Nombre moyen …` en **décimal (1)**.

## 6. Enregistrer en projet PBIP nommé `Telco`

Fichier > **Enregistrer sous** > **Projet Power BI (.pbip)** > nom de fichier
**`Telco`**. On obtient un dossier projet contenant :
```
Telco/
  Telco.pbip
  Telco.Report/              (le rapport vide créé par Desktop)
  Telco.SemanticModel/       <- notre modèle
```
Le nom `Telco.SemanticModel` doit être respecté : c'est la référence par défaut du
générateur (`--modele Telco` → `definition.pbir` pointe vers `../Telco.SemanticModel`).

## 7. Test de référence

Rouvrir le `.pbip` : ouverture **sans erreur**, et les 9 mesures renvoient des
valeurs cohérentes (taux de résiliation global ≈ 26,5 %).

## 8. Générer un rapport et l'ouvrir

Générer **dans le dossier projet `Telco/`** (pour que `Telco.Report` généré soit
frère de `Telco.SemanticModel/`) :

```bash
python -m generator --fixture 1 --sortie "C:/chemin/vers/Telco" --nom "Churn par contrat" --modele Telco
```

On obtient `Telco/churn_par_contrat.Report/` + `Telco/churn_par_contrat.trace.md`.

Dans Power BI Desktop : **Fichier > Ouvrir un rapport** >
`Telco/churn_par_contrat.Report/definition.pbir`. Le modèle `Telco.SemanticModel`
se charge automatiquement (référence `../Telco.SemanticModel`).

## 9. En cas d'erreur — quoi remonter

Si Desktop affiche une **erreur bloquante** à l'ouverture, elle nomme le fichier
fautif. Copier :
- le message complet ;
- le contenu du `visual.json` / `page.json` incriminé ;
- ce que dit `python scripts/valider_pbir.py "Telco/churn_par_contrat.Report"`.

Erreurs probables et piste : nom de mesure/colonne avec accent (§2), mesure sur une
autre table que `Clients` (§5), version de schéma PBIR décalée
(`generator/schemas.py` — Microsoft les met à jour ~tous les mois).
