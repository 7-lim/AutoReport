"""Skill choix_visuel : regle de choix des visuels injectee dans les prompts.

La regle est assemblee a partir des skills de visuel : une ligne par valeur de
`TypeVisuel`, tiree de l'en-tete `regle` du SKILL.md du visuel. Ajouter un type de
visuel (dossier + valeur de l'enum) l'ajoute donc a la regle, sans toucher aux
prompts. Aucun module d'outil n'est charge ici : `nlu.prompt` l'appelle a l'import.
"""

from __future__ import annotations

from nlu.schema import TypeVisuel
from skills import obtenir_skill


def regle_choix_visuels() -> str:
    """Lignes de la regle 3 des prompts, dans l'ordre de `TypeVisuel`."""
    return "".join(f'   - "{t.value}" : {obtenir_skill(t.value).regle}\n' for t in TypeVisuel)
