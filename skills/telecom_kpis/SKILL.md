---
name: telecom_kpis
description: KPIs telecom du modele (churn, ARPU, anciennete, adoption des services) : definitions, axes utiles, pieges.
---

# telecom_kpis (connaissance, pas d'outil)

Modele : une ligne = un client (photo a une date, pas d'historique). Les cles
ci-dessous sont celles du dictionnaire ; seules elles peuvent apparaitre dans une spec.

## KPIs

| KPI metier | Cle | Definition | Format |
| --- | --- | --- | --- |
| Nombre de clients | `nb_clients` | nombre de lignes de la table Clients | entier |
| Clients resilies | `nb_clients_resilies` | clients avec resiliation = Oui | entier |
| Taux de resiliation (churn) | `taux_resiliation` | resilies / nombre de clients | % |
| ARPU, revenu mensuel moyen | `arpu` | moyenne des charges mensuelles par client | EUR |
| Revenu total | `revenu_total` | somme des charges totales facturees (proxy du revenu cumule) | EUR |
| Anciennete moyenne | `anciennete_moyenne` | moyenne de l'anciennete, en mois | mois |
| Services par client | `nb_moyen_services` | moyenne du nombre de services souscrits | decimal |
| Adoption d'une option | `taux_securite_en_ligne`, `taux_sauvegarde_en_ligne` | part des clients qui ont l'option | % |

## Vocabulaire du besoin -> KPI

- "churn", "resiliation", "attrition", "depart" -> `taux_resiliation` (ou
  `nb_clients_resilies` pour un volume).
- "fidelite", "retention" -> `taux_resiliation` et souvent `anciennete_moyenne`.
- "revenu moyen", "facture moyenne", "charges mensuelles moyennes", "ARPU" -> `arpu`.
- "repartition des clients", "volume", "combien de clients" -> `nb_clients`.
- "adoption", "taux de souscription" d'une option -> le `taux_*` de cette option.

## Axes d'analyse habituels

- Churn : `contrat`, `mode_paiement`, `tranche_anciennete`, `service_internet`,
  `senior`, `facturation_dematerialisee`, `nombre_services`.
- Revenu : `service_internet`, `contrat`, `personnes_a_charge`, `partenaire`.
- Une dimension ordonnee (`tranche_anciennete`, `nombre_services`) se lit en courbe.

## Pieges

- Pas d'historique : "evolution" veut dire le long d'une dimension ordonnee
  (anciennete, nombre de services), pas dans le temps.
- `charges_totales` est vide pour les clients d'anciennete 0 : `revenu_total` les
  ignore.
- Les options valent "Pas d'acces internet" ou "Pas de service telephonique" quand
  l'offre de base manque : a compter comme "Non" pour l'adoption.
- `id_client` est un identifiant technique, jamais un axe d'analyse.
