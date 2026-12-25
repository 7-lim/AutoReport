# Trace de generation - golden

- Genere le : <date>
- Besoin reformule : Présentation du nombre total de clients, du taux de churn, du revenu mensuel moyen et de l'ancienneté moyenne.
- Modele cible : Telco.SemanticModel  (table `Clients`)
- Dossier : `golden.Report/`

## KPIs (mesures)
- nb_clients  ->  mesure `Nombre de clients`  -- Comptage total de clients (lignes de la table Clients).
- taux_resiliation  ->  mesure `Taux de resiliation`  -- Part des clients ayant resilie : clients resilies / nombre de clients.
- arpu  ->  mesure `Revenu mensuel moyen`  -- Moyenne des charges mensuelles par client (ARPU - Average Revenue Per User).
- anciennete_moyenne  ->  mesure `Anciennete moyenne`  -- Anciennete moyenne des clients, en mois (moyenne de anciennete_mois).

## Dimensions

## Filtres (a ajouter manuellement dans Power BI Desktop)
- (aucun)

## Visualisations
- table - "Indicateurs clés des clients"
    - fichier : `definition/pages/golden/visuals/v01_indicateurs_cles_des_clients/visual.json`
    - mesure(s) : Nombre de clients, Taux de resiliation, Revenu mensuel moyen, Anciennete moyenne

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
- `golden.Report/definition/pages/golden/visuals/v01_indicateurs_cles_des_clients/visual.json`

## Etape suivante
1. Placer `golden.Report/` a cote du dossier `Telco.SemanticModel/` (reference relative `../Telco.SemanticModel` dans definition.pbir).
2. Dans Power BI Desktop : Fichier > Ouvrir un rapport > `golden.Report/definition.pbir`. Le modele est charge automatiquement.
3. Verifier l'ouverture sans erreur, relire, puis Enregistrer sous / publier.
