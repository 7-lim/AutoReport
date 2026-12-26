"""Registre des skills (skills/) : decouverte, en-tetes, skills de visuel."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

import skills
from generator.visuals import construire_visuel
from nlu.schema import RapportSpec, TypeVisuel, Visualisation
from nlu.validation import valider_spec
from skills import (
    SkillInconnu,
    SkillInvalide,
    charger_registre,
    charger_skill,
    lire_entete,
    lister_skills,
    obtenir_skill,
    skills_visuels,
)

VISUELS = {"bar_chart", "line_chart", "carte_kpi", "table"}


# --------------------------------------------------------------------------- #
# Registre du paquet
# --------------------------------------------------------------------------- #
def test_lister_skills_noms_et_descriptions():
    liste = lister_skills()
    assert {nom for nom, _ in liste} >= VISUELS
    for nom, description in liste:
        assert description and "\n" not in description, nom


def test_chaque_type_de_visuel_a_son_skill():
    visuels = skills_visuels()
    assert {t.value for t in TypeVisuel} <= set(visuels)
    for nom, skill in visuels.items():
        template = json.loads((skill.dossier / "template.json").read_text(encoding="utf-8"))
        assert template["visual"]["visualType"] == skill.visual_type, nom


def test_axe_obligatoire_selon_le_skill():
    assert obtenir_skill("bar_chart").axe_obligatoire
    assert obtenir_skill("line_chart").axe_obligatoire
    assert not obtenir_skill("carte_kpi").axe_obligatoire
    assert not obtenir_skill("table").axe_obligatoire


def test_charger_skill_renvoie_le_skill_md_complet():
    texte = charger_skill("table")
    assert texte.startswith("---\nname: table\n")
    assert "## Quand l'utiliser" in texte and "## Pieges" in texte


def test_skill_inconnu():
    with pytest.raises(SkillInconnu, match="camembert"):
        charger_skill("camembert")


@pytest.mark.parametrize(
    ("visuel", "attendus"),
    [
        (Visualisation(type="bar_chart", titre="t", mesures=["nb_clients"]),
         [("axe", "un visuel bar_chart devrait avoir un axe")]),
        (Visualisation(type="line_chart", titre="t", mesures=["nb_clients"], axe="contrat"), []),
        (Visualisation(type="carte_kpi", titre="t", mesures=["nb_clients", "arpu"], axe="contrat"),
         [("axe", "une carte_kpi ne devrait pas avoir d'axe"),
          ("mesures", "une carte_kpi ne devrait porter qu'une seule mesure")]),
        (Visualisation(type="table", titre="t", mesures=["nb_clients"]), []),
    ],
)
def test_valider_du_skill_chemins_relatifs(visuel, attendus, dico):
    problemes = obtenir_skill(visuel.type).valider(visuel, dico)
    assert [(p.chemin, p.message) for p in problemes] == attendus


def test_valider_spec_prefixe_le_chemin_du_visuel(dico):
    spec = RapportSpec(
        titre_rapport="T", reformulation="R", kpis=["nb_clients"], dimensions=[],
        visualisations=[Visualisation(type="bar_chart", titre="t", mesures=["nb_clients"])],
    )
    chemins = [p.chemin for p in valider_spec(spec, dico).avertissements]
    assert "visualisations[0].axe" in chemins


# --------------------------------------------------------------------------- #
# Dossiers de skills mal formes
# --------------------------------------------------------------------------- #
def _skill(dossier: Path, nom: str, entete: str, outil: str | None = None) -> Path:
    sous = dossier / nom
    sous.mkdir(parents=True)
    (sous / "SKILL.md").write_text(entete + "\n# doc\n", encoding="utf-8")
    if outil is not None:
        (sous / "tool.py").write_text(outil, encoding="utf-8")
    return sous


def test_skill_de_connaissance_sans_outil(tmp_path):
    _skill(tmp_path, "theme", "---\nname: theme\ndescription: Couleurs du theme.\n---")
    (tmp_path / "_commun").mkdir()  # pas de SKILL.md : ignore
    registre = charger_registre(tmp_path)
    assert list(registre) == ["theme"]
    assert not registre["theme"].est_visuel
    with pytest.raises(SkillInvalide, match="pas un skill de visuel"):
        registre["theme"].visual_type


def test_skill_outille_non_visuel(tmp_path):
    _skill(tmp_path, "aide", "---\nname: aide\ndescription: d\n---", "def calculer():\n    return 42\n")
    skill = charger_registre(tmp_path)["aide"]
    assert not skill.est_visuel
    assert skill.outil.calculer() == 42


@pytest.mark.parametrize(
    ("entete", "message"),
    [
        ("name: x\ndescription: d", "premiere ligne"),
        ("---\nname: x\ndescription: d", "non ferme"),
        ("---\nname x\n---", "sans ':'"),
    ],
)
def test_lire_entete_refuse(entete, message):
    with pytest.raises(SkillInvalide, match=message):
        lire_entete(entete)


def test_lire_entete_guillemets_et_bom():
    assert lire_entete('\ufeff---\nname: a\ndescription: "Une ligne."\n---\n') == {
        "name": "a", "description": "Une ligne."
    }


def test_nom_different_du_dossier(tmp_path):
    _skill(tmp_path, "theme", "---\nname: autre\ndescription: d\n---")
    with pytest.raises(SkillInvalide, match="different du dossier"):
        charger_registre(tmp_path)


def test_description_vide(tmp_path):
    _skill(tmp_path, "theme", "---\nname: theme\n---")
    with pytest.raises(SkillInvalide, match="description vide"):
        charger_registre(tmp_path)


def test_outil_de_visuel_incomplet(tmp_path):
    sous = _skill(tmp_path, "rond", "---\nname: rond\ndescription: d\n---", "VISUAL_TYPE = 'donutChart'\n")
    (sous / "template.json").write_text("{}", encoding="utf-8")
    skill = charger_registre(tmp_path)["rond"]  # lecture du registre : rien n'est importe
    assert skill.est_visuel
    with pytest.raises(SkillInvalide, match="construire manquant"):
        skill.outil


def test_visuel_sans_tool_py(tmp_path):
    sous = _skill(tmp_path, "rond", "---\nname: rond\ndescription: d\n---")
    (sous / "template.json").write_text("{}", encoding="utf-8")
    with pytest.raises(SkillInvalide, match="pas de tool.py"):
        charger_registre(tmp_path)["rond"].visual_type


def test_lire_le_registre_n_importe_aucun_outil(tmp_path):
    _skill(tmp_path, "casse", "---\nname: casse\ndescription: d\nregle: une ligne\n---",
           "raise RuntimeError('importe trop tot')\n")
    skill = charger_registre(tmp_path)["casse"]
    assert skill.regle == "une ligne"
    with pytest.raises(RuntimeError, match="importe trop tot"):
        skill.outil


# --------------------------------------------------------------------------- #
# Un nouveau type de visuel = un dossier, sans toucher a generator/ ni nlu/
# --------------------------------------------------------------------------- #
def test_nouveau_skill_de_visuel_sans_changer_le_code(tmp_path, dico, monkeypatch):
    copie = tmp_path / "skills"
    shutil.copytree(skills.DOSSIER_SKILLS, copie, ignore=shutil.ignore_patterns("__pycache__"))
    nouveau = copie / "colonnes"
    shutil.copytree(copie / "bar_chart", nouveau)
    doc = (nouveau / "SKILL.md").read_text(encoding="utf-8")
    (nouveau / "SKILL.md").write_text(doc.replace("name: bar_chart", "name: colonnes"), encoding="utf-8")
    outil = (nouveau / "tool.py").read_text(encoding="utf-8")
    (nouveau / "tool.py").write_text(outil.replace('"barChart"', '"columnChart"'), encoding="utf-8")
    template = (nouveau / "template.json").read_text(encoding="utf-8")
    (nouveau / "template.json").write_text(template.replace('"barChart"', '"columnChart"'), encoding="utf-8")

    registre = {n: s for n, s in charger_registre(copie).items() if s.est_visuel}
    monkeypatch.setattr("generator.visuals.skills_visuels", lambda: registre)
    monkeypatch.setattr("nlu.validation.skills_visuels", lambda: registre)

    # TypeVisuel n'a pas (encore) la valeur : model_construct contourne l'enum
    visuel = Visualisation.model_construct(
        type="colonnes", titre="Clients par contrat", mesures=["nb_clients"], axe=None, legende=None
    )
    rendu = construire_visuel(visuel, dico=dico, name="v01", position={"x": 0})
    assert rendu["visual"]["visualType"] == "columnChart"
    assert rendu["visual"]["query"]["queryState"]["Y"]["projections"]

    spec = RapportSpec.model_construct(
        titre_rapport="T", reformulation="R", kpis=["nb_clients"], dimensions=[],
        filtres=[], visualisations=[visuel],
    )
    messages = [p.message for p in valider_spec(spec, dico).avertissements]
    assert "un visuel colonnes devrait avoir un axe" in messages


# --------------------------------------------------------------------------- #
# Le dictionnaire reste la source de verite : un SKILL.md ne cite que des cles
# qui existent (texte entre backticks et exemples JSON)
# --------------------------------------------------------------------------- #
def _termes_hors_dictionnaire() -> set[str]:
    from nlu.schema import Filtre, Operateur

    termes = {nom for nom, _ in lister_skills()}
    termes |= {o.value for o in Operateur} | {t.value for t in TypeVisuel}
    termes |= set(Visualisation.model_fields) | set(Filtre.model_fields) | set(RapportSpec.model_fields)
    termes |= {"card", "numerique_continu", "numerique_discret", "valider_spec", "definition_dax",
               "id_client", "regle"}
    return termes


@pytest.mark.parametrize("nom", sorted(n for n, _ in lister_skills()))
def test_skill_md_ne_cite_que_des_cles_du_dictionnaire(nom, dico):
    import re

    texte = charger_skill(nom)
    cles = dico.mesure_keys() | dico.dimension_keys()
    cites = set(re.findall(r"`([a-z][a-z0-9_]*)`", texte)) - _termes_hors_dictionnaire()
    cites |= set(re.findall(r'"(?:axe|legende|champ)": "([^"]+)"', texte))
    for liste in re.findall(r'"mesures": \[([^\]]*)\]', texte):
        cites |= set(re.findall(r'"([^"]+)"', liste))
    assert cites <= cles, f"{nom} : cles absentes du dictionnaire : {sorted(cites - cles)}"


# --------------------------------------------------------------------------- #
# choix_visuel : regle des prompts assemblee depuis les skills de visuel
# --------------------------------------------------------------------------- #
def test_chaque_skill_de_visuel_a_sa_regle():
    for nom, skill in skills_visuels().items():
        assert "regle" in skill.entete and "\n" not in skill.regle, nom


def test_regle_choix_visuels_une_ligne_par_type():
    from nlu.prompt import INSTRUCTIONS_SYSTEME, REGLE_CHOIX_VISUELS

    lignes = REGLE_CHOIX_VISUELS.splitlines()
    assert [l.split('"')[1] for l in lignes] == [t.value for t in TypeVisuel]
    for t, ligne in zip(TypeVisuel, lignes):
        assert ligne == f'   - "{t.value}" : {obtenir_skill(t.value).regle}'
    assert REGLE_CHOIX_VISUELS in INSTRUCTIONS_SYSTEME


# --------------------------------------------------------------------------- #
# Visuels ajoutes en Phase 4 : matrix, slicer, donut, scatter, combo
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    ("visuel", "attendus"),
    [
        (Visualisation(type="matrix", titre="t", mesures=["nb_clients"]),
         [("axe", "un visuel matrix devrait avoir un axe")]),
        (Visualisation(type="slicer", titre="t", mesures=["arpu"], axe="contrat", legende="senior"),
         [("mesures", "un slicer ne porte pas de mesure"), ("legende", "un slicer n'a pas de legende")]),
        (Visualisation(type="donut", titre="t", mesures=["nb_clients", "arpu"], axe="contrat"),
         [("mesures", "un donut ne porte qu'une seule mesure")]),
        (Visualisation(type="scatter", titre="t", mesures=["arpu"], axe="contrat"),
         [("mesures", "un scatter attend 2 mesures (X puis Y)")]),
        (Visualisation(type="combo", titre="t", mesures=["arpu"], axe="contrat", legende="senior"),
         [("mesures", "un combo attend 2 mesures (colonnes puis courbe)"),
          ("legende", "un combo n'a pas de legende")]),
        (Visualisation(type="combo", titre="t", mesures=["nb_clients", "taux_resiliation"], axe="contrat"), []),
    ],
)
def test_valider_nouveaux_visuels(visuel, attendus, dico):
    problemes = obtenir_skill(visuel.type).valider(visuel, dico)
    assert [(p.chemin, p.message) for p in problemes] == attendus


def test_slicer_sans_mesure_pas_d_avertissement(dico):
    spec = RapportSpec(
        titre_rapport="T", reformulation="R", dimensions=["contrat"],
        visualisations=[Visualisation(type="slicer", titre="Contrat", mesures=[], axe="contrat")],
    )
    assert valider_spec(spec, dico).problemes == []


def test_visuels_compacts():
    compacts = {n for n, s in skills_visuels().items() if not s.est_graphique}
    assert compacts == {"carte_kpi", "slicer"}
    assert not obtenir_skill("slicer").mesures_requises
    assert all(s.mesures_requises for n, s in skills_visuels().items() if n != "slicer")


def test_critique_ne_compte_pas_les_slicers():
    from agents.critique import MAX_GRAPHIQUES, regles_conception

    axes = ["contrat", "mode_paiement", "service_internet"][:MAX_GRAPHIQUES]
    visuels = [Visualisation(type="bar_chart", titre=a, mesures=["nb_clients"], axe=a) for a in axes]
    visuels.append(Visualisation(type="slicer", titre="Senior", mesures=[], axe="senior"))
    spec = RapportSpec(titre_rapport="T", reformulation="R", visualisations=visuels)
    assert regles_conception(spec) == []
    spec.visualisations.append(Visualisation(type="donut", titre="d", mesures=["nb_clients"], axe="senior"))
    assert any("graphiques : au plus" in c for c in regles_conception(spec))


def test_slicer_dans_la_rangee_du_haut():
    outil = obtenir_skill("mise_en_page").outil
    visuels = [
        Visualisation(type="bar_chart", titre="b", mesures=["nb_clients"], axe="contrat"),
        Visualisation(type="slicer", titre="s", mesures=[], axe="senior"),
    ]
    positions = dict(outil.paginer(visuels)[0].placements)
    assert positions[1]["y"] < positions[0]["y"]
    assert positions[1]["height"] == outil.CARTE_HAUTEUR
