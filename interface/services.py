"""Logique de l'interface web, sans Streamlit : testable sans navigateur.

L'interface n'est qu'un autre point d'entree vers les memes fonctions que la ligne
de commande (generer_depuis_besoin, modifier_rapport, construire_dictionnaire, le
harnais d'evaluation). Elle n'ajoute aucune regle : le LLM n'ecrit jamais le PBIR,
le dictionnaire reste la source de verite, le budget d'appels est le meme.

Une generation tourne dans un thread (`Tache`) : la page reste vivante, affiche les
etapes de l'agent au fil de l'eau et repond aux questions de l'Analyste, que le
thread attend (`Tache.repondre`).
"""

from __future__ import annotations

import io
import queue
import sys
import threading
import time
import zipfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from agents.etat import SUIVI, Ambiguite, EvenementTrace
from nlu.config import FIXTURES_DIR, REPO_ROOT as RACINE, fournisseur_de, load_settings
from nlu.dictionary import DataDictionary, load_dictionary

#: dossier des rapports produits depuis l'interface (out/ est ignore par git)
SORTIE_DEFAUT = RACINE / "out" / "interface"
#: delai maximal d'attente d'une reponse de l'utilisateur, ensuite : hypothese
ATTENTE_REPONSE_S = 600.0


# --------------------------------------------------------------------------- #
# Catalogue des dictionnaires
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class SourceDictionnaire:
    libelle: str
    #: None : dictionnaire par defaut (Telco)
    chemin: Path | None
    #: champs du modele pour le binding (facultatif)
    champs: Path | None
    modele: str
    exemples: tuple[str, ...] = ()
    #: modele Power BI (<Nom>.SemanticModel) lu directement, a la place d'un JSON
    modele_semantique: Path | None = None


CATALOGUE: tuple[SourceDictionnaire, ...] = (
    SourceDictionnaire(
        "Telco (une table)", None, FIXTURES_DIR / "champs_modele_telco.txt", "Teleco",
        ("Taux de résiliation par type de contrat.",
         "Quelle part de nos clients est en contrat mensuel, selon le mode de paiement ?",
         "Vue d'ensemble : nombre de clients, taux de résiliation et revenu mensuel moyen."),
    ),
    SourceDictionnaire(
        "TelecomChurn (3 tables reliées)", FIXTURES_DIR / "dictionnaire_multi_tables.json",
        FIXTURES_DIR / "telecomchurn" / "champs_modele.txt", "TelecomChurn",
        ("Taux de résiliation selon que l'opérateur est public ou privé.",
         "Nombre moyen d'appels et de SMS par opérateur.",
         "Répartition des clients par état."),
    ),
)


def dictionnaires_construits(dossier: Path = RACINE / "out") -> list[SourceDictionnaire]:
    """Brouillons produits par le constructeur de dictionnaire (out/**/*.draft.json)."""
    if not dossier.is_dir():
        return []
    return [SourceDictionnaire(f"{p.stem.removesuffix('.draft')} (construit)", p, None,
                               p.stem.removesuffix("_dictionary.draft").removesuffix(".draft"))
            for p in sorted(dossier.rglob("*.draft.json"))]


def modeles_trouves(racine: Path = RACINE) -> list[SourceDictionnaire]:
    """Dossiers <Nom>.SemanticModel du projet (demos, modele de test), lus directement."""
    trouves: list[Path] = []
    for motif in ("*/*.SemanticModel", "tests/fixtures/modele_tmdl/*.SemanticModel"):
        trouves += [p for p in sorted(racine.glob(motif)) if (p / "definition").is_dir()]
    sources = []
    for p in trouves:
        nom = p.name.removesuffix(".SemanticModel")
        exemples = next((s.exemples for s in CATALOGUE if s.modele.lower() == nom.lower()), ())
        sources.append(SourceDictionnaire(f"Modèle Power BI : {nom} ({p.parent.relative_to(racine).as_posix()})",
                                          None, None, nom, exemples, modele_semantique=p))
    return sources


def charger_source(source: SourceDictionnaire) -> tuple[DataDictionary, list[str] | None]:
    from nlu.binding import champs_depuis_source

    if source.modele_semantique is not None:
        from nlu.modele_semantique import charger_modele

        modele = charger_modele(source.modele_semantique)
        return modele.dico, modele.champs
    dico = load_dictionary(source.chemin) if source.chemin else load_dictionary()
    champs = (champs_depuis_source(str(source.champs)) or None) if source.champs else None
    return dico, champs


def resume_dictionnaire(dico: DataDictionary) -> dict[str, list[str]]:
    """Mesures et dimensions lisibles, pour l'aide a la saisie du besoin."""
    return {
        "mesures": [f"{m.nom} ({m.cle})" for m in dico.mesures],
        "dimensions": [f"{d.libelle} ({d.champ})" for d in dico.dimensions],
    }


