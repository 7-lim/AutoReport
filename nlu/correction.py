"""Boucle d'auto-correction de l'extraction (Phase 1, sans framework d'agent).

    extraire -> valider_spec -> (si champs reels) rapprocher les dimensions
             -> si probleme : prompt de correction (spec precedente + chaque
                probleme + cles valides proches) -> nouvel appel LLM

Arret : succes, `max_tours` atteint, budget d'appels epuise, ou spec identique a
la precedente (le meme prompt redonnerait la meme reponse : inutile de payer un
appel de plus).

Le premier tour envoie exactement le prompt du pipeline historique : sans
probleme, la boucle coute un seul appel, comme avant.

Problemes qui declenchent un tour : les erreurs de `valider_spec` (cle hors
dictionnaire) et, si des champs reels sont fournis, les dimensions non
rapprochees, ambigues ou en collision. Seules les dimensions sont rapprochees,
comme le fait le generateur : les mesures sont referencees par leur nom du
dictionnaire et une entete CSV n'en contient pas.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from difflib import get_close_matches

from nlu import llm
from nlu.binding import Binding, reconcilier, reconcilier_dimensions
from nlu.config import Settings, load_settings
from nlu.dictionary import DataDictionary, load_dictionary
from nlu.extractor import ExtractionError, extraire_depuis_prompt, verifier_cle
from nlu.prompt import construire_prompt, construire_prompt_correction
from nlu.schema import RapportSpec
from nlu.validation import ResultatValidation, valider_spec

MAX_TOURS_DEFAUT = 3

ARRET_SUCCES = "succes"
ARRET_MAX_TOURS = "max_tours"
ARRET_BUDGET = "budget"
ARRET_STAGNATION = "spec_inchangee"
ARRET_ECHEC_LLM = "echec_llm"

_LIBELLES_ARRET = {
    ARRET_SUCCES: "succes",
    ARRET_MAX_TOURS: "nombre maximal de tours atteint",
    ARRET_BUDGET: "budget d'appels LLM epuise",
    ARRET_STAGNATION: "le LLM a renvoye la meme spec",
    ARRET_ECHEC_LLM: "appel LLM impossible",
}


@dataclass
class TourCorrection:
    """Un tour de la boucle : la spec obtenue et les problemes qu'elle porte."""

    numero: int
    spec: RapportSpec
    problemes: list[str]
    modele: str | None = None
    appels: int = 0
    changements: list[str] = field(default_factory=list)
    incidents: list[str] = field(default_factory=list)


@dataclass
class ResultatCorrection:
    spec: RapportSpec
    validation: ResultatValidation
    binding: Binding | None
    tours: list[TourCorrection]
    arret: str
    max_tours: int
    appels: int
    max_appels: int | None
    #: detail de l'erreur LLM qui a interrompu la boucle, s'il y en a une
    erreur_llm: str | None = None

    @property
    def ok(self) -> bool:
        return self.arret == ARRET_SUCCES

    @property
    def tours_correction(self) -> int:
        """Appels de correction, apres l'extraction initiale."""
        return max(0, len(self.tours) - 1)

    @property
    def problemes_restants(self) -> list[str]:
        return self.tours[-1].problemes if self.tours else []

    def message_echec(self) -> str:
        """Explication lisible d'un echec (vide en cas de succes)."""
        if self.ok:
            return ""
        lignes = [
            f"Correction abandonnee apres {len(self.tours)} tour(s) : "
            f"{_LIBELLES_ARRET.get(self.arret, self.arret)}."
        ]
        if self.erreur_llm:
            lignes.append(f"Erreur LLM : {self.erreur_llm.splitlines()[0]}")
        if self.problemes_restants:
            lignes.append("Problemes restants :")
            lignes.extend(f"- {p}" for p in self.problemes_restants)
        return "\n".join(lignes)


# --------------------------------------------------------------------------- #
# Diagnostic
# --------------------------------------------------------------------------- #
def problemes_binding(binding: Binding) -> list[str]:
    """Problemes de rapprochement que le LLM peut corriger en changeant de dimension."""
    problemes = []
    for c in binding.non_resolues():
        problemes.append(f"binding : la dimension {c.cle!r} n'existe pas dans le modele cible")
    for c in binding.ambigues():
        problemes.append(
            f"binding : la dimension {c.cle!r} correspond a plusieurs champs du modele "
            f"({', '.join((c.nom_reel or '?', *c.candidats))})"
        )
    for reel, cles in binding.collisions.items():
        problemes.append(
            f"binding : les dimensions {', '.join(map(repr, cles))} pointent toutes vers "
            f"le champ {reel!r} du modele : n'en garder qu'une"
        )
    return problemes


