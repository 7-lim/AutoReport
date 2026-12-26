# Trace de generation - golden

- Genere le : <date>
- Besoin reformule : Spec de reference avec 6 visuels : 2 cartes KPI et 4 graphiques.
- Modele cible : Telco.SemanticModel  (table `Clients`)
- Dossier : `golden.Report/`

## KPIs (mesures)
- nb_clients  ->  mesure `Nombre de clients`  -- Comptage total de clients (lignes de la table Clients).
- taux_resiliation  ->  mesure `Taux de resiliation`  -- Part des clients ayant resilie : clients resilies / nombre de clients.
- arpu  ->  mesure `Revenu mensuel moyen`  -- Moyenne des charges mensuelles par client (ARPU - Average Revenue Per User).

## Dimensions
- Type de contrat [contrat]  ->  colonne `contrat`  [exact]
- Mode de paiement [mode_paiement]  ->  colonne `mode_paiement`  [exact]
- Tranche d'anciennete [tranche_anciennete]  ->  colonne `tranche_anciennete`  [exact]
- Type de connexion internet [service_internet]  ->  colonne `service_internet`  [exact]

## Filtres
- (aucun)

## Visualisations
- 2 pages (4 visuels au plus par page) : golden, golden_p2
- bar_chart - "Taux de resiliation par contrat"
    - fichier : `definition/pages/golden/visuals/v01_taux_de_resiliation_par_contrat/visual.json`
    - mesure(s) : Taux de resiliation
    - axe : contrat
- carte_kpi - "Nombre de clients"
    - fichier : `definition/pages/golden/visuals/v02_nombre_de_clients/visual.json`
    - mesure(s) : Nombre de clients
- bar_chart - "Taux de resiliation par mode de paiement"
    - fichier : `definition/pages/golden/visuals/v03_taux_de_resiliation_par_mode_de/visual.json`
    - mesure(s) : Taux de resiliation
    - axe : mode_paiement
- line_chart - "Taux de resiliation par anciennete"
    - fichier : `definition/pages/golden_p2/visuals/v04_taux_de_resiliation_par_ancienne/visual.json`
    - mesure(s) : Taux de resiliation
    - axe : tranche_anciennete
- carte_kpi - "Revenu mensuel moyen"
    - fichier : `definition/pages/golden/visuals/v05_revenu_mensuel_moyen/visual.json`
    - mesure(s) : Revenu mensuel moyen
- bar_chart - "Revenu mensuel moyen par service internet"
    - fichier : `definition/pages/golden_p2/visuals/v06_revenu_mensuel_moyen_par_service/visual.json`
    - mesure(s) : Revenu mensuel moyen
    - axe : service_internet

## Reconciliation
- champs du modele fournis : id_client, genre, senior, partenaire, personnes_a_charge, anciennete_mois, service_telephonique, lignes_multiples, service_internet, securite_en_ligne, sauvegarde_en_ligne, protection_appareil, support_technique, streaming_tv, streaming_films, contrat, facturation_dematerialisee, mode_paiement, charges_mensuelles, charges_totales, resiliation, tranche_anciennete, nombre_services, Nombre de clients, Nombre de clients resilies, Taux de resiliation, Revenu mensuel moyen, Revenu total, Anciennete moyenne, Nombre moyen de services souscrits, Taux d'abonnes a la securite en ligne, Taux d'abonnes a la sauvegarde en ligne
- non rapproches : (aucun)
- ambigus : (aucun)

## Fichiers generes
- `golden.Report/StaticResources/SharedResources/BaseThemes/CY24SU10.json`
- `golden.Report/definition.pbir`
- `golden.Report/.platform`
- `golden.Report/definition/version.json`
- `golden.Report/definition/report.json`
- `golden.Report/definition/pages/pages.json`
- `golden.Report/definition/pages/golden/page.json`
- `golden.Report/definition/pages/golden_p2/page.json`
- `golden.Report/definition/pages/golden/visuals/v01_taux_de_resiliation_par_contrat/visual.json`
- `golden.Report/definition/pages/golden/visuals/v02_nombre_de_clients/visual.json`
- `golden.Report/definition/pages/golden/visuals/v03_taux_de_resiliation_par_mode_de/visual.json`
- `golden.Report/definition/pages/golden_p2/visuals/v04_taux_de_resiliation_par_ancienne/visual.json`
- `golden.Report/definition/pages/golden/visuals/v05_revenu_mensuel_moyen/visual.json`
- `golden.Report/definition/pages/golden_p2/visuals/v06_revenu_mensuel_moyen_par_service/visual.json`

## Etape suivante
1. Placer `golden.Report/` a cote du dossier `Telco.SemanticModel/` (reference relative `../Telco.SemanticModel` dans definition.pbir).
2. Dans Power BI Desktop : Fichier > Ouvrir un rapport > `golden.Report/definition.pbir`. Le modele est charge automatiquement.
3. Verifier l'ouverture sans erreur, relire, puis Enregistrer sous / publier.
