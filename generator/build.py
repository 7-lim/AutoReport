"""Assemblage du dossier <Nom>.Report/ (couche rapport PBIR) a partir d'une spec.

Le generateur ne produit QUE la couche rapport. Le modele semantique est ouvert
manuellement dans Power BI Desktop ; `definition.pbir` y fait reference par chemin
relatif (`../<modele>.SemanticModel`).
"""

from __future__ import annotations

import json
import shutil
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from nlu.binding import Binding, reconcilier_dimensions
from nlu.correction import ResultatCorrection, extraire_avec_correction, rendre_boucle_correction
from nlu.dictionary import DataDictionary, load_dictionary
from nlu.extractor import ExtractionError, extraire_et_valider
from nlu.schema import RapportSpec
from nlu.validation import valider_spec
from skills import obtenir_skill

from generator.errors import GenerationError, GenerationVisuelError
from generator.fields import entite, nom_reel_dimension, nom_reel_mesure
from generator.names import Nommeur, est_nom_valide, slugifier
from generator.pbir import Valideur
from generator.report_files import (
    definition_pbir,
    page_json,
    pages_json,
    platform_json,
    report_json,
    version_json,
)
from generator.schemas import BASE_THEME_FILE
from generator.visuals import construire_visuel

ASSETS_DIR = Path(__file__).resolve().parent / "assets"

__all__ = ["GenerationError", "GenerationVisuelError", "RapportGenere",
           "generer_rapport", "generer_depuis_besoin"]


@dataclass
class RapportGenere:
    dossier: Path
    trace: Path
    fichiers: list[Path] = field(default_factory=list)
    binding: Binding | None = None
    spec: RapportSpec | None = None
    #: <Nom>.mesures_proposees.md (mode agent avec --mesures, s'il y a des propositions)
    mesures: Path | None = None


def _val(x) -> str:
    return x.value if hasattr(x, "value") else str(x)


