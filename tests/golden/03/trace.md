# Trace de generation - golden

- Genere le : <date>
- Besoin reformule : Comparer le taux de résiliation des clients selon le mode de paiement utilisé.
- Modele cible : Telco.SemanticModel  (table `Clients`)
- Dossier : `golden.Report/`

## KPIs (mesures)
- taux_resiliation  ->  mesure `Taux de resiliation`  -- Part des clients ayant resilie : clients resilies / nombre de clients.
- nb_clients_resilies  ->  mesure `Nombre de clients resilies`  -- Nombre de clients ayant resilie (resiliation = Oui).

## Dimensions
- Mode de paiement [mode_paiement]  ->  colonne `mode_paiement`  [exact]

## Filtres
- (aucun)

## Visualisations
- carte_kpi - "Taux de résiliation global"
    - fichier : `definition/pages/golden/visuals/v01_taux_de_resiliation_global/visual.json`
    - mesure(s) : Taux de resiliation
- bar_chart - "Taux de résiliation par mode de paiement"
    - fichier : `definition/pages/golden/visuals/v02_taux_de_resiliation_par_mode_de/visual.json`
    - mesure(s) : Taux de resiliation
    - axe : mode_paiement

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
- `golden.Report/definition/pages/golden/visuals/v01_taux_de_resiliation_global/visual.json`
- `golden.Report/definition/pages/golden/visuals/v02_taux_de_resiliation_par_mode_de/visual.json`

## Etape suivante
1. Placer `golden.Report/` a cote du dossier `Telco.SemanticModel/` (reference relative `../Telco.SemanticModel` dans definition.pbir).
2. Dans Power BI Desktop : Fichier > Ouvrir un rapport > `golden.Report/definition.pbir`. Le modele est charge automatiquement.
3. Verifier l'ouverture sans erreur, relire, puis Enregistrer sous / publier.
