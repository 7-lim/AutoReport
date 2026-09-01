# Premier rapport dans Power BI Desktop — pas à pas (débutant)

Objectif : voir **un** rapport généré s'ouvrir dans Power BI Desktop.
Chemin le plus court : chargement du CSV + 4 mesures. ~15 min.

> Les noms de menus sont donnés en **français (anglais)**. Adapte selon ta langue.
> ⚠️ **Zéro accent** dans les noms de table, colonnes et mesures. Le rapport
> généré référence `Clients`, `contrat`, `Taux de resiliation`… au caractère près.

---

## Étape 0 — le CSV francisé (déjà fait)

Dans le terminal, à la racine du projet :

```bash
python scripts/franciser_dataset.py
```

Doit afficher `OK : data\telco_churn_fr.csv (7043 lignes)`. Note le chemin complet,
p. ex. `D:\amaris_auto_report\data\telco_churn_fr.csv`.

---

## Étape 1 — nouveau fichier + vérifier PBIR

1. Ouvre **Power BI Desktop**. Ferme l'écran d'accueil (croix).
2. **Fichier (File) > Options et paramètres (Options and settings) > Options >
   Fonctionnalités en préversion (Preview features)**.
3. La case **« Store reports using enhanced metadata format (PBIR) »** doit être
   **cochée**. Si tu viens de la cocher : **OK**, puis **ferme et rouvre Power BI
   Desktop**.

---

## Étape 2 — charger le CSV

1. Ruban **Accueil (Home) > Obtenir les données (Get data) > Texte/CSV (Text/CSV)**.
2. Sélectionne `data\telco_churn_fr.csv`. **Ouvrir**.
3. Une fenêtre d'aperçu s'ouvre. Vérifie en haut :
   - **Origine du fichier (File origin)** = `65001: Unicode (UTF-8)`
   - **Délimiteur (Delimiter)** = `Virgule (Comma)`
   - Tu dois voir 21 colonnes : `id_client`, `genre`, … `contrat`, …,
     `charges_mensuelles`, `charges_totales`, `resiliation`.
4. Clique **Charger (Load)** (le bouton simple, **pas** « Transformer les données »).
5. À droite, le volet **Données (Data)** affiche une table `telco_churn_fr`.

> ⚠️ **Colonnes décimales et locale française.** Le CSV utilise le point comme
> séparateur décimal (`29.85`). Si ta locale Windows est française, Power BI
> importe `charges_mensuelles` et `charges_totales` en **texte**, et les mesures
> `AVERAGE`/`SUM` échouent (« cannot work with values of type String »).
> Correction : ruban **Home > Transform data**, clic droit sur l'en-tête de
> `charges_mensuelles` > **Change Type > Using Locale…** > *Decimal Number* +
> *English (United States)*. Idem pour `charges_totales`. Puis **Close & Apply**.

---

## Étape 3 — renommer la table en `Clients`

1. Dans le volet **Données (Data)** à droite, **double-clique** sur le nom
   `telco_churn_fr` (ou clic droit > **Renommer (Rename)**).
2. Tape **`Clients`** puis **Entrée**. (Majuscule au C, sans accent, sans espace.)

---

## Étape 4 — créer 4 mesures

Pour **chaque** mesure : clic droit sur la table **`Clients`** dans le volet
Données > **Nouvelle mesure (New measure)**. Une barre de formule apparaît en haut.
**Efface tout** ce qu'elle contient, **colle** le bloc ci-dessous (nom **et**
formule d'un coup), puis clique la **coche ✓** (ou Entrée).

Respecte l'ordre : la 3ᵉ utilise les deux premières.

**1.**
```DAX
Nombre de clients = COUNTROWS('Clients')
```

**2.**
```DAX
Nombre de clients resilies = CALCULATE(COUNTROWS('Clients'), 'Clients'[resiliation] = "Oui")
```

**3.**
```DAX
Taux de resiliation = DIVIDE([Nombre de clients resilies], [Nombre de clients])
```

