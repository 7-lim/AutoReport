# AutoReport — guide de projet pour Claude Code

## Contexte

POC (projet de fin d'études / mission entreprise) : transformer une description
métier en langage naturel en rapport Power BI généré automatiquement. L'entreprise
travaille principalement sur des données télécom (contexte Orange France). Ce n'est
pas un remplacement de Power BI, mais une automatisation de la première ébauche d'un
rapport, avant relecture et publication par l'équipe Power BI.

Deadline : démonstration au manager dans 2 semaines. Le périmètre ci-dessous est
volontairement réduit pour être réalisable en solo dans ce délai.

## Objectif du POC

À partir d'un besoin métier écrit en langage naturel **en français**, identifier les
KPIs, dimensions, filtres et visualisations pertinents, puis générer automatiquement
les éléments d'un rapport Power BI ouvrable dans Power BI Desktop. **Le rapport
généré (titres, KPIs, légendes) doit être en français**, même si le dataset source
est en anglais.

## Contraintes connues (important)

- **Licence Power BI** : compte Power BI Desktop gratuit, pas de Pro/PPU/Fabric.
  Pas de publication automatique vers un workspace Power BI Service via API pour
  l'instant (nécessite Pro au minimum). Le pipeline s'arrête à la génération d'un
  fichier PBIP/PBIX local ouvert manuellement dans Power BI Desktop. Publication API :
  notée comme évolution future.
- **Exécution locale** uniquement pour l'instant. Hébergement serveur possible plus
  tard si le manager valide le travail.
- **Usage actuel** : un seul utilisateur (vous) teste et développe. Objectif à moyen
  terme : qu'un membre de l'équipe Power BI teste le pipeline sur un vrai dataset de
  l'entreprise. Conséquence de conception : **rien dans le code de compréhension IA,
  des templates ou du générateur ne doit dépendre du dataset choisi.** Le seul
  artefact spécifique au dataset est le dictionnaire de données (fichier de config).
  Remplacer le dataset public par un dataset réel de l'entreprise doit se faire en
  remplaçant ce fichier, pas en réécrivant la logique du pipeline.
- **À vérifier avant de commencer (risque technique n°1)** : ouvrir Power BI Desktop,
  aller dans Fichier > Options et paramètres > Options > Fonctionnalités en
  préversion, et vérifier que l'option "Store reports using enhanced metadata format
  (PBIR)" est disponible et activable. Toute l'architecture de génération repose sur
  ce format. Si l'option n'existe pas, mettre à jour Power BI Desktop avant de
  continuer.

## Dataset du POC

Dataset public retenu : **Telco Customer Churn (IBM)**, disponible sur Kaggle :
https://www.kaggle.com/datasets/blastchar/telco-customer-churn
Fichier : `WA_Fn-UseC_-Telco-Customer-Churn.csv` (~7043 clients d'une entreprise
télécom fictive en Californie). Secteur proche du métier réel de l'entreprise
(télécom), bon terrain pour des KPIs réalistes : taux de churn, revenu moyen par
client (ARPU), répartition par type de contrat, adoption de services.

**Données en français.** Les datasets réels de l'équipe Power BI sont en français
(noms de colonnes *et* valeurs), et les rapports sont produits en français. Le CSV
Kaggle est en anglais : on le francise une fois pour toutes avec
`scripts/franciser_dataset.py`, qui écrit `data/telco_churn_fr.csv` (colonnes +
valeurs FR). C'est ce fichier francisé qui sert de dataset du POC.

**Instabilité des noms de colonnes.** Un même concept métier n'a pas le même nom
technique d'une table à l'autre (ex. `charges_mensuelles` vs `prix` vs `prix_eur`).
Le dictionnaire liste donc, pour chaque concept, ses `alias` connus, et une couche
de **réconciliation** (`nlu/binding.py`) rapproche les colonnes réelles du modèle
ouvert des concepts canoniques (exact → normalisé → approché), en signalant les
concepts non trouvés, les rapprochements approchés, les ambiguïtés et les
collisions.

Colonnes du dataset francisé (`data/telco_churn_fr.csv`) :
`id_client, genre, senior, partenaire, personnes_a_charge, anciennete_mois,
service_telephonique, lignes_multiples, service_internet, securite_en_ligne,
sauvegarde_en_ligne, protection_appareil, support_technique, streaming_tv,
streaming_films, contrat, facturation_dematerialisee, mode_paiement,
charges_mensuelles, charges_totales, resiliation`.

Si un autre dataset (public ou réel) est utilisé plus tard, seul le dictionnaire de
données change (voir contrainte de conception ci-dessus).

## Non-objectifs (à ne pas construire dans ce POC)

- Ne remplace pas Power BI ni ses connecteurs de données, sa gouvernance, ses
  permissions au niveau ligne (RLS).
- Pas de publication automatique vers un workspace Power BI Service (bloqué par la
  licence actuelle).
- Pas de génération JSON PBIR totalement libre par le LLM — trop fragile pour 2
  semaines. On part sur une bibliothèque de templates paramétrables.

## Architecture

Le pipeline produit **uniquement la couche rapport** d'un projet PBIP. Le **modèle
sémantique** (tables, mesures, et surtout la connexion aux sources : SharePoint,
dossiers partagés, base Oracle, lakehouse) est ouvert **manuellement** dans Power BI
Desktop par l'équipe Power BI. Le pipeline ne télécharge aucune donnée et ne gère
aucune connexion — import, DirectQuery ou Direct Lake sont invisibles pour la
couche rapport.

1. **Dictionnaire de données** — fichier JSON décrivant la *surface interrogeable*
   d'un modèle sémantique existant : mesures et dimensions, **en français** (nom
   technique canonique + `alias` connus + libellé métier + description + type +
   DAX de référence). Sert de contexte à l'IA (anti-hallucination) et de référentiel
   pour la réconciliation. **Seul fichier à remplacer pour changer de dataset.**
