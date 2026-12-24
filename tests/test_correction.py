"""Boucle d'auto-correction (nlu/correction.py). LLM simule, aucun appel reseau."""

from __future__ import annotations

import json

import pytest
from pydantic_ai.exceptions import ModelHTTPError

from nlu import correction
from nlu.binding import champs_depuis_source, reconcilier
from nlu.config import FIXTURES_DIR, Settings
from nlu.extractor import ExtractionError
from nlu.prompt import construire_prompt
from nlu.schema import RapportSpec

FIXTURE_1 = json.loads((FIXTURES_DIR / "01_churn_par_type_de_contrat.json").read_text("utf-8"))
BESOIN = FIXTURE_1["description_metier"]
VALIDE = RapportSpec.model_validate(FIXTURE_1["spec_attendu"])
CHAMPS = champs_depuis_source(FIXTURES_DIR / "champs_modele_telco.txt")


def _invalide(cle: str = "churn_rate") -> RapportSpec:
    """Spec de la fixture 1 avec une mesure inventee a la place du taux de resiliation."""
    donnees = VALIDE.model_dump(mode="json")
    donnees["kpis"] = [cle, "arpu"]
    donnees["visualisations"][0]["mesures"] = [cle]
    return RapportSpec.model_validate(donnees)


def _settings(**kw) -> Settings:
    return Settings(modele="groq:m1", cles={"groq": "cle-de-test"}, tentatives=1, **kw)


def _repondre_dans_l_ordre(llm_simule, *specs):
    """Le LLM simule renvoie `specs` dans l'ordre ; renvoie les prompts recus."""
    prompts: list[str] = []
    suite = iter(specs)

    def repondre(nom, prompt):
        prompts.append(prompt)
        return next(suite)

    llm_simule(repondre)
    return prompts


# --------------------------------------------------------------------------- #
def test_spec_valide_du_premier_coup_un_seul_appel(llm_simule, dico):
    prompts = _repondre_dans_l_ordre(llm_simule, VALIDE)
    res = correction.extraire_avec_correction(BESOIN, dico=dico, settings=_settings())
    assert res.ok and res.arret == correction.ARRET_SUCCES
    assert (len(res.tours), res.tours_correction, res.appels) == (1, 0, 1)
    # meme prompt que le pipeline : le rejeu du harnais partage les enregistrements
    assert prompts == [construire_prompt(BESOIN, dico)]


def test_invalide_puis_valide_deux_tours(llm_simule, dico):
    prompts = _repondre_dans_l_ordre(llm_simule, _invalide(), VALIDE)
    trace: dict = {}
    res = correction.extraire_avec_correction(
        BESOIN, dico=dico, settings=_settings(), trace=trace
    )
    assert res.ok
    assert (len(res.tours), res.tours_correction, res.appels) == (2, 1, 2)
    assert res.spec == VALIDE
    assert res.tours[0].problemes == [
        "kpis[0] : mesure inconnue du dictionnaire : 'churn_rate'",
        "visualisations[0].mesures[0] : mesure inconnue du dictionnaire : 'churn_rate'",
    ]
    assert res.tours[1].changements == [
        "kpis : -churn_rate +taux_resiliation",
        "visuels : -bar_chart(churn_rate par contrat) +bar_chart(taux_resiliation par contrat)",
    ]
    # le prompt de correction porte la spec refusee, les erreurs et les cles proches
    correction_prompt = prompts[1]
    assert prompts[0] in correction_prompt
    assert "CORRECTION DEMANDEE" in correction_prompt
    assert '"churn_rate"' in correction_prompt
    assert "mesure inconnue du dictionnaire : 'churn_rate'" in correction_prompt
    assert "mesure 'churn_rate' -> " in correction_prompt
    assert "taux_resiliation" in correction_prompt.split("CLES VALIDES PROCHES")[1]
    assert (trace["fournisseur"], trace["modele"], trace["appels"], trace["tours"]) == (
        "groq", "m1", 2, 2
    )


def test_reste_invalide_arret_a_max_tours(llm_simule, dico):
    _repondre_dans_l_ordre(llm_simule, _invalide("a_1"), _invalide("a_2"), _invalide("a_3"))
    res = correction.extraire_avec_correction(BESOIN, dico=dico, settings=_settings())
    assert not res.ok
    assert res.arret == correction.ARRET_MAX_TOURS
    assert (len(res.tours), res.appels) == (3, 3)
    message = res.message_echec()
    assert "3 tour(s)" in message and "nombre maximal de tours atteint" in message
    assert "mesure inconnue du dictionnaire : 'a_3'" in message
    assert res.spec == _invalide("a_3")  # la derniere spec reste disponible


