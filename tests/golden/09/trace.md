# Trace de generation - golden

- Genere le : <date>
- Besoin reformule : Analyse du revenu mensuel moyen (ARPU) selon la présence de personnes à charge et d'un partenaire.
- Modele cible : Telco.SemanticModel  (table `Clients`)
- Dossier : `golden.Report/`

## KPIs (mesures)
- arpu  ->  mesure `Revenu mensuel moyen`  -- Moyenne des charges mensuelles par client (ARPU - Average Revenue Per User).

## Dimensions
- A des personnes a charge [personnes_a_charge]  ->  colonne `personnes_a_charge`  [exact]
- A un partenaire [partenaire]  ->  colonne `partenaire`  [exact]

## Filtres (a ajouter manuellement dans Power BI Desktop)
- (aucun)

## Visualisations
- bar_chart - "ARPU par présence de personnes à charge et de partenaire"
    - fichier : `definition/pages/golden/visuals/v01_arpu_par_presence_de_personnes_a/visual.json`
    - mesure(s) : Revenu mensuel moyen
    - axe : personnes_a_charge
    - legende : partenaire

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
- `golden.Report/definition/pages/golden/visuals/v01_arpu_par_presence_de_personnes_a/visual.json`

## Etape suivante
1. Placer `golden.Report/` a cote du dossier `Telco.SemanticModel/` (reference relative `../Telco.SemanticModel` dans definition.pbir).
2. Dans Power BI Desktop : Fichier > Ouvrir un rapport > `golden.Report/definition.pbir`. Le modele est charge automatiquement.
3. Verifier l'ouverture sans erreur, relire, puis Enregistrer sous / publier.
