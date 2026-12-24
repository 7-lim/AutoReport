"""Construction du prompt d'extraction (en francais).

Le prompt donne au LLM :
- son role (assistant de l'equipe Power BI d'un operateur telecom) ;
- les regles strictes (ne rien inventer hors dictionnaire, tout en francais) ;
- le dictionnaire de donnees (source de verite) ;
- le besoin metier a analyser.
"""

from __future__ import annotations

from nlu.dictionary import DataDictionary

#: role de l'assistant (commun au pipeline et a l'agent Concepteur)
ROLE = """\
Tu es un assistant qui aide l'equipe Power BI d'un operateur telecom (contexte Orange France).
A partir d'un besoin metier ecrit en francais, tu produis la specification d'une PREMIERE
ebauche de rapport Power BI : KPIs, dimensions, filtres et visualisations. Cette ebauche
sera relue et publiee par l'equipe Power BI ; elle ne doit contenir aucune invention.
"""

#: regle de choix des visuels (futur skill `choix_visuel`, Phase 4)
REGLE_CHOIX_VISUELS = """\
   - "carte_kpi" : une valeur unique, sans axe (une carte par mesure) ;
   - "bar_chart" : comparer une mesure entre les categories d'une dimension (axe obligatoire) ;
   - "line_chart" : evolution d'une mesure le long d'une dimension ordonnee
     (ex. tranche_anciennete, nombre_services, anciennete_mois) (axe obligatoire) ;
   - "table" : RARE. Uniquement si le besoin demande explicitement un detail ou une
     liste, ou si 3 mesures ou plus doivent etre lues cote a cote par categorie.
     Ne mets JAMAIS une table qui repete ce qu'un graphique montre deja.
"""

#: regle d'economie de visuels
REGLE_ECONOMIE = """\
propose 1 a 3 visualisations, une seule idee par visuel, et
   AUCUN doublon — deux visuels ne doivent pas montrer le meme couple
   (mesure, dimension). En cas de doute, produis moins de visuels.
"""

#: regle des valeurs de filtre
REGLE_FILTRES = """\
Pour un filtre, "valeurs" reprend les libelles francais listes dans le dictionnaire
   pour la dimension concernee. "entre" attend exactement 2 valeurs ; "egal" / "different"
   attendent 1 valeur.
"""

INSTRUCTIONS_SYSTEME = (
    ROLE
    + """
REGLES STRICTES
1. N'utilise QUE les mesures et dimensions listees dans le DICTIONNAIRE fourni.
   - chaque element de "kpis" est une "cle" de mesure du dictionnaire ;
   - chaque element de "dimensions", chaque "axe", "legende" et "champ" de filtre est
     un "champ" de dimension du dictionnaire.
   - n'invente jamais une cle ou un champ. Si une notion du besoin n'existe pas dans le
     dictionnaire, choisis l'element existant le plus proche, ou ignore la notion.
2. Tous les textes visibles (titre_rapport, reformulation, titres de visuels) sont en FRANCAIS.
3. Choix des visuels :
"""
    + REGLE_CHOIX_VISUELS
    + "4. Economie de visuels : "
    + REGLE_ECONOMIE
    + """5. Coherence : "kpis" = union des mesures utilisees dans les visuels ;
   "dimensions" = union des dimensions utilisees en axe, legende ou filtre.
   N'ajoute pas de mesure ou de dimension qui ne sert dans aucun visuel.
6. """
    + REGLE_FILTRES
    + """7. Reponds UNIQUEMENT par un objet JSON conforme au schema demande, sans texte autour.
"""
)


def construire_prompt(description_metier: str, dico: DataDictionary) -> str:
    """Assemble le prompt utilisateur complet (dictionnaire + besoin)."""
    return (
        f"{INSTRUCTIONS_SYSTEME}\n\n"
        "DICTIONNAIRE DE DONNEES (source de verite, ne rien inventer) :\n"
        f"{dico.to_prompt_json()}\n\n"
        "BESOIN METIER A ANALYSER :\n"
        f'"""{description_metier.strip()}"""\n\n'
        "Produis la specification de rapport au format JSON."
    )


CONSIGNES_CORRECTION = """\
CORRECTION DEMANDEE
Ta specification precedente (ci-dessous) a ete refusee par les controles automatiques.
Corrige-la en respectant toutes les REGLES STRICTES :
- remplace chaque cle ou champ fautif par une cle valide du DICTIONNAIRE (les cles
  valides les plus proches sont proposees plus bas) ;
- si une dimension n'existe pas dans le modele cible, choisis une dimension presente
  dans le modele ou retire le visuel concerne ;
- garde tout ce qui etait correct ; ne change pas le sens du besoin.
Reponds par la specification COMPLETE corrigee, au meme format JSON.
"""


def construire_prompt_correction(
    description_metier: str,
    dico: DataDictionary,
    *,
    spec_precedente: str,
    problemes: list[str],
    suggestions: list[str],
) -> str:
    """Prompt d'un tour de correction : prompt initial + spec refusee + problemes."""
    lignes_problemes = "\n".join(f"- {p}" for p in problemes)
    lignes_suggestions = "\n".join(f"- {s}" for s in suggestions) or "- (aucune)"
    return (
        f"{construire_prompt(description_metier, dico)}\n\n"
        f"{CONSIGNES_CORRECTION}\n"
        "SPECIFICATION PRECEDENTE (refusee) :\n"
        f"{spec_precedente}\n\n"
        "PROBLEMES DETECTES :\n"
        f"{lignes_problemes}\n\n"
        "CLES VALIDES PROCHES :\n"
        f"{lignes_suggestions}\n"
    )