def test_meme_spec_renvoyee_arret_sans_tour_de_plus(llm_simule, dico):
    _repondre_dans_l_ordre(llm_simule, _invalide(), _invalide(), VALIDE)
    res = correction.extraire_avec_correction(BESOIN, dico=dico, settings=_settings())
    assert res.arret == correction.ARRET_STAGNATION
    assert res.appels == 2


def test_max_tours_un_equivaut_au_pipeline(llm_simule, dico):
    _repondre_dans_l_ordre(llm_simule, _invalide())
    res = correction.extraire_avec_correction(BESOIN, dico=dico, settings=_settings(), max_tours=1)
    assert (res.arret, res.appels) == (correction.ARRET_MAX_TOURS, 1)


def test_dimension_absente_du_modele_declenche_un_tour(llm_simule, dico):
    """Le modele cible n'a pas la colonne du type de contrat : le LLM doit
    choisir une dimension presente."""
    sans_contrat = [c for c in CHAMPS if reconcilier(dico, [c], concepts={"contrat"}).ok is False]
    assert len(sans_contrat) == len(CHAMPS) - 1
    autre = VALIDE.model_dump(mode="json")
    for v in autre["visualisations"]:
        v["axe"] = "mode_paiement"
    autre["dimensions"] = ["mode_paiement"]
    autre = RapportSpec.model_validate(autre)

    prompts = _repondre_dans_l_ordre(llm_simule, VALIDE, autre)
    res = correction.extraire_avec_correction(
        BESOIN, dico=dico, settings=_settings(), champs_reels=sans_contrat
    )
    assert res.ok and len(res.tours) == 2
    assert res.tours[0].problemes == [
        "binding : la dimension 'contrat' n'existe pas dans le modele cible"
    ]
    presentes = prompts[1].split("dimensions presentes dans le modele cible : ")[1]
    assert "mode_paiement" in presentes.splitlines()[0]
    assert "contrat," not in presentes.splitlines()[0]
    assert res.binding is not None and res.binding.ok


def test_les_mesures_ne_sont_pas_rapprochees(llm_simule, dico):
    """Une entete CSV ne contient pas de mesures : pas de tour de correction pour ca."""
    _repondre_dans_l_ordre(llm_simule, VALIDE)
    colonnes = [c for c in CHAMPS if c[0].islower()]  # sans les noms de mesures
    res = correction.extraire_avec_correction(
        BESOIN, dico=dico, settings=_settings(), champs_reels=colonnes
    )
    assert res.ok and res.appels == 1


def test_budget_epuise_garde_la_derniere_spec(llm_simule, dico):
    _repondre_dans_l_ordre(llm_simule, _invalide("a_1"), _invalide("a_2"), VALIDE)
    res = correction.extraire_avec_correction(
        BESOIN, dico=dico, settings=_settings(max_appels=2)
    )
    assert res.arret == correction.ARRET_BUDGET
    assert (len(res.tours), res.appels) == (2, 2)
    assert res.spec == _invalide("a_2")
    assert "budget" in res.message_echec()


def test_premier_appel_en_echec_leve_extraction_error(llm_simule, dico):
    def repondre(nom, prompt):
        raise ModelHTTPError(503, nom)

    llm_simule(repondre)
    with pytest.raises(ExtractionError):
        correction.extraire_avec_correction(BESOIN, dico=dico, settings=_settings())


def test_collision_signalee():
    from nlu.binding import Binding

    b = Binding(correspondances={}, champs_reels=("x",), champs_non_utilises=(),
                collisions={"x": ("a", "b")})
    assert correction.problemes_binding(b) == [
        "binding : les dimensions 'a', 'b' pointent toutes vers le champ 'x' du modele : "
        "n'en garder qu'une"
    ]


def test_section_de_trace(llm_simule, dico):
    _repondre_dans_l_ordre(llm_simule, _invalide(), VALIDE)
    res = correction.extraire_avec_correction(BESOIN, dico=dico, settings=_settings(max_appels=8))
    texte = "\n".join(correction.rendre_boucle_correction(res))
    assert "## Boucle de correction" in texte
    assert "- Tours : 2 / 3 au plus  —  arret : succes" in texte
    assert "- Tour 1, extraction (Groq (m1)) : 2 probleme(s)" in texte
    assert "    - change : kpis : -churn_rate +taux_resiliation" in texte
    assert "- Tour 2, correction (Groq (m1)) : aucun probleme" in texte
    assert "## Budget\n- Appels LLM : 2 / 8\n- Modeles : Groq (m1) x2" in texte
