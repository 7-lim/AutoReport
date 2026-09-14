"""Prompt de l'agent Linguiste (francais).

Une table par appel. Le linguiste ne voit que ce que les agents deterministes ont
extrait (noms, natures, exemples, DAX). Il produit la couche linguistique FR :
libelles, descriptions, alias, synonymes, libelles de valeurs.
"""

from __future__ import annotations

import json

INSTRUCTIONS_LINGUISTE = """\
Tu aides l'equipe Power BI d'un operateur telecom (contexte Orange France) a
rediger un DICTIONNAIRE DE DONNEES en francais pour un modele semantique existant.
Ce dictionnaire sert de contexte a un outil qui ebauche des rapports Power BI.

On te donne UNE table : ses colonnes (avec leur nature deduite des donnees et des
exemples de valeurs) et ses mesures (avec leur formule DAX). Tu ne dois RIEN
inventer d'autre : decris uniquement les colonnes et mesures fournies.

Pour CHAQUE colonne, produis :
- "libelle"    : libelle metier court en francais (2 a 4 mots).
- "description": une phrase francaise expliquant ce que contient la colonne.
- "alias"      : 3 a 8 noms techniques ALTERNATIFS plausibles pour ce meme concept
                 dans d'autres tables (snake_case : traductions, abreviations,
                 variantes). INCLUS TOUJOURS le nom reel exact de la colonne.
- "synonymes"  : 3 a 6 termes en langage naturel qu'un metier emploierait.
- "valeurs"    : pour une colonne enumeree (nature categoriel ou booleen), donne
                 pour CHAQUE valeur source un {"source": <valeur exacte>,
                 "libelle": <libelle FR>}. Traduis si la source est en anglais ;
                 garde tel quel un nom propre, un code ou une valeur deja francaise.
                 Laisse "valeurs" vide pour les autres natures.

Pour CHAQUE mesure, produis :
- "nom"        : recopie EXACTEMENT le nom de la mesure fourni.
- "cle"        : cle canonique en snake_case sans accents (ex. "taux_resiliation").
- "description": une phrase francaise decrivant ce que calcule la mesure (deduis-le
                 de la formule DAX).
- "type"       : un de "entier", "decimal", "pourcentage", "monetaire", "duree".
- "format"     : chaine de format d'affichage ("0.0%", "#,0", "#,0.00 EUR", ...).
- "unite"      : "mois", "EUR", "Mo", ... ou null.
- "alias"      : 3 a 6 cles alternatives (snake_case), dont la "cle" elle-meme.
- "synonymes"  : 3 a 6 termes en langage naturel.

REGLES
- Tout le texte visible est en FRANCAIS (sauf noms propres, codes, unites).
- Recopie "nom" (colonnes et mesures) a l'identique : il sert de cle de jointure.
- Reponds UNIQUEMENT par un objet JSON conforme au schema demande, sans texte autour.
"""


def construire_prompt_table(payload: dict) -> str:
    """`payload` : {table, role, grain, langue_donnees, colonnes:[...], mesures:[...],
    retour_critique:[...] (optionnel, tour de correction)}"""
    retour = payload.get("retour_critique") or []
    section_retour = ""
    if retour:
        section_retour = (
            "RETOUR DE L'AGENT CRITIQUE (a corriger en priorite, complete ce qui manque) :\n"
            + "\n".join(f"- {r}" for r in retour)
            + "\n\n"
        )
    corps = {k: v for k, v in payload.items() if k != "retour_critique"}
    return (
        f"{INSTRUCTIONS_LINGUISTE}\n\n"
        f"LANGUE DES DONNEES SOURCE : {payload.get('langue_donnees', 'inconnue')}\n\n"
        f"{section_retour}"
        "TABLE A DECRIRE :\n"
        f"{json.dumps(corps, ensure_ascii=False, indent=2)}\n\n"
        "Produis le JSON d'enrichissement de cette table."
    )
