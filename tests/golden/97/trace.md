# Trace de generation - golden

- Genere le : <date>
- Besoin reformule : Spec de reference avec matrix, slicer, donut, scatter et combo.
- Modele cible : Telco.SemanticModel  (table `Clients`)
- Dossier : `golden.Report/`

## KPIs (mesures)
- taux_resiliation  ->  mesure `Taux de resiliation`  -- Part des clients ayant resilie : clients resilies / nombre de clients.
- nb_clients  ->  mesure `Nombre de clients`  -- Comptage total de clients (lignes de la table Clients).
- arpu  ->  mesure `Revenu mensuel moyen`  -- Moyenne des charges mensuelles par client (ARPU - Average Revenue Per User).

## Dimensions
- Type de contrat [contrat]  ->  colonne `contrat`  [exact]
- Type de connexion internet [service_internet]  ->  colonne `service_internet`  [exact]
- Mode de paiement [mode_paiement]  ->  colonne `mode_paiement`  [exact]

## Filtres
- (aucun)

## Visualisations
- 2 pages (4 visuels au plus par page) : golden, golden_p2
- matrix - "Taux de resiliation par contrat et service internet"
    - fichier : `definition/pages/golden/visuals/v01_taux_de_resiliation_par_contrat/visual.json`
    - mesure(s) : Taux de resiliation
    - axe : contrat
    - legende : service_internet
- donut - "Part des clients par type de contrat"
    - fichier : `definition/pages/golden/visuals/v02_part_des_clients_par_type_de_con/visual.json`
    - mesure(s) : Nombre de clients
    - axe : contrat
- scatter - "Revenu moyen et taux de resiliation par mode de paiement"
    - fichier : `definition/pages/golden/visuals/v03_revenu_moyen_et_taux_de_resiliat/visual.json`
    - mesure(s) : Revenu mensuel moyen, Taux de resiliation
    - axe : mode_paiement
- slicer - "Type de contrat"
    - fichier : `definition/pages/golden/visuals/v04_type_de_contrat/visual.json`
    - mesure(s) : (aucune)
    - axe : contrat
- combo - "Clients et taux de resiliation par service internet"
    - fichier : `definition/pages/golden_p2/visuals/v05_clients_et_taux_de_resiliation_p/visual.json`
    - mesure(s) : Nombre de clients, Taux de resiliation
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
- `golden.Report/definition/pages/golden/visuals/v02_part_des_clients_par_type_de_con/visual.json`
- `golden.Report/definition/pages/golden/visuals/v03_revenu_moyen_et_taux_de_resiliat/visual.json`
- `golden.Report/definition/pages/golden/visuals/v04_type_de_contrat/visual.json`
- `golden.Report/definition/pages/golden_p2/visuals/v05_clients_et_taux_de_resiliation_p/visual.json`

## Etape suivante
1. Placer `golden.Report/` a cote du dossier `Telco.SemanticModel/` (reference relative `../Telco.SemanticModel` dans definition.pbir).
2. Dans Power BI Desktop : Fichier > Ouvrir un rapport > `golden.Report/definition.pbir`. Le modele est charge automatiquement.
3. Verifier l'ouverture sans erreur, relire, puis Enregistrer sous / publier.
