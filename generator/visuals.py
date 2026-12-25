"""Construction d'un visual.json : delegue au skill du type de visuel.

Chaque type de la spec a son dossier `skills/<type>/` (template.json + tool.py),
decouvert par le registre `skills`. Ajouter un type = un dossier de skill + une
valeur de `TypeVisuel`.
"""

from __future__ import annotations

from nlu.binding import Binding
from nlu.dictionary import DataDictionary
from nlu.schema import Visualisation
from skills import ContexteVisuel, skills_visuels

from generator.errors import GenerationVisuelError


def _val(x) -> str:
    return x.value if hasattr(x, "value") else str(x)


def visual_types_pbir() -> set[str]:
    """visualType PBIR que la generation peut produire."""
    return {s.visual_type for s in skills_visuels().values()}


def construire_visuel(
    v: Visualisation,
    *,
    dico: DataDictionary,
    name: str,
    position: dict,
    binding: Binding | None = None,
) -> dict:
    """Rend le dict visual.json complet pour une Visualisation."""
    type_spec = _val(v.type)
    skill = skills_visuels().get(type_spec)
    if skill is None:
        raise GenerationVisuelError(
            f"type de visuel non supporte par la generation v1 : {type_spec!r} "
            f"(supportes : {', '.join(sorted(skills_visuels()))})"
        )
    contexte = ContexteVisuel(dico=dico, name=name, position=position, binding=binding)
    return skill.construire(v, contexte)