# --------------------------------------------------------------------------- #
# Configuration (jamais les cles)
# --------------------------------------------------------------------------- #
def etat_configuration() -> dict[str, Any]:
    """Modele principal, secours, budget, fournisseurs avec une cle : oui / non.
    Ne renvoie jamais la valeur d'une cle."""
    s = load_settings()
    fournisseurs = sorted({fournisseur_de(m) for m in s.modeles})
    return {
        "modeles": list(s.modeles),
        "cles": {f: bool(s.cles.get(f)) for f in fournisseurs},
        "max_appels": s.max_appels,
        "max_appels_mesures": s.max_appels_mesures,
        "peut_appeler": s.peut_appeler_llm,
    }


# --------------------------------------------------------------------------- #
# Taches en arriere-plan
# --------------------------------------------------------------------------- #
@dataclass
class Question:
    ambiguite: Ambiguite
    libelles: list[str]


@dataclass
class Tache:
    """Execute `travail` dans un thread ; collecte les etapes de l'agent et relaie
    les questions de l'Analyste a la page."""

    titre: str
    etapes: list[EvenementTrace] = field(default_factory=list)
    resultat: Any = None
    erreur: str | None = None
    debut: float = field(default_factory=time.monotonic)
    fin: float | None = None
    question: Question | None = None
    _reponses: queue.Queue[str] = field(default_factory=queue.Queue)
    _thread: threading.Thread | None = None

    @property
    def en_cours(self) -> bool:
        return self.fin is None

    @property
    def duree_s(self) -> float:
        return (self.fin or time.monotonic()) - self.debut

    def demarrer(self, travail: Callable[["Tache"], Any]) -> "Tache":
        def corps() -> None:
            jeton = SUIVI.set(self.etapes.append)
            try:
                self.resultat = travail(self)
            except Exception as exc:  # noqa: BLE001 - affiche dans la page
                self.erreur = f"{type(exc).__name__} : {exc}"
            finally:
                SUIVI.reset(jeton)
                self.question = None
                self.fin = time.monotonic()

        self._thread = threading.Thread(target=corps, name=f"autoreport-{self.titre}", daemon=True)
        self._thread.start()
        return self

    def attendre(self, delai_s: float | None = None) -> None:
        if self._thread is not None:
            self._thread.join(delai_s)

    # -- questions de l'Analyste ------------------------------------------------
    def demander(self, ambiguite: Ambiguite, dico: DataDictionary) -> str:
        """`Demander` de l'Analyste : publie la question et attend la reponse de la
        page ; sans reponse a temps, chaine vide (hypothese par defaut)."""
        from agents.analyste import libelle_option

        self.question = Question(ambiguite, [libelle_option(o, dico) for o in ambiguite.options])
        try:
            return self._reponses.get(timeout=ATTENTE_REPONSE_S)
        except queue.Empty:
            return ""
        finally:
            self.question = None

    def repondre(self, choix: str) -> None:
        """Reponse de la page : une option, un texte libre, ou "" (hypothese)."""
        self._reponses.put(choix)


# --------------------------------------------------------------------------- #
# Generation, modification
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class ParametresGeneration:
    besoin: str
    source: SourceDictionnaire
    nom: str | None = None
    modele: str | None = None
    questions: bool = True
    mesures: bool = False
    modele_desktop: str | None = None
    revue_llm: bool = True
    schemas_pbir: bool = True
    mode: str = "agent"
    sortie: Path = SORTIE_DEFAUT


def generer(params: ParametresGeneration, tache: Tache | None = None):
    """Meme chaine que `python -m generator "<besoin>"` ; renvoie RapportGenere."""
    from generator.build import generer_depuis_besoin
    from generator.pbir import valideur_pbir_microsoft

    dico, champs = charger_source(params.source)
    valideur_dax = None
    if params.mesures and params.modele_desktop:
        from agents.mesures import table_modele
        from generator.mcp_powerbi import ValideurDaxDesktop

        valideur_dax = ValideurDaxDesktop(table=table_modele(dico),
                                          commande=load_settings().mcp_powerbi,
                                          instance=params.modele_desktop)
    agent = params.mode == "agent"
    return generer_depuis_besoin(
        params.besoin,
        sortie=params.sortie,
        nom_rapport=params.nom or None,
        modele_nom=params.modele or params.source.modele,
        champs_modele=champs,
        dico=dico,
        mode=params.mode,
        valideur_pbir=valideur_pbir_microsoft() if agent and params.schemas_pbir else None,
        demander=tache.demander if (agent and params.questions and tache) else None,
        revue_llm=params.revue_llm,
        mesures=agent and params.mesures,
        valideur_dax=valideur_dax,
    )


def lancer_generation(params: ParametresGeneration) -> Tache:
    return Tache("generation").demarrer(lambda t: generer(params, t))


def lancer_modification(dossier: Path, demande: str, source: SourceDictionnaire,
                        forcer: bool = False) -> Tache:
    """Meme chaine que `python -m generator --modifier <dossier> "<demande>"`."""
    def travail(_t: Tache):
        from generator.modification import modifier_rapport
        from generator.pbir import valideur_pbir_microsoft

        dico, champs = charger_source(source)
        return modifier_rapport(dossier, demande, dico=dico, champs_modele=champs,
                                forcer=forcer, valideur_pbir=valideur_pbir_microsoft())

    return Tache("modification").demarrer(travail)


