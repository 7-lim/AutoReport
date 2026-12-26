"""CLI de generation du rapport PBIR.

Exemples :
    python -m generator --fixture 1 --sortie out/
    python -m generator "Taux de resiliation par type de contrat" --sortie out/ --nom "Churn contrat"
    python -m generator --fixture 2 --sortie out/ --modele Telco --champs-modele data/telco_churn_fr.csv
    python -m generator --fixture 1 --sortie out/ --corriger --champs-modele data/telco_churn_fr.csv
    python -m generator "Taux de resiliation par type de contrat" --sortie out/ --mode agent
    python -m generator --fixture 3 --sortie out/ --mode agent --sans-questions
"""

from __future__ import annotations

import argparse
import json
import sys

from nlu.binding import champs_depuis_source
from nlu.config import FIXTURES_DIR
from nlu.dictionary import load_dictionary

from generator.build import GenerationError, generer_depuis_besoin
from generator.pbir import valideur_pbir_microsoft

for _flux in (sys.stdout, sys.stderr):
    try:
        _flux.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    except (AttributeError, ValueError):  # pragma: no cover
        pass


def _fixture(numero: int) -> str:
    for chemin in sorted(FIXTURES_DIR.glob("*.json")):
        d = json.loads(chemin.read_text(encoding="utf-8"))
        if d.get("id") == numero:
            return d["description_metier"]
    raise SystemExit(f"Aucune fixture d'id {numero}")


def _demander(args: argparse.Namespace):
    """Questions de l'Analyste dans le terminal, sauf --sans-questions ou hors terminal."""
    if args.mode != "agent" or args.sans_questions or not sys.stdin.isatty():
        return None
    from agents.analyste import demander_terminal

    return demander_terminal


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m generator", description=__doc__)
    p.add_argument("description", nargs="?", help="Besoin metier en francais.")
    p.add_argument("--fixture", type=int, metavar="N", help="Utiliser la fixture d'id N.")
    p.add_argument("--sortie", required=True, metavar="DOSSIER", help="Dossier de sortie.")
    p.add_argument("--nom", help="Nom du rapport (defaut : titre extrait).")
    p.add_argument("--modele", default="Telco", help="Nom du modele semantique cible (defaut : Telco).")
    p.add_argument(
        "--dictionnaire", metavar="FICHIER",
        help="Dictionnaire JSON a utiliser (defaut : data_dictionary/telco_dictionary.json).",
    )
    p.add_argument("--champs-modele", metavar="SOURCE", help="Champs reels du modele (.csv / .txt / liste).")
    p.add_argument(
        "--corriger", action="store_true",
        help="Boucle d'auto-correction : le LLM corrige sa spec si elle a des erreurs "
        "ou des dimensions absentes du modele (--champs-modele).",
    )
    p.add_argument("--max-tours", type=int, default=3, metavar="N",
                   help="Tours de la boucle de correction, extraction comprise (defaut : 3) ; "
                   "en mode agent : boucles Concepteur -> Critique.")
    p.add_argument(
        "--mode", choices=("pipeline", "agent"), default="pipeline",
        help="pipeline : une extraction (defaut) ; agent : Concepteur + Critique (agents/).",
    )
    p.add_argument(
        "--sans-schemas-pbir", action="store_true",
        help="Mode agent : la Critique ne valide pas les schemas PBIR Microsoft "
        "(telecharges puis mis en cache).",
    )
    p.add_argument(
        "--sans-questions", action="store_true",
        help="Mode agent : l'Analyste ne pose pas de question ; chaque ambiguite devient "
        "une hypothese explicite, en tete de la trace (automatique hors terminal).",
    )
    p.add_argument(
        "--sans-revue-llm", action="store_true",
        help="Mode agent : pas de revue LLM du Critique (un appel de moins) ; ses "
        "controles deterministes restent.",
    )
    args = p.parse_args(argv)
    if args.mode == "agent" and args.corriger:
        p.error("--corriger concerne le mode pipeline : le mode agent a sa propre boucle")

    if args.fixture is not None:
        description = _fixture(args.fixture)
    elif args.description:
        description = args.description
    else:
        p.error("fournir une description ou --fixture N")

    champs = champs_depuis_source(args.champs_modele) if args.champs_modele else None
    dico = load_dictionary(args.dictionnaire) if args.dictionnaire else None

    try:
        res = generer_depuis_besoin(
            description,
            sortie=args.sortie,
            nom_rapport=args.nom,
            modele_nom=args.modele,
            champs_modele=champs,
            dico=dico,
            corriger=args.corriger,
            max_tours=args.max_tours,
            mode=args.mode,
            valideur_pbir=(
                None if args.mode != "agent" or args.sans_schemas_pbir
                else valideur_pbir_microsoft()
            ),
            demander=_demander(args),
            revue_llm=not args.sans_revue_llm,
        )
    except GenerationError as exc:
        print(f"ERREUR : {exc}", file=sys.stderr)
        return 2

    print(f"Rapport genere : {res.dossier}")
    print(f"Trace          : {res.trace}")
    print(f"Fichiers       : {len(res.fichiers)}")
    if res.binding is not None and not res.binding.ok:
        print("Attention : certains champs n'ont pas ete rapproches du modele (voir la trace).")
    print()
    print(res.trace.read_text(encoding="utf-8"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
