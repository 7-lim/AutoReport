"""CLI de la comprehension IA.

Exemples :
    python -m nlu "Taux de resiliation par type de contrat, avec le revenu mensuel moyen."
    python -m nlu --fixture 1 --champs-modele data/telco_churn_fr.csv
    python -m nlu --fixture 1 --champs-modele "prix_eur,contrat,resiliation"
    python -m nlu --fixture 1 --corriger --champs-modele data/telco_churn_fr.csv
    echo "Vue d'ensemble de la base clients" | python -m nlu -
"""

from __future__ import annotations

import argparse
import json
import sys

from nlu.binding import (
    BindingIncomplet,
    appliquer_binding,
    champs_depuis_source,
    reconcilier_pour_spec,
    trace_reconciliation,
)
from nlu.config import FIXTURES_DIR, load_settings
from nlu.correction import extraire_avec_correction, rendre_boucle_correction
from nlu.dictionary import load_dictionary
from nlu.extractor import ExtractionError, extraire_et_valider, trace_lisible
from nlu.llm import modele_lisible

# La sortie contient des libelles francais : force UTF-8 meme sur console cp1252.
for _flux in (sys.stdout, sys.stderr):
    try:
        _flux.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    except (AttributeError, ValueError):  # pragma: no cover
        pass


def _charger_fixture(numero: int) -> str:
    for chemin in sorted(FIXTURES_DIR.glob("*.json")):
        donnees = json.loads(chemin.read_text(encoding="utf-8"))
        if donnees.get("id") == numero:
            return donnees["description_metier"]
    raise SystemExit(f"Aucune fixture d'id {numero} dans {FIXTURES_DIR}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m nlu",
        description="Extrait KPIs / dimensions / filtres / visuels d'un besoin metier francais.",
    )
    parser.add_argument(
        "description", nargs="?",
        help="Besoin metier en francais. '-' pour lire l'entree standard.",
    )
    parser.add_argument("--fixture", type=int, metavar="N", help="Utiliser la fixture d'id N.")
    parser.add_argument(
        "--champs-modele", metavar="SOURCE",
        help="Champs reels du modele ouvert : fichier .csv (entete), .txt (une ligne "
        "par nom) ou liste separee par des virgules. Active la reconciliation.",
    )
    parser.add_argument("--json-only", action="store_true", help="N'afficher que la spec JSON.")
    parser.add_argument(
        "--corriger", action="store_true",
        help="Boucle d'auto-correction : le LLM corrige sa spec si elle a des erreurs "
        "ou des dimensions absentes du modele (--champs-modele).",
    )
    parser.add_argument("--max-tours", type=int, default=3, metavar="N",
                        help="Tours de la boucle de correction, extraction comprise (defaut : 3).")
    args = parser.parse_args(argv)

    if args.fixture is not None:
        description = _charger_fixture(args.fixture)
    elif args.description == "-":
        description = sys.stdin.read().strip()
    elif args.description:
        description = args.description
    else:
        parser.error("fournir une description, '-' ou --fixture N")

    settings = load_settings()
    dico = load_dictionary()
    champs = champs_depuis_source(args.champs_modele) if args.champs_modele else None

    trace_appel: dict = {}
    correction = None
    try:
        if args.corriger:
            correction = extraire_avec_correction(
                description, dico=dico, champs_reels=champs, max_tours=args.max_tours,
                trace=trace_appel, settings=settings,
            )
            spec, resultat = correction.spec, correction.validation
        else:
            spec, resultat = extraire_et_valider(
                description, settings=settings, dico=dico, trace_appel=trace_appel
            )
    except ExtractionError as exc:
        print(f"ERREUR : {exc}", file=sys.stderr)
        return 2

    binding = None
    spec_reelle = None
    if champs:
        binding = reconcilier_pour_spec(dico, spec, champs)
        try:
            spec_reelle = appliquer_binding(spec, binding)
        except BindingIncomplet:
            spec_reelle = None

    spec_json = json.dumps(spec.model_dump(mode="json"), ensure_ascii=False, indent=2)

    if args.json_only:
        cible = spec_reelle if spec_reelle is not None else spec
        print(json.dumps(cible.model_dump(mode="json"), ensure_ascii=False, indent=2))
    else:
        if trace_appel.get("modele"):
            mode = modele_lisible(f"{trace_appel['fournisseur']}:{trace_appel['modele']}")
            mode += f", {trace_appel.get('appels', 1)} appel(s)"
        else:
            mode = "LLM"
        print(f"# Mode : {mode}")
        for incident in trace_appel.get("incidents", []):
            print(f"#   repli : {incident[:160]}")
        if correction is not None:
            print("#")
            for ligne in rendre_boucle_correction(correction):
                print(f"# {ligne}" if ligne else "#")
        print()
        print(trace_lisible(spec, dico))
        print("\n# Spec JSON (cles canoniques)\n")
        print(spec_json)
        if binding is not None:
            print("\n# " + trace_reconciliation(binding, dico).replace("\n", "\n# "))
            if spec_reelle is not None:
                print("\n# Spec JSON (noms reels du modele)\n")
                print(json.dumps(spec_reelle.model_dump(mode="json"), ensure_ascii=False, indent=2))
        print("\n# Validation\n")
        if resultat.ok and not resultat.avertissements:
            print("  OK - aucun probleme.")
        else:
            for p in resultat.problemes:
                print(f"  {p}")

    if correction is not None:
        if not correction.ok:
            print(f"\n{correction.message_echec()}", file=sys.stderr)
        return 0 if correction.ok else 1
    ok = resultat.ok and (binding is None or binding.ok)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
