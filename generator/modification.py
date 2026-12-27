"""Mode modification : relire un rapport genere, appliquer une demande, regenerer.

    python -m generator --modifier out/<Nom>.Report "transforme le bar chart en line chart"

1. `lire_rapport` : le dossier .Report redevient une RapportSpec ; ce qui ne peut
   pas etre relu (et serait perdu) arrete tout, sauf `forcer`.
2. Les agents appliquent la demande a cette spec (Concepteur + Critique, sans
   Analyste ni revue LLM par defaut ; voir `agents.orchestrer(spec_depart=...)`).
3. L'ancienne version est copiee dans `<Nom>.Report.bak/` (et la trace dans
   `<Nom>.trace.bak.md`), puis le rapport est regenere dans le meme dossier ;
   la trace commence par la section "Modifications".
"""

from __future__ import annotations

import difflib
import shutil
from pathlib import Path

from nlu.dictionary import DataDictionary, load_dictionary
from nlu.extractor import ExtractionError
from nlu.schema import Filtre, RapportSpec, Visualisation

from generator.build import RapportGenere, generer_rapport
from generator.errors import GenerationError
from generator.lecture import lire_rapport
from generator.pbir import Valideur

__all__ = ["decrire_modifications", "modifier_rapport"]

SUFFIXE_SAUVEGARDE = ".bak"


def _val(x: object) -> str:
    return str(getattr(x, "value", x))


def _visuel(v: Visualisation) -> str:
    axe = f" par {v.axe}" if v.axe else ""
    legende = f" / {v.legende}" if v.legende else ""
    return f"{_val(v.type)}({', '.join(v.mesures)}{axe}{legende}) {v.titre!r}"


def _filtre(f: Filtre) -> str:
    return f"{f.champ} {_val(f.operateur)} {'/'.join(f.valeurs)}"


def _differences(avant: Visualisation, apres: Visualisation) -> str:
    parties = []
    if _val(avant.type) != _val(apres.type):
        parties.append(f"type {_val(avant.type)} -> {_val(apres.type)}")
    if avant.titre != apres.titre:
        parties.append(f"titre {avant.titre!r} -> {apres.titre!r}")
    if avant.mesures != apres.mesures:
        parties.append(f"mesures {', '.join(avant.mesures) or '-'} -> {', '.join(apres.mesures) or '-'}")
    for nom in ("axe", "legende"):
        a, b = getattr(avant, nom), getattr(apres, nom)
        if a != b:
            parties.append(f"{nom} {a or '-'} -> {b or '-'}")
    return " ; ".join(parties)


def decrire_modifications(avant: RapportSpec, apres: RapportSpec) -> list[str]:
    """Differences lisibles entre le rapport de depart et le rapport modifie :
    titre, visuels (numeros du rapport modifie) et filtres."""
    lignes: list[str] = []
    if avant.titre_rapport != apres.titre_rapport:
        lignes.append(f"titre du rapport : {avant.titre_rapport!r} -> {apres.titre_rapport!r}")

    a, b = list(avant.visualisations), list(apres.visualisations)
    blocs = difflib.SequenceMatcher(a=[v.model_dump_json() for v in a],
                                    b=[v.model_dump_json() for v in b], autojunk=False)
    for op, i1, i2, j1, j2 in blocs.get_opcodes():
        if op == "equal":
            continue
        communs = min(i2 - i1, j2 - j1)
        for k in range(communs):  # remplacement sur place : visuel modifie
            lignes.append(f"visuel {j1 + k + 1} modifie : {_differences(a[i1 + k], b[j1 + k])}")
        for k in range(i1 + communs, i2):
            lignes.append(f"visuel retire : {_visuel(a[k])}")
        for k in range(j1 + communs, j2):
            lignes.append(f"visuel {k + 1} ajoute : {_visuel(b[k])}")

    fa, fb = [_filtre(f) for f in avant.filtres], [_filtre(f) for f in apres.filtres]
    lignes += [f"filtre retire : {f}" for f in fa if f not in fb]
    lignes += [f"filtre ajoute : {f}" for f in fb if f not in fa]
    return lignes


def _sauvegarder(dossier: Path) -> tuple[Path, Path | None]:
    """Copie le dossier et sa trace a cote (ecrase la sauvegarde precedente)."""
    copie = dossier.with_name(dossier.name + SUFFIXE_SAUVEGARDE)
    if copie.exists():
        if not (copie / "definition").is_dir():
            raise GenerationError(
                f"{copie} existe et n'est pas une sauvegarde de rapport ; deplace-le d'abord."
            )
        shutil.rmtree(copie)
    shutil.copytree(dossier, copie)
    trace = dossier.parent / f"{dossier.stem}.trace.md"
    trace_copie = None
    if trace.exists():
        trace_copie = trace.with_name(f"{dossier.stem}.trace{SUFFIXE_SAUVEGARDE}.md")
        shutil.copyfile(trace, trace_copie)
    return copie, trace_copie


def modifier_rapport(
    dossier: str | Path,
    demande: str,
    *,
    dico: DataDictionary | None = None,
    champs_modele: list[str] | None = None,
    forcer: bool = False,
    max_boucles: int = 3,
    valideur_pbir: Valideur | None = None,
    analyser: bool = False,
    revue_llm: bool = False,
) -> RapportGenere:
    """Applique `demande` au rapport `dossier` (<Nom>.Report/) et le regenere sur place.

    `forcer` : continuer meme si la relecture a ignore des elements (ils seront
    perdus ; listes dans la trace). `analyser` / `revue_llm` : Analyste et revue
    LLM du Critique, coupes par defaut (un appel chacun).
    """
    from agents import orchestrer, rendre_entete_agent, rendre_trace_agent

    dossier = Path(dossier)
    if not demande or not demande.strip():
        raise GenerationError("Demande de modification vide.")
    dico = dico or load_dictionary()
    lu = lire_rapport(dossier, dico, champs_modele=champs_modele)
    if lu.ignores and not forcer:
        details = "\n".join(f"- {i}" for i in lu.ignores)
        raise GenerationError(
            "Relecture incomplete : ces elements seraient perdus a la regeneration.\n"
            f"{details}\nRelance avec --forcer pour continuer sans eux."
        )

    try:
        resultat = orchestrer(
            demande, dico=dico, champs_reels=champs_modele, max_boucles=max_boucles,
            valideur_pbir=valideur_pbir, analyser=analyser, revue=revue_llm,
            spec_depart=lu.spec,
        )
    except ExtractionError as exc:  # AgentError comprise
        raise GenerationError(str(exc)) from exc
    if not resultat.critique.validation.ok:
        raise GenerationError(f"Spec modifiee invalide. {resultat.message_echec()}")

    copie, trace_copie = _sauvegarder(dossier)
    modifications = decrire_modifications(lu.spec, resultat.spec)
    entete = ["## Modifications", f"- Demande : {demande.strip()}",
              f"- Version precedente : `{copie.name}/`"
              + (f" (trace : `{trace_copie.name}`)" if trace_copie else "")]
    entete += [f"- {m}" for m in modifications] or ["- aucune modification (rapport inchange)"]
    entete += [f"- PERDU a la relecture (--forcer) : {i}" for i in lu.ignores]
    entete.append("")
    return generer_rapport(
        resultat.spec,
        dico=dico,
        sortie=dossier.parent,
        nom_rapport=resultat.spec.titre_rapport,
        nom_dossier=dossier.name,
        modele_nom=lu.modele_nom,
        champs_modele=champs_modele,
        sections_trace=rendre_trace_agent(resultat),
        sections_entete=entete + rendre_entete_agent(resultat),
    )