def lister_rapports(dossier: Path = RACINE / "out") -> list[Path]:
    """Dossiers <Nom>.Report/ (hors sauvegardes .bak), les plus recents d'abord."""
    if not dossier.is_dir():
        return []
    rapports = [p for p in dossier.rglob("*.Report") if p.is_dir() and (p / "definition.pbir").exists()]
    return sorted(rapports, key=lambda p: p.stat().st_mtime, reverse=True)


def trace_de(dossier: Path) -> Path:
    """<Nom>.trace.md a cote de <Nom>.Report/."""
    return dossier.with_name(dossier.name.removesuffix(".Report") + ".trace.md")


def zipper(dossier: Path) -> bytes:
    """Archive du dossier <Nom>.Report/ (et de sa trace), a ouvrir dans Power BI Desktop
    a cote du modele semantique."""
    tampon = io.BytesIO()
    with zipfile.ZipFile(tampon, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(dossier.rglob("*")):
            if f.is_file():
                z.write(f, Path(dossier.name) / f.relative_to(dossier))
        trace = trace_de(dossier)
        if trace.exists():
            z.write(trace, trace.name)
    return tampon.getvalue()


# --------------------------------------------------------------------------- #
# Evaluation (rejeu, aucun appel)
# --------------------------------------------------------------------------- #
def _verifier():
    dossier = str(RACINE / "scripts")
    if dossier not in sys.path:
        sys.path.insert(0, dossier)
    import verifier  # type: ignore[import-not-found]

    return verifier


def references() -> list[Any]:
    return list(_verifier().REFERENCES)


@dataclass
class ResultatEvaluation:
    nom: str
    ok: bool
    detail: str
    lignes: list[Any]


def lancer_evaluation(noms: list[str], dossier_rapports: Path = SORTIE_DEFAUT / "evaluation") -> Tache:
    """Rejoue les modes choisis (enregistrements, aucun appel) et les compare a leur
    score de reference, comme scripts/verifier.py."""
    def travail(_t: Tache) -> list[ResultatEvaluation]:
        v = _verifier()
        sortie: list[ResultatEvaluation] = []
        for ref in v.REFERENCES:
            if ref.nom not in noms:
                continue
            lignes = v.executer_rejeu(ref, dossier_rapports / ref.nom.replace(" ", "_").strip("()"))
            ok, detail = v.juger(ref, lignes)
            sortie.append(ResultatEvaluation(ref.nom, ok, detail, lignes))
        return sortie

    return Tache("evaluation").demarrer(travail)


def tableau_evaluation(r: ResultatEvaluation) -> list[dict[str, Any]]:
    """Une ligne par besoin, pour st.dataframe."""
    def oui_non(x: bool | None) -> str:
        return "—" if x is None else ("oui" if x else "non")

    lignes = []
    for l in r.lignes:
        ligne: dict[str, Any] = {"#": l.id, "besoin": l.nom, "statut": l.statut}
        if l.spec_valide is not None:
            ligne |= {"spec valide": oui_non(l.spec_valide), "binding": oui_non(l.binding_ok),
                      "PBIR": oui_non(l.pbir_ok)}
        if l.pertinence:
            ligne |= {"KPIs": round(l.pertinence[0], 2), "dimensions": round(l.pertinence[1], 2),
                      "visuels": round(l.pertinence[2], 2)}
        if l.modification_ok is not None:
            ligne |= {"appliquée": oui_non(l.modification_ok), "reste inchangé": oui_non(l.reste_ok)}
        if l.mesures_attendu_ok is not None:
            ligne |= {"attendu": oui_non(l.mesures_attendu_ok)}
        ligne["réponses rejouées"] = l.appels_llm
        lignes.append(ligne)
    return lignes


# --------------------------------------------------------------------------- #
# Constructeur de dictionnaire
# --------------------------------------------------------------------------- #
def enregistrer_csv(fichiers: dict[str, bytes], dossier: Path) -> dict[str, Path]:
    """Ecrit les CSV deposes dans la page (table -> contenu) dans `dossier`, localement :
    ils ne quittent pas la machine (le constructeur n'envoie au LLM que des profils
    de colonnes, jamais les lignes)."""
    dossier.mkdir(parents=True, exist_ok=True)
    chemins = {}
    for table, contenu in fichiers.items():
        nom = "".join(c if c.isalnum() or c in "_-" else "_" for c in table) or "table"
        chemin = dossier / f"{nom}.csv"
        chemin.write_bytes(contenu)
        chemins[nom] = chemin
    return chemins


def lancer_dictionnaire(*, csv: dict[str, Path], modele: Path | None, nom: str,
                        langue: str, sortie: Path = RACINE / "out") -> Tache:
    def travail(_t: Tache):
        from dictionary_builder.build import construire_dictionnaire

        return construire_dictionnaire(modele=modele, csv=csv or None, sortie=sortie,
                                       nom=nom, langue_donnees=langue)

    return Tache("dictionnaire").demarrer(travail)
