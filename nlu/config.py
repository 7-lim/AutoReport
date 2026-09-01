"""Configuration du pipeline : chemins, acces au LLM Gemini, mode hors-ligne.

Toute la configuration passe par des variables d'environnement (fichier .env a la
racine du projet). Aucune cle secrete n'est stockee dans le code.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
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

# Modele Gemini par defaut (Google AI Studio). Surchargable via GEMINI_MODEL.
# Mesure du 2026-08-31 sur l'extraction (fixture 6, sortie structuree) :
#   gemini-3.6-flash 73,6 s  |  gemini-3.5-flash 10,4 s  |  3.5 sans reflexion 6,2 s
# Qualite equivalente sur le jeu de test -> on prend le plus rapide (demo en direct).
# Note : gemini-2.5-flash n'est plus servi aux nouvelles cles (404).
DEFAULT_MODEL = "gemini-3.5-flash"

# Modeles de secours essayes dans l'ordre si le principal est retire (404),
# sature (503) ou hors quota (429). Surchargeable via GEMINI_MODELES_SECOURS.
DEFAULT_MODELES_SECOURS = ("gemini-3.6-flash", "gemini-flash-latest", "gemini-3.7-flash")

# Budget de reflexion. 0 = desactivee (extraction guidee par un schema strict :
# la reflexion n'apporte rien et triple la latence). "auto" / -1 = laisser le
# modele decider. Surchargeable via GEMINI_THINKING.
DEFAULT_THINKING_BUDGET: int | None = 0

# Nombre de passages sur la chaine de modeles avant d'abandonner (les 429/503 du
# palier gratuit sont frequents et transitoires).
DEFAULT_TENTATIVES = 2

_VRAI = {"1", "true", "vrai", "yes", "oui", "on"}


def _flag(nom: str, defaut: bool) -> bool:
    brut = os.environ.get(nom)
    if brut is None or brut.strip() == "":
        return defaut
    return brut.strip().lower() in _VRAI


@dataclass(frozen=True)
class Settings:
    """Parametres resolus pour une execution."""

    gemini_api_key: str | None
    gemini_model: str
    temperature: float
    offline: bool
    modeles_secours: tuple[str, ...] = ()
    thinking_budget: int | None = DEFAULT_THINKING_BUDGET
    tentatives: int = DEFAULT_TENTATIVES

    @property
    def peut_appeler_llm(self) -> bool:
        """Vrai si un appel reel a Gemini est possible et autorise."""
        return bool(self.gemini_api_key) and not self.offline

    @property
    def modeles(self) -> tuple[str, ...]:
        """Modele principal puis secours, sans doublon."""
        return tuple(dict.fromkeys((self.gemini_model, *self.modeles_secours)))


def load_settings() -> Settings:
    """Construit les parametres a partir de l'environnement.

    - GEMINI_API_KEY (ou GOOGLE_API_KEY) : cle Google AI Studio.
    - GEMINI_MODEL : nom du modele (defaut : gemini-3.5-flash).
    - GEMINI_MODELES_SECOURS : modeles de repli, separes par des virgules.
    - GEMINI_TEMPERATURE : temperature d'echantillonnage (defaut : 0).
    - GEMINI_THINKING : budget de reflexion (0 = desactivee, 'auto' = modele).
    - GEMINI_TENTATIVES : passages sur la chaine de modeles (defaut : 2).
    - AUTOREPORT_OFFLINE : force le mode hors-ligne (stub, aucun appel reseau).
      Par defaut : hors-ligne si aucune cle n'est disponible.
    """
    cle = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    cle = cle.strip() if cle else None

    # Vide ou absent -> valeurs par defaut (comme les autres variables).
    brut_secours = (os.environ.get("GEMINI_MODELES_SECOURS") or "").strip()
    secours = (
        tuple(m.strip() for m in brut_secours.split(",") if m.strip())
        if brut_secours
        else DEFAULT_MODELES_SECOURS
    )

    brut_thinking = (os.environ.get("GEMINI_THINKING") or "").strip().lower()
    if not brut_thinking:
        thinking = DEFAULT_THINKING_BUDGET
    elif brut_thinking in {"auto", "-1"}:
        thinking = None  # laisser le modele decider
    else:
        thinking = int(brut_thinking)

    try:
        tentatives = max(1, int((os.environ.get("GEMINI_TENTATIVES") or "").strip() or DEFAULT_TENTATIVES))
    except ValueError:
        tentatives = DEFAULT_TENTATIVES

    return Settings(
        gemini_api_key=cle,
        gemini_model=os.environ.get("GEMINI_MODEL", DEFAULT_MODEL).strip() or DEFAULT_MODEL,
        temperature=float(os.environ.get("GEMINI_TEMPERATURE", "0") or "0"),
        offline=_flag("AUTOREPORT_OFFLINE", defaut=cle is None),
        modeles_secours=secours,
        thinking_budget=thinking,
        tentatives=tentatives,
    )
