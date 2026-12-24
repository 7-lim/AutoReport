"""Etat partage des agents (EtatAgent) et evenements de trace."""

from __future__ import annotations

from pydantic import BaseModel, Field

from nlu.schema import Filtre, RapportSpec, Visualisation
from nlu.validation import completer_spec


class EvenementTrace(BaseModel):
    """Une etape : quel agent, quel outil, quel resultat (court)."""

    agent: str
    outil: str
    resultat: str


class BoucleCritique(BaseModel):
    """Un passage Concepteur -> Critique."""

    numero: int
    modele: str | None = None
    appels: int = 0
    correctifs: list[str] = Field(default_factory=list)
    changements: list[str] = Field(default_factory=list)


class EtatAgent(BaseModel):
    """Etat d'une execution agentique, modifie par les outils et l'orchestrateur."""

    besoin: str
    hypotheses: list[str] = Field(default_factory=list)
    questions_reponses: list[tuple[str, str]] = Field(default_factory=list)

    # brouillon de spec, construit outil par outil par le Concepteur
    titre_rapport: str = ""
    reformulation: str = ""
    visualisations: list[Visualisation] = Field(default_factory=list)
    filtres: list[Filtre] = Field(default_factory=list)

    #: derniere spec assemblee (sortie de l'outil `terminer`)
    spec: RapportSpec | None = None
    boucles: list[BoucleCritique] = Field(default_factory=list)
    evenements: list[EvenementTrace] = Field(default_factory=list)

    def noter(self, agent: str, outil: str, resultat: str) -> None:
        self.evenements.append(EvenementTrace(agent=agent, outil=outil, resultat=resultat))

    def assembler_spec(self) -> RapportSpec:
        """RapportSpec du brouillon ; kpis et dimensions deduits des visuels et filtres."""
        return completer_spec(
            RapportSpec(
                titre_rapport=self.titre_rapport,
                reformulation=self.reformulation,
                filtres=list(self.filtres),
                visualisations=list(self.visualisations),
            )
        )

    def charger_spec(self, spec: RapportSpec) -> None:
        """Remplace le brouillon par `spec` (reprise d'une spec existante)."""
        self.titre_rapport = spec.titre_rapport
        self.reformulation = spec.reformulation
        self.visualisations = list(spec.visualisations)
        self.filtres = list(spec.filtres)
