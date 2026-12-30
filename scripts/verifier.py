"""Verification complete d'AutoReport : une commande, du controle le moins cher au plus cher.

    python scripts/verifier.py                    # etapes 1 a 4 : aucun appel LLM
    python scripts/verifier.py --live 2           # + 2 besoins de bout en bout, vrais appels
    python scripts/verifier.py --desktop teleco   # + DAX des mesures valide sur Power BI Desktop
    python scripts/verifier.py --sans-reseau      # sans l'etape des schemas PBIR en ligne

Etapes :
  1. la suite pytest par defaut (LLM simule, aucun reseau) ;
  2. les schemas PBIR Microsoft sur les fixtures (pytest -m pbir_schema) ;
  3. le rejeu de toutes les evaluations (enregistrements, aucun appel) : pipeline,
     correction, agent, agent sur TelecomChurn (dictionnaire JSON puis modele lu
     directement), modification, mesures ;
  4. (dans 3) chaque rejeu compare a son score de reference : une baisse est un echec ;
  5. --live N : N besoins Telco en mode agent avec de vrais appels (spec, binding,
     schemas PBIR ; la pertinence est indicative), environ 5 appels par besoin ;
  6. --desktop NOM : les mesures proposees (rejouees) validees sur le modele ouvert
     dans Power BI Desktop, operation Validate seulement (licence du serveur MCP
     acceptee par l'utilisateur lui-meme).
Les etapes 5 et 6 ne tournent que si les etapes 1 a 4 passent (sauf --forcer).

Sortie : un bloc par etape, puis out/verification_<date>.md. Code retour 0 si tout passe.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Callable

RACINE = Path(__file__).resolve().parent.parent
for _chemin in (RACINE, RACINE / "scripts"):
    if str(_chemin) not in sys.path:
        sys.path.insert(0, str(_chemin))

import evaluer_agent as ea  # noqa: E402

VERT, ROUGE, JAUNE, GRAS, RAZ = "\033[32m", "\033[31m", "\033[33m", "\033[1m", "\033[0m"


# --------------------------------------------------------------------------- #
# Resultats
# --------------------------------------------------------------------------- #
@dataclass
class Etape:
    nom: str
    #: None : etape ignoree (raison dans `detail`)
    ok: bool | None
    detail: str
    duree_s: float = 0.0
    appels_reels: int = 0
    lignes: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Reference:
    """Score de reference d'un rejeu (derniers enregistrements, 2026-12-28)."""

    mode: str
    jeu: str = ea.JEU_DEFAUT
    #: specs valides (= nombre de besoins), binding et schemas PBIR tous bons
    valides: int | None = None
    #: pertinence moyenne (KPIs, dimensions, visuels), arrondie a 2 decimales
    pertinence: tuple[float, float, float] | None = None
    #: mode modification : demandes appliquees, reste inchange
    modifications: int | None = None
    #: mode mesures : cas au resultat attendu
    mesures: int | None = None

    @property
    def nom(self) -> str:
        return self.mode if self.jeu == ea.JEU_DEFAUT else f"{self.mode} ({self.jeu})"


REFERENCES: tuple[Reference, ...] = (
    Reference("pipeline", valides=10, pertinence=(0.78, 0.90, 0.60)),
    Reference("correction", valides=10, pertinence=(0.78, 0.90, 0.60)),
    Reference("agent", valides=10, pertinence=(0.93, 1.00, 1.00)),
    Reference("agent", jeu="telecomchurn", valides=8, pertinence=(1.00, 1.00, 1.00)),
    Reference("agent", jeu="telecomchurn-modele", valides=8, pertinence=(0.92, 1.00, 1.00)),
    Reference("agent", jeu="telco-en", valides=5, pertinence=(0.87, 1.00, 1.00)),
    Reference("modification", modifications=6),
    Reference("mesures", mesures=7),
)


def _txt(p: tuple[float, float, float]) -> str:
    return " / ".join(f"{x:.2f}".replace(".", ",") for x in p)


def pertinence_moyenne(lignes: list[ea.LigneEvaluation]) -> tuple[float, float, float] | None:
    """Comme le tableau du harnais : un besoin evalue sans pertinence compte 0."""
    scores = [l.pertinence or (0.0, 0.0, 0.0) for l in ea.evaluees(lignes)]
    if not scores:
        return None
    return tuple(round(sum(s[i] for s in scores) / len(scores), 2) for i in range(3))  # type: ignore[return-value]


