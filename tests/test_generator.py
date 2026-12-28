"""Generation de la couche rapport PBIR."""

from __future__ import annotations

import json
import re

import pytest

from tests.conftest import spec_depuis_fixture
from nlu.schema import RapportSpec, TypeVisuel, Visualisation
from generator import GenerationError, generer_rapport
from generator.schemas import SCHEMA_VISUAL_CONTAINER
from generator.visuals import visual_types_pbir

RE_NOM = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_-]*$")


def _generer(fixture: dict, tmp_path, **kw):
    spec = spec_depuis_fixture(fixture)
    return spec, generer_rapport(spec, sortie=tmp_path, nom_rapport="Test", **kw)


def _visuels(res) -> list[dict]:
    dossier = res.dossier / "definition" / "pages"
    return [json.loads(p.read_text(encoding="utf-8"))
            for p in sorted(dossier.glob("*/visuals/*/visual.json"))]


# --------------------------------------------------------------------------- #
def test_structure_de_fichiers(fixtures_metier, tmp_path, dico):
    _, res = _generer(fixtures_metier[0], tmp_path, dico=dico)
    d = res.dossier
    for rel in [
        "definition.pbir",
        ".platform",
        "definition/version.json",
        "definition/report.json",
        "definition/pages/pages.json",
        "StaticResources/SharedResources/BaseThemes/CY24SU10.json",
    ]:
        chemin = d / rel
        assert chemin.is_file(), rel
        json.loads(chemin.read_text(encoding="utf-8"))  # JSON valide
    assert (d / "definition" / "pages").is_dir()


def test_un_visuel_par_visualisation(fixture_metier, tmp_path, dico):
    spec, res = _generer(fixture_metier, tmp_path, dico=dico)
    visuels = _visuels(res)
    assert len(visuels) == len(spec.visualisations)


def test_visual_json_conforme(fixture_metier, tmp_path, dico):
    _, res = _generer(fixture_metier, tmp_path, dico=dico)
    page_dir = res.dossier / "definition" / "pages"
    for vjson in sorted(page_dir.glob("*/visuals/*/visual.json")):
        v = json.loads(vjson.read_text(encoding="utf-8"))
        assert v["$schema"] == SCHEMA_VISUAL_CONTAINER
        assert RE_NOM.match(v["name"])
        assert v["name"] == vjson.parent.name  # nom == nom du dossier
        assert set(v["position"]) >= {"x", "y", "z", "width", "height", "tabOrder"}
        assert v["visual"]["visualType"] in visual_types_pbir()
        assert v["visual"]["drillFilterOtherVisuals"] is True


def test_noms_de_visuels_uniques(fixture_metier, tmp_path, dico):
    _, res = _generer(fixture_metier, tmp_path, dico=dico)
    noms = [v["name"] for v in _visuels(res)]
    assert len(noms) == len(set(noms))


def test_projections_bar_chart(fixtures_metier, tmp_path, dico):
    # fixture 1 : bar_chart taux_resiliation / arpu par contrat
    _, res = _generer(fixtures_metier[0], tmp_path, dico=dico)
    v0 = _visuels(res)[0]["visual"]
    assert v0["visualType"] == "barChart"
    cat = v0["query"]["queryState"]["Category"]["projections"][0]
    assert cat["field"]["Column"]["Property"] == "contrat"
    assert cat["field"]["Column"]["Expression"]["SourceRef"]["Entity"] == "Clients"
    assert cat["queryRef"] == "Clients.contrat"
    assert cat["nativeQueryRef"] == "contrat"
    assert cat.get("active") is True
    ys = v0["query"]["queryState"]["Y"]["projections"]
    assert ys[0]["field"]["Measure"]["Property"] == "Taux de resiliation"
    assert ys[0]["queryRef"] == "Clients.Taux de resiliation"