def _ecrire_json(chemin: Path, donnees: dict) -> Path:
    chemin.parent.mkdir(parents=True, exist_ok=True)
    chemin.write_text(
        json.dumps(donnees, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return chemin


def _preparer_dossier(dossier: Path) -> None:
    """Vide le dossier cible s'il ressemble a un rapport deja genere."""
    if not dossier.exists():
        return
    if not dossier.is_dir():
        raise GenerationError(f"La cible existe et n'est pas un dossier : {dossier}")
    contenu = {p.name for p in dossier.iterdir()}
    # .pbi : reglages locaux de Power BI Desktop (localSettings.json)
    if contenu and not (contenu <= {"definition.pbir", ".platform", "definition", "StaticResources", ".pbi"}):
        raise GenerationError(
            f"Le dossier {dossier} contient des fichiers inattendus ; suppression refusee. "
            "Choisis un --sortie vide ou supprime-le manuellement."
        )
    shutil.rmtree(dossier)


def generer_rapport(
    spec: RapportSpec,
    *,
    dico: DataDictionary | None = None,
    sortie: str | Path,
    nom_rapport: str = "Rapport",
    modele_nom: str = "Telco",
    champs_modele: list[str] | None = None,
    nettoyer: bool = True,
    correction: ResultatCorrection | None = None,
    sections_trace: list[str] | None = None,
    sections_entete: list[str] | None = None,
    nom_dossier: str | None = None,
) -> RapportGenere:
    """Ecrit <sortie>/<slug>.Report/ pour une RapportSpec deja validee.

    `nom_dossier` : nom du dossier .Report a ecrire (mode modification : le dossier
    garde son nom meme si le titre change) ; par defaut, slug de `nom_rapport`.

    `correction` : resultat de la boucle d'auto-correction, rendu dans la trace.
    `sections_trace` : lignes Markdown ajoutees a la trace (sections de l'agent).
    `sections_entete` : lignes placees juste apres l'en-tete de la trace
    (hypotheses et questions de l'Analyste).
    """
    dico = dico or load_dictionary()

    resultat = valider_spec(spec, dico)
    if not resultat.ok:
        details = "; ".join(str(p) for p in resultat.erreurs)
        raise GenerationError(f"Spec invalide, generation annulee : {details}")
    if not spec.visualisations:
        raise GenerationError("Spec sans visualisation : rien a generer.")

    binding: Binding | None = None
    if champs_modele:
        binding = reconcilier_dimensions(dico, spec, champs_modele)

    sortie = Path(sortie)
    dossier = sortie / (nom_dossier or f"{slugifier(nom_rapport, defaut='rapport')}.Report")
    if nettoyer:
        _preparer_dossier(dossier)
    dossier.mkdir(parents=True, exist_ok=True)

    fichiers: list[Path] = []

    # -- theme embarque ------------------------------------------------
    theme_src = ASSETS_DIR / BASE_THEME_FILE
    theme_dst = dossier / "StaticResources" / "SharedResources" / "BaseThemes" / BASE_THEME_FILE
    theme_dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(theme_src, theme_dst)
    fichiers.append(theme_dst)

    # -- fichiers de niveau rapport ---------------------------------
    fichiers.append(_ecrire_json(dossier / "definition.pbir", definition_pbir(modele_nom)))
    fichiers.append(_ecrire_json(dossier / ".platform", platform_json(nom_rapport)))
    fichiers.append(_ecrire_json(dossier / "definition" / "version.json", version_json()))
    filtres = obtenir_skill("filtres_pbir").outil.construire_filtres(
        list(spec.filtres), dico=dico, binding=binding
    )
    fichiers.append(
        _ecrire_json(dossier / "definition" / "report.json", report_json(filtres.filtres))
    )

    # -- pages + visuels (skill mise_en_page) ----------------------
    pages = obtenir_skill("mise_en_page").outil.paginer(list(spec.visualisations))
    base_page = slugifier(nom_rapport, defaut="page")
    if not est_nom_valide(base_page):
        base_page = "page1"
    noms_pages = [base_page] + [f"{base_page}_p{p.numero}" for p in pages[1:]]
    pages_dir = dossier / "definition" / "pages"
    fichiers.append(_ecrire_json(pages_dir / "pages.json", pages_json(noms_pages)))
    placement: dict[int, tuple[Path, dict]] = {}  # indice du visuel -> (dossier de page, position)
    for page, nom_page in zip(pages, noms_pages):
        affiche = nom_rapport if len(pages) == 1 else f"{nom_rapport} ({page.numero}/{len(pages)})"
        fichiers.append(_ecrire_json(pages_dir / nom_page / "page.json", page_json(nom_page, affiche)))
        for indice, position in page.placements:
            placement[indice] = (pages_dir / nom_page, position)

    nommeur = Nommeur()
    visuels_info: list[tuple[str, str]] = []  # (nom, chemin relatif)
    for i, v in enumerate(spec.visualisations, start=1):
        page_dir, pos = placement[i - 1]
        base = f"v{i:02d}_{slugifier(v.titre, defaut='visuel', max_len=32)}"
        name = nommeur.unique(base if est_nom_valide(base) else f"v{i:02d}")
        visuel = construire_visuel(v, dico=dico, name=name, position=pos, binding=binding)
        chemin = page_dir / "visuals" / name / "visual.json"
        _ecrire_json(chemin, visuel)
        fichiers.append(chemin)
        visuels_info.append((name, str(chemin.relative_to(dossier)).replace("\\", "/")))

    # -- trace lisible ------------------------------------------------
    trace = dossier.parent / f"{dossier.stem}.trace.md"
    trace.write_text(
        _rendre_trace(
            spec, dico, nom_rapport, modele_nom, binding, visuels_info, fichiers, dossier,
            correction, sections_trace, filtres, sections_entete,
        ),
        encoding="utf-8",
    )

    return RapportGenere(dossier=dossier, trace=trace, fichiers=fichiers, binding=binding, spec=spec)


def generer_depuis_besoin(
    description: str,
    *,
    sortie: str | Path,
    nom_rapport: str | None = None,
    modele_nom: str = "Telco",
    champs_modele: list[str] | None = None,
    dico: DataDictionary | None = None,
    corriger: bool = False,
    max_tours: int = 3,
    mode: str | None = None,
    valideur_pbir: Valideur | None = None,
    demander: Any = None,
    revue_llm: bool = True,
    mesures: bool = False,
    valideur_dax: Any = None,
) -> RapportGenere:
    """Chaine complete : besoin metier FR -> extraction -> validation -> rapport PBIR.

    `mode` : "agent" (defaut : Analyste, Concepteur + Critique, `agents/`) ou
    "pipeline" (une extraction, chemin historique ; defaut si `corriger`). En mode agent, `max_tours` borne les
    boucles Concepteur -> Critique et `valideur_pbir` sert a la Critique ;
    `demander` pose les questions de l'Analyste (sinon : hypotheses explicites) ;
    `revue_llm` : revue LLM du Critique apres ses controles deterministes.
    `mesures` (mode agent) : l'agent des mesures propose le DAX des notions absentes
    du dictionnaire, dans <Nom>.mesures_proposees.md ; `valideur_dax` les valide sur
    le modele (generator.mcp_powerbi.ValideurDaxDesktop).
    `corriger` (mode pipeline) : boucle d'auto-correction (le LLM corrige sa spec
    tant qu'elle a des erreurs ou des dimensions absentes du modele), au plus
    `max_tours` tours.
    """
    dico = dico or load_dictionary()
    mode = mode or ("pipeline" if corriger else "agent")
    if mode == "agent":
        if corriger:
            raise GenerationError("--corriger concerne le mode pipeline : le mode agent a sa "
                                  "propre boucle")
        return _generer_par_agent(
            description, dico=dico, sortie=sortie, nom_rapport=nom_rapport,
            modele_nom=modele_nom, champs_modele=champs_modele, max_boucles=max_tours,
            valideur_pbir=valideur_pbir, demander=demander, revue_llm=revue_llm,
            mesures=mesures, valideur_dax=valideur_dax,
        )
    if mesures:
        raise GenerationError("--mesures demande le mode agent (sans --mode pipeline)")
    if mode != "pipeline":
        raise GenerationError(f"mode inconnu : {mode!r} (pipeline ou agent)")
    correction: ResultatCorrection | None = None
    if corriger:
        try:
            correction = extraire_avec_correction(
                description, dico=dico, champs_reels=champs_modele, max_tours=max_tours
            )
        except ExtractionError as exc:
            raise GenerationError(str(exc)) from exc
        spec = correction.spec
        if not correction.validation.ok:
            raise GenerationError(f"Extraction invalide. {correction.message_echec()}")
    else:
        try:
            spec, resultat = extraire_et_valider(description, dico=dico)
        except ExtractionError as exc:
            raise GenerationError(str(exc)) from exc
        if not resultat.ok:
            details = "; ".join(str(p) for p in resultat.erreurs)
            raise GenerationError(f"Extraction invalide : {details}")
    return generer_rapport(
        spec,
        dico=dico,
        sortie=sortie,
        nom_rapport=nom_rapport or spec.titre_rapport,
        modele_nom=modele_nom,
        champs_modele=champs_modele,
        correction=correction,
    )


def _generer_par_agent(
    description: str,
    *,
    dico: DataDictionary,
    sortie: str | Path,
    nom_rapport: str | None,
    modele_nom: str,
    champs_modele: list[str] | None,
    max_boucles: int,
    valideur_pbir: Valideur | None,
    demander: Any = None,
    revue_llm: bool = True,
    mesures: bool = False,
    valideur_dax: Any = None,
) -> RapportGenere:
    from agents import orchestrer, rendre_entete_agent, rendre_trace_agent
    from agents.mesures import rendre_fichier_propositions

    try:
        resultat = orchestrer(
            description, dico=dico, champs_reels=champs_modele, max_boucles=max_boucles,
            valideur_pbir=valideur_pbir, demander=demander, revue=revue_llm,
            mesures=mesures, valideur_dax=valideur_dax,
        )
    except ExtractionError as exc:  # AgentError comprise
        raise GenerationError(str(exc)) from exc
    if not resultat.critique.validation.ok:
        raise GenerationError(f"Spec invalide. {resultat.message_echec()}")
    nom = nom_rapport or resultat.spec.titre_rapport
    fichier_mesures = Path(sortie) / f"{slugifier(nom, defaut='rapport')}.mesures_proposees.md"
    res = generer_rapport(
        resultat.spec,
        dico=dico,
        sortie=sortie,
        nom_rapport=nom,
        modele_nom=modele_nom,
        champs_modele=champs_modele,
        sections_trace=rendre_trace_agent(resultat, fichier_mesures=fichier_mesures.name),
        sections_entete=rendre_entete_agent(resultat),
    )
    # pas de fichier perime d'une execution precedente
    fichier_mesures.unlink(missing_ok=True)
    if resultat.mesures is not None and resultat.mesures.mesures:
        fichier_mesures.write_text(
            rendre_fichier_propositions(resultat.mesures, besoin=description, dico=dico,
                                        titre=nom, date_jour=date.today().isoformat()),
            encoding="utf-8",
        )
        res.mesures = fichier_mesures
    return res


def _rendre_trace(
    spec: RapportSpec,
    dico: DataDictionary,
    nom_rapport: str,
    modele_nom: str,
    binding: Binding | None,
    visuels_info: list[tuple[str, str]],
    fichiers: list[Path],
    dossier: Path,
    correction: ResultatCorrection | None = None,
    sections_trace: list[str] | None = None,
    filtres: Any = None,
    sections_entete: list[str] | None = None,
) -> str:
    """`filtres` : ResultatFiltres du skill filtres_pbir (filtres ecrits / manuels)."""
    entity = entite(dico)
    L: list[str] = []
    L.append(f"# Trace de generation - {nom_rapport}")
    L.append("")
    L.append(f"- Genere le : {date.today().isoformat()}")
    L.append(f"- Besoin reformule : {spec.reformulation}")
    L.append(f"- Modele cible : {modele_nom}.SemanticModel  (table `{entity}`)")
    L.append(f"- Dossier : `{dossier.name}/`")
    L.append("")
    if sections_entete:
        L.extend(sections_entete)

    L.append("## KPIs (mesures)")
    for cle in spec.kpis:
        m = dico.get_mesure(cle)
        reel = nom_reel_mesure(cle, dico, binding)
        L.append(f"- {cle}  ->  mesure `{reel}`" + (f"  -- {m.description}" if m else "  -- INCONNUE"))
    L.append("")

    L.append("## Dimensions")
    for champ in spec.dimensions:
        d = dico.get_dimension(champ)
        reel = nom_reel_dimension(champ, binding)
        methode = ""
        if binding and champ in binding.correspondances:
            c = binding.correspondances[champ]
            methode = f"  [{c.methode}{'' if c.resolue else ' - NON TROUVE'}]"
        libelle = d.libelle if d else "INCONNUE"
        L.append(f"- {libelle} [{champ}]  ->  colonne `{reel}`{methode}")
    L.append("")

    L.append("## Filtres")
    if not spec.filtres:
        L.append("- (aucun)")

    def _filtre(f) -> str:
        d = dico.get_dimension(f.champ)
        op = _val(f.operateur)
        return f"{(d.libelle if d else f.champ)}  {op}  {', '.join(f.valeurs) or '(sans valeur)'}"

    for f in filtres.ecrits:
        L.append(f"- {_filtre(f)}  ->  ecrit dans le rapport (filtre de niveau rapport)")
    for m in filtres.manuels:
        L.append(f"- {_filtre(m.filtre)}  ->  A AJOUTER MANUELLEMENT dans Power BI Desktop "
                 f"({m.raison})")
    L.append("")

    L.append("## Visualisations")
    pages_visuels = list(dict.fromkeys(rel.split("/")[2] for _, rel in visuels_info))
    if len(pages_visuels) > 1:
        L.append(f"- {len(pages_visuels)} pages (4 visuels au plus par page) : "
                 f"{', '.join(pages_visuels)}")
    for (name, rel), v in zip(visuels_info, spec.visualisations):
        L.append(f"- {_val(v.type)} - \"{v.titre}\"")
        L.append(f"    - fichier : `{rel}`")
        noms = [nom_reel_mesure(m, dico, binding) for m in v.mesures]
        L.append(f"    - mesure(s) : {', '.join(noms) or '(aucune)'}")
        if v.axe:
            L.append(f"    - axe : {nom_reel_dimension(v.axe, binding)}")
        if v.legende:
            L.append(f"    - legende : {nom_reel_dimension(v.legende, binding)}")
    L.append("")

    if binding is not None:
        non_res = [c.cle for c in binding.non_resolues()]
        amb = [f"{c.cle} (candidats : {', '.join(c.candidats)})" for c in binding.ambigues()]
        L.append("## Reconciliation")
        L.append(f"- champs du modele fournis : {', '.join(binding.champs_reels)}")
        L.append(f"- non rapproches : {', '.join(non_res) if non_res else '(aucun)'}")
        L.append(f"- ambigus : {', '.join(amb) if amb else '(aucun)'}")
        if binding.collisions:
            L.append(f"- COLLISIONS : {binding.collisions}")
        L.append("")

    if correction is not None:
        L.extend(rendre_boucle_correction(correction))
    if sections_trace:
        L.extend(sections_trace)

    L.append("## Fichiers generes")
    for p in fichiers:
        L.append(f"- `{p.relative_to(dossier.parent)}`".replace("\\", "/"))
    L.append("")
    L.append("## Etape suivante")
    L.append(
        f"1. Placer `{dossier.name}/` a cote du dossier `{modele_nom}.SemanticModel/` "
        f"(reference relative `../{modele_nom}.SemanticModel` dans definition.pbir)."
    )
    L.append(
        f"2. Dans Power BI Desktop : Fichier > Ouvrir un rapport > "
        f"`{dossier.name}/definition.pbir`. Le modele est charge automatiquement."
    )
    L.append("3. Verifier l'ouverture sans erreur, relire, puis Enregistrer sous / publier.")
    return "\n".join(L) + "\n"