def juger(ref: Reference, lignes: list[ea.LigneEvaluation]) -> tuple[bool, str]:
    """Compare un rejeu a sa reference : (ok, detail lisible)."""
    problemes: list[str] = []
    faites = ea.evaluees(lignes)
    if len(faites) != len(lignes):
        manquants = [l.nom for l in lignes if l not in faites]
        problemes.append(f"non rejoues : {', '.join(manquants)}")
    if any(l.appels_reels for l in lignes):
        problemes.append("appels reels pendant un rejeu")
    morceaux: list[str] = []
    if ref.valides is not None:
        valides = sum(1 for l in faites if l.spec_valide)
        morceaux.append(f"{valides}/{len(lignes)} valides")
        if valides < ref.valides:
            problemes.append(f"specs valides {valides} < {ref.valides}")
        if any(l.binding_ok is False for l in lignes):
            problemes.append("binding en echec")
        if any(l.pbir_ok is False for l in lignes):
            problemes.append("schemas PBIR en echec")
        if any(l.pbir_ok is None and l.rapport_genere for l in lignes):
            morceaux.append("schemas PBIR non verifies")
    if ref.pertinence is not None:
        moy = pertinence_moyenne(lignes)
        morceaux.append(f"pertinence {_txt(moy) if moy else '—'} (ref. {_txt(ref.pertinence)})")
        if moy is None or any(m < r - 1e-9 for m, r in zip(moy, ref.pertinence)):
            problemes.append("pertinence en baisse")
    if ref.modifications is not None:
        n = sum(1 for l in faites if l.modification_ok and l.reste_ok)
        morceaux.append(f"{n}/{len(lignes)} modifications appliquees, reste inchange")
        if n < ref.modifications:
            problemes.append(f"modifications {n} < {ref.modifications}")
    if ref.mesures is not None:
        n = sum(1 for l in faites if l.mesures_attendu_ok)
        morceaux.append(f"{n}/{len(lignes)} cas attendus (ref. {ref.mesures})")
        if n < ref.mesures:
            problemes.append(f"mesures {n} < {ref.mesures}")
    morceaux.append(f"{sum(l.appels_llm for l in lignes)} reponses rejouees")
    detail = ", ".join(morceaux)
    if problemes:
        detail += " — " + " ; ".join(problemes)
    return not problemes, detail


def _ligne_md(l: ea.LigneEvaluation) -> str:
    etat = l.statut if l.statut != ea.STATUT_OK else ("valide" if l.spec_valide else "")
    if l.pertinence:
        etat += f", pertinence {_txt(l.pertinence)}"
    if l.modification_ok is not None:
        etat = f"appliquee {'oui' if l.modification_ok else 'non'}, reste {'oui' if l.reste_ok else 'non'}"
    if l.mesures_attendu_ok is not None:
        etat = f"attendu {'oui' if l.mesures_attendu_ok else 'non'}"
    return f"  - {l.id:02d} {l.nom} : {etat.strip(', ')}"


# --------------------------------------------------------------------------- #
# Etapes
# --------------------------------------------------------------------------- #
def _pytest(args: list[str], env: dict[str, str] | None = None) -> tuple[bool, str, str]:
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "--no-header", "-p", "no:cacheprovider", *args],
        cwd=RACINE, capture_output=True, text=True, encoding="utf-8", errors="replace",
        env={**os.environ, **(env or {})},
    )
    derniere = (proc.stdout.strip().splitlines() or ["(pas de sortie)"])[-1].strip("= ")
    return proc.returncode == 0, derniere, proc.stdout[-3000:]


def etape_tests() -> Etape:
    ok, derniere, sortie = _pytest([])
    e = Etape("Tests pytest (LLM simule)", ok, derniere)
    if not ok:
        e.lignes = ["```", *sortie.splitlines()[-40:], "```"]
    return e


def etape_schemas(sans_reseau: bool) -> Etape:
    nom = "Schemas PBIR Microsoft (fixtures)"
    if sans_reseau:
        return Etape(nom, None, "ignoree (--sans-reseau)")
    ok, derniere, sortie = _pytest(["-m", "pbir_schema"], {"PBIR_SCHEMA_VALIDATION": "1"})
    e = Etape(nom, ok, derniere if ok else f"{derniere} (reseau indisponible ?)")
    if not ok:
        e.lignes = ["```", *sortie.splitlines()[-30:], "```"]
    return e