def test_carte_kpi_role_values(fixtures_metier, tmp_path, dico):
    # fixture 10 : 4 cartes KPI
    _, res = _generer(fixtures_metier[9], tmp_path, dico=dico)
    visuels = _visuels(res)
    assert all(v["visual"]["visualType"] == "card" for v in visuels)
    for v in visuels:
        proj = v["visual"]["query"]["queryState"]["Values"]["projections"]
        assert len(proj) == 1
        assert "Measure" in proj[0]["field"]
        assert "Category" not in v["visual"]["query"]["queryState"]


def test_titre_avec_apostrophe_echappe(fixtures_metier, tmp_path, dico):
    # fixture 5 : titres "Taux d'abonnes ..."
    _, res = _generer(fixtures_metier[4], tmp_path, dico=dico)
    v0 = _visuels(res)[0]
    litteral = v0["visual"]["visualContainerObjects"]["title"][0]["properties"]["text"]["expr"]["Literal"]["Value"]
    assert litteral.startswith("'") and litteral.endswith("'")
    assert "d''abonnes" in litteral  # quote simple doublee


def test_pages_json_coherent(fixture_metier, tmp_path, dico):
    _, res = _generer(fixture_metier, tmp_path, dico=dico)
    pages = json.loads((res.dossier / "definition/pages/pages.json").read_text(encoding="utf-8"))
    assert len(pages["pageOrder"]) == 1
    page_name = pages["pageOrder"][0]
    assert pages["activePageName"] == page_name
    assert (res.dossier / "definition" / "pages" / page_name / "page.json").is_file()


def test_definition_pbir(fixtures_metier, tmp_path, dico):
    _, res = _generer(fixtures_metier[0], tmp_path, dico=dico, modele_nom="MonModele")
    pbir = json.loads((res.dossier / "definition.pbir").read_text(encoding="utf-8"))
    assert pbir["version"] == "4.0"
    assert pbir["datasetReference"]["byPath"]["path"] == "../MonModele.SemanticModel"


def test_report_json_theme(fixtures_metier, tmp_path, dico):
    _, res = _generer(fixtures_metier[0], tmp_path, dico=dico)
    rj = json.loads((res.dossier / "definition/report.json").read_text(encoding="utf-8"))
    assert rj["themeCollection"]["baseTheme"]["name"] == "CY24SU10"
    assert "filterConfig" in rj
    theme = res.dossier / "StaticResources/SharedResources/BaseThemes/CY24SU10.json"
    assert json.loads(theme.read_text(encoding="utf-8"))["name"] == "CY24SU10"


def test_reconciliation_applique_noms_reels(fixtures_metier, tmp_path, dico):
    _, res = _generer(
        fixtures_metier[0], tmp_path, dico=dico,
        champs_modele=["type_contrat", "resiliation", "id_client"],
    )
    v0 = _visuels(res)[0]["visual"]
    assert v0["query"]["queryState"]["Category"]["projections"][0]["field"]["Column"]["Property"] == "type_contrat"


def test_nettoyage_supprime_les_visuels_obsoletes(fixtures_metier, tmp_path, dico):
    _generer(fixtures_metier[9], tmp_path, dico=dico)  # 4 cartes
    _, res = _generer(fixtures_metier[5], tmp_path, dico=dico)  # 1 bar
    assert len(_visuels(res)) == 1


def test_table_role_values_colonnes_puis_mesures(tmp_path, dico):
    spec = RapportSpec(
        titre_rapport="T", reformulation="R",
        kpis=["taux_resiliation", "nb_clients"], dimensions=["contrat", "mode_paiement"],
        visualisations=[Visualisation(
            type="table", titre="Detail", mesures=["taux_resiliation", "nb_clients"],
            axe="contrat", legende="mode_paiement",
        )],
    )
    res = generer_rapport(spec, sortie=tmp_path, nom_rapport="Tab", dico=dico)
    v = _visuels(res)[0]["visual"]
    assert v["visualType"] == "tableEx"
    props = [
        p["field"].get("Column", p["field"].get("Measure"))["Property"]
        for p in v["query"]["queryState"]["Values"]["projections"]
    ]
    assert props == ["contrat", "mode_paiement", "Taux de resiliation", "Nombre de clients"]
    assert "Category" not in v["query"]["queryState"]


