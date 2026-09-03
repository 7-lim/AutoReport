"""Genere une version francisee du CSV Telco Customer Churn (IBM).

Contexte reel de l'equipe Power BI : datasets ET rapports en francais. Le dataset
public retenu pour le POC est en anglais ; on le francise (noms de colonnes +
valeurs categorielles) pour que le POC reflete la situation reelle.

  Entree : data/WA_Fn-UseC_-Telco-Customer-Churn.csv   (telechargement Kaggle)
  Sortie : data/telco_churn_fr.csv                      (UTF-8, colonnes + valeurs FR)

Ce script est deterministe et rejouable. La table de correspondance ci-dessous
sert aussi de documentation du mapping anglais -> francais.
"""

from __future__ import annotations

import csv
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
SOURCE = RACINE / "data" / "WA_Fn-UseC_-Telco-Customer-Churn.csv"
CIBLE = RACINE / "data" / "telco_churn_fr.csv"

# --- noms de colonnes : anglais -> francais (ordre de sortie) ------------------
COLONNES: dict[str, str] = {
    "customerID": "id_client",
    "gender": "genre",
    "SeniorCitizen": "senior",
    "Partner": "partenaire",
    "Dependents": "personnes_a_charge",
    "tenure": "anciennete_mois",
    "PhoneService": "service_telephonique",
    "MultipleLines": "lignes_multiples",
    "InternetService": "service_internet",
    "OnlineSecurity": "securite_en_ligne",
    "OnlineBackup": "sauvegarde_en_ligne",
    "DeviceProtection": "protection_appareil",
    "TechSupport": "support_technique",
    "StreamingTV": "streaming_tv",
    "StreamingMovies": "streaming_films",
    "Contract": "contrat",
    "PaperlessBilling": "facturation_dematerialisee",
    "PaymentMethod": "mode_paiement",
    "MonthlyCharges": "charges_mensuelles",
    "TotalCharges": "charges_totales",
    "Churn": "resiliation",
}

# Colonnes numeriques : on normalise les blancs. Le CSV Kaggle met " " (espace)
# dans TotalCharges pour les clients d'anciennete 0 -> on ecrit une valeur vide,
# lue comme "manquante" par Power BI / pandas (et non comme la chaine " ").
COLONNES_NUMERIQUES = {"anciennete_mois", "charges_mensuelles", "charges_totales"}

_OUI_NON = {"Yes": "Oui", "No": "Non"}
_SERVICE = {"Yes": "Oui", "No": "Non", "No internet service": "Pas d'acces internet"}

# --- valeurs categorielles : anglais -> francais (par colonne francaise) -------
VALEURS: dict[str, dict[str, str]] = {
    "genre": {"Male": "Homme", "Female": "Femme"},
    "senior": {"0": "Non", "1": "Oui"},
    "partenaire": _OUI_NON,
    "personnes_a_charge": _OUI_NON,
    "service_telephonique": _OUI_NON,
    "facturation_dematerialisee": _OUI_NON,
    "resiliation": _OUI_NON,
    "lignes_multiples": {
        "Yes": "Oui",
        "No": "Non",
        "No phone service": "Pas de service telephonique",
    },
    "service_internet": {"DSL": "DSL", "Fiber optic": "Fibre optique", "No": "Aucun"},
    "securite_en_ligne": _SERVICE,
    "sauvegarde_en_ligne": _SERVICE,
    "protection_appareil": _SERVICE,
    "support_technique": _SERVICE,
    "streaming_tv": _SERVICE,
    "streaming_films": _SERVICE,
    "contrat": {"Month-to-month": "Mensuel", "One year": "Un an", "Two year": "Deux ans"},
    "mode_paiement": {
        "Electronic check": "Cheque electronique",
        "Mailed check": "Cheque par courrier",
        "Bank transfer (automatic)": "Virement bancaire (automatique)",
        "Credit card (automatic)": "Carte de credit (automatique)",
    },
}


def franciser(source: Path = SOURCE, cible: Path = CIBLE) -> int:
    if not source.exists():
        raise SystemExit(
            f"Source absente : {source}\n"
            "Telecharge d'abord le CSV Kaggle (voir data/README.md)."
        )

    with source.open(encoding="utf-8-sig", newline="") as f:
        lecteur = csv.DictReader(f)
        manquantes = set(COLONNES) - set(lecteur.fieldnames or [])
        if manquantes:
            raise SystemExit(f"Colonnes attendues absentes du CSV source : {sorted(manquantes)}")
        lignes = list(lecteur)

    with cible.open("w", encoding="utf-8", newline="") as f:
        ecrivain = csv.DictWriter(f, fieldnames=list(COLONNES.values()))
        ecrivain.writeheader()
        for row in lignes:
            nouvelle = {}
            for col_en, col_fr in COLONNES.items():
                valeur = row[col_en]
                if col_fr in COLONNES_NUMERIQUES:
                    valeur = valeur.strip()
                mapping = VALEURS.get(col_fr)
                if mapping and valeur in mapping:
                    valeur = mapping[valeur]
                nouvelle[col_fr] = valeur
            ecrivain.writerow(nouvelle)

    return len(lignes)


if __name__ == "__main__":
    n = franciser()
    print(f"OK : {CIBLE.relative_to(RACINE)}  ({n} lignes)")
