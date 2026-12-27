"""Registre des skills : un dossier `skills/<nom>/` par savoir-faire.

Contenu d'un dossier de skill :
- `SKILL.md` (obligatoire) : en-tete `name` + `description` (une ligne), puis la
  documentation lue par un agent (`charger_skill`) ;
- `template.json` + `tool.py` (skills de visuel) : squelette PBIR du visuel et
  module qui expose `VISUAL_TYPE`, `ROLES` (roles PBIR -> champs de la spec, pour
  relire un rapport), `construire(visualisation, contexte) -> dict` et
  `valider(visualisation, dico) -> list[ProblemeValidation]` ;
- `tool.py` seul (autres skills outilles, ex. `filtres_pbir`) : fonctions propres
  au skill, appelees via `obtenir_skill(nom).outil`.

Un skill de visuel est un dossier avec `template.json`. Son en-tete peut porter
`regle` : la ligne de choix du visuel injectee dans les prompts (skill `choix_visuel`),
et `declencheurs` : mots dont l'un doit figurer dans le besoin pour que l'agent ait
le droit de choisir ce visuel (types RARES ; separes par des virgules).

Un dossier sans `SKILL.md` n'est pas un skill. Le registre (en-tetes des SKILL.md)
est lu une fois par processus ; un module `tool.py` n'est charge qu'au premier usage
du skill, jamais a la lecture du registre : `nlu.prompt` peut lire les regles des
skills a l'import sans import circulaire avec `generator`.

    from skills import lister_skills, charger_skill
    lister_skills()            # [("bar_chart", "Comparer une mesure ..."), ...]
    charger_skill("table")     # SKILL.md complet
"""

from __future__ import annotations

import hashlib
import importlib.util
import sys
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from types import ModuleType
from typing import Any

DOSSIER_SKILLS = Path(__file__).resolve().parent

FICHIER_DOC = "SKILL.md"
FICHIER_TEMPLATE = "template.json"
FICHIER_OUTIL = "tool.py"


class SkillInconnu(LookupError):
    """Nom de skill absent du registre."""


class SkillInvalide(ValueError):
    """Dossier de skill mal forme (en-tete, tool.py)."""


@dataclass(frozen=True)
class ContexteVisuel:
    """Ce qu'il faut a un skill de visuel pour rendre son visual.json."""

    dico: Any  # nlu.dictionary.DataDictionary
    name: str
    position: dict
    binding: Any = None  # nlu.binding.Binding | None


@dataclass
class Skill:
    """Un skill du registre. Son `tool.py` n'est charge qu'au premier usage : lire
    le registre (noms, descriptions, en-tetes) n'importe aucun module d'outil."""

    nom: str
    description: str
    dossier: Path
    entete: dict[str, str] = field(default_factory=dict)
    _outil: ModuleType | None = field(default=None, init=False, repr=False)
    _outil_charge: bool = field(default=False, init=False, repr=False)

    @property
    def est_visuel(self) -> bool:
        """Skill de visuel : il a un template.json (et un tool.py qui le construit)."""
        return (self.dossier / FICHIER_TEMPLATE).exists()

    @property
    def outil(self) -> ModuleType | None:
        """Module tool.py du skill (None s'il n'en a pas), charge une fois."""
        if not self._outil_charge:
            self._outil = _charger_outil(self.dossier, self.nom, visuel=self.est_visuel)
            self._outil_charge = True
        return self._outil

    @property
    def visual_type(self) -> str:
        """visualType PBIR rendu par le skill (skills de visuel)."""
        return str(self._outil_visuel().VISUAL_TYPE)

    @property
    def axe_obligatoire(self) -> bool:
        return bool(getattr(self._outil_visuel(), "AXE_OBLIGATOIRE", False))

    @property
    def mesures_requises(self) -> bool:
        """Faux pour un visuel sans mesure (ex. slicer)."""
        return bool(getattr(self._outil_visuel(), "MESURES_REQUISES", True))

    @property
    def est_graphique(self) -> bool:
        """Faux pour un visuel compact (carte KPI, slicer) : il n'entre pas dans la
        limite de graphiques et se place dans la rangee du haut."""
        return bool(getattr(self._outil_visuel(), "GRAPHIQUE", True))

    @property
    def unites_mixtes(self) -> bool:
        """Vrai si le visuel peut montrer des mesures d'unites differentes (un axe
        par mesure, ou une colonne par mesure) ; faux pour un seul axe de valeurs."""
        return bool(getattr(self._outil_visuel(), "UNITES_MIXTES", False))

    @property
    def roles(self) -> dict[str, str]:
        """Roles PBIR du visuel (`ROLES` du tool.py) -> champ de la spec : "axe",
        "legende", "mesures", ou "champs" (colonnes vers axe puis legende, mesures
        vers mesures). Sert a relire un rapport (generator.lecture)."""
        return dict(getattr(self._outil_visuel(), "ROLES", {}))

    @property
    def regle(self) -> str:
        """Regle de choix en une ligne (en-tete `regle`, sinon la description)."""
        return self.entete.get("regle") or self.description

    @property
    def declencheurs(self) -> tuple[str, ...]:
        """Mots (en-tete `declencheurs`) dont l'un doit figurer dans le besoin pour
        choisir ce visuel ; vide = aucune restriction."""
        brut = self.entete.get("declencheurs", "")
        return tuple(m.strip() for m in brut.split(",") if m.strip())

    def documentation(self) -> str:
        return (self.dossier / FICHIER_DOC).read_text(encoding="utf-8")

    def construire(self, visualisation: Any, contexte: ContexteVisuel) -> dict:
        return self._outil_visuel().construire(visualisation, contexte)

    def valider(self, visualisation: Any, dico: Any) -> list:
        return list(self._outil_visuel().valider(visualisation, dico))

    def _outil_visuel(self) -> ModuleType:
        if not self.est_visuel:
            raise SkillInvalide(f"le skill {self.nom!r} n'est pas un skill de visuel")
        outil = self.outil
        if outil is None:
            raise SkillInvalide(f"le skill de visuel {self.nom!r} n'a pas de {FICHIER_OUTIL}")
        return outil