def executer_rejeu(ref: Reference, dossier_rapports: Path) -> list[ea.LigneEvaluation]:
    """Rejoue un mode du harnais comme `evaluer_agent.py --mode ... [--jeu ...]`."""
    jeu = ea.JEUX[ref.jeu]
    fixtures = ea.charger_fixtures(ref.mode, None, ref.jeu)
    dico = ea.dico_du_jeu(jeu)
    dossier = ea.DOSSIER_ENREGISTREMENTS
    if jeu.sous_dossier and ref.mode not in (ea.MODE_MODIFICATION, ea.MODE_MESURES):
        dossier = dossier / jeu.sous_dossier
    return ea.evaluer(
        fixtures, mode=ref.mode, enregistrer=False, dico=dico,
        champs=ea.champs_du_jeu(jeu),
        dossier_enregistrements=dossier, dossier_rapports=dossier_rapports,
        valideur_pbir=ea.valideur_pbir_microsoft(), afficher=lambda _: None,
    )


def etape_rejeux(dossier_rapports: Path,
                 rejouer: Callable[[Reference, Path], list[ea.LigneEvaluation]] = executer_rejeu,
                 afficher: Callable[[str], None] = print) -> Etape:
    debut = time.perf_counter()
    e = Etape("Rejeu des evaluations vs references", True, "")
    reussis = 0
    for ref in REFERENCES:
        try:
            lignes = rejouer(ref, dossier_rapports / ref.nom.replace(" ", "_").strip("()"))
            ok, detail = juger(ref, lignes)
        except Exception as exc:  # noqa: BLE001 - un mode casse ne doit pas masquer les autres
            lignes, ok, detail = [], False, f"erreur : {exc}"
        reussis += ok
        e.ok = e.ok and ok
        afficher(f"  {_marque(ok)}  {ref.nom} : {detail}")
        e.lignes.append(f"- **{ref.nom}** : {'OK' if ok else 'ÉCHEC'} — {detail}")
        e.lignes += [_ligne_md(l) for l in lignes]
    e.detail = f"{reussis}/{len(REFERENCES)} modes au niveau de leur reference"
    e.duree_s = time.perf_counter() - debut
    return e


def etape_live(n: int, dossier_rapports: Path) -> Etape:
    """N besoins Telco en mode agent, vrais appels. Enregistrements dans un dossier
    temporaire vide : rien n'est ecrit dans tests/enregistrements/."""
    nom = f"Bout en bout reel (mode agent, {n} besoin(s))"
    settings = ea.load_settings()
    if not settings.peut_appeler_llm:
        return Etape(nom, None, "ignoree : aucune cle API (voir .env.example)")
    fixtures = ea.charger_fixtures("agent", list(range(1, n + 1)))
    jeu = ea.JEUX[ea.JEU_DEFAUT]
    debut = time.perf_counter()
    with tempfile.TemporaryDirectory() as vide:
        lignes = ea.evaluer(
            fixtures, mode="agent", enregistrer=True, dico=ea.load_dictionary(),
            champs=ea.champs_depuis_source(str(jeu.champs)) or None,
            dossier_enregistrements=Path(vide), dossier_rapports=dossier_rapports,
            valideur_pbir=ea.valideur_pbir_microsoft(),
            plafond_appels_reels=n * settings.max_appels, settings=settings,
            afficher=lambda s: print(f"  {s}"),
        )
    faites = ea.evaluees(lignes)
    valides = sum(1 for l in faites if l.spec_valide)
    ok = (len(faites) == len(lignes) and valides == len(lignes)
          and all(l.binding_ok is not False and l.pbir_ok is not False for l in lignes))
    reels = sum(l.appels_reels for l in lignes)
    modeles = sorted({m for l in lignes for m in l.modeles})
    moy = pertinence_moyenne(lignes)
    e = Etape(nom, ok,
              f"{valides}/{len(lignes)} valides, binding et schemas "
              f"{'bons' if ok else 'a voir'}, pertinence {_txt(moy) if moy else '—'} "
              f"(indicative), modeles : {', '.join(modeles) or '—'}",
              duree_s=time.perf_counter() - debut, appels_reels=reels)
    e.lignes = [_ligne_md(l) for l in lignes]
    e.lignes += [f"  - {l.nom} : {i}" for l in lignes for i in l.incidents]
    return e