def diagnostiquer(
    spec: RapportSpec, dico: DataDictionary, champs_reels: list[str] | None
) -> tuple[ResultatValidation, Binding | None, list[str]]:
    """Controles deterministes, du moins cher au plus cher. Renvoie (validation,
    binding, problemes). Le binding n'est calcule que si la spec est valide."""
    validation = valider_spec(spec, dico)
    problemes = [f"{p.chemin} : {p.message}" for p in validation.erreurs]
    binding = None
    if champs_reels and validation.ok:
        binding = reconcilier_dimensions(dico, spec, champs_reels)
        problemes.extend(problemes_binding(binding))
    return validation, binding, problemes


def _cles_utilisees(spec: RapportSpec) -> tuple[list[str], list[str]]:
    mesures = list(spec.kpis) + [m for v in spec.visualisations for m in v.mesures]
    dimensions = list(spec.dimensions) + [f.champ for f in spec.filtres]
    for v in spec.visualisations:
        dimensions.extend(c for c in (v.axe, v.legende) if c)
    return list(dict.fromkeys(mesures)), list(dict.fromkeys(dimensions))


def _proches(terme: str, valides: Iterable[str], dico: DataDictionary) -> list[str]:
    valides = sorted(valides)
    resolu = dico.resolve(terme)
    proches = [resolu] if resolu in valides else []
    proches += get_close_matches(terme, valides, n=3, cutoff=0.4)
    return list(dict.fromkeys(proches))[:3]


def suggestions(
    spec: RapportSpec,
    dico: DataDictionary,
    binding: Binding | None,
    champs_reels: list[str] | None,
) -> list[str]:
    """Pour chaque cle fautive, les cles valides les plus proches du dictionnaire."""
    lignes = []
    mesures, dimensions = _cles_utilisees(spec)
    for m in mesures:
        if dico.get_mesure(m) is None:
            proches = _proches(m, dico.mesure_keys(), dico)
            lignes.append(f"mesure {m!r} -> " + (", ".join(proches) or "aucune cle proche"))
    for d in dimensions:
        if dico.get_dimension(d) is None:
            proches = _proches(d, dico.dimension_keys(), dico)
            lignes.append(f"dimension {d!r} -> " + (", ".join(proches) or "aucun champ proche"))

    if binding is not None and champs_reels and not _binding_propre(binding):
        # dimensions du dictionnaire qui existent vraiment dans le modele cible
        complet = reconcilier(dico, champs_reels, concepts=dico.dimension_keys())
        presentes = sorted(
            c.cle for c in complet.correspondances.values()
            if c.resolue and not c.ambigue and c.nom_reel not in complet.collisions
        )
        lignes.append("dimensions presentes dans le modele cible : " + ", ".join(presentes))
    return lignes


def _binding_propre(binding: Binding) -> bool:
    return binding.ok and not binding.ambigues()


def decrire_changements(avant: RapportSpec, apres: RapportSpec) -> list[str]:
    """Differences lisibles entre deux specs (cles, filtres, visuels)."""
    changements = []

    def ensembles(nom: str, a: Iterable[str], b: Iterable[str]) -> None:
        a, b = list(dict.fromkeys(a)), list(dict.fromkeys(b))
        retires = [x for x in a if x not in b]
        ajoutes = [x for x in b if x not in a]
        if retires or ajoutes:
            parts = [f"-{x}" for x in retires] + [f"+{x}" for x in ajoutes]
            changements.append(f"{nom} : {' '.join(parts)}")

    ensembles("kpis", avant.kpis, apres.kpis)
    ensembles("dimensions", avant.dimensions, apres.dimensions)

    def filtre(f) -> str:
        op = f.operateur.value if hasattr(f.operateur, "value") else f.operateur
        return f"{f.champ} {op} {'/'.join(f.valeurs)}"

    ensembles("filtres", map(filtre, avant.filtres), map(filtre, apres.filtres))

    def visuel(v) -> str:
        vtype = v.type.value if hasattr(v.type, "value") else v.type
        axe = f" par {v.axe}" if v.axe else ""
        legende = f" / {v.legende}" if v.legende else ""
        return f"{vtype}({', '.join(v.mesures)}{axe}{legende})"

    ensembles("visuels", map(visuel, avant.visualisations), map(visuel, apres.visualisations))
    if not changements and avant != apres:
        changements.append("textes seulement (titres, reformulation)")
    return changements


