"""Configuration du pipeline et des fournisseurs de LLM.

Toute la configuration passe par des variables d'environnement (fichier .env a la
racine du projet). Aucune cle secrete n'est stockee dans le code.

Un modele se designe par `fournisseur:modele`, par exemple
`groq:openai/gpt-oss-120b` ou `google:gemini-3.5-flash`. Un nom sans prefixe est
un modele Gemini (compatibilite avec les anciens reglages GEMINI_*).
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

# Chargement du .env s'il existe (python-dotenv est optionnel : le code marche sans).
try:  # pragma: no cover - depend de l'environnement
    from dotenv import load_dotenv

    load_dotenv()
except ModuleNotFoundError:  # pragma: no cover
    pass


REPO_ROOT = Path(__file__).resolve().parent.parent
DICTIONARY_PATH = REPO_ROOT / "data_dictionary" / "telco_dictionary.json"
FIXTURES_DIR = REPO_ROOT / "tests" / "fixtures"

#: fournisseur -> variables d'environnement de sa cle, par ordre de preference
FOURNISSEURS: dict[str, tuple[str, ...]] = {
    "groq": ("GROQ_API_KEY",),
    "google": ("GEMINI_API_KEY", "GOOGLE_API_KEY"),
}

#: autres noms acceptes pour un fournisseur
ALIAS_FOURNISSEURS = {"gemini": "google", "google-gla": "google"}

# Modele principal : Groq, palier gratuit (100 requetes/jour et 8 000 jetons/min
# par modele au 2026-12-24, sortie JSON schema stricte). Surchargeable via
# AUTOREPORT_MODELE.
DEFAULT_MODELE = "groq:openai/gpt-oss-120b"

# Secours essayes dans l'ordre si un modele est hors quota (429), sature (503),
# retire (404) ou trop lent. Chaque modele a son propre quota gratuit.
# Surchargeable via AUTOREPORT_MODELES_SECOURS (alias obsolete : GEMINI_MODELES_SECOURS).
DEFAULT_MODELES_SECOURS = (
    "groq:openai/gpt-oss-20b",
    "google:gemini-3.5-flash",
    "google:gemini-3.6-flash",
    "google:gemini-flash-latest",
)

# Reflexion. 0 = au plus bas (extraction guidee par un schema strict : la
# reflexion n'apporte rien et multiplie la latence). "auto" / -1 = laisser le
# modele decider. Surchargeable via AUTOREPORT_REFLEXION (alias : GEMINI_THINKING).
DEFAULT_THINKING_BUDGET: int | None = 0

# Nombre de passages sur la chaine de modeles avant d'abandonner (les 429/503 des
# paliers gratuits sont frequents et transitoires).
DEFAULT_TENTATIVES = 2

# Delai maximal d'une requete a un modele, en secondes : au-dela, modele suivant.
DEFAULT_DELAI_S = 90.0

# Budget d'appels LLM d'une execution (invariant 6 de CLAUDE.md).
DEFAULT_MAX_APPELS = 10

# Budget separe de l'agent des mesures (--mesures) : une proposition, deux corrections.
DEFAULT_MAX_APPELS_MESURES = 3

# Serveur MCP Power BI Modeling (validation DAX, --modele-desktop). Version figee ;
# --readonly est toujours impose par generator/mcp_powerbi.py.
DEFAULT_MCP_POWERBI = "npx -y @microsoft/powerbi-modeling-mcp@1.0.2 --start --readonly"


def normaliser_modele(nom: str) -> str:
    """`fournisseur:modele` canonique. Un nom sans prefixe est un modele Gemini."""
    nom = nom.strip()
    fournisseur, sep, modele = nom.partition(":")
    if not sep:
        return f"google:{nom}"
    fournisseur = ALIAS_FOURNISSEURS.get(fournisseur.strip().lower(), fournisseur.strip().lower())
    return f"{fournisseur}:{modele.strip()}"


def fournisseur_de(nom: str) -> str:
    return normaliser_modele(nom).partition(":")[0]


@dataclass(frozen=True)
class Settings:
    """Parametres resolus pour une execution."""

    modele: str = DEFAULT_MODELE
    modeles_secours: tuple[str, ...] = ()
    #: fournisseur -> cle API. Jamais affiche (repr=False).
    cles: Mapping[str, str] = field(default_factory=dict, repr=False, compare=False)
    temperature: float = 0.0
    thinking_budget: int | None = DEFAULT_THINKING_BUDGET
    tentatives: int = DEFAULT_TENTATIVES
    delai_s: float = DEFAULT_DELAI_S
    max_appels: int = DEFAULT_MAX_APPELS
    max_appels_mesures: int = DEFAULT_MAX_APPELS_MESURES
    #: commande du serveur MCP Power BI Modeling
    mcp_powerbi: str = DEFAULT_MCP_POWERBI

    @property
    def modeles(self) -> tuple[str, ...]:
        """Modele principal puis secours, noms canoniques, sans doublon."""
        noms = (normaliser_modele(m) for m in (self.modele, *self.modeles_secours) if m.strip())
        return tuple(dict.fromkeys(noms))

    def cle_pour(self, nom: str) -> str | None:
        return self.cles.get(fournisseur_de(nom)) or None

    @property
    def modeles_utilisables(self) -> tuple[str, ...]:
        """Modeles de la chaine dont le fournisseur a une cle."""
        return tuple(m for m in self.modeles if self.cle_pour(m))

    @property
    def peut_appeler_llm(self) -> bool:
        """Vrai si au moins un modele de la chaine a une cle."""
        return bool(self.modeles_utilisables)

    @property
    def gemini_api_key(self) -> str | None:
        """Compatibilite : cle Google AI Studio."""
        return self.cles.get("google") or None


def _env(*noms: str) -> str:
    """Premiere variable non vide parmi `noms` ("" sinon)."""
    for nom in noms:
        valeur = (os.environ.get(nom) or "").strip()
        if valeur:
            return valeur
    return ""


def _liste(brut: str) -> tuple[str, ...]:
    return tuple(m.strip() for m in brut.split(",") if m.strip())


def lire_cles() -> dict[str, str]:
    """Cles API presentes dans l'environnement, par fournisseur."""
    cles = {}
    for fournisseur, variables in FOURNISSEURS.items():
        valeur = _env(*variables)
        if valeur:
            cles[fournisseur] = valeur
    return cles


