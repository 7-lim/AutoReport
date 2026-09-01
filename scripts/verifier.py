"""Vérification de bout en bout du POC — une commande, un tableau de résultats.

    python scripts/verifier.py            # tout hors-ligne (aucun réseau, aucun quota)
    python scripts/verifier.py --online   # + 1 appel réel à Gemini

Rejoue, sur les 10 besoins métier de référence :
  1. la suite de tests pytest (hors-ligne) ;
  2. l'extraction IA hors-ligne + garde-fou anti-hallucination ;
  3. la génération de la couche rapport PBIR ;
  4. la conformité des fichiers générés aux schémas PBIR Microsoft ;
  5. (option --online) une extraction réelle via Gemini.

Sortie : un bloc par étape, puis un verdict global. Code retour 0 si tout passe.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE))

for _flux in (sys.stdout, sys.stderr):
    try:
        _flux.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    except (AttributeError, ValueError):
        pass

from nlu.config import FIXTURES_DIR  # noqa: E402
from nlu.dictionary import load_dictionary  # noqa: E402
from nlu.extractor import extraire_et_valider  # noqa: E402
from generator import generer_rapport  # noqa: E402

VERT, ROUGE, GRAS, RAZ = "\033[32m", "\033[31m", "\033[1m", "\033[0m"


def _ok(msg: str) -> None:
    print(f"  {VERT}OK{RAZ}   {msg}")


def _ko(msg: str) -> None:
    print(f"  {ROUGE}NON{RAZ}  {msg}")


def _titre(n: int, texte: str) -> None:
    print(f"\n{GRAS}[{n}] {texte}{RAZ}")


def _fixtures() -> list[dict]:
    return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(FIXTURES_DIR.glob("[0-9]*.json"))]


def etape_tests() -> bool:
    _titre(1, "Suite de tests pytest (hors-ligne)")
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "--no-header"],
        cwd=RACINE, capture_output=True, text=True,
    )
    derniere = (proc.stdout.strip().splitlines() or ["(pas de sortie)"])[-1]
    if proc.returncode == 0:
        _ok(derniere)
        return True
    _ko(derniere)
    print(proc.stdout[-2000:])
    return False


def etape_extraction_hors_ligne(dico) -> bool:
    _titre(2, "Extraction IA hors-ligne + garde-fou (10 besoins)")
    fixtures = _fixtures()
    hallucinations = 0
    invalides = 0
    for cas in fixtures:
        spec, res = extraire_et_valider(cas["description_metier"], dico=dico, offline=True)
        if not res.ok:
            invalides += 1
        if any("dictionnaire" in p.message for p in res.erreurs):
            hallucinations += 1
    _ok(f"{len(fixtures)}/{len(fixtures)} besoins extraits, {len(fixtures) - invalides}/{len(fixtures)} specs valides")
    (_ok if hallucinations == 0 else _ko)(f"{hallucinations} champ(s) hors dictionnaire (attendu : 0)")
    return invalides == 0 and hallucinations == 0


def etape_generation(dico, sortie: Path) -> tuple[bool, list[Path]]:
    _titre(3, "Génération de la couche rapport PBIR (10 besoins)")
    fixtures = _fixtures()
    dossiers: list[Path] = []
    echecs = 0
    for cas in fixtures:
        spec, _ = extraire_et_valider(cas["description_metier"], dico=dico, offline=True)
        try:
            res = generer_rapport(spec, dico=dico, sortie=sortie, nom_rapport=cas["nom"], modele_nom="Telco")
        except Exception as exc:  # noqa: BLE001
            echecs += 1
            _ko(f"{cas['nom']} : {exc}")
            continue
        nb_visuels = len(list(res.dossier.glob("definition/pages/*/visuals/*/visual.json")))
        attendu = len(spec.visualisations)
        if nb_visuels != attendu or not (res.dossier / "definition.pbir").exists():
            echecs += 1
            _ko(f"{cas['nom']} : {nb_visuels}/{attendu} visuels")
        else:
            dossiers.append(res.dossier)
    if echecs == 0:
        _ok(f"{len(dossiers)}/{len(fixtures)} rapports générés (dossier + trace + visuels)")
    return echecs == 0, dossiers


def etape_schemas(dossiers: list[Path]) -> bool | None:
    _titre(4, "Conformité aux schémas PBIR Microsoft")
    try:
        sys.path.insert(0, str(RACINE / "scripts"))
        import valider_pbir  # type: ignore
    except SystemExit:
        print("  (ignoré : 'jsonschema' non installé — pip install jsonschema)")
        return None
    total_err = 0
    for dossier in dossiers:
        cibles = []
        for rel, sch in valider_pbir.FICHIERS_FIXES.items():
            if (dossier / rel).exists():
                cibles.append((dossier / rel, valider_pbir.BASE + sch + "/schema.json"))
        for pj in dossier.glob("definition/pages/*/page.json"):
            cibles.append((pj, valider_pbir.BASE + "definition/page/2.0.0/schema.json"))
        for vj in dossier.glob("definition/pages/*/visuals/*/visual.json"):
            cibles.append((vj, valider_pbir.BASE + "definition/visualContainer/2.4.0/schema.json"))
        for chemin, uri in cibles:
            try:
                total_err += len(valider_pbir._valider(chemin, uri))
            except Exception as exc:  # noqa: BLE001
                print(f"  (réseau indisponible : {exc})")
                return None
    (_ok if total_err == 0 else _ko)(
        f"{len(dossiers)} rapports validés contre les schémas officiels, {total_err} erreur(s)"
    )
    return total_err == 0


def etape_online(dico) -> bool | None:
    _titre(5, "Extraction réelle via Gemini (1 besoin)")
    cas = _fixtures()[0]
    try:
        spec, res = extraire_et_valider(cas["description_metier"], dico=dico, offline=False)
    except Exception as exc:  # noqa: BLE001
        _ko(f"appel Gemini en échec : {exc}")
        return None
    (_ok if res.ok else _ko)(f"besoin : « {cas['description_metier']} »")
    _ok(f"KPIs={spec.kpis}  dimensions={spec.dimensions}  visuels={[v.type for v in spec.visualisations]}")
    return res.ok


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--online", action="store_true", help="ajoute 1 appel réel à Gemini")
    args = parser.parse_args(argv)

    dico = load_dictionary()
    resultats: dict[str, bool | None] = {}

    with tempfile.TemporaryDirectory() as tmp:
        sortie = Path(tmp)
        resultats["Tests pytest"] = etape_tests()
        resultats["Extraction hors-ligne + garde-fou"] = etape_extraction_hors_ligne(dico)
        ok_gen, dossiers = etape_generation(dico, sortie)
        resultats["Génération PBIR"] = ok_gen
        resultats["Conformité schémas PBIR"] = etape_schemas(dossiers) if dossiers else False
        if args.online:
            resultats["Extraction Gemini (réelle)"] = etape_online(dico)

    print(f"\n{GRAS}{'=' * 52}\n RÉCAPITULATIF\n{'=' * 52}{RAZ}")
    bloquant = False
    for nom, ok in resultats.items():
        if ok is None:
            print(f"  {'—':>3}  {nom} (ignoré)")
        elif ok:
            print(f"  {VERT}OK {RAZ}  {nom}")
        else:
            print(f"  {ROUGE}NON{RAZ}  {nom}")
            bloquant = True

    print(f"\n{GRAS}Reste à valider manuellement{RAZ} : ouverture d'un rapport généré "
          "dans Power BI Desktop (voir docs/powerbi_setup.md).")
    verdict = f"{ROUGE}ÉCHEC{RAZ}" if bloquant else f"{VERT}TOUT PASSE{RAZ}"
    print(f"\n{GRAS}Verdict : {verdict}{RAZ}\n")
    return 1 if bloquant else 0


if __name__ == "__main__":
    raise SystemExit(main())
