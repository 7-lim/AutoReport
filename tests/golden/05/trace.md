# Trace de generation - golden

- Genere le : <date>
- Besoin reformule : Taux d'adoption des services de sécurité en ligne et de sauvegarde, ventilés par type de contrat.
- Modele cible : Telco.SemanticModel  (table `Clients`)
- Dossier : `golden.Report/`

## KPIs (mesures)
- taux_securite_en_ligne  ->  mesure `Taux d'abonnes a la securite en ligne`  -- Part des clients ayant souscrit l'option de securite en ligne (securite_en_ligne = Oui).
- taux_sauvegarde_en_ligne  ->  mesure `Taux d'abonnes a la sauvegarde en ligne`  -- Part des clients ayant souscrit l'option de sauvegarde en ligne (sauvegarde_en_ligne = Oui).

## Dimensions
- Type de contrat [contrat]  ->  colonne `contrat`  [exact]

## Filtres (a ajouter manuellement dans Power BI Desktop)
- (aucun)

## Visualisations
- bar_chart - "Taux d'adoption par type de contrat"
    - fichier : `definition/pages/golden/visuals/v01_taux_d_adoption_par_type_de_cont/visual.json`
    - mesure(s) : Taux d'abonnes a la securite en ligne, Taux d'abonnes a la sauvegarde en ligne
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
- `golden.Report/definition/pages/golden/visuals/v01_taux_d_adoption_par_type_de_cont/visual.json`

## Etape suivante
1. Placer `golden.Report/` a cote du dossier `Telco.SemanticModel/` (reference relative `../Telco.SemanticModel` dans definition.pbir).
2. Dans Power BI Desktop : Fichier > Ouvrir un rapport > `golden.Report/definition.pbir`. Le modele est charge automatiquement.
3. Verifier l'ouverture sans erreur, relire, puis Enregistrer sous / publier.