2. **Modèle sémantique Power BI** — *prérequis*, pas une sortie du pipeline. Pour la
   démo : petit modèle Telco jeté, construit une fois depuis `data/telco_churn_fr.csv`
   (voir `docs/powerbi_setup.md`). En réel : le modèle de l'équipe, ouvert tel quel.
3. **Compréhension IA** — appel LLM (Gemini via Google AI Studio) avec sortie
   structurée (JSON schema) qui extrait KPIs, dimensions, filtres et type de visuel à
   partir de la description métier + le dictionnaire. Garde-fou : tout champ extrait
   doit exister dans le dictionnaire. Sortie textuelle (titres, libellés) en français.
4. **Réconciliation** — rapproche les cles canoniques de la spec des vrais noms de
   colonnes/mesures du modèle ouvert (`nlu/binding.py`). La spec est ré-exprimée avec
   les noms réels avant génération. Concepts non trouvés / ambigus → signalés.
5. **Génération du rapport** — sélection et paramétrage de 2-3 templates PBIR (carte
   KPI, bar chart, line chart), assemblage du dossier `<Nom>.Report/`, textes en
   français, `definition.pbir` pointant vers le modèle ouvert.
6. **Ouverture locale** — le `.Report` généré est déposé dans le PBIP et ouvert dans
   Power BI Desktop. C'est la démo montrée au manager.

*(Publication via API REST Power BI/Fabric : évolution future, hors périmètre tant
qu'il n'y a pas de licence Pro/Fabric.)*

## Dictionnaire de données (état réel)

Le dictionnaire complet est dans `data_dictionary/telco_dictionary.json` (v2, noms
techniques francisés). Structure par entrée :

```json
{
  "dimensions": [
    {
      "champ": "contrat",
      "libelle": "Type de contrat",
      "type": "categoriel",
      "derive": false,
      "alias": ["contrat", "type_contrat", "type_de_contrat", "contract"],
      "synonymes": ["engagement", "duree de contrat"],
      "valeurs": [{"source": "Mensuel", "libelle": "Mensuel"}, {"source": "Un an", "libelle": "Un an"}]
    }
  ],
  "mesures": [
    {
      "cle": "taux_resiliation",
      "nom": "Taux de resiliation",
      "type": "pourcentage",
      "format": "0.0%",
      "colonnes_sources": ["resiliation"],
      "definition_dax": "DIVIDE([Nombre de clients resilies], [Nombre de clients])",
      "alias": ["taux_resiliation", "taux_churn", "churn_rate"],
      "synonymes": ["taux de churn", "taux d'attrition"]
    }
  ]
}
```

