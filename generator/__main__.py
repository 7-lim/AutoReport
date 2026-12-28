"""CLI de generation du rapport PBIR.

Exemples :
    python -m generator "Taux de resiliation par type de contrat" --sortie out/ --nom "Churn contrat"
    python -m generator --fixture 3 --sortie out/ --sans-questions
    python -m generator --fixture 2 --sortie out/ --modele Telco --champs-modele data/telco_churn_fr.csv
    python -m generator --fixture 1 --sortie out/ --mode pipeline
    python -m generator --fixture 1 --sortie out/ --corriger --champs-modele data/telco_churn_fr.csv
    python -m generator --modifier out/churn_contrat.Report "transforme le bar chart en line chart"
    python -m generator "Part des contrats mensuels par mode de paiement" --sortie out/ --mesures
    python -m generator --fixture 1 --sortie out/ --mesures --modele-desktop telco
    python -m generator "Taux de resiliation par operateur" --sortie out/ \
        --modele-semantique demo-autoReport2/TelecomChurn.SemanticModel
"""

from __future__ import annotations

import argparse
import json
import sys

from nlu.binding import champs_depuis_source
from nlu.config import FIXTURES_DIR
from nlu.dictionary import load_dictionary

from generator.build import GenerationError, RapportGenere, generer_depuis_besoin
from generator.modification import modifier_rapport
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
    p.add_argument("description", nargs="?",
                   help="Besoin metier en francais (avec --modifier : la modification demandee).")
    p.add_argument("--fixture", type=int, metavar="N", help="Utiliser la fixture d'id N.")
    p.add_argument("--sortie", metavar="DOSSIER", help="Dossier de sortie (sauf --modifier).")
    p.add_argument(
        "--modifier", metavar="RAPPORT",
        help="Mode modification : applique la demande au dossier <Nom>.Report/ existant "
        "(agents ; ancienne version copiee dans <Nom>.Report.bak/).",
    )
    p.add_argument(
        "--forcer", action="store_true",
        help="Avec --modifier : continuer meme si des elements du rapport ne peuvent pas "
        "etre relus (ils seront perdus ; listes dans la trace).",
    )
    p.add_argument("--nom", help="Nom du rapport (defaut : titre extrait).")
    p.add_argument("--modele", default=None,
                   help="Nom du modele semantique cible (defaut : celui de --modele-semantique, "
                   "sinon Telco).")
    p.add_argument(
        "--modele-semantique", metavar="DOSSIER",
        help="Lire le modele Power BI (<Nom>.SemanticModel) comme source de verite, sans "
        "dictionnaire JSON : tables, colonnes, mesures, relations, descriptions, synonymes.",
    )
    p.add_argument(
        "--csv", action="append", default=[], metavar="TABLE=CHEMIN",
        help="Avec --modele-semantique : CSV source d'une table, profile localement pour "
        "les types et les valeurs des colonnes (facultatif, repetable).",
    )
    p.add_argument(
        "--dictionnaire", metavar="FICHIER",
        help="Dictionnaire JSON a utiliser (defaut : data_dictionary/telco_dictionary.json).",
    )
    p.add_argument("--champs-modele", metavar="SOURCE", help="Champs reels du modele (.csv / .txt / liste).")
    p.add_argument(
        "--corriger", action="store_true",
        help="Mode pipeline (implique si --mode est omis) : boucle d'auto-correction, le "
        "LLM corrige sa spec si elle a des erreurs ou des dimensions absentes du modele "
        "(--champs-modele).",
    )
    p.add_argument("--max-tours", type=int, default=3, metavar="N",
                   help="Tours de la boucle de correction, extraction comprise (defaut : 3) ; "
                   "en mode agent : boucles Concepteur -> Critique.")
    p.add_argument(
        "--mode", choices=("pipeline", "agent"), default=None,
        help="agent (defaut) : Analyste, Concepteur + Critique (agents/), 4 a 10 appels LLM ; "
        "pipeline : une seule extraction, un appel (defaut avec --corriger).",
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
    p.add_argument(
        "--mesures", action="store_true",
        help="Mode agent : l'agent des mesures propose le DAX des notions du besoin "
        "absentes du dictionnaire, dans <Nom>.mesures_proposees.md (a relire ; jamais "
        "utilise par le rapport ; budget AUTOREPORT_MAX_APPELS_MESURES a part).",
    )
    p.add_argument(
        "--modele-desktop", metavar="NOM",
        help="Avec --mesures : valide ce DAX sur le modele ouvert dans Power BI Desktop "
        "(nom du fichier, ou 'auto' s'il n'y en a qu'un), par le serveur MCP Power BI "
        "Modeling en lecture seule. Licence a accepter vous-meme "
        "(PBI_MODELING_MCP_ACCEPT_EULA).",
    )
    args = p.parse_args(argv)
    if args.modele_semantique and args.dictionnaire:
        p.error("--modele-semantique remplace --dictionnaire : choisir l'un des deux")
    if args.csv and not args.modele_semantique:
        p.error("--csv accompagne --modele-semantique")
    if args.modele_desktop and not args.mesures:
        p.error("--modele-desktop accompagne --mesures")
    if args.modifier:
        return _modifier(p, args)
    if args.sortie is None:
        p.error("--sortie est obligatoire (sauf avec --modifier)")
    if args.forcer:
        p.error("--forcer accompagne --modifier")
    if args.mode == "agent" and args.corriger:
        p.error("--corriger concerne le mode pipeline : le mode agent a sa propre boucle")
    if args.mode is None:
        args.mode = "pipeline" if args.corriger else "agent"
    if args.mesures and args.mode != "agent":
        p.error("--mesures demande le mode agent (sans --mode pipeline ni --corriger)")

    if args.fixture is not None:
        description = _fixture(args.fixture)
    elif args.description:
        description = args.description
    else:
        p.error("fournir une description ou --fixture N")

    dico, champs, modele_nom = _source(p, args)

    try:
        res = generer_depuis_besoin(
            description,
            sortie=args.sortie,
            nom_rapport=args.nom,
            modele_nom=modele_nom,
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
            mesures=args.mesures,
            valideur_dax=_valideur_dax(args, dico),
        )
    except GenerationError as exc:
        print(f"ERREUR : {exc}", file=sys.stderr)
        return 2

    _afficher(res, "Rapport genere")
    return 0


def _modifier(p: argparse.ArgumentParser, args: argparse.Namespace) -> int:
    """--modifier : relit le rapport, applique la demande par les agents, regenere."""
    incompatibles = [nom for nom, actif in (
        ("--fixture", args.fixture is not None), ("--sortie", args.sortie), ("--nom", args.nom),
        ("--corriger", args.corriger), ("--mode", args.mode is not None),
        ("--mesures", args.mesures),
    ) if actif]
    if incompatibles:
        p.error(f"--modifier : {', '.join(incompatibles)} sans objet (le rapport garde son "
                "dossier et son modele ; la modification passe toujours par les agents)")
    if not args.description:
        p.error("--modifier : donner la modification demandee, ex. "
                "\"transforme le bar chart en line chart\"")
    dico, champs, _ = _source(p, args)
    try:
        res = modifier_rapport(
            args.modifier,
            args.description,
            dico=dico,
            champs_modele=champs,
            forcer=args.forcer,
            max_boucles=args.max_tours,
            valideur_pbir=None if args.sans_schemas_pbir else valideur_pbir_microsoft(),
        )
    except GenerationError as exc:
        print(f"ERREUR : {exc}", file=sys.stderr)
        return 2
    _afficher(res, "Rapport modifie")
    return 0


def _source(p: argparse.ArgumentParser, args: argparse.Namespace):
    """(dictionnaire, champs reels, nom du modele) : depuis le modele semantique
    (--modele-semantique) ou depuis un dictionnaire JSON (--dictionnaire, defaut)."""
    champs = champs_depuis_source(args.champs_modele) if args.champs_modele else None
    if args.modele_semantique:
        from nlu.modele_semantique import charger_modele

        try:
            csv = dict(_table_chemin(x) for x in args.csv)
            modele = charger_modele(args.modele_semantique, csv=csv or None)
        except (FileNotFoundError, ValueError) as exc:
            p.error(f"--modele-semantique : {exc}")
        return modele.dico, champs or modele.champs, args.modele or modele.nom
    dico = load_dictionary(args.dictionnaire) if args.dictionnaire else None
    return dico, champs, args.modele or "Telco"


def _table_chemin(valeur: str) -> tuple[str, str]:
    table, sep, chemin = valeur.partition("=")
    if not sep or not table.strip() or not chemin.strip():
        raise ValueError(f"--csv attend TABLE=CHEMIN, recu : {valeur!r}")
    return table.strip(), chemin.strip()


def _valideur_dax(args: argparse.Namespace, dico):
    """Valideur DAX du modele ouvert dans Power BI Desktop (--modele-desktop)."""
    if not args.modele_desktop:
        return None
    from agents.mesures import table_modele
    from generator.mcp_powerbi import ValideurDaxDesktop
    from nlu.config import load_settings

    return ValideurDaxDesktop(table=table_modele(dico or load_dictionary()),
                              commande=load_settings().mcp_powerbi,
                              instance=args.modele_desktop)


def _afficher(res: RapportGenere, libelle: str) -> None:
    largeur = max(15, len(libelle) + 1)  # "Rapport genere : " comme avant
    print(f"{libelle:<{largeur}}: {res.dossier}")
    print(f"{'Trace':<{largeur}}: {res.trace}")
    print(f"{'Fichiers':<{largeur}}: {len(res.fichiers)}")
    if res.mesures is not None:
        print(f"{'Mesures':<{largeur}}: {res.mesures}")
    if res.binding is not None and not res.binding.ok:
        print("Attention : certains champs n'ont pas ete rapproches du modele (voir la trace).")
    print()
    print(res.trace.read_text(encoding="utf-8"))


if __name__ == "__main__":
    raise SystemExit(main())
