"""Validation des fichiers PBIR generes contre les schemas JSON Microsoft.

Enveloppe `scripts/valider_pbir.py` (schemas publics telecharges a la demande,
puis mis en cache) : aucune donnee n'est envoyee, seuls des schemas sont lus.
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent

#: (dossier du rapport) -> (ok, ou None si la validation est impossible ; detail)
Valideur = Callable[[Path], "tuple[bool | None, str]"]


def valideur_pbir_microsoft() -> Valideur:
    """Validation par scripts/valider_pbir.py ; (None, raison) si elle est impossible."""
    dossier_scripts = str(RACINE / "scripts")
    if dossier_scripts not in sys.path:
        sys.path.insert(0, dossier_scripts)
    try:
        import valider_pbir  # type: ignore[import-not-found]
    except SystemExit:  # jsonschema absent
        return lambda dossier: (None, "jsonschema absent (pip install jsonschema)")

    def valider(dossier: Path) -> tuple[bool | None, str]:
        try:
            resultats = valider_pbir.valider_dossier(dossier)
        except Exception as exc:  # noqa: BLE001 - schemas inaccessibles (reseau, cache vide)
            return None, f"schemas PBIR inaccessibles : {exc}"
        erreurs = [f"{rel.as_posix()} : {e}" for rel, liste in resultats.items() for e in liste]
        return not erreurs, "; ".join(erreurs[:3])

    return valider