# --------------------------------------------------------------------------- #
# Boucle
# --------------------------------------------------------------------------- #
def extraire_avec_correction(
    description: str,
    *,
    dico: DataDictionary | None = None,
    champs_reels: list[str] | None = None,
    max_tours: int = MAX_TOURS_DEFAUT,
    trace: dict | None = None,
    settings: Settings | None = None,
    session: llm.SessionLLM | None = None,
) -> ResultatCorrection:
    """Extrait une spec et la fait corriger par le LLM tant qu'elle a des problemes.

    Renvoie toujours la derniere spec obtenue (`resultat.ok` dit si elle passe
    tous les controles). Leve ExtractionError si le premier appel echoue : il
    n'y a alors aucune spec. `trace` (optionnel) recoit le fournisseur et le
    modele du dernier appel, le total d'appels et les incidents.
    """
    if not description or not description.strip():
        raise ExtractionError("Description metier vide.")
    settings = settings or load_settings()
    dico = dico or load_dictionary()
    verifier_cle(settings)
    session = session if session is not None else llm.SessionLLM(max_appels=settings.max_appels)
    max_tours = max(1, max_tours)

    tours: list[TourCorrection] = []
    prompt = construire_prompt(description, dico)
    validation: ResultatValidation | None = None
    binding: Binding | None = None
    arret = ARRET_MAX_TOURS
    erreur_llm: str | None = None
    incidents: list[str] = []

    for numero in range(1, max_tours + 1):
        trace_appel: dict = {}
        try:
            spec = extraire_depuis_prompt(
                prompt, settings=settings, session=session, trace_appel=trace_appel
            )
        except ExtractionError as exc:
            incidents.extend(trace_appel.get("incidents", []))
            if not tours:
                raise  # aucune spec a corriger
            budget = isinstance(exc.__cause__, llm.BudgetLLMEpuise)
            arret = ARRET_BUDGET if budget else ARRET_ECHEC_LLM
            erreur_llm = str(exc)
            break
        incidents.extend(trace_appel.get("incidents", []))

        validation, binding, problemes = diagnostiquer(spec, dico, champs_reels)
        tour = TourCorrection(
            numero=numero,
            spec=spec,
            problemes=problemes,
            modele=_modele(trace_appel),
            appels=trace_appel.get("appels", 0),
            incidents=list(trace_appel.get("incidents", [])),
        )
        if tours:
            tour.changements = decrire_changements(tours[-1].spec, spec)
        tours.append(tour)

        if not problemes:
            arret = ARRET_SUCCES
            break
        if len(tours) > 1 and spec == tours[-2].spec:
            arret = ARRET_STAGNATION
            break
        if numero < max_tours:
            prompt = construire_prompt_correction(
                description,
                dico,
                spec_precedente=json.dumps(spec.model_dump(mode="json"), ensure_ascii=False, indent=2),
                problemes=problemes,
                suggestions=suggestions(spec, dico, binding, champs_reels),
            )

    dernier = tours[-1]
    if trace is not None:
        modele = dernier.modele or ""
        fournisseur, _, nom = modele.partition(":")
        trace.update(
            fournisseur=fournisseur, modele=nom, appels=sum(t.appels for t in tours),
            incidents=incidents, tours=len(tours), arret=arret,
        )
    if validation is None or validation.spec is not dernier.spec:
        validation, binding, _ = diagnostiquer(dernier.spec, dico, champs_reels)
    return ResultatCorrection(
        spec=dernier.spec,
        validation=validation,
        binding=binding,
        tours=tours,
        arret=arret,
        max_tours=max_tours,
        appels=session.appels,
        max_appels=session.max_appels,
        erreur_llm=erreur_llm,
    )


def _modele(trace_appel: dict) -> str | None:
    if not trace_appel.get("modele"):
        return None
    return f"{trace_appel.get('fournisseur', '')}:{trace_appel['modele']}"


# --------------------------------------------------------------------------- #
# Trace lisible (<Nom>.trace.md)
# --------------------------------------------------------------------------- #
def rendre_boucle_correction(resultat: ResultatCorrection) -> list[str]:
    """Sections Markdown "Boucle de correction" et "Budget"."""
    L = ["## Boucle de correction"]
    L.append(
        f"- Tours : {len(resultat.tours)} / {resultat.max_tours} au plus  —  "
        f"arret : {_LIBELLES_ARRET.get(resultat.arret, resultat.arret)}"
    )
    for tour in resultat.tours:
        modele = f" ({llm.modele_lisible(tour.modele)})" if tour.modele else ""
        etat = (
            "aucun probleme" if not tour.problemes else f"{len(tour.problemes)} probleme(s)"
        )
        titre = "extraction" if tour.numero == 1 else "correction"
        L.append(f"- Tour {tour.numero}, {titre}{modele} : {etat}")
        for changement in tour.changements:
            L.append(f"    - change : {changement}")
        if tour.numero > 1 and not tour.changements:
            L.append("    - change : rien")
        for probleme in tour.problemes:
            L.append(f"    - probleme : {probleme}")
    if resultat.erreur_llm:
        L.append(f"- Erreur LLM : {resultat.erreur_llm.splitlines()[0]}")
    L.append("")

    L.append("## Budget")
    limite = f" / {resultat.max_appels}" if resultat.max_appels else ""
    L.append(f"- Appels LLM : {resultat.appels}{limite}")
    modeles = Counter(t.modele for t in resultat.tours if t.modele)
    if modeles:
        L.append(
            "- Modeles : "
            + ", ".join(f"{llm.modele_lisible(m)} x{n}" for m, n in modeles.items())
        )
    L.append("")
    return L
