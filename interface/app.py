"""Interface web d'AutoReport (Streamlit).

    python -m interface            # ou : streamlit run interface/app.py

Quatre pages : nouveau rapport, modifier un rapport, evaluation (rejeu), dictionnaire.
Toute la logique est dans interface/services.py ; cette page ne fait qu'afficher.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
if str(RACINE) not in sys.path:
    sys.path.insert(0, str(RACINE))

import streamlit as st  # noqa: E402

from interface import services as sv  # noqa: E402

st.set_page_config(page_title="AutoReport", page_icon="📊", layout="wide")

PAGES = ("Nouveau rapport", "Modifier un rapport", "Évaluation", "Dictionnaire")


# --------------------------------------------------------------------------- #
# Barre laterale
# --------------------------------------------------------------------------- #
def barre_laterale() -> str:
    st.sidebar.title("📊 AutoReport")
    st.sidebar.caption("Du besoin métier en français à un premier rapport Power BI (PBIR), "
                       "relu ensuite par l'équipe.")
    page = st.sidebar.radio("Page", PAGES, key="page", label_visibility="collapsed")
    conf = sv.etat_configuration()
    with st.sidebar.expander("Configuration", expanded=False):
        st.markdown(f"**Modèle principal** : `{conf['modeles'][0]}`" if conf["modeles"] else "Aucun modèle")
        if len(conf["modeles"]) > 1:
            st.markdown("**Secours** : " + ", ".join(f"`{m}`" for m in conf["modeles"][1:]))
        st.markdown("**Clés API** : " + ", ".join(
            f"{f} {'✅' if ok else '❌'}" for f, ok in conf["cles"].items()))
        st.markdown(f"**Budget** : {conf['max_appels']} appels par rapport, "
                    f"{conf['max_appels_mesures']} pour les mesures")
        st.caption("Réglages dans `.env` (voir `.env.example`). Seuls le besoin et le "
                   "dictionnaire sont envoyés au modèle de langage, jamais des données.")
    if not conf["peut_appeler"]:
        st.sidebar.warning("Aucune clé API : la génération est indisponible "
                           "(l'évaluation par rejeu fonctionne).")
    return page


# --------------------------------------------------------------------------- #
# Composants
# --------------------------------------------------------------------------- #
def _icone(agent: str) -> str:
    return {"analyste": "🔎", "concepteur": "✏️", "critique": "🧪", "orchestrateur": "🧭",
            "mesures": "🧮"}.get(agent.lower(), "•")


def afficher_etapes(tache: sv.Tache) -> None:
    for i, e in enumerate(tache.etapes, start=1):
        st.markdown(f"{i}. {_icone(e.agent)} **{e.agent}** · `{e.outil}` — {e.resultat}")


def suivi(cle: str) -> None:
    """Suivi d'une tache : etapes au fil de l'eau, question de l'Analyste, fin."""
    tache: sv.Tache | None = st.session_state.get(cle)
    if tache is None or not tache.en_cours:
        return

    @st.fragment(run_every="1s")
    def bloc() -> None:
        if not tache.en_cours:
            st.rerun(scope="app")
        q = tache.question
        if q is not None:
            st.info(f"**Question de l'Analyste** : {q.ambiguite.question}")
            defaut = q.ambiguite.options.index(q.ambiguite.hypothese) \
                if q.ambiguite.hypothese in q.ambiguite.options else 0
            choix = st.radio("Réponse", range(len(q.libelles)), index=defaut,
                             format_func=lambda i: q.libelles[i] + ("  (par défaut)" if i == defaut else ""),
                             key=f"q_{cle}_{q.ambiguite.question}")
            libre = st.text_input("…ou une réponse libre", key=f"libre_{cle}_{q.ambiguite.question}")
            c1, c2 = st.columns(2)
            if c1.button("Répondre", type="primary", key=f"rep_{cle}_{q.ambiguite.question}"):
                tache.repondre(libre.strip() or q.ambiguite.options[choix])
            if c2.button("Garder l'hypothèse par défaut", key=f"def_{cle}_{q.ambiguite.question}"):
                tache.repondre("")
        else:
            st.info(f"⏳ {tache.titre.capitalize()} en cours… {tache.duree_s:.0f} s")
        afficher_etapes(tache)

    bloc()


