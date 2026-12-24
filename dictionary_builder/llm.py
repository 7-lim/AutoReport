"""Appel LLM a sortie structuree, pour les agents du constructeur de dictionnaire.

Delegue a la couche commune `nlu/llm.py` (chaine de modeles multi-fournisseurs,
quota par modele, budget d'appels) : un seul endroit parle aux LLM.
`QuotaEpuiseError` derive d'`AppelLLMError` : un appelant qui rattrape
`AppelLLMError` retombe proprement sur son repli deterministe.
"""

from __future__ import annotations

from typing import TypeVar

from pydantic import BaseModel

from nlu.config import Settings
from nlu.llm import (  # noqa: F401 - reexport
    AppelLLMError,
    BudgetLLMEpuise,
    QuotaEpuiseError,
    SessionLLM,
)
from nlu.llm import generer_structure as _generer

T = TypeVar("T", bound=BaseModel)


def generer_structure(
    prompt: str,
    schema: type[T],
    *,
    settings: Settings | None = None,
    session: SessionLLM | None = None,
    trace: dict | None = None,
) -> T:
    """Envoie `prompt` au LLM et renvoie une instance de `schema`.

    Leve `QuotaEpuiseError` si tous les modeles sont hors quota, `AppelLLMError`
    pour les autres echecs.
    """
    return _generer(prompt, schema, settings=settings, session=session, trace=trace)
