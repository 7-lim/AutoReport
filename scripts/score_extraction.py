"""Score de pertinence de l'extraction IA sur les 10 besoins de reference.

Compare la spec produite par Gemini a la spec attendue de chaque fixture
(indice de Jaccard sur les KPIs, les dimensions et les types de visuel), et
verifie qu'aucune spec ne reference un champ hors dictionnaire.

    python scripts/score_extraction.py              # appel reel a Gemini
    python scripts/score_extraction.py --offline    # rejeu des fixtures (score parfait)

Attention au quota : le palier gratuit Google AI Studio est limite a
20 requetes/jour et par modele. Un passage complet consomme 10 requetes.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

logging.disable(logging.WARNING)

from nlu.config import FIXTURES_DIR, load_settings  # noqa: E402
from nlu.dictionary import load_dictionary  # noqa: E402
from nlu.extractor import ExtractionError, extraire_et_valider  # noqa: E402
from nlu.schema import RapportSpec  # noqa: E402


def jaccard(a: set[str], b: set[str]) -> float:
    if not a and not b:
        return 1.0
    return len(a & b) / len(a | b)


def _types(spec: RapportSpec) -> set[str]:
    return {v.type if isinstance(v.type, str) else v.type.value for v in spec.visualisations}


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--offline", action="store_true", help="Rejouer les fixtures (sans reseau).")
    args = p.parse_args(argv)

    dico = load_dictionary()
    settings = load_settings()
    if args.offline:
        print("Mode hors-ligne (rejeu des fixtures)\n")
    else:
        print(f"Modeles : {' -> '.join(settings.modeles)}\n")

    cas = [json.loads(p.read_text("utf-8")) for p in sorted(FIXTURES_DIR.glob("[0-9]*.json"))]
    sk: list[float] = []
    sd: list[float] = []
    sv: list[float] = []
    problemes: list[str] = []

    for c in cas:
        attendu = RapportSpec.model_validate(c["spec_attendu"])
        trace: dict = {}
        t0 = time.time()
        try:
            obtenu, res = extraire_et_valider(
                c["description_metier"], dico=dico, offline=args.offline or None,
                trace_appel=trace,
            )
        except ExtractionError as exc:
            print(f"{c['id']:2d} {c['nom']:<36} ECHEC : {str(exc).splitlines()[0]}")
            problemes.append(c["nom"])
            sk.append(0.0), sd.append(0.0), sv.append(0.0)
            continue
        dt = time.time() - t0

        jk = jaccard(set(attendu.kpis), set(obtenu.kpis))
        jd = jaccard(set(attendu.dimensions), set(obtenu.dimensions))
        jv = jaccard(_types(attendu), _types(obtenu))
        sk.append(jk), sd.append(jd), sv.append(jv)
        if not res.ok:
            problemes.append(c["nom"])

        print(f"{c['id']:2d} {c['nom']:<36} {'OK ' if res.ok else 'INV'} {dt:5.1f}s "
              f" kpi={jk:.2f} dim={jd:.2f} vis={jv:.2f}  [{trace.get('modele') or 'hors-ligne'}]")
        if jk < 1.0:
            print(f"     kpis   attendu={sorted(attendu.kpis)}  obtenu={sorted(obtenu.kpis)}")
        if jd < 1.0:
            print(f"     dims   attendu={sorted(attendu.dimensions)}  obtenu={sorted(obtenu.dimensions)}")
        if jv < 1.0:
            print(f"     visuel attendu={sorted(_types(attendu))}  obtenu={sorted(_types(obtenu))}")

    n = len(sk) or 1
    print(f"\nJaccard moyen : KPIs={sum(sk)/n:.2f}  dimensions={sum(sd)/n:.2f}  "
          f"types de visuel={sum(sv)/n:.2f}")
    print(f"Specs problematiques : {len(problemes)} / {len(cas)} {problemes or ''}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
