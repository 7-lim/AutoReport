"""Appel Gemini generique a sortie structuree, pour les agents du constructeur.

Meme plomberie que `nlu/extractor.py` (chaine de modeles, repli sans schema,
gestion du quota gratuit par modele) mais parametree par un schema Pydantic
quelconque. On reutilise les predicats de detection d'erreur de `nlu.extractor`
pour n'avoir qu'une source de verite.
"""

from __future__ import annotations

import logging
import time
from typing import TypeVar

from pydantic import BaseModel

from nlu.config import Settings, load_settings
from nlu.extractor import (  # noqa: F401 - reutilisation volontaire
    QuotaEpuiseError,
    _modele_indisponible,
    _nettoyer_json,
    _quota_epuise,
)

T = TypeVar("T", bound=BaseModel)

_DELAI_REESSAI = 2.0


class AppelLLMError(RuntimeError):
    """Appel Gemini impossible (indisponible, non conforme, pas de cle)."""


def _appeler_gemini(client, types, modele, prompt, temperature, schema, thinking):
    """Un appel. Isole pour etre remplace dans les tests."""
    kwargs = {"temperature": temperature, "response_mime_type": "application/json"}
    if schema is not None:
        kwargs["response_schema"] = schema
    if thinking is not None:
        kwargs["thinking_config"] = types.ThinkingConfig(thinking_budget=thinking)
    return client.models.generate_content(
        model=modele, contents=prompt, config=types.GenerateContentConfig(**kwargs)
    )


def _parser(reponse, schema: type[T]) -> T | None:
    parsed = getattr(reponse, "parsed", None)
    if isinstance(parsed, schema):
        return parsed
    if isinstance(parsed, dict):
        try:
            return schema.model_validate(parsed)
        except Exception:
            return None
    texte = getattr(reponse, "text", None)
    if not texte:
        return None
    try:
        return schema.model_validate_json(_nettoyer_json(texte))
    except Exception:
        return None


def generer_structure(
    prompt: str,
    schema: type[T],
    *,
    settings: Settings | None = None,
    trace: dict | None = None,
) -> T:
    """Envoie `prompt` a Gemini et renvoie une instance de `schema`.

    Leve `QuotaEpuiseError` si tous les modeles sont hors quota, `AppelLLMError`
    pour les autres echecs.
    """
    settings = settings or load_settings()
    if not settings.gemini_api_key:
        raise AppelLLMError("Aucune cle GEMINI_API_KEY : impossible d'appeler Gemini.")

    try:
        from google import genai
        from google.genai import types
    except ModuleNotFoundError as exc:  # pragma: no cover
        raise AppelLLMError(
            "Paquet 'google-genai' absent : pip install -r requirements.txt"
        ) from exc

    for nom in ("google_genai.models", "google.genai.models"):
        logging.getLogger(nom).setLevel(logging.ERROR)

    client = genai.Client(api_key=settings.gemini_api_key)
    incidents: list[str] = []
    hors_quota: set[str] = set()

    for tentative in range(1, max(1, settings.tentatives) + 1):
        for modele in settings.modeles:
            if modele in hors_quota:
                continue
            for mode, sch, thinking in (
                ("structure", schema, settings.thinking_budget),
                ("json", None, None),
            ):
                try:
                    rep = _appeler_gemini(
                        client, types, modele, prompt, settings.temperature, sch, thinking
                    )
                except Exception as exc:  # pragma: no cover - reseau / API
                    incidents.append(f"[{tentative}] {modele} / {mode} : {exc}")
                    if _quota_epuise(exc):
                        hors_quota.add(modele)
                        break
                    if _modele_indisponible(exc):
                        break
                    continue

                obj = _parser(rep, schema)
                if obj is not None:
                    if trace is not None:
                        trace.update(
                            {
                                "modele": modele,
                                "mode": mode,
                                "tentative": tentative,
                                "incidents": list(incidents),
                            }
                        )
                    return obj
                apercu = (getattr(rep, "text", "") or "")[:400]
                incidents.append(
                    f"[{tentative}] {modele} / {mode} : reponse non conforme : {apercu!r}"
                )

        if hors_quota >= set(settings.modeles):
            break
        if tentative < settings.tentatives:
            time.sleep(_DELAI_REESSAI * tentative)

    if trace is not None:
        trace["incidents"] = list(incidents)

    if hors_quota >= set(settings.modeles):
        raise QuotaEpuiseError(
            "Quota de l'API Gemini epuise sur tous les modeles "
            f"({', '.join(settings.modeles)}). Palier gratuit = 20 requetes/jour et "
            "par modele. Options : attendre, ajouter des modeles dans "
            "GEMINI_MODELES_SECOURS, ou travailler hors-ligne (--offline)."
        )

    raise AppelLLMError("Appel Gemini impossible :\n- " + "\n- ".join(incidents))
