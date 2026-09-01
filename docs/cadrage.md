# Cadrage — AutoReport (POC)

## But

À partir d'un besoin métier en français, produire automatiquement une **première
ébauche** de rapport Power BI (couche PBIR) à déposer dans un projet Power BI
existant. Ce n'est pas un remplacement de Power BI : l'équipe Power BI relit et
publie.

## Ce que le pipeline fait / ne fait pas

| Fait | Ne fait pas |
| --- | --- |
| Comprendre le besoin (KPIs, dimensions, filtres, visuels) | Créer ou modifier le modèle sémantique |
| Valider chaque champ contre le dictionnaire | Se connecter aux sources (SharePoint, Oracle, lakehouse…) |
| Réconcilier les concepts avec les vrais noms de colonnes du modèle | Télécharger la moindre donnée |
| Générer un dossier `<Nom>.Report/` (PBIR) + une trace lisible | Publier vers Power BI Service |

Le **modèle sémantique est ouvert manuellement** dans Power BI Desktop par
l'équipe. Import, DirectQuery ou Direct Lake : indifférent pour la couche rapport.

## Périmètre de ce POC (2 semaines, solo)

Inclus :
- dataset public **Telco Customer Churn (IBM)**, francisé (colonnes + valeurs) par
  `scripts/franciser_dataset.py` pour refléter les datasets réels de l'équipe ;
- dictionnaire de données FR : concepts canoniques + `alias` + `synonymes` + DAX ;
- extraction IA (Gemini / Google AI Studio) : sortie structurée (JSON schema strict),
  libellés en français, garde-fou contre le dictionnaire ;
- réconciliation concept ↔ nom de colonne réel (exact → normalisé → approché), avec
  signalement des non-trouvés / ambiguïtés / collisions ;
- 2-3 templates PBIR paramétrables (carte KPI, bar chart, line chart) + assemblage
  du dossier `<Nom>.Report/` ;
- ouverture manuelle dans Power BI Desktop = la démo.

Exclus (à mentionner au manager) :
- publication automatique vers Power BI Service (Pro/PPU/Fabric requis) ;
- génération JSON PBIR totalement libre par le LLM (trop fragile) ;
- génération / gestion du modèle sémantique et de ses connexions ;
- RLS, gouvernance, hébergement serveur.

## Choix techniques

| Sujet | Choix | Note |
| --- | --- | --- |
| Langage | Python 3.11+ | script CLI, pas de framework web |
| LLM | **Gemini via Google AI Studio** (`google-genai`) | clé `GEMINI_API_KEY` dans `.env` ; remplace l'API Anthropic initialement envisagée |
| Modèle | `gemini-3.6-flash` + chaîne de repli | Google retire les modèles sans préavis (`gemini-2.5-flash` = 404 depuis 2026) et renvoie des 503 en cas de charge : le pipeline bascule automatiquement sur un modèle de secours |
| Sortie LLM | JSON schema strict (Pydantic `RapportSpec`) | + validation contre le dictionnaire |
| Langue | données **et** rapport en français | le CSV Kaggle (anglais) est francisé une fois |
| Découplage dataset | dictionnaire = seul artefact couplé ; `alias` + réconciliation absorbent l'instabilité des noms de colonnes | |
| Rapport | templates PBIR paramétrés | 2-3 templates max |
| Tests | pytest | suite hors-ligne + test `live` optionnel (score de pertinence) |

## Definition of done (POC)

1. `pytest` vert (suite hors-ligne).
2. `python -m nlu` produit, sur les 10 besoins de référence, une spec valide
   (aucune erreur) et une trace lisible en français.
3. `python -m nlu --champs-modele …` réconcilie correctement même quand les colonnes
   du modèle portent d'autres noms (`prix_eur`, `type_contrat`…).
4. `python -m generator …` produit un dossier `<Nom>.Report/` conforme aux schémas
   PBIR Microsoft (vérifié par `scripts/valider_pbir.py`).
5. Ce dossier s'ouvre dans Power BI Desktop sans erreur (validation manuelle).
6. Note d'une page : limites actuelles + prochaines étapes.