def _jeu_desktop(instance: str) -> str:
    return "telecomchurn" if "churn" in instance.lower() else ea.JEU_DEFAUT


def propositions_rejouees(jeu: str) -> list[tuple[str, object]]:
    """Mesures retenues des cas du mode mesures qui visent le modele du jeu, rejouees
    depuis les enregistrements (aucun appel)."""
    multi = jeu != ea.JEU_DEFAUT
    dico_defaut = ea.load_dictionary()
    reglages = ea.reglages_rejeu()
    dossier = ea.DOSSIER_ENREGISTREMENTS / ea.SOUS_DOSSIER_MESURES
    sortie: list[tuple[str, object]] = []
    for chemin, fixture in ea.charger_fixtures(ea.MODE_MESURES):
        if bool(fixture.get("dictionnaire")) != multi:
            continue
        fiche = ea.charger_fiche(dossier, chemin, fixture)
        enregistreur = ea.Enregistreur(fiche, enregistrer=False)
        _, resultat = ea.executer_mode(fixture, mode=ea.MODE_MESURES, dico=dico_defaut,
                                       settings=reglages, enregistreur=enregistreur)
        if resultat is not None and resultat.mesures is not None:
            sortie += [(fixture["nom"], m.proposition) for m in resultat.mesures.retenues]
    return sortie


def etape_desktop(instance: str, jeu: str | None = None) -> Etape:
    from agents.mesures import ValidationIndisponible
    from generator.mcp_powerbi import ValideurDaxDesktop

    jeu = jeu or _jeu_desktop(instance)
    nom = f"Mesures validees sur Power BI Desktop ({instance}, jeu {jeu})"
    debut = time.perf_counter()
    propositions = propositions_rejouees(jeu)
    if not propositions:
        return Etape(nom, None, "aucune mesure retenue a valider")
    valideur = ValideurDaxDesktop(table="clients" if jeu != ea.JEU_DEFAUT else "Clients",
                                  commande=ea.load_settings().mcp_powerbi, instance=instance)
    try:
        retours = valideur([p for _, p in propositions])  # type: ignore[misc]
    except ValidationIndisponible as exc:
        return Etape(nom, False, f"validation indisponible : {exc}")
    e = Etape(nom, True, "", duree_s=time.perf_counter() - debut)
    for cas, p in propositions:
        erreur = retours.get(p.cle)  # type: ignore[attr-defined]
        e.ok = e.ok and erreur is None
        e.lignes.append(f"- {cas} : `{p.nom}` : "  # type: ignore[attr-defined]
                        f"{'valide' if erreur is None else 'refusee : ' + erreur}")
    valides = sum(1 for _, p in propositions if retours.get(p.cle) is None)  # type: ignore[attr-defined]
    e.detail = f"{valides}/{len(propositions)} mesures valides ({valideur.description})"
    return e


# --------------------------------------------------------------------------- #
# Restitution
# --------------------------------------------------------------------------- #
def _marque(ok: bool | None) -> str:
    if ok is None:
        return f"{JAUNE} — {RAZ}"
    return f"{VERT}OK {RAZ}" if ok else f"{ROUGE}NON{RAZ}"


def verdict(etapes: list[Etape]) -> bool:
    return all(e.ok is not False for e in etapes)


