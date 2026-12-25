"""Golden test : le rapport PBIR genere pour des specs figees ne change pas.

Garde-fou des refactorisations (Phase 3 : registre de skills). Specs d'entree :
les 10 specs enregistrees du pipeline (tests/enregistrements/, reponse figee du
LLM, aucun appel reseau) et trois specs ecrites a la main qui couvrent ce qu'elles
n'utilisent pas (table, legende, filtre ; plus de 4 visuels, donc deux pages ;
chaque type de visuel).

Chaque fichier du dossier .Report est compare octet par octet a tests/golden/,
sauf le theme embarque (copie d'un asset) ; le `logicalId` aleatoire de
.platform et la date de la trace sont masques.

Mise a jour volontaire des fichiers attendus :
    AUTOREPORT_GOLDEN_MAJ=1 pytest tests/test_golden.py
"""

from __future__ import annotations

import json
import os
import re
import shutil
from pathlib import Path

import pytest

from generator import generer_rapport
from nlu.schema import RapportSpec, TypeVisuel

RACINE = Path(__file__).resolve().parent
GOLDEN = RACINE / "golden"
ENREGISTREMENTS = RACINE / "enregistrements"
CHAMPS_MODELE = RACINE / "fixtures" / "champs_modele_telco.txt"

#: spec a la main : les cas absents des specs enregistrees
SPEC_COUVERTURE = {
    "titre_rapport": "Couverture des types de visuel",
    "reformulation": "Spec de reference qui utilise table, legende et filtre.",
    "kpis": ["nb_clients", "taux_resiliation", "arpu"],
    "dimensions": ["contrat", "service_internet", "senior"],
    "filtres": [{"champ": "senior", "operateur": "egal", "valeurs": ["Non"]}],
    "visualisations": [
        {"type": "carte_kpi", "titre": "Nombre de clients", "mesures": ["nb_clients"]},
        {
            "type": "bar_chart",
            "titre": "Taux de resiliation par contrat et service internet",
            "mesures": ["taux_resiliation"],
            "axe": "contrat",
            "legende": "service_internet",
        },
        {
            "type": "line_chart",
            "titre": "Revenu mensuel moyen par contrat",
            "mesures": ["arpu"],
            "axe": "contrat",
        },
        {
            "type": "table",
            "titre": "Detail par contrat et service internet",
            "mesures": ["nb_clients", "arpu"],
            "axe": "contrat",
            "legende": "service_internet",
        },
    ],
}


#: spec a la main : plus de 4 visuels, donc deux pages (skill mise_en_page)
SPEC_DEUX_PAGES = {
    "titre_rapport": "Rapport sur deux pages",
    "reformulation": "Spec de reference avec 6 visuels : 2 cartes KPI et 4 graphiques.",
    "kpis": ["nb_clients", "taux_resiliation", "arpu"],
    "dimensions": ["contrat", "mode_paiement", "tranche_anciennete", "service_internet"],
    "filtres": [],
    "visualisations": [
        {"type": "bar_chart", "titre": "Taux de resiliation par contrat",
         "mesures": ["taux_resiliation"], "axe": "contrat"},
        {"type": "carte_kpi", "titre": "Nombre de clients", "mesures": ["nb_clients"]},
        {"type": "bar_chart", "titre": "Taux de resiliation par mode de paiement",
         "mesures": ["taux_resiliation"], "axe": "mode_paiement"},
        {"type": "line_chart", "titre": "Taux de resiliation par anciennete",
         "mesures": ["taux_resiliation"], "axe": "tranche_anciennete"},
        {"type": "carte_kpi", "titre": "Revenu mensuel moyen", "mesures": ["arpu"]},
        {"type": "bar_chart", "titre": "Revenu mensuel moyen par service internet",
         "mesures": ["arpu"], "axe": "service_internet"},
    ],
}