def test_tous_les_types_de_la_spec_sont_generables():
    """Garde-fou : tout TypeVisuel que le LLM peut produire doit avoir son skill.

    Regression : Gemini a renvoye un visuel 'table' non gere -> traceback brut.
    """
    from skills import skills_visuels

    assert {t.value for t in TypeVisuel} <= set(skills_visuels())


def test_template_invalide_leve_generation_error(tmp_path, dico, monkeypatch):
    import shutil

    import skills
    from skills import charger_registre

    copie = tmp_path / "skills"
    shutil.copytree(skills.DOSSIER_SKILLS / "carte_kpi", copie / "carte_kpi")
    (copie / "carte_kpi" / "template.json").write_text("{pas du json", encoding="utf-8")
    monkeypatch.setattr("generator.visuals.skills_visuels", lambda: charger_registre(copie))
    spec = RapportSpec(
        titre_rapport="T", reformulation="R", kpis=["nb_clients"], dimensions=[],
        visualisations=[Visualisation(type="carte_kpi", titre="C", mesures=["nb_clients"])],
    )
    with pytest.raises(GenerationError, match="template JSON invalide"):
        generer_rapport(spec, sortie=tmp_path / "out", nom_rapport="X", dico=dico)


def test_refuse_spec_invalide(tmp_path, dico):
    spec = RapportSpec(
        titre_rapport="X", reformulation="X",
        kpis=["mesure_bidon"], dimensions=[],
        visualisations=[Visualisation(type="carte_kpi", titre="X", mesures=["mesure_bidon"])],
    )
    with pytest.raises(GenerationError):
        generer_rapport(spec, sortie=tmp_path, dico=dico)


def test_trace_generee(fixtures_metier, tmp_path, dico):
    spec, res = _generer(fixtures_metier[0], tmp_path, dico=dico)
    txt = res.trace.read_text(encoding="utf-8")
    for v in spec.visualisations:
        assert v.titre in txt
    assert "Etape suivante" in txt


def test_cli_rejette_offline_option(tmp_path):
    from generator.__main__ import main

    with pytest.raises(SystemExit):
        main(["--fixture", "3", "--sortie", str(tmp_path), "--offline", "--nom", "CliTest"])


def test_cli_accepte_dictionnaire_personnalise(tmp_path, dico, monkeypatch):
    from generator.__main__ import main

    chemin = tmp_path / "dictionnaire.json"
    chemin.write_text(
        __import__("json").dumps({
            "modele_semantique": {"table": "Clients"},
            "dimensions": [],
            "mesures": [],
        }),
        encoding="utf-8",
    )
    monkeypatch.setattr("generator.__main__._fixture", lambda _: "besoin")
    monkeypatch.setattr(
        "generator.__main__.generer_depuis_besoin",
        lambda description, **kwargs: (_ for _ in ()).throw(SystemExit(0)),
    )
    with pytest.raises(SystemExit) as exc:
        main([
            "--fixture", "1", "--sortie", str(tmp_path),
            "--dictionnaire", str(chemin),
        ])
    assert exc.value.code == 0


# --------------------------------------------------------------------------- #
# Boucle d'auto-correction (--corriger)
# --------------------------------------------------------------------------- #
def _llm_qui_se_corrige(llm_simule, monkeypatch, fixture: dict) -> list[str]:
    """Le LLM invente une mesure, puis la corrige. Renvoie les modeles appeles."""
    monkeypatch.setenv("GROQ_API_KEY", "cle-de-test")
    monkeypatch.setenv("AUTOREPORT_MAX_APPELS", "8")
    bonne = fixture["spec_attendu"]
    fausse = json.loads(json.dumps(bonne))
    fausse["kpis"][0] = "churn_rate"
    fausse["visualisations"][0]["mesures"] = ["churn_rate"]
    reponses = iter([fausse, bonne])
    return llm_simule(lambda nom, prompt: next(reponses))


