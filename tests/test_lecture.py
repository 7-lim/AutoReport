"""Relecture d'un rapport PBIR en RapportSpec (generator/lecture.py, Phase 6)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from generator import generer_rapport
from generator.lecture import LectureError, lire_rapport
from nlu.schema import Filtre, RapportSpec, Visualisation
from skills import skills_visuels

from tests.test_golden import CHAMPS_MODELE, SPEC_COUVERTURE, SPECS

CHAMPS = [l.strip() for l in CHAMPS_MODELE.read_text(encoding="utf-8").splitlines() if l.strip()]


def _generer(spec: RapportSpec | dict, dico, sortie: Path, champs=CHAMPS, nom="Mon rapport"):
    if isinstance(spec, dict):
        spec = RapportSpec.model_validate(spec)
    return spec, generer_rapport(spec, dico=dico, sortie=sortie, nom_rapport=nom, champs_modele=champs)


def _visuels(spec: RapportSpec) -> list[dict]:
    return [v.model_dump() for v in spec.visualisations]


def test_chaque_skill_de_visuel_declare_ses_roles():
    for nom, skill in skills_visuels().items():
        assert skill.roles, f"{nom} : ROLES manquant"
        assert set(skill.roles.values()) <= {"axe", "legende", "mesures", "champs"}, nom
    types = [s.visual_type for s in skills_visuels().values()]
    assert len(types) == len(set(types)), "deux skills rendent le meme visualType"


@pytest.mark.parametrize("ident", sorted(SPECS))
def test_aller_retour_des_specs_de_reference(ident, dico, tmp_path):
    """Generer puis relire redonne les memes visuels (ordre compris) et filtres."""
    spec, rapport = _generer(SPECS[ident], dico, tmp_path)
    lu = lire_rapport(rapport.dossier, dico, champs_modele=CHAMPS)
    assert lu.ignores == []
    assert _visuels(lu.spec) == _visuels(spec)
    assert [f.model_dump() for f in lu.spec.filtres] == [f.model_dump() for f in spec.filtres]
    assert lu.spec.reformulation == spec.reformulation
    assert lu.nom_rapport == lu.spec.titre_rapport == "Mon rapport"
    assert lu.modele_nom == "Telco"
    assert set(spec.visualisations[0].mesures) <= set(lu.spec.kpis)


def test_aller_retour_sans_champs_du_modele(dico, tmp_path):
    spec, rapport = _generer(SPEC_COUVERTURE, dico, tmp_path, champs=None)
    lu = lire_rapport(rapport.dossier, dico)
    assert _visuels(lu.spec) == _visuels(spec)


def test_noms_rapproches_des_champs_du_modele(dico, tmp_path):
    """Colonnes du modele aux noms techniques (type_contrat, type_internet) :
    la relecture revient aux cles du dictionnaire."""
    champs = ["type_contrat", "type_internet", "client_senior"]
    spec, rapport = _generer(SPEC_COUVERTURE, dico, tmp_path, champs=champs)
    visuel = (rapport.dossier / "definition").rglob("v02_*/visual.json").__next__()
    assert "type_contrat" in visuel.read_text(encoding="utf-8")
    sans = lire_rapport(rapport.dossier, dico)  # type_contrat est un alias : resolve suffit
    avec = lire_rapport(rapport.dossier, dico, champs_modele=champs)
    assert _visuels(avec.spec) == _visuels(sans.spec) == _visuels(spec)
    assert avec.spec.filtres[0].champ == "senior"


def test_filtres_de_tous_les_operateurs(dico, tmp_path):
    filtres = [
        Filtre(champ="contrat", operateur="different", valeurs=["Mensuel"]),
        Filtre(champ="mode_paiement", operateur="dans",
               valeurs=["Cheque electronique", "Cheque par courrier"]),
        Filtre(champ="anciennete_mois", operateur="entre", valeurs=["12", "24.5"]),
        Filtre(champ="nombre_services", operateur="superieur", valeurs=["2"]),
        Filtre(champ="charges_mensuelles", operateur="inferieur", valeurs=["70"]),
    ]
    spec = RapportSpec.model_validate(SPEC_COUVERTURE).model_copy(update={"filtres": filtres})
    _, rapport = _generer(spec, dico, tmp_path)
    lu = lire_rapport(rapport.dossier, dico, champs_modele=CHAMPS)
    assert [f.model_dump() for f in lu.spec.filtres] == [f.model_dump() for f in filtres]


def test_filtre_manuel_de_la_trace_signale(dico, tmp_path):
    """Un filtre non ecrit dans le PBIR (reste dans la trace) serait perdu."""
    filtres = [Filtre(champ="contrat", operateur="superieur", valeurs=["Un an"])]
    spec = RapportSpec.model_validate(SPEC_COUVERTURE).model_copy(update={"filtres": filtres})
    _, rapport = _generer(spec, dico, tmp_path)
    lu = lire_rapport(rapport.dossier, dico)
    assert lu.spec.filtres == []
    assert len(lu.ignores) == 1 and "filtre manuel" in lu.ignores[0]
    assert "superieur  Un an" in lu.ignores[0]


def _modifier_json(chemin: Path, fonction) -> None:
    donnees = json.loads(chemin.read_text(encoding="utf-8"))
    fonction(donnees)
    chemin.write_text(json.dumps(donnees), encoding="utf-8")


def test_elements_non_compris_dans_ignores(dico, tmp_path):
    _, rapport = _generer(SPEC_COUVERTURE, dico, tmp_path)
    visuels = sorted((rapport.dossier / "definition").rglob("visual.json"))
    # type inconnu
    _modifier_json(visuels[0], lambda d: d["visual"].update(visualType="gauge"))
    # champ absent du dictionnaire
    def champ_inconnu(d):
        d["visual"]["query"]["queryState"]["Y"]["projections"][0]["field"]["Measure"]["Property"] = "Marge brute"
    _modifier_json(visuels[1], champ_inconnu)
    # filtre d'un autre format
    report = rapport.dossier / "definition" / "report.json"
    _modifier_json(report, lambda d: d["filterConfig"]["filters"][0]["filter"].update(Where=[]))

    lu = lire_rapport(rapport.dossier, dico)
    assert len(lu.spec.visualisations) == 2
    assert [v.type for v in lu.spec.visualisations] == ["line_chart", "table"]
    assert lu.spec.filtres == []
    texte = " | ".join(lu.ignores)
    assert "'gauge' non gere" in texte
    assert "'Marge brute' absente du dictionnaire" in texte
    assert "filtre filtre_01_senior" in texte


def test_ordre_des_visuels_non_generes_par_position(dico, tmp_path):
    """Noms de Power BI Desktop (pas vNN_) : ordre de page puis de position."""
    spec = RapportSpec(titre_rapport="t", reformulation="r", visualisations=[
        Visualisation(type="bar_chart", titre="A", mesures=["taux_resiliation"], axe="contrat"),
        Visualisation(type="bar_chart", titre="B", mesures=["arpu"], axe="contrat"),
    ])
    _, rapport = _generer(spec, dico, tmp_path)
    for i, visuel in enumerate(sorted((rapport.dossier / "definition").rglob("visual.json"))):
        dossier = visuel.parent
        shutil.move(str(dossier), str(dossier.with_name(["zz", "aa"][i])))
    lu = lire_rapport(rapport.dossier, dico)
    assert [v.titre for v in lu.spec.visualisations] == ["A", "B"]


def test_dossier_qui_n_est_pas_un_rapport(dico, tmp_path):
    with pytest.raises(LectureError, match="pas un dossier de rapport"):
        lire_rapport(tmp_path, dico)
    (tmp_path / "definition" / "pages").mkdir(parents=True)
    with pytest.raises(LectureError, match="aucun visuel"):
        lire_rapport(tmp_path, dico)