- `champ` / `cle` = nom **canonique** (ce que produit l'IA et ce que valide le garde-fou).
- `alias` = noms techniques réels possibles pour ce concept → utilisés par la
  réconciliation, **jamais** envoyés au LLM.
- `synonymes` = termes en langage naturel → aident l'extraction et le matching.
- `derive: true` (ex. `tranche_anciennete`, `nombre_services`) → colonne calculée à
  créer dans le modèle, `definition_dax` fournie.

## Notes techniques importantes (PBIR/PBIP)

- Le format PBIR (Power BI Enhanced Report Format) stocke chaque page/visuel/bookmark
  comme fichier JSON séparé dans un dossier au lieu d'un unique `report.json` opaque
  — c'est ce qui rend la génération programmatique réaliste.
- PBIR est devenu le format par défaut pour les nouveaux rapports dans le service
  Power BI depuis janvier 2026, et dans Power BI Desktop depuis mars 2026. GA prévue
  autour du T3 2026 — techno encore en évolution.
- Structure d'un projet PBIP : dossier `<Report>.Report/definition/` contenant
  `report.json`, `pages/`, un fichier par page et par visuel. Le modèle sémantique
  est stocké séparément en TMDL (`<Model>.SemanticModel/definition/`).
- Référence en cas de doute sur le schéma exact :
  https://learn.microsoft.com/en-us/power-bi/developer/projects/projects-report
- Le test de validation le plus important : Power BI Desktop doit ouvrir le PBIP
  généré sans erreur.

## Stack technique

- Backend : Python 3.11+
- LLM : Gemini via Google AI Studio (SDK `google-genai`), sortie structurée (JSON
  schema strict), prompts et sorties textuelles en français. Clé `GEMINI_API_KEY`
  dans `.env`. Mode hors-ligne (rejeu des fixtures) quand aucune clé n'est fournie.
  *(Décision de session : remplace l'API Anthropic initialement envisagée.)*
- Modèle : `gemini-3.5-flash`, **réflexion désactivée** (`GEMINI_THINKING=0`), avec
  **chaîne de repli automatique** (`gemini-3.6-flash`, `gemini-flash-latest`,
  `gemini-3.7-flash`). Mesuré : ~7,5 s/besoin contre 11–108 s avec `3.6-flash`, pour
  une qualité égale ou meilleure (voir `docs/score_extraction.md`).
- Pièges API à connaître (tous rencontrés le 2026-08-31) :
  - Google **retire des modèles sans préavis** — `gemini-2.5-flash` renvoie 404
    « no longer available to new users ». Ne jamais coder un seul modèle en dur.
  - **503** fréquents en cas de charge → repli sur le modèle suivant, 2 passages.
  - **Quota gratuit : 20 requêtes/jour et par modèle.** Le quota étant *par modèle*,
    la chaîne de repli donne ~80 requêtes/jour. Au-delà : `QuotaEpuiseError`.
  - Avant une démo : `python -m nlu --online --fixture 1` (affiche le modèle
    réellement utilisé) et garder `--offline` comme filet.
- Génération de rapport : templates PBIR paramétrés
- Tests : pytest
- Pas de framework web nécessaire pour le cœur du pipeline — un script CLI suffit ;
  une interface de démo légère peut être branchée en semaine 2 si le temps le permet.

## Structure de repo

```
data/
  WA_Fn-UseC_-Telco-Customer-Churn.csv   # CSV Kaggle (non versionné)
  telco_churn_fr.csv                     # généré par scripts/franciser_dataset.py
data_dictionary/
  telco_dictionary.json   # seul fichier à remplacer pour changer de dataset
scripts/
  franciser_dataset.py    # CSV EN -> CSV FR (colonnes + valeurs)
  valider_pbir.py         # valide un .Report contre les schémas PBIR Microsoft
nlu/                       # extraction IA : prompt, schéma, validation, réconciliation
  binding.py               # concept canonique <-> nom de colonne réel du modèle
templates/                 # templates PBIR (carte_kpi / bar_chart / line_chart)
generator/                 # assemblage du dossier <Nom>.Report/ (couche rapport PBIR)
  assets/CY24SU10.json     # thème de base Microsoft embarqué
tests/fixtures/            # 10 descriptions métier + specs attendus
docs/                      # cadrage.md, demo_script.md, powerbi_setup.md
.env                       # GEMINI_API_KEY (non versionné)
```

## Feuille de route — 2 semaines

**Semaine 1**
- J1 : charger le dataset Telco dans Power BI Desktop (voir instructions ci-dessus),
  vérifier que PBIR est activable, créer les mesures de base, écrire le dictionnaire
  de données en français.
- J2-3 : compréhension IA — prompt d'extraction + schéma JSON + validation contre le
  dictionnaire. Tester sur les 10 exemples de `tests/fixtures/` (voir plus bas).
- J4-5 : génération — 2-3 templates PBIR (carte KPI, bar chart, line chart) et script
  d'assemblage du PBIP.

**Semaine 2**
- J6-7 : intégration bout en bout — description en entrée, PBIP en sortie, ouverture
  et vérification dans Power BI Desktop.
- J8 : tests & validation sur le jeu de fixtures, score de pertinence, corrections.
- J9 : polish — script/interface de démo, trace des KPIs/dimensions/filtres identifiés.
- J10 : préparation démo — répétition, note d'une page sur les limites actuelles
  (licence Pro, dataset réel) et les prochaines étapes.

## État d'avancement

| Étape | État |
| --- | --- |
| Dataset francisé + dictionnaire FR (concepts + `alias` + DAX) | fait |
| 10 fixtures (besoin + spec attendu) | fait |
| NLU : prompt FR, schéma strict, validation, CLI `python -m nlu` | fait |
| Extraction Gemini + mode hors-ligne | fait |
| Réconciliation concept ↔ colonne réelle (`nlu/binding.py`) | fait |
| Génération PBIR : `templates/` + `generator/`, CLI `python -m generator` | fait |
| — conforme aux schémas Microsoft (`scripts/valider_pbir.py`) | vérifié |
| — ouverture dans Power BI Desktop (fixture 1, 2 visuels, vraies valeurs) | vérifié le 2026-09-01 |
| Bout-en-bout réel (besoin inédit → Gemini → PBIR valide) | vérifié |
| Score de pertinence sur les 10 fixtures (J8) | mesuré — `docs/score_extraction.md` |
| Modèle sémantique de démo (Teleco.pbip) : table + 4 mesures de base | fait (voir `docs/premier_rapport_pas_a_pas.md`) |
| — 5 mesures + 2 colonnes calculées restantes (pour les 10 fixtures) | en cours (`docs/powerbi_setup.md`) |
| Filtres écrits en PBIR ; multi-pages | hors périmètre v1 (filtres listés dans la trace) |

## Jeu de test initial (tests/fixtures/)

Dix demandes métier types en français, à utiliser dès le jour 2 pour tester
l'extraction IA (le spec attendu — KPIs/dimensions/filtres/visuel — est à définir en
même temps que le dictionnaire, au jour 1) :

1. Taux de désabonnement par type de contrat, avec le revenu mensuel moyen associé.
2. Évolution du taux de résiliation selon l'ancienneté des clients.
3. Analyse du churn selon le mode de paiement utilisé.
4. Revenu total et charges mensuelles moyennes par type de connexion internet.
5. Taux d'adoption des services de sécurité en ligne et de sauvegarde, par type de contrat.
6. Comparaison du taux de désabonnement entre clients seniors et non-seniors.
7. Impact du nombre de services souscrits sur la fidélité des clients.
8. Suivi des clients en facturation dématérialisée versus facturation papier, et leur taux de résiliation.
9. Répartition des clients avec personnes à charge ou partenaire, et leur revenu mensuel moyen.
10. Vue d'ensemble : nombre total de clients, taux de churn global, revenu mensuel moyen et ancienneté moyenne.

## Convention de travail

- Construire dans l'ordre : ne pas commencer la génération PBIR avant que
  l'extraction IA soit fiable sur le jeu de test.
- Chaque champ utilisé dans un template doit être vérifiable contre le dictionnaire
  de données — jamais de champ codé en dur sans validation.
- Toute génération de rapport produit une trace lisible (KPIs/dimensions/filtres
  utilisés) à côté du fichier PBIP.
- Garder le nombre de templates PBIR à 2-3 pour ce POC.
- Le dictionnaire de données est le seul point de couplage au dataset — le reste du
  code doit rester générique.
- Tous les textes visibles dans le rapport généré (titres, libellés de KPI, légendes)
  sont en français.

## Pour la suite (hors périmètre des 2 semaines, à mentionner au manager)

- Publication automatique vers un workspace Power BI Service via API REST
  (nécessite une licence Pro/PPU/Fabric).
- Test sur un dataset réel de l'entreprise par un membre de l'équipe Power BI — ne
  devrait nécessiter que le remplacement du dictionnaire de données.
- Hébergement du pipeline sur un serveur de l'entreprise si le POC est validé.
