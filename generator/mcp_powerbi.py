"""Validation DAX sur le modele ouvert dans Power BI Desktop, par le serveur MCP
Power BI Modeling (`@microsoft/powerbi-modeling-mcp`), pour l'agent des mesures.

Garde-fous :
- le serveur est toujours lance en `--readonly` (ajoute s'il manque, `--readwrite`
  retire) : aucune ecriture possible dans le modele ;
- Python appelle lui-meme trois operations, et seulement elles (liste blanche) :
  lister les instances locales, s'y connecter, valider une requete DAX. Le LLM ne
  voit jamais les outils du serveur ;
- l'operation `Validate` analyse la requete sans l'executer : aucune ligne de
  donnees ne revient. Seul le message d'erreur (raccourci) est rendu ;
- la licence du serveur n'est jamais acceptee ici : l'utilisateur la lit puis
  passe lui-meme PBI_MODELING_MCP_ACCEPT_EULA=true (ou --accepteula dans la
  commande AUTOREPORT_MCP_POWERBI).

Le client MCP (extra `mcp` de pydantic-ai-slim) n'est importe qu'a l'usage.
"""

from __future__ import annotations

import asyncio
import json
import os
import shlex
import shutil
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

from agents.mesures import PropositionMesure, ValidationIndisponible
from nlu.dictionary import normaliser

#: (outil, operation) autorises ; tout le reste est refuse avant l'envoi
OPERATIONS_AUTORISEES = frozenset({
    ("connection_operations", "ListLocalInstances"),
    ("connection_operations", "Connect"),
    ("dax_query_operations", "Validate"),
})
#: longueur maximale d'un message d'erreur rendu
MAX_MESSAGE = 300
#: delai d'une operation MCP, en secondes (le premier lancement telecharge le paquet)
DELAI_S = 120.0
NOM_TEST = "__autoreport_validation"

#: (outil, requete) -> (erreur ?, texte de la reponse)
Appeler = Callable[[str, dict], tuple[bool, str]]


class OperationInterdite(RuntimeError):
    """Operation MCP hors liste blanche."""


#: Seule variable transmise au serveur en plus de l'environnement minimal du client MCP
#: (PATH, APPDATA...) : l'acceptation de la licence, faite par l'utilisateur dans .env.
#: Les cles API ne sont jamais transmises.
VARIABLE_LICENCE = "PBI_MODELING_MCP_ACCEPT_EULA"


def environnement_serveur() -> dict[str, str]:
    """Variables ajoutees a l'environnement du serveur : la licence, si renseignee."""
    valeur = (os.environ.get(VARIABLE_LICENCE) or "").strip()
    return {VARIABLE_LICENCE: valeur} if valeur else {}


def commande_serveur(brute: str) -> list[str]:
    """Commande du serveur, `--readonly` impose et `--start` ajoute s'il manque."""
    morceaux = [m.strip('"') for m in shlex.split(brute, posix=False)]
    if not morceaux:
        raise ValidationIndisponible("commande du serveur MCP vide (AUTOREPORT_MCP_POWERBI)")
    morceaux = [m for m in morceaux if m.lower() != "--readwrite"]
    if "--start" not in morceaux:
        morceaux.append("--start")
    if "--readonly" not in morceaux:
        morceaux.append("--readonly")
    executable = shutil.which(morceaux[0]) or shutil.which(f"{morceaux[0]}.cmd")
    if executable is None:
        raise ValidationIndisponible(
            f"{morceaux[0]!r} introuvable (Node.js est requis pour le serveur MCP)"
        )
    return [executable, *morceaux[1:]]


def _verifier_operation(outil: str, requete: dict) -> None:
    if (outil, requete.get("operation")) not in OPERATIONS_AUTORISEES:
        raise OperationInterdite(f"operation MCP refusee : {outil}.{requete.get('operation')}")