def afficher_rapport(res, *, titre: str) -> None:
    """Resultat d'une generation ou d'une modification (RapportGenere)."""
    st.success(f"{titre} : `{res.dossier}`")
    c1, c2, c3, c4 = st.columns(4)
    nb_visuels = len(res.spec.visualisations) if res.spec else 0
    c1.metric("Visuels", nb_visuels)
    c2.metric("Fichiers PBIR", len(res.fichiers))
    c3.metric("Champs rapprochés", "—" if res.binding is None else ("oui" if res.binding.ok else "à vérifier"))
    c4.download_button("⬇️ Télécharger le .Report (zip)", sv.zipper(res.dossier),
                       file_name=f"{res.dossier.name}.zip", mime="application/zip",
                       width="stretch")
    st.caption("Pour l'ouvrir : copier le dossier à côté du modèle sémantique "
               "(`<Modele>.SemanticModel`), puis ouvrir `definition.pbir` dans Power BI Desktop.")
    onglets = ["Trace"] + (["Mesures proposées"] if res.mesures else []) + ["Spec JSON"]
    vues = st.tabs(onglets)
    with vues[0]:
        st.markdown(res.trace.read_text(encoding="utf-8"))
    if res.mesures:
        with vues[1]:
            st.warning("DAX proposé pour relecture humaine : jamais créé dans le modèle ni "
                       "utilisé par le rapport.")
            st.markdown(res.mesures.read_text(encoding="utf-8"))
    with vues[-1]:
        st.json(json.loads(res.spec.model_dump_json()) if res.spec else {})


def fin_de_tache(cle: str, rendu) -> None:
    tache: sv.Tache | None = st.session_state.get(cle)
    if tache is None or tache.en_cours:
        return
    if tache.erreur:
        st.error(tache.erreur)
        with st.expander("Étapes de l'agent avant l'erreur"):
            afficher_etapes(tache)
        return
    rendu(tache)
    with st.expander(f"Étapes de l'agent ({len(tache.etapes)}) — {tache.duree_s:.0f} s"):
        afficher_etapes(tache)


def choisir_source(cle: str) -> sv.SourceDictionnaire:
    sources = sv.modeles_trouves() + list(sv.CATALOGUE) + sv.dictionnaires_construits()
    return st.selectbox("Source : modèle Power BI ou dictionnaire", sources,
                        format_func=lambda s: s.libelle, key=cle,
                        help="Un modèle Power BI (.SemanticModel) est lu directement : tables, "
                             "colonnes, mesures, relations, descriptions et synonymes. Un "
                             "dictionnaire JSON reste possible.")


def occupe() -> bool:
    return any(isinstance(t, sv.Tache) and t.en_cours for t in st.session_state.values())


# --------------------------------------------------------------------------- #
# Pages
# --------------------------------------------------------------------------- #
def page_nouveau() -> None:
    st.header("Nouveau rapport")
    st.caption("Analyste → Concepteur ⇄ Critique (3 boucles au plus) → génération PBIR par le code. "
               "Le modèle de langage n'écrit jamais le JSON Power BI.")
    source = choisir_source("source_gen")
    dico, _ = sv.charger_source(source)
    with st.expander("Ce que contient le dictionnaire"):
        r = sv.resume_dictionnaire(dico)
        c1, c2 = st.columns(2)
        c1.markdown("**Mesures**\n" + "\n".join(f"- {m}" for m in r["mesures"]))
        c2.markdown("**Dimensions**\n" + "\n".join(f"- {d}" for d in r["dimensions"]))

    if source.exemples:
        st.write("Exemples :")
        cols = st.columns(len(source.exemples))
        for col, ex in zip(cols, source.exemples):
            if col.button(ex, key=f"ex_{ex}", width="stretch"):
                st.session_state["besoin"] = ex
    besoin = st.text_area("Besoin métier, en français", key="besoin", height=90,
                          placeholder="Ex. : Taux de résiliation par type de contrat.")
    c1, c2 = st.columns(2)
    nom = c1.text_input("Nom du rapport (facultatif)", key="nom_gen")
    modele = c2.text_input("Modèle sémantique", value=source.modele, key=f"modele_{source.libelle}",
                           help="Nom du dossier <Modele>.SemanticModel que le rapport référence.")
    c1, c2 = st.columns(2)
    questions = c1.checkbox("L'Analyste peut me poser des questions (2 au plus)", value=True)
    mesures = c2.checkbox("Proposer le DAX des KPIs absents du dictionnaire")
    desktop = ""
    if mesures:
        desktop = c2.text_input("Valider sur Power BI Desktop (nom du fichier ouvert, facultatif)",
                                help="Serveur MCP Power BI Modeling, lecture seule, opération "
                                     "Validate. La licence du serveur s'accepte soi-même dans .env.")
    with st.expander("Options avancées"):
        revue = st.checkbox("Revue LLM du Critique après ses contrôles", value=True)
        schemas = st.checkbox("Vérifier les schémas PBIR Microsoft pendant la boucle", value=True)
        pipeline = st.checkbox("Ancien chemin : une seule extraction (mode pipeline)")

    if st.button("Générer le rapport", type="primary", disabled=occupe() or not besoin.strip()):
        st.session_state["tache_gen"] = sv.lancer_generation(sv.ParametresGeneration(
            besoin=besoin, source=source, nom=nom or None, modele=modele or None,
            questions=questions, mesures=mesures, modele_desktop=desktop.strip() or None,
            revue_llm=revue, schemas_pbir=schemas, mode="pipeline" if pipeline else "agent"))
        st.rerun()
    suivi("tache_gen")
    fin_de_tache("tache_gen", lambda t: afficher_rapport(t.resultat, titre="Rapport généré"))