def test_corriger_ecrit_la_boucle_dans_la_trace(tmp_path, llm_simule, monkeypatch, fixtures_metier):
    from generator.__main__ import main

    fixture = fixtures_metier[0]
    appels = _llm_qui_se_corrige(llm_simule, monkeypatch, fixture)
    assert main(["--fixture", "1", "--sortie", str(tmp_path), "--nom", "f1", "--corriger"]) == 0
    assert len(appels) == 2
    trace = (tmp_path / "f1.trace.md").read_text(encoding="utf-8")
    assert "## Boucle de correction" in trace
    assert "- Tours : 2 / 3 au plus  —  arret : succes" in trace
    assert "mesure inconnue du dictionnaire : 'churn_rate'" in trace
    assert "change : kpis : -churn_rate +taux_resiliation" in trace
    assert "## Budget\n- Appels LLM : 2 / 8" in trace
    # sections dans l'ordre : existantes, puis correction, puis fichiers generes
    assert trace.index("## Visualisations") < trace.index("## Boucle de correction")
    assert trace.index("## Budget") < trace.index("## Fichiers generes")


def test_sans_corriger_le_chemin_historique_ne_change_pas(
    tmp_path, llm_simule, monkeypatch, fixtures_metier
):
    from generator import generer_depuis_besoin

    monkeypatch.setenv("GROQ_API_KEY", "cle-de-test")
    fixture = fixtures_metier[0]
    appels = llm_simule(lambda nom, prompt: fixture["spec_attendu"])
    res = generer_depuis_besoin(fixture["description_metier"], sortie=tmp_path, nom_rapport="f1",
                                mode="pipeline")
    assert len(appels) == 1
    assert "Boucle de correction" not in res.trace.read_text(encoding="utf-8")


def test_sans_corriger_une_spec_invalide_echoue(tmp_path, llm_simule, monkeypatch, fixtures_metier):
    from generator import GenerationError, generer_depuis_besoin

    fixture = fixtures_metier[0]
    appels = _llm_qui_se_corrige(llm_simule, monkeypatch, fixture)
    with pytest.raises(GenerationError, match="churn_rate"):
        generer_depuis_besoin(fixture["description_metier"], sortie=tmp_path, mode="pipeline")
    assert len(appels) == 1  # pas de second appel sans --corriger


# --------------------------------------------------------------------------- #
# Mode agent (defaut ; --mode agent)
# --------------------------------------------------------------------------- #
def _concepteur_scripte(llm_scripte, monkeypatch, fixture: dict, analyse: list,
                        revue: list) -> list[str]:
    """L'Analyste repond `analyse`, le Concepteur reconstruit la spec attendue en une
    requete, puis la revue du Critique repond `revue`."""
    from pydantic_ai.messages import ToolCallPart

    monkeypatch.setenv("GROQ_API_KEY", "cle-de-test")
    monkeypatch.setenv("AUTOREPORT_MAX_APPELS", "8")
    spec = fixture["spec_attendu"]
    parts = [ToolCallPart("rechercher_dictionnaire", {"requete": "resiliation"})]
    for v in spec["visualisations"]:
        args = {"type": v["type"], "titre": v["titre"], "mesures": v["mesures"]}
        if v.get("axe"):
            args["axe"] = v["axe"]
        parts.append(ToolCallPart("ajouter_visuel", args))
    parts.append(ToolCallPart("terminer", {"titre": spec["titre_rapport"],
                                           "reformulation": spec["reformulation"]}))
    return llm_scripte(analyse, parts, revue)