@contextmanager
def _ouvrir_session(commande: list[str], delai_s: float = DELAI_S) -> Iterator[Appeler]:
    """Seul point de contact avec le serveur MCP (remplace par les tests).

    Lance le serveur (stdio) et rend une fonction synchrone d'appel d'outil."""
    try:
        from fastmcp import Client
        from fastmcp.client.transports import StdioTransport
    except ImportError as exc:  # pragma: no cover - depend de l'installation
        raise ValidationIndisponible(
            'client MCP absent : pip install "pydantic-ai-slim[mcp]"'
        ) from exc

    boucle = asyncio.new_event_loop()
    transport = StdioTransport(command=commande[0], args=commande[1:],
                               env=environnement_serveur() or None)
    client = Client(transport, timeout=delai_s)
    try:
        boucle.run_until_complete(client.__aenter__())
    except Exception as exc:  # serveur absent, paquet introuvable, plantage
        boucle.close()
        raise ValidationIndisponible(f"serveur MCP impossible a lancer ({type(exc).__name__})") from exc

    def appeler(outil: str, requete: dict) -> tuple[bool, str]:
        r = boucle.run_until_complete(
            client.call_tool(outil, {"request": requete}, raise_on_error=False)
        )
        texte = "\n".join(getattr(b, "text", "") for b in r.content)
        return bool(r.is_error), texte

    try:
        yield appeler
    finally:
        try:
            boucle.run_until_complete(client.__aexit__(None, None, None))
        finally:
            boucle.close()


# --------------------------------------------------------------------------- #
# Lecture des reponses
# --------------------------------------------------------------------------- #
def _json(texte: str) -> Any:
    try:
        return json.loads(texte)
    except (ValueError, TypeError):
        return None


def _message(texte: str) -> str:
    """Message lisible d'une reponse (champ message / error si JSON), raccourci."""
    donnees = _json(texte)
    if isinstance(donnees, dict):
        for cle in ("message", "error", "errorMessage", "Message", "Error"):
            v = donnees.get(cle)
            if isinstance(v, str) and v.strip():
                texte = v
                break
            if isinstance(v, dict) and isinstance(v.get("message"), str):
                texte = v["message"]
                break
        else:
            erreurs = donnees.get("errors") or donnees.get("Errors")
            if isinstance(erreurs, list) and erreurs:
                texte = "; ".join(
                    e.get("message", str(e)) if isinstance(e, dict) else str(e) for e in erreurs
                )
    texte = " ".join(str(texte).split())
    return texte if len(texte) <= MAX_MESSAGE else texte[: MAX_MESSAGE - 1] + "…"


def _controler_licence(texte: str) -> None:
    if "eula" in texte.lower() and "accept" in texte.lower():
        raise ValidationIndisponible(
            "licence du serveur MCP non acceptee : lisez "
            "https://go.microsoft.com/fwlink/?LinkId=2381247 puis, si vous l'acceptez, "
            "passez PBI_MODELING_MCP_ACCEPT_EULA=true (AutoReport ne l'accepte pas a "
            "votre place)"
        )


def _echec_validation(erreur: bool, texte: str) -> str | None:
    """Message d'erreur d'une reponse Validate (None : requete valide)."""
    if erreur:
        return _message(texte) or "requete DAX refusee par le modele"
    donnees = _json(texte)
    if isinstance(donnees, dict):
        for cle in ("isValid", "valid", "IsValid", "success", "Success"):
            if donnees.get(cle) is False:
                return _message(texte) or "requete DAX refusee par le modele"
        erreurs = donnees.get("errors") or donnees.get("Errors")
        if erreurs:
            return _message(texte)
    return None


def _liste_instances(texte: str) -> list[dict]:
    donnees = _json(texte)
    if isinstance(donnees, dict):
        for cle in ("instances", "Instances", "data", "result", "results", "localInstances"):
            if isinstance(donnees.get(cle), list):
                donnees = donnees[cle]
                break
    if not isinstance(donnees, list):
        return []
    return [d for d in donnees if isinstance(d, dict)]


def _valeur(d: dict, *motifs: str) -> Any:
    for cle, v in d.items():
        if any(m in cle.lower() for m in motifs) and v not in (None, ""):
            return v
    return None


def _libelle_instance(d: dict) -> str:
    """Tous les champs de l'instance : sert a la retrouver par son nom."""
    return " ".join(str(v) for v in d.values() if isinstance(v, (str, int)))


