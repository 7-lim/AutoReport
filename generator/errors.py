"""Exceptions du generateur.

`GenerationVisuelError` derive de `GenerationError` : la CLI n'a qu'un seul type
a intercepter, et un probleme sur un visuel ne remonte jamais en traceback brut.
"""

from __future__ import annotations


class GenerationError(RuntimeError):
    """Echec de generation du rapport."""


class GenerationVisuelError(GenerationError):
    """Echec de construction d'un visuel (type non supporte, template invalide)."""