#: spec a la main : les types de visuel ajoutes en Phase 4 (skills matrix, slicer,
#: donut, scatter, combo) ; 5 visuels, donc deux pages, slicer dans la rangee du haut
SPEC_NOUVEAUX_VISUELS = {
    "titre_rapport": "Nouveaux types de visuel",
    "reformulation": "Spec de reference avec matrix, slicer, donut, scatter et combo.",
    "kpis": ["taux_resiliation", "nb_clients", "arpu"],
    "dimensions": ["contrat", "service_internet", "mode_paiement"],
    "filtres": [],
    "visualisations": [
        {"type": "matrix", "titre": "Taux de resiliation par contrat et service internet",
         "mesures": ["taux_resiliation"], "axe": "contrat", "legende": "service_internet"},
        {"type": "donut", "titre": "Part des clients par type de contrat",
         "mesures": ["nb_clients"], "axe": "contrat"},
        {"type": "scatter", "titre": "Revenu moyen et taux de resiliation par mode de paiement",
         "mesures": ["arpu", "taux_resiliation"], "axe": "mode_paiement"},
        {"type": "slicer", "titre": "Type de contrat", "mesures": [], "axe": "contrat"},
        {"type": "combo", "titre": "Clients et taux de resiliation par service internet",
         "mesures": ["nb_clients", "taux_resiliation"], "axe": "service_internet"},
    ],
}


def _specs() -> dict[str, dict]:
    specs: dict[str, dict] = {}
    for fiche in sorted(ENREGISTREMENTS.glob("*.json")):
        donnees = json.loads(fiche.read_text(encoding="utf-8"))
        reponses = [
            r for liste in donnees["reponses"].values() for r in liste
            if r.get("sortie") == "native" and r.get("reponse")
        ]
        if reponses:
            specs[fiche.stem[:2]] = reponses[0]["reponse"]
    specs["97"] = SPEC_NOUVEAUX_VISUELS
    specs["98"] = SPEC_DEUX_PAGES
    specs["99"] = SPEC_COUVERTURE
    return specs


SPECS = _specs()


def _normaliser(chemin: Path, texte: str, sortie: Path) -> str:
    if chemin.name == ".platform":
        texte = re.sub(r'"logicalId": "[^"]+"', '"logicalId": "<uuid>"', texte)
    if chemin.name.endswith(".md"):
        texte = re.sub(r"Genere le : \d{4}-\d{2}-\d{2}", "Genere le : <date>", texte)
    for forme in (str(sortie), sortie.as_posix()):
        texte = texte.replace(forme, "<sortie>")
    return texte.replace("\r\n", "\n")


def _cle(rel: str) -> str:
    """Chemin stocke sous tests/golden/ : sans `.Report/` ni `.trace.md`, que le
    .gitignore exclut (sorties de demo)."""
    rel = re.sub(r"^[^/]+\.Report/", "rapport/", rel)
    return re.sub(r"^[^/]+\.trace\.md$", "trace.md", rel)


def _fichiers(dossier: Path) -> dict[str, Path]:
    return {
        _cle(p.relative_to(dossier).as_posix()): p
        for p in sorted(dossier.rglob("*"))
        if p.is_file() and "StaticResources" not in p.parts
    }


def test_specs_couvrent_tous_les_cas():
    assert len(SPECS) == 13
    types = {v["type"] for s in SPECS.values() for v in s["visualisations"]}
    assert types == {t.value for t in TypeVisuel}
    assert any(v.get("legende") for s in SPECS.values() for v in s["visualisations"])
    assert any(s.get("filtres") for s in SPECS.values())


@pytest.mark.parametrize("ident", sorted(SPECS))
def test_rapport_genere_identique(ident, dico, tmp_path):
    spec = RapportSpec.model_validate(SPECS[ident])
    champs = [l.strip() for l in CHAMPS_MODELE.read_text(encoding="utf-8").splitlines() if l.strip()]
    rapport = generer_rapport(
        spec, dico=dico, sortie=tmp_path, nom_rapport="golden", champs_modele=champs
    )
    obtenus = _fichiers(tmp_path)
    attendu_dir = GOLDEN / ident

    if os.environ.get("AUTOREPORT_GOLDEN_MAJ") == "1":
        shutil.rmtree(attendu_dir, ignore_errors=True)
        for rel, chemin in obtenus.items():
            cible = attendu_dir / rel
            cible.parent.mkdir(parents=True, exist_ok=True)
            cible.write_text(
                _normaliser(chemin, chemin.read_text(encoding="utf-8"), tmp_path),
                encoding="utf-8", newline="\n",
            )
        pytest.skip("fichiers attendus regeneres")

    assert rapport.dossier.exists()
    attendus = _fichiers(attendu_dir)
    assert sorted(obtenus) == sorted(attendus), "liste des fichiers generes differente"
    for rel, chemin in obtenus.items():
        obtenu = _normaliser(chemin, chemin.read_text(encoding="utf-8"), tmp_path)
        attendu = attendus[rel].read_text(encoding="utf-8").replace("\r\n", "\n")
        assert obtenu == attendu, f"{ident}/{rel} differe du fichier attendu"