def test_mode_agent_ecrit_les_etapes_dans_la_trace(tmp_path, llm_scripte, monkeypatch,
                                                    fixtures_metier, reponse_analyste,
                                                    reponse_revue):
    from generator.__main__ import main

    analyse = reponse_analyste(
        mesures=["taux_resiliation", "arpu"], axes=["contrat"],
        ambiguites=[{"question": "Quel revenu montrer ?", "options": ["arpu", "revenu_total"],
                     "hypothese": "arpu"}])
    appels = _concepteur_scripte(llm_scripte, monkeypatch, fixtures_metier[0], analyse,
                                 reponse_revue())
    code = main(["--fixture", "1", "--sortie", str(tmp_path), "--nom", "f1",
                 "--mode", "agent", "--sans-schemas-pbir", "--sans-questions"])
    assert code == 0 and len(appels) == 3
    trace = (tmp_path / "f1.trace.md").read_text(encoding="utf-8")
    assert "## Hypothèses\n- Quel revenu montrer ? -> arpu (Revenu mensuel moyen)" in trace
    # hypotheses en tete : juste apres l'en-tete, avant les KPIs
    assert trace.index("- Dossier : ") < trace.index("## Hypothèses") < trace.index("## KPIs")
    assert "analyste · analyser_besoin → mesures : taux_resiliation, arpu ; axes : contrat" in trace
    assert "## Étapes de l'agent" in trace
    assert "concepteur · rechercher_dictionnaire" in trace
    assert "critique · " in trace
    assert "## Boucles de correction" in trace and "## Budget" in trace
    assert "- Appels LLM : 3 / 8" in trace
    assert "critique · revue_llm → ok, rien a corriger" in trace
    assert trace.index("## Visualisations") < trace.index("## Étapes de l'agent")
    assert trace.index("## Budget") < trace.index("## Fichiers generes")
    assert len(list((tmp_path / "f1.Report").rglob("visual.json"))) == 2


def test_mode_agent_et_corriger_sont_exclusifs(tmp_path, capsys):
    from generator.__main__ import main

    with pytest.raises(SystemExit):
        main(["--fixture", "1", "--sortie", str(tmp_path), "--mode", "agent", "--corriger"])
    assert "--corriger" in capsys.readouterr().err


def _mode_choisi(monkeypatch, tmp_path, argv: list[str]) -> str:
    """Mode que la CLI passe a generer_depuis_besoin (generation remplacee)."""
    from generator.__main__ import main

    vu: dict = {}

    def faux(description, **kwargs):
        vu.update(kwargs)
        raise SystemExit(0)

    monkeypatch.setattr("generator.__main__.generer_depuis_besoin", faux)
    with pytest.raises(SystemExit):
        main(["--fixture", "1", "--sortie", str(tmp_path), "--sans-questions", *argv])
    return vu["mode"]


@pytest.mark.parametrize(("argv", "attendu"), [
    ([], "agent"),
    (["--mode", "pipeline"], "pipeline"),
    (["--corriger"], "pipeline"),
    (["--mode", "agent"], "agent"),
])
def test_cli_mode_agent_par_defaut(monkeypatch, tmp_path, argv, attendu):
    assert _mode_choisi(monkeypatch, tmp_path, argv) == attendu


def test_generer_depuis_besoin_mode_agent_par_defaut(monkeypatch, tmp_path):
    import generator.build as build

    vu: list[str] = []
    monkeypatch.setattr(build, "_generer_par_agent", lambda *a, **k: vu.append("agent"))
    build.generer_depuis_besoin("besoin", sortie=tmp_path)
    assert vu == ["agent"]


def test_generer_depuis_besoin_agent_et_corriger_exclusifs(tmp_path):
    from generator import GenerationError, generer_depuis_besoin

    with pytest.raises(GenerationError, match="--corriger"):
        generer_depuis_besoin("besoin", sortie=tmp_path, mode="agent", corriger=True)


def test_mode_inconnu_refuse(tmp_path):
    from generator import GenerationError, generer_depuis_besoin

    with pytest.raises(GenerationError, match="mode inconnu"):
        generer_depuis_besoin("besoin", sortie=tmp_path, mode="magique")


def test_mode_agent_sans_cle_echoue_proprement(tmp_path):
    from generator import GenerationError, generer_depuis_besoin

    with pytest.raises(GenerationError):
        generer_depuis_besoin("Taux de resiliation par contrat", sortie=tmp_path, mode="agent")
