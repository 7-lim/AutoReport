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


class Ambiguite(BaseModel):
    """Point du besoin qui admet deux lectures donnant des rapports differents."""

    question: str = Field(description="Question a poser, en francais, une phrase.")
    options: list[str] = Field(
        description="2 a 4 reponses possibles ; de preference une cle de mesure ou un "
        "champ de dimension de l'INDEX."
    )
    hypothese: str = Field(description="Option retenue si personne ne repond (l'une des options).")


class AnalyseBesoin(BaseModel):
    """Sortie de l'Analyste : ce que le rapport doit montrer, cles verifiees."""

    mesures: list[str] = Field(
        description="Cles des mesures attendues, implicites comprises (ex. le nombre de "
        "clients quand le besoin parle des clients eux-memes)."
    )
    axes: list[str] = Field(
        description="Champs des dimensions d'analyse (\"par\", \"selon\", \"versus\"...) ; "
        "vide pour une vue d'ensemble."
    )
    restrictions: list[str] = Field(
        description="Restrictions de population, en clair (ex. \"clients seniors "
        "uniquement\") ; vide s'il n'y en a pas."
    )
    ambiguites: list[Ambiguite] = Field(
        description="Au plus 2 ; vide si le besoin et le dictionnaire suffisent a trancher."
    )
    hypotheses: list[str] = Field(
        description="Choix d'interpretation faits sans poser de question, en francais."
    )


class BoucleCritique(BaseModel):
    """Un passage Concepteur -> Critique."""

    numero: int
    modele: str | None = None
    appels: int = 0
    correctifs: list[str] = Field(default_factory=list)
    #: controle qui a produit chaque correctif (meme ordre que `correctifs`)
    origines: list[str] = Field(default_factory=list)
    changements: list[str] = Field(default_factory=list)


class EtatAgent(BaseModel):
    """Etat d'une execution agentique, modifie par les outils et l'orchestrateur."""

    besoin: str
    #: sortie de l'Analyste (None : analyse indisponible, le Concepteur s'en passe)
    analyse: AnalyseBesoin | None = None
    hypotheses: list[str] = Field(default_factory=list)
    questions_reponses: list[tuple[str, str]] = Field(default_factory=list)

    # brouillon de spec, construit outil par outil par le Concepteur
    titre_rapport: str = ""
    reformulation: str = ""
    visualisations: list[Visualisation] = Field(default_factory=list)
    filtres: list[Filtre] = Field(default_factory=list)
    #: visuels au plus (None : limite de creation, outils.MAX_VISUELS) ; plus haute en
    #: mode modification, pour un rapport qui en a deja davantage
    limite_visuels: int | None = None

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
