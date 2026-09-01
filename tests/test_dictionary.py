"""Coherence interne du dictionnaire de donnees."""

from __future__ import annotations

from nlu.binding import _norme_technique
from nlu.dictionary import load_dictionary, normaliser

# Colonnes du CSV francise (data/telco_churn_fr.csv, genere par scripts/franciser_dataset.py).
COLONNES_CSV = {
    "id_client", "genre", "senior", "partenaire", "personnes_a_charge",
    "anciennete_mois", "service_telephonique", "lignes_multiples",
    "service_internet", "securite_en_ligne", "sauvegarde_en_ligne",
    "protection_appareil", "support_technique", "streaming_tv", "streaming_films",
    "contrat", "facturation_dematerialisee", "mode_paiement", "charges_mensuelles",
    "charges_totales", "resiliation",
}


def test_chargement_ok(dico):
    assert dico.version
    assert dico.dimensions
    assert dico.mesures
    assert dico.modele_semantique.get("table") == "Clients"


def test_cles_uniques(dico):
    champs = [d.champ for d in dico.dimensions]
    cles = [m.cle for m in dico.mesures]
    assert len(champs) == len(set(champs)), "champs de dimensions dupliques"
    assert len(cles) == len(set(cles)), "cles de mesures dupliquees"
    assert not (set(champs) & set(cles)), "collision champ dimension / cle mesure"


def test_champs_obligatoires(dico):
    for d in dico.dimensions:
        assert d.champ and d.libelle and d.description and d.type
        assert d.alias, f"{d.champ} sans alias"
    for m in dico.mesures:
        assert m.cle and m.nom and m.description and m.definition_dax
        assert m.alias, f"{m.cle} sans alias"


def test_cle_canonique_dans_ses_propres_alias(dico):
    for d in dico.dimensions:
        assert _norme_technique(d.champ) in {_norme_technique(a) for a in d.alias}
    for m in dico.mesures:
        assert _norme_technique(m.cle) in {_norme_technique(a) for a in m.alias}


def test_alias_normalises_globalement_uniques(dico):
    """Aucun alias technique ne doit pointer vers deux concepts differents :
    sinon la reconciliation serait ambigue par construction."""
    vus: dict[str, str] = {}
    for cle, noms in [
        *[(d.champ, d.noms_techniques()) for d in dico.dimensions],
        *[(m.cle, m.noms_techniques()) for m in dico.mesures],
    ]:
        for a in noms:
            n = _norme_technique(a)
            assert n not in vus or vus[n] == cle, (
                f"alias {a!r} partage par {vus.get(n)!r} et {cle!r}"
            )
            vus[n] = cle


def test_colonnes_sources_dans_le_csv(dico):
    derivees = {d.champ for d in dico.dimensions if d.derive}
    for d in dico.dimensions:
        for col in d.colonnes_sources:
            assert col in COLONNES_CSV, f"{d.champ}: colonne source inconnue {col!r}"
    for m in dico.mesures:
        for col in m.colonnes_sources:
            assert col in COLONNES_CSV or col in derivees, \
                f"{m.cle}: colonne source inconnue {col!r}"


def test_dimensions_non_derivees_sont_des_colonnes_csv(dico):
    for d in dico.dimensions:
        if not d.derive:
            assert d.champ in COLONNES_CSV, f"{d.champ} n'est pas une colonne du CSV"


def test_dimensions_derivees_ont_une_definition(dico):
    for d in dico.dimensions:
        if d.derive:
            assert d.definition_dax, f"{d.champ} derivee sans definition_dax"
            assert d.colonnes_sources, f"{d.champ} derivee sans colonnes_sources"


def test_resolveur_libelles_synonymes_et_alias(dico):
    assert dico.resolve("Type de contrat") == "contrat"
    assert dico.resolve("taux de churn") == "taux_resiliation"
    assert dico.resolve("ARPU") == "arpu"
    assert dico.resolve("revenu total") == "revenu_total"
    assert dico.resolve("prix_eur") == "charges_mensuelles"       # alias technique
    assert dico.resolve("inconnu au bataillon") is None


def test_valeurs_connues_normalisees(dico):
    contrat = dico.get_dimension("contrat")
    assert normaliser("Mensuel") in contrat.valeurs_connues()
    assert normaliser("Deux ans") in contrat.valeurs_connues()


def test_prompt_json_est_francais_sans_dax_ni_alias(dico):
    txt = dico.to_prompt_json()
    assert "Type de contrat" in txt
    assert "definition_dax" not in txt
    assert "COUNTROWS" not in txt
    assert '"alias"' not in txt  # les alias ne sont pas envoyes au LLM