**4.**
```DAX
Revenu mensuel moyen = AVERAGE('Clients'[charges_mensuelles])
```

Après chaque validation, une petite icône **calculatrice** apparaît sous `Clients`
dans le volet Données. Tu dois en avoir **4**.

*(Optionnel, pour un joli affichage : clique la mesure `Taux de resiliation`, puis
ruban **Outils de mesure (Measure tools) > Format > Pourcentage**, 1 décimale.
Idem `Revenu mensuel moyen` en **Monétaire (Currency)**.)*

---

## Étape 5 — enregistrer en projet `.pbip`

1. **Fichier (File) > Enregistrer sous (Save as)**.
2. Type de fichier : **Projet Power BI (*.pbip) (Power BI project)**.
3. Crée un **dossier vide** dédié, p. ex. `Documents\demo-autoreport\`.
4. Nom du fichier : **`Telco`**. **Enregistrer**.

Tu obtiens sur le disque :
```
Documents\demo-autoreport\
    Telco.pbip
    Telco.Report\          (rapport vide créé par Desktop — on n'y touche pas)
    Telco.SemanticModel\   (← notre modèle : tables + 4 mesures)
```

Laisse Power BI Desktop ouvert.

---

## Étape 6 — générer le rapport

Dans le terminal, à la racine du projet (remplace le chemin par ton dossier) :

```bash
python -m generator --fixture 1 --nom "Demo churn" --modele Telco --sortie "C:\Users\...\Documents\demo-autoreport"
```

Ça crée `demo-autoreport\demo_churn.Report\` + `demo-autoreport\demo_churn.trace.md`.
La sortie du terminal se termine par « Etape suivante ».

Vérifie que les fichiers sont conformes (optionnel) :

```bash
python scripts/valider_pbir.py "C:\Users\...\Documents\demo-autoreport\demo_churn.Report"
```

Doit afficher `0 erreur(s) de schema`.

---

## Étape 7 — ouvrir le rapport généré

1. Dans Power BI Desktop : **Fichier (File) > Ouvrir un rapport (Open report) >
   Parcourir les rapports (Browse reports)**.
2. En bas à droite de la fenêtre, change le filtre de type sur **« Tous les
   fichiers » (All files)** si besoin.
3. Va dans `Documents\demo-autoreport\demo_churn.Report\` et sélectionne
   **`definition.pbir`**. **Ouvrir**.
4. S'il demande de garder/abandonner les modifications du fichier courant : choisis
   ce que tu veux (le modèle est déjà enregistré).

**Résultat attendu** : une page « Demo churn » avec 2 graphiques à barres —
*Taux de resiliation par type de contrat* et *Revenu mensuel moyen par type de
contrat*, en français.

---

## Si ça ne s'ouvre pas

Copie-moi :

1. le **message d'erreur complet** de Power BI Desktop (il nomme souvent le fichier
   fautif) ;
2. le contenu du fichier `visual.json` ou `page.json` cité ;
3. la sortie de `python scripts/valider_pbir.py "...\demo_churn.Report"`.

Causes probables : une mesure mal nommée (accent, faute de frappe), table non
nommée `Clients`, ou version de schéma PBIR décalée (Microsoft les change souvent).

**« Required artifact is missing … definition.pbism »** : le rapport n'est pas
dans le même dossier que `<modele>.SemanticModel/`, ou `--modele` ne correspond
pas au nom exact du `.pbip` enregistré. Régénère avec le bon `--modele` et le bon
`--sortie`.

**« AVERAGE / SUM cannot work with values of type String »** : colonne décimale
importée en texte (locale française + point décimal). Voir l'encadré de l'étape 2.

---

## Aller plus loin (autres fixtures)

Fixtures 2, 5, 7 ont besoin de colonnes calculées / mesures en plus. Voir
`docs/powerbi_setup.md` (liste complète des 9 mesures + 2 colonnes calculées).
Après les avoir créées, régénère avec `--fixture N` et rouvre le `definition.pbir`.
