"""Agents d'AutoReport (Phase 2) : orchestrateur, Concepteur et Critique.

    from agents import orchestrer
    resultat = orchestrer("Taux de resiliation par type de contrat")
"""

from agents.orchestrateur import AgentError, ResultatAgent, orchestrer, rendre_trace_agent

__all__ = ["AgentError", "ResultatAgent", "orchestrer", "rendre_trace_agent"]
