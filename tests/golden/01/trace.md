# Trace de generation - golden

- Genere le : <date>
- Besoin reformule : Analyse du taux de résiliation selon le type de contrat, avec le revenu mensuel moyen correspondant.
- Modele cible : Telco.SemanticModel  (table `Clients`)
- Dossier : `golden.Report/`

## KPIs (mesures)
- taux_resiliation  ->  mesure `Taux de resiliation`  -- Part des clients ayant resilie : clients resilies / nombre de clients.
- arpu  ->  mesure `Revenu mensuel moyen`  -- Moyenne des charges mensuelles par client (ARPU - Average Revenue Per User).

## Dimensions
- Type de contrat [contrat]  ->  colonne `contrat`  [exact]

## Filtres (a ajouter manuellement dans Power BI Desktop)
- (aucun)

## Visualisations
- bar_chart - "Taux de résiliation par type de contrat"
    - fichier : `definition/pages/golden/visuals/v01_taux_de_resiliation_par_type_de/visual.json`
    - mesure(s) : Taux de resiliation
    - axe : contrat
- bar_chart - "Revenu mensuel moyen (ARPU) par type de contrat"
    - fichier : `definition/pages/golden/visuals/v02_revenu_mensuel_moyen_arpu_par_ty/visual.json`
    - mesure(s) : Revenu mensuel moyen
    - axe : contrat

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
- `golden.Report/definition/pages/golden/visuals/v01_taux_de_resiliation_par_type_de/visual.json`
- `golden.Report/definition/pages/golden/visuals/v02_revenu_mensuel_moyen_arpu_par_ty/visual.json`

## Etape suivante
1. Placer `golden.Report/` a cote du dossier `Telco.SemanticModel/` (reference relative `../Telco.SemanticModel` dans definition.pbir).
2. Dans Power BI Desktop : Fichier > Ouvrir un rapport > `golden.Report/definition.pbir`. Le modele est charge automatiquement.
3. Verifier l'ouverture sans erreur, relire, puis Enregistrer sous / publier.