def _titre_instance(d: dict) -> str:
    """Nom lisible d'une instance : titre de la fenetre Desktop, sinon son port."""
    titre = _valeur(d, "windowtitle") or _valeur(d, "title")
    port = _valeur(d, "port")
    if titre:
        return _message(str(titre))[:80]
    return f"port {port}" if port is not None else _message(_libelle_instance(d))[:80]


def chaine_connexion(instance: dict) -> str:
    """Chaine de connexion d'une instance locale (connectionString, dataSource ou port)."""
    chaine = _valeur(instance, "connectionstring")
    if chaine:
        return str(chaine)
    source = _valeur(instance, "datasource", "server")
    if not source:
        port = _valeur(instance, "port")
        if port is None:
            raise ValidationIndisponible("instance Power BI Desktop sans port ni chaine de connexion")
        source = f"localhost:{port}"
    return f"Data Source={source}"


def choisir_instance(instances: list[dict], nom: str | None) -> dict:
    """L'instance dont le libelle contient `nom` ; sans nom, la seule ouverte."""
    if not instances:
        raise ValidationIndisponible("aucun Power BI Desktop ouvert (ouvrez le modele d'abord)")
    if nom and nom.lower() != "auto":
        cible = normaliser(nom)
        retenues = [i for i in instances if cible in normaliser(_libelle_instance(i))]
        exactes = [i for i in retenues if normaliser(_titre_instance(i)) == cible]
        if len(exactes) == 1:  # "teleco" ouvert a cote de "TelecomChurn"
            return exactes[0]
    else:
        retenues = instances
    if len(retenues) == 1:
        return retenues[0]
    libelles = "; ".join(_titre_instance(i) for i in instances)
    if not retenues:
        raise ValidationIndisponible(f"aucune instance ouverte ne correspond a {nom!r} : {libelles}")
    raise ValidationIndisponible(
        f"{len(retenues)} instances Power BI Desktop ouvertes : preciser --modele-desktop "
        f"({libelles})"
    )


def requete_validation(p: PropositionMesure, table: str) -> str:
    """Requete DAX qui definit la mesure le temps de la requete, dans sa table de
    rangement (`table` par defaut). Validate l'analyse sans l'executer."""
    nom_table = p.table.strip() or table  # table de rangement (modele a plusieurs tables)
    t = "'" + nom_table.replace("'", "''") + "'"
    nom = p.nom.strip().replace("]", "]]") or NOM_TEST
    return f"DEFINE\n    MEASURE {t}[{nom}] =\n        {p.expression_dax.strip()}\nEVALUATE\n    ROW(\"v\", [{nom}])"


# --------------------------------------------------------------------------- #
# Valideur
# --------------------------------------------------------------------------- #
class ValideurDaxDesktop:
    """Valideur de l'agent des mesures : modele ouvert dans Power BI Desktop."""

    def __init__(self, *, table: str, commande: str, instance: str | None = None,
                 delai_s: float = DELAI_S) -> None:
        self.table = table
        self.commande = commande
        self.instance = instance
        self.delai_s = delai_s
        self.description = "Power BI Desktop"

    def __call__(self, propositions: list[PropositionMesure]) -> dict[str, str | None]:
        commande = commande_serveur(self.commande)
        retours: dict[str, str | None] = {}
        with _ouvrir_session(commande, self.delai_s) as appeler_brut:
            def appeler(outil: str, requete: dict) -> tuple[bool, str]:
                _verifier_operation(outil, requete)
                erreur, texte = appeler_brut(outil, requete)
                _controler_licence(texte)
                return erreur, texte

            erreur, texte = appeler("connection_operations", {"operation": "ListLocalInstances"})
            if erreur:
                raise ValidationIndisponible(f"instances locales illisibles : {_message(texte)}")
            instance = choisir_instance(_liste_instances(texte), self.instance)
            erreur, texte = appeler("connection_operations", {
                "operation": "Connect", "connectionString": chaine_connexion(instance),
            })
            if erreur:
                raise ValidationIndisponible(f"connexion au modele impossible : {_message(texte)}")
            self.description = f"Power BI Desktop, {_titre_instance(instance)}"
            for p in propositions:
                erreur, texte = appeler("dax_query_operations", {
                    "operation": "Validate", "query": requete_validation(p, self.table),
                })
                retours[p.cle] = _echec_validation(erreur, texte)
        return retours