def lire_entete(texte: str, *, source: str = FICHIER_DOC) -> dict[str, str]:
    """En-tete `---` ... `---` d'un SKILL.md : une paire `cle: valeur` par ligne.

    Seul le sous-ensemble utilise est lu (pas de YAML complet, pas de dependance)."""
    lignes = texte.lstrip("\ufeff").splitlines()
    if not lignes or lignes[0].strip() != "---":
        raise SkillInvalide(f"{source} : en-tete '---' attendu en premiere ligne")
    entete: dict[str, str] = {}
    for ligne in lignes[1:]:
        if ligne.strip() == "---":
            return entete
        if not ligne.strip():
            continue
        cle, sep, valeur = ligne.partition(":")
        if not sep:
            raise SkillInvalide(f"{source} : ligne d'en-tete sans ':' : {ligne!r}")
        entete[cle.strip()] = valeur.strip().strip("'\"")
    raise SkillInvalide(f"{source} : en-tete non ferme par '---'")


def _charger_outil(dossier: Path, nom: str, *, visuel: bool) -> ModuleType | None:
    chemin = dossier / FICHIER_OUTIL
    if not chemin.exists():
        return None
    # nom de module unique par dossier de skills (un dossier de test ne remplace pas
    # le module du paquet) ; enregistre dans sys.modules, comme un import normal
    # (necessaire aux dataclasses du module)
    if dossier.parent == DOSSIER_SKILLS:
        nom_module = f"skills.{nom}.tool"
    else:
        nom_module = f"skills_{hashlib.sha1(str(dossier).encode()).hexdigest()[:10]}.{nom}.tool"
    spec = importlib.util.spec_from_file_location(nom_module, chemin)
    if spec is None or spec.loader is None:  # pragma: no cover - chemin .py lisible
        raise SkillInvalide(f"{chemin} : module illisible")
    module = importlib.util.module_from_spec(spec)
    sys.modules[nom_module] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        del sys.modules[nom_module]
        raise
    if visuel:
        for attendu in ("VISUAL_TYPE", "construire", "valider"):
            if not hasattr(module, attendu):
                raise SkillInvalide(f"{chemin} : {attendu} manquant")
    return module


def charger_registre(dossier: Path = DOSSIER_SKILLS) -> dict[str, Skill]:
    """Tous les skills d'un dossier, par nom (ordre alphabetique)."""
    registre: dict[str, Skill] = {}
    for sous in sorted(p for p in dossier.iterdir() if p.is_dir()):
        doc = sous / FICHIER_DOC
        if not doc.exists():
            continue
        entete = lire_entete(doc.read_text(encoding="utf-8"), source=str(doc))
        nom = entete.get("name", "")
        description = entete.get("description", "")
        if nom != sous.name:
            raise SkillInvalide(f"{doc} : name {nom!r} different du dossier {sous.name!r}")
        if not description:
            raise SkillInvalide(f"{doc} : description vide")
        registre[nom] = Skill(nom, description, sous, entete)
    return registre


@lru_cache(maxsize=1)
def registre() -> dict[str, Skill]:
    """Registre du paquet, lu une fois par processus."""
    return charger_registre()


def obtenir_skill(nom: str) -> Skill:
    try:
        return registre()[nom]
    except KeyError:
        raise SkillInconnu(
            f"skill inconnu : {nom!r} (disponibles : {', '.join(registre())})"
        ) from None


def lister_skills() -> list[tuple[str, str]]:
    """(nom, description) de chaque skill : ce qu'un agent voit avant d'en charger un."""
    return [(s.nom, s.description) for s in registre().values()]


def charger_skill(nom: str) -> str:
    """SKILL.md complet d'un skill."""
    return obtenir_skill(nom).documentation()


def skills_visuels() -> dict[str, Skill]:
    """Skills qui savent construire un visuel, par type de visuel de la spec."""
    return {nom: s for nom, s in registre().items() if s.est_visuel}


__all__ = [
    "ContexteVisuel",
    "Skill",
    "SkillInconnu",
    "SkillInvalide",
    "charger_registre",
    "charger_skill",
    "lire_entete",
    "lister_skills",
    "obtenir_skill",
    "registre",
    "skills_visuels",
]