def rendre_markdown(etapes: list[Etape], *, jour: str, commande: str) -> str:
    def res(ok: bool | None) -> str:
        return "ignorée" if ok is None else ("OK" if ok else "**ÉCHEC**")

    lignes = [
        f"# Vérification complète d'AutoReport — {jour}",
        "",
        f"Commande : `{commande}`",
        "",
        f"**Verdict : {'tout passe' if verdict(etapes) else 'ÉCHEC'}**",
        "",
        "| # | Étape | Résultat | Détail | Durée (s) | Appels LLM réels |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for i, e in enumerate(etapes, start=1):
        detail = e.detail.replace("|", "/")
        lignes.append(f"| {i} | {e.nom} | {res(e.ok)} | {detail} | {e.duree_s:.1f} | {e.appels_reels} |")
    for i, e in enumerate(etapes, start=1):
        if e.lignes:
            lignes += ["", f"## {i}. {e.nom}", "", *e.lignes]
    lignes += ["", "Reste à valider à la main : ouvrir un rapport généré dans Power BI Desktop "
               "(voir docs/powerbi_setup.md).", ""]
    return "\n".join(lignes)


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    p = argparse.ArgumentParser(prog="python scripts/verifier.py", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--live", type=int, default=0, metavar="N",
                   help="N besoins Telco de bout en bout avec de vrais appels (environ 5 "
                   "appels chacun, plafond N x AUTOREPORT_MAX_APPELS)")
    p.add_argument("--desktop", metavar="NOM",
                   help="valider les mesures rejouees sur le modele ouvert dans Power BI "
                   "Desktop (nom du fichier, ex. teleco ou telecomchurn)")
    p.add_argument("--desktop-jeu", choices=tuple(ea.JEUX),
                   help="cas de mesures a valider (defaut : deduit du nom, 'churn' -> telecomchurn)")
    p.add_argument("--sans-reseau", action="store_true",
                   help="sauter l'etape des schemas PBIR (telechargement des schemas)")
    p.add_argument("--forcer", action="store_true",
                   help="lancer --live et --desktop meme si une etape gratuite echoue")
    p.add_argument("--sortie", default=str(RACINE / "out"), metavar="DOSSIER",
                   help="dossier du compte rendu (defaut : out/)")
    args = p.parse_args(argv)
    if args.live < 0:
        p.error("--live : nombre de besoins positif")
    if args.live > 10:
        p.error("--live : 10 besoins au plus (quota)")

    jour = date.today().isoformat()
    sortie = Path(args.sortie)
    etapes: list[Etape] = []

    def lancer(numero: int, titre: str, fn: Callable[[], Etape]) -> None:
        print(f"\n{GRAS}[{numero}] {titre}{RAZ}")
        debut = time.perf_counter()
        e = fn()
        e.duree_s = e.duree_s or time.perf_counter() - debut
        print(f"  {_marque(e.ok)}  {e.detail}")
        etapes.append(e)

    with tempfile.TemporaryDirectory() as tmp:
        lancer(1, "Suite de tests pytest (LLM simule, aucun reseau)", etape_tests)
        lancer(2, "Schemas PBIR Microsoft sur les fixtures", lambda: etape_schemas(args.sans_reseau))
        lancer(3, "Rejeu des evaluations et comparaison aux references (aucun appel)",
               lambda: etape_rejeux(Path(tmp) / "rejeux"))
        gratuites_ok = verdict(etapes)
        if (args.live or args.desktop) and not gratuites_ok and not args.forcer:
            print(f"\n{JAUNE}Etapes payantes sautees : une etape gratuite echoue "
                  f"(--forcer pour les lancer quand meme).{RAZ}")
            etapes.append(Etape("Etapes avec appels ou Desktop", None,
                                "sautees : une etape gratuite echoue"))
        else:
            if args.live:
                lancer(4, f"Bout en bout reel : {args.live} besoin(s), vrais appels LLM",
                       lambda: etape_live(args.live, sortie / f"verification_live_{jour}"))
            if args.desktop:
                lancer(5, "Mesures validees sur Power BI Desktop (Validate seulement)",
                       lambda: etape_desktop(args.desktop, args.desktop_jeu))

    compte_rendu = sortie / f"verification_{jour}.md"
    compte_rendu.parent.mkdir(parents=True, exist_ok=True)
    commande = "python scripts/verifier.py" + "".join(f" {a}" for a in argv)
    compte_rendu.write_text(rendre_markdown(etapes, jour=jour, commande=commande), encoding="utf-8")

    ok = verdict(etapes)
    print(f"\n{GRAS}Verdict : {VERT + 'TOUT PASSE' if ok else ROUGE + 'ECHEC'}{RAZ}")
    print(f"Compte rendu : {compte_rendu}")
    print("Reste a valider a la main : ouvrir un rapport genere dans Power BI Desktop.")
    return 0 if ok else 1


if __name__ == "__main__":
    for _flux in (sys.stdout, sys.stderr):
        try:
            _flux.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
        except (AttributeError, ValueError):
            pass
    raise SystemExit(main())