def page_modifier() -> None:
    st.header("Modifier un rapport")
    st.caption("Le rapport est relu, les agents appliquent la demande, il est régénéré sur place ; "
               "l'ancienne version est gardée en .Report.bak.")
    rapports = sv.lister_rapports()
    if not rapports:
        st.info("Aucun rapport dans out/ : générez-en un d'abord.")
        return
    dossier = st.selectbox("Rapport", rapports, format_func=lambda p: str(p.relative_to(sv.RACINE)))
    trace = sv.trace_de(dossier)
    if trace.exists():
        with st.expander("Trace actuelle"):
            st.markdown(trace.read_text(encoding="utf-8"))
    source = choisir_source("source_mod")
    demande = st.text_area("Modification demandée", key="demande", height=70,
                           placeholder="Ex. : transforme le bar chart en line chart ; "
                                       "ajoute une carte KPI avec le nombre de clients.")
    forcer = st.checkbox("Continuer même si des éléments du rapport ne peuvent pas être relus")
    if st.button("Appliquer", type="primary", disabled=occupe() or not demande.strip()):
        st.session_state["tache_mod"] = sv.lancer_modification(dossier, demande, source, forcer)
        st.rerun()
    suivi("tache_mod")
    fin_de_tache("tache_mod", lambda t: afficher_rapport(t.resultat, titre="Rapport modifié"))


def page_evaluation() -> None:
    st.header("Évaluation (rejeu, aucun appel)")
    st.caption("Rejoue les réponses enregistrées du modèle de langage et compare chaque mode à "
               "son score de référence. Pertinence = indice de Jaccard (KPIs / dimensions / visuels).")
    noms = [r.nom for r in sv.references()]
    choisis = st.multiselect("Modes", noms, default=["agent", "agent (telecomchurn)"])
    if st.button("Rejouer", type="primary", disabled=occupe() or not choisis):
        st.session_state["tache_eval"] = sv.lancer_evaluation(choisis)
        st.rerun()
    suivi("tache_eval")

    def rendu(t: sv.Tache) -> None:
        for r in t.resultat:
            (st.success if r.ok else st.error)(f"**{r.nom}** — {r.detail}")
            st.dataframe(sv.tableau_evaluation(r), width="stretch", hide_index=True)

    fin_de_tache("tache_eval", rendu)


def page_dictionnaire() -> None:
    st.header("Construire un dictionnaire")
    st.caption("À partir de CSV (et/ou d'un modèle TMDL). Les fichiers restent sur cette machine : "
               "seuls des profils de colonnes sont envoyés au modèle de langage. "
               "Quelques appels LLM.")
    fichiers = st.file_uploader("CSV (un fichier par table)", type=["csv"], accept_multiple_files=True)
    modele = st.text_input("Dossier .SemanticModel (facultatif)",
                           placeholder=r"D:\...\MonModele.SemanticModel")
    c1, c2 = st.columns(2)
    nom = c1.text_input("Nom du dictionnaire", value="mon_dictionnaire")
    langue = c2.selectbox("Langue des données", ["fr", "en"])
    pret = bool(fichiers) or bool(modele.strip())
    if st.button("Construire", type="primary", disabled=occupe() or not pret):
        dossier = sv.RACINE / "out" / "interface" / "csv" / nom
        csv = sv.enregistrer_csv({Path(f.name).stem: f.getvalue() for f in fichiers or []}, dossier)
        st.session_state["tache_dico"] = sv.lancer_dictionnaire(
            csv=csv, modele=Path(modele.strip()) if modele.strip() else None, nom=nom, langue=langue)
        st.rerun()
    suivi("tache_dico")

    def rendu(t: sv.Tache) -> None:
        r = t.resultat
        (st.success if r.critique.ok else st.warning)(
            f"Dictionnaire : `{r.dictionnaire}` — {'contrôles OK' if r.critique.ok else 'à corriger'}")
        st.caption("Il apparaît maintenant dans la liste des dictionnaires de la page « Nouveau rapport ».")
        st.markdown(Path(r.rapport).read_text(encoding="utf-8"))

    fin_de_tache("tache_dico", rendu)


page = barre_laterale()
{"Nouveau rapport": page_nouveau, "Modifier un rapport": page_modifier,
 "Évaluation": page_evaluation, "Dictionnaire": page_dictionnaire}[page]()
