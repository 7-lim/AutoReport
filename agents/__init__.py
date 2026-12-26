"""Agents d'AutoReport : orchestrateur, Analyste, Concepteur et Critique.

    from agents import orchestrer
    resultat = orchestrer("Taux de resiliation par type de contrat")
"""

from agents.orchestrateur import (
    AgentError,
    ResultatAgent,
    orchestrer,
    rendre_entete_agent,
    rendre_trace_agent,
)

__all__ = ["AgentError", "ResultatAgent", "orchestrer", "rendre_entete_agent",
           "rendre_trace_agent"]
