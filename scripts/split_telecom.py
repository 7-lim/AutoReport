"""Decoupe data/telecom_churn.csv en 3 tables reliees, pour la demo "from scratch"
du constructeur de dictionnaire (dataset n2, colonnes laissees en anglais).

  Entree : data/telecom_churn.csv          (Kaggle "telecom churn", ~243k clients)
  Sorties :
    data/telecom_operateurs.csv   dimension : un operateur telecom  (4 lignes)
    data/telecom_clients.csv      faits     : un client             (~243k lignes)
    data/telecom_usage.csv        faits     : conso d'un client      (~243k lignes)

Relations (a creer dans Power BI Desktop) :
    telecom_clients[telecom_partner]  * --> 1  telecom_operateurs[telecom_partner]
    telecom_usage[customer_id]        1 --> 1  telecom_clients[customer_id]

Script deterministe et rejouable. Les colonnes gardent leur nom d'origine : c'est
au constructeur de dictionnaire de produire les libelles/alias/synonymes FR.
"""

from __future__ import annotations

import csv
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
SOURCE = RACINE / "data" / "telecom_churn.csv"
CIBLE_OPERATEURS = RACINE / "data" / "telecom_operateurs.csv"
CIBLE_CLIENTS = RACINE / "data" / "telecom_clients.csv"
CIBLE_USAGE = RACINE / "data" / "telecom_usage.csv"

# Colonnes de chaque table de sortie (dans l'ordre).
COLS_CLIENTS = [
    "customer_id",
    "telecom_partner",          # cle etrangere -> telecom_operateurs
    "gender",
    "age",
    "state",
    "city",
    "pincode",
    "date_of_registration",
    "num_dependents",
    "estimated_salary",
    "churn",
]
COLS_USAGE = ["customer_id", "calls_made", "sms_sent", "data_used"]

# Dimension operateur : un attribut ajoute, factuel (BSNL = operateur public de
# l'Etat indien ; Airtel / Reliance Jio / Vodafone = prives). Supprimer la colonne
# si une table a une seule colonne convient mieux.
STATUT_OPERATEUR = {
    "Airtel": "Private",
    "BSNL": "Public",
    "Reliance Jio": "Private",
    "Vodafone": "Private",
}


def decouper(source: Path = SOURCE) -> dict[str, int]:
    if not source.exists():
        raise SystemExit(f"Source absente : {source}")

    with source.open(encoding="utf-8", newline="") as f:
        lignes = list(csv.DictReader(f))

    manquantes = (set(COLS_CLIENTS) | set(COLS_USAGE)) - set(lignes[0])
    if manquantes:
        raise SystemExit(f"Colonnes attendues absentes de la source : {sorted(manquantes)}")

    operateurs = sorted({r["telecom_partner"] for r in lignes})
    inconnus = [o for o in operateurs if o not in STATUT_OPERATEUR]
    if inconnus:
        raise SystemExit(f"Operateur sans statut connu : {inconnus} (completer STATUT_OPERATEUR)")

    with CIBLE_OPERATEURS.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["telecom_partner", "operator_status"])
        for o in operateurs:
            w.writerow([o, STATUT_OPERATEUR[o]])

    with CIBLE_CLIENTS.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLS_CLIENTS, extrasaction="ignore")
        w.writeheader()
        w.writerows(lignes)

    with CIBLE_USAGE.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLS_USAGE, extrasaction="ignore")
        w.writeheader()
        w.writerows(lignes)

    return {
        "operateurs": len(operateurs),
        "clients": len(lignes),
        "usage": len(lignes),
    }


if __name__ == "__main__":
    n = decouper()
    for nom, cible in [
        ("operateurs", CIBLE_OPERATEURS),
        ("clients", CIBLE_CLIENTS),
        ("usage", CIBLE_USAGE),
    ]:
        print(f"OK : {cible.relative_to(RACINE)}  ({n[nom]} lignes)")
