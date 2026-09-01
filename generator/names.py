"""Noms de pages / visuels conformes a PBIR.

Regle PBIR : la propriete `name` doit correspondre a `[a-zA-Z0-9_][a-zA-Z0-9_-]*`
(pas d'espace, pas de tiret en tete), etre unique entre freres, et **egale au nom
du dossier**. On genere donc des slugs lisibles plutot que les identifiants hex de
Power BI Desktop.
"""

from __future__ import annotations

import re
import unicodedata

_AUTORISE = re.compile(r"[^a-zA-Z0-9_-]+")
_VALIDE = re.compile(r"^[a-zA-Z0-9_][a-zA-Z0-9_-]*$")


def est_nom_valide(nom: str) -> bool:
    return bool(_VALIDE.match(nom))


def slugifier(texte: str, *, defaut: str = "x", max_len: int = 40) -> str:
    """Texte libre -> slug PBIR valide (minuscule, ascii, [a-z0-9_-])."""
    sans_accents = "".join(
        c for c in unicodedata.normalize("NFKD", texte) if not unicodedata.combining(c)
    )
    slug = _AUTORISE.sub("_", sans_accents.lower()).strip("_-")
    slug = re.sub(r"_{2,}", "_", slug)[:max_len].strip("_-")
    if not slug or not slug[0].isalnum() and slug[0] != "_":
        slug = f"{defaut}_{slug}" if slug else defaut
    return slug


class Nommeur:
    """Distribue des noms uniques (suffixe _2, _3... en cas de collision)."""

    def __init__(self) -> None:
        self._vus: set[str] = set()

    def unique(self, base: str) -> str:
        candidat = base
        i = 2
        while candidat in self._vus:
            candidat = f"{base}_{i}"
            i += 1
        self._vus.add(candidat)
        return candidat