def load_settings() -> Settings:
    """Construit les parametres a partir de l'environnement.

    - GROQ_API_KEY, GEMINI_API_KEY (ou GOOGLE_API_KEY) : cles des fournisseurs.
    - AUTOREPORT_MODELE : modele principal (defaut : groq:openai/gpt-oss-120b).
    - AUTOREPORT_MODELES_SECOURS : modeles de repli, separes par des virgules
      (alias obsolete : GEMINI_MODELES_SECOURS).
    - AUTOREPORT_TEMPERATURE (alias : GEMINI_TEMPERATURE) : defaut 0.
    - AUTOREPORT_REFLEXION (alias : GEMINI_THINKING) : 0 = au plus bas, 'auto' = modele.
    - AUTOREPORT_TENTATIVES (alias : GEMINI_TENTATIVES) : passages sur la chaine (defaut 2).
    - AUTOREPORT_DELAI_S : delai maximal d'une requete (defaut 90 s).
    - AUTOREPORT_MAX_APPELS : budget d'appels LLM d'une execution (defaut 10).
    - AUTOREPORT_MAX_APPELS_MESURES : budget de l'agent des mesures (defaut 3).
    - AUTOREPORT_MCP_POWERBI : commande du serveur MCP Power BI Modeling.

    GEMINI_MODEL n'est plus lu : AUTOREPORT_MODELE le remplace.
    """
    secours = _liste(_env("AUTOREPORT_MODELES_SECOURS", "GEMINI_MODELES_SECOURS"))

    brut_thinking = _env("AUTOREPORT_REFLEXION", "GEMINI_THINKING").lower()
    if not brut_thinking:
        thinking = DEFAULT_THINKING_BUDGET
    elif brut_thinking in {"auto", "-1"}:
        thinking = None  # laisser le modele decider
    else:
        thinking = int(brut_thinking)

    def entier(valeur: str, defaut: int) -> int:
        try:
            return max(1, int(valeur or defaut))
        except ValueError:
            return defaut

    try:
        delai = float(_env("AUTOREPORT_DELAI_S") or DEFAULT_DELAI_S)
    except ValueError:
        delai = DEFAULT_DELAI_S

    return Settings(
        modele=_env("AUTOREPORT_MODELE") or DEFAULT_MODELE,
        modeles_secours=secours or DEFAULT_MODELES_SECOURS,
        cles=lire_cles(),
        temperature=float(_env("AUTOREPORT_TEMPERATURE", "GEMINI_TEMPERATURE") or "0"),
        thinking_budget=thinking,
        tentatives=entier(_env("AUTOREPORT_TENTATIVES", "GEMINI_TENTATIVES"), DEFAULT_TENTATIVES),
        delai_s=delai if delai > 0 else DEFAULT_DELAI_S,
        max_appels=entier(_env("AUTOREPORT_MAX_APPELS"), DEFAULT_MAX_APPELS),
        max_appels_mesures=entier(_env("AUTOREPORT_MAX_APPELS_MESURES"),
                                  DEFAULT_MAX_APPELS_MESURES),
        mcp_powerbi=_env("AUTOREPORT_MCP_POWERBI") or DEFAULT_MCP_POWERBI,
    )
