# AutoReport (POC)

[![tests](https://github.com/7-lim/AutoReport/actions/workflows/tests.yml/badge.svg)](https://github.com/7-lim/AutoReport/actions/workflows/tests.yml)

Transformer un **besoin métier écrit en français** en une **première ébauche de
rapport Power BI** (couche PBIR), relue ensuite par l'équipe Power BI.

Cadrage : [docs/cadrage.md](docs/cadrage.md). Flux, dossiers et rôle des fichiers :
[docs/architecture.md](docs/architecture.md). Chiffres d'évaluation :
[docs/evaluation.md](docs/evaluation.md). Déroulé de démonstration :
[docs/demo_script.md](docs/demo_script.md).

## Comment ça marche

Des agents spécialisés se partagent le travail. Le LLM ne fait que choisir des outils
et remplir des champs ; le JSON PBIR est toujours écrit par le code Python, et seuls
les concepts du dictionnaire de données sont acceptés.

```mermaid
flowchart LR
    B["Besoin métier<br/>(français)"] --> A["Analyste<br/>mesures, axes, hypothèses"]
    A --> C["Concepteur<br/>construit la spec par outils"]
    C --> K["Critique<br/>contrôles déterministes<br/>puis une revue LLM"]
    K -->|"correctifs (3 boucles au plus)"| C
    K -->|ok| G["Générateur Python<br/>+ skills"]
    G --> R["Nom.Report/ (PBIR)<br/>+ Nom.trace.md"]
    K -.->|"puis, option --mesures"| M["Agent des mesures<br/>DAX à relire"]
    M -.-> D[("Power BI Desktop<br/>MCP, lecture seule")]
```

Déroulé d'une exécution (l'orchestrateur tient l'état partagé, le budget d'appels
`AUTOREPORT_MAX_APPELS` et les conditions d'arrêt) :

```mermaid
sequenceDiagram
    actor U as Utilisateur
    participant O as Orchestrateur
    participant A as Analyste
    participant C as Concepteur
    participant K as Critique
    participant L as LLM (Groq, secours Gemini)
    participant G as Générateur

    U->>O: besoin en français
    O->>A: analyser le besoin
    A->>L: 1 appel, sortie structurée
    L-->>A: mesures, axes, ambiguïtés
    A-->>O: analyse + hypothèses (ou questions à l'utilisateur)
    loop 3 boucles au plus
        O->>C: construire, ou corriger, la spec
        C->>L: appels d'outils
        L-->>C: ajouter_visuel, ajouter_filtre, terminer...
        C-->>O: spec du rapport
        O->>K: critiquer la spec
        K->>G: génération d'essai + schémas PBIR
        G-->>K: ok, ou erreurs
        opt contrôles ok, revue pas encore faite
            K->>L: revue LLM (une seule fois)
            L-->>K: remarques retenues
        end
        K-->>O: ok, ou correctifs concrets
    end
    O->>G: générer le rapport final
    G-->>U: Nom.Report/ + Nom.trace.md
```

Extrait réel de la section « Étapes de l'agent » d'une trace (besoin : « Quelle part de
nos clients est en contrat mensuel, selon le mode de paiement ? », avec `--mesures` et
validation sur Power BI Desktop) :

```text
2. analyste · analyser_besoin → mesures : nb_clients ; axes : mode_paiement, contrat ; 0 ambiguite(s)
3. concepteur · valeurs_dimension('contrat') → Mensuel, Un an, Deux ans
4. concepteur · ajouter_filtre → ok : filtre 1 = contrat egal Mensuel
5. concepteur · ajouter_visuel → ok : visuel 1 = bar_chart(nb_clients par mode_paiement)
6. concepteur · terminer → 1 visuel(s), 1 filtre(s)
7. critique · valider_spec + couverture + regles_conception → 1 correctif(s)
8. orchestrateur · renvoi au concepteur → 1 correctif(s)
9. concepteur · retirer_visuel → ok : visuel 1 retire (bar_chart(nb_clients par mode_paiement)) ; les suivants sont renumerotes
10. concepteur · ajouter_visuel → ok : visuel 1 = bar_chart(nb_clients par contrat / mode_paiement)
11. concepteur · terminer → 1 visuel(s), 1 filtre(s)
12. critique · valider_spec + couverture + regles_conception + generation + schemas_pbir → ok
14. mesures · proposer_mesures → 1 proposition(s) : part_clients_contrat_mensuel ; controles ok
15. mesures · valider_dax → 1 mesure(s) validee(s) sur le modele, 0 en erreur
```

Et la mesure proposée, à relire avant de la créer dans le modèle
(`Nom.mesures_proposees.md`) :

```dax
Part des clients en contrat mensuel =
DIVIDE(CALCULATE(COUNTROWS('Clients'), 'Clients'[contrat] = "Mensuel"), [Nombre de clients])
```

## État d'avancement

| Brique | État |
| --- | --- |
| Dataset Telco francisé (`scripts/franciser_dataset.py` → `data/telco_churn_fr.csv`) | fait |
| Dictionnaire de données FR : concepts + `alias` + `synonymes` + DAX (`data_dictionary/`) | fait |
| Jeu de test : 10 besoins métier + specs attendues (`tests/fixtures/`) | fait |
| Compréhension IA : prompt FR + schéma strict + validation (`nlu/`) | fait |
| Extraction LLM multi-fournisseurs : Groq (principal), Gemini (secours), via Pydantic AI (`nlu/llm.py`) | fait |
| Boucle d'auto-correction de la spec (`nlu/correction.py`, `--corriger`) | fait |
| Mode agent : Concepteur + Critique (`agents/`, mode par défaut) | fait |
| Mode modification d'un rapport existant (`--modifier`, `generator/lecture.py`) | fait |
| Agent des mesures : DAX proposé pour les KPI absents du dictionnaire (`--mesures`, `agents/mesures.py`), modèles à une ou plusieurs tables | fait |
| Validation de ce DAX sur le modèle ouvert dans Power BI Desktop (serveur MCP, `--modele-desktop`) | fait, testé sur Power BI Desktop (2026-12-28) |
| Réconciliation concept ↔ nom de colonne réel (`nlu/binding.py`) | fait |
| Templates PBIR + génération du dossier `<Nom>.Report/` (`generator/`) | fait |
| Conformité aux schémas PBIR Microsoft (`scripts/valider_pbir.py`) | vérifiée |
| Ouverture dans Power BI Desktop (fixture 1, 2 visuels, vraies valeurs) | vérifiée |
| Modèle sémantique TelecomChurn multi-table (clients, usage, operateurs + relations) | fait |
| Évaluation du mode agent sur TelecomChurn (8 besoins, `--jeu telecomchurn`) | 8/8, pertinence 1,00 / 1,00 / 1,00 |
| Modèle Power BI lu directement, sans dictionnaire JSON (`--modele-semantique`, `--jeu telecomchurn-modele`) | 8/8, pertinence 0,92 / 1,00 / 1,00 |
| Génération avec dictionnaire JSON personnalisé (`--dictionnaire`) | fait |
| Projections PBIR multi-tables avec entités réelles | fait |
| Intégration continue : suite de tests sans réseau à chaque push (GitHub Actions) | fait |
| Interface web (Streamlit, `python -m interface`) : générer, modifier, évaluer, construire un dictionnaire | fait |

## Installation

```bash
python -m venv .venv
.venv\Scripts\Activate.ps1        # Windows PowerShell
pip install -r requirements.txt
copy .env.example .env            # puis coller GROQ_API_KEY (et GEMINI_API_KEY en secours)
python scripts/franciser_dataset.py   # génère data/telco_churn_fr.csv
```

Clés (paliers gratuits) : Groq https://console.groq.com/keys, Gemini
https://aistudio.google.com/apikey. Modèle principal et secours : `AUTOREPORT_MODELE`,
`AUTOREPORT_MODELES_SECOURS` (voir `.env.example`). Quand un modèle est hors quota,
saturé ou trop lent (90 s), le suivant prend le relais ; la trace indique quel
fournisseur et quel modèle ont répondu.

## Utilisation

### Interface web (sans commande)

```bash
python -m interface        # ouvre http://localhost:8501 dans le navigateur
```

| Page | Ce qu'elle fait |
| --- | --- |
| Nouveau rapport | Choisir un dictionnaire (Telco, TelecomChurn, ou un dictionnaire construit), écrire le besoin ou cliquer un exemple, générer. Les questions de l'Analyste s'affichent en boutons, les étapes de l'agent au fil de l'eau ; ensuite la trace, la spec, les mesures proposées et le `.Report` en zip. |
| Modifier un rapport | Choisir un rapport de `out/`, écrire la modification ; l'ancienne version est gardée en `.Report.bak`. |
| Évaluation | Rejouer les évaluations (aucun appel) et voir les scores par besoin face aux références. |
| Dictionnaire | Déposer des CSV (et/ou un dossier `.SemanticModel`) pour construire un dictionnaire, réutilisable aussitôt. |

La page appelle les mêmes fonctions que la ligne de commande (mêmes agents, même
budget, mêmes contrôles) ; elle n'écoute que sur `localhost` et n'affiche jamais les
clés, seulement leur présence. Les rapports produits vont dans `out/interface/`.

### Ligne de commande

```bash
# Appel LLM sur une fixture (clé GROQ_API_KEY ou GEMINI_API_KEY requise) :
python -m nlu --fixture 1

# Appel réel sur un besoin libre :
python -m nlu "Taux de résiliation par type de contrat, avec le revenu mensuel moyen."

# Réconciliation avec les vrais noms de colonnes du modèle ouvert :
python -m nlu --fixture 1 --champs-modele data/telco_churn_fr.csv
python -m nlu --fixture 1 --champs-modele "type_contrat,churn_rate,arpu_mensuel"
```

Sortie : trace lisible (KPIs / dimensions / filtres / visuels), spec JSON,
réconciliation éventuelle, rapport de validation.

### Tout vérifier en une commande

```bash
python scripts/verifier.py                   # étapes gratuites : aucun appel LLM (~4 min)
python scripts/verifier.py --live 2          # + 2 besoins de bout en bout, vrais appels (~10)
python scripts/verifier.py --desktop teleco  # + DAX des mesures validé sur Power BI Desktop
```

Du contrôle le moins cher au plus cher :

| Étape | Ce qui est vérifié | Coût |
| --- | --- | --- |
| 1 | Suite `pytest` (LLM simulé) | 0 appel |
| 2 | Schémas PBIR Microsoft sur les fixtures (`-m pbir_schema`) | 0 appel (schémas téléchargés une fois) |
| 3 | Rejeu de toutes les évaluations (pipeline, correction, agent, agent TelecomChurn au dictionnaire et au modèle lu directement, modification, mesures), chacune comparée à son score de référence : une baisse est un échec | 0 appel |
| 4 | `--live N` : N besoins en mode agent avec de vrais appels (spec, binding, schémas) | ~5 appels par besoin |
| 5 | `--desktop NOM` : mesures rejouées validées sur le modèle ouvert (`Validate` seulement) | 0 appel LLM |

Les étapes 4 et 5 ne tournent que si les étapes gratuites passent. Compte rendu dans
`out/verification_<date>.md`, code retour 0 si tout passe.

### Générer le rapport PBIR

```bash
python -m generator --fixture 1 --sortie out/
python -m generator "Taux de résiliation par type de contrat" --sortie out/ --nom "Churn contrat"
python -m generator --fixture 1 --sortie out/ --mode pipeline   # une seule extraction, un appel
```

Le mode agent (décrit plus bas) est le défaut : 4 à 10 appels LLM par rapport, pour une
meilleure pertinence sur les 10 besoins de test (0,93 / 1,00 / 1,00 contre 0,78 / 0,90 /
0,60 en pipeline, `docs/evaluation.md`). `--mode pipeline` garde l'ancien chemin en une
extraction, utile quand le quota du jour est presque épuisé.

Produit `out/<Nom>.Report/` (couche rapport PBIR) + `out/<Nom>.trace.md`. Placer ce
dossier à côté de `<modèle>.SemanticModel/`, puis ouvrir
`out/<Nom>.Report/definition.pbir` dans Power BI Desktop.

Boucle d'auto-correction du mode pipeline (désactivée par défaut ; `--corriger` choisit le pipeline si `--mode` est omis) : si la spec cite une clé absente du
dictionnaire, ou une dimension absente du modèle (`--champs-modele`), le LLM reçoit la
spec refusée, chaque problème et les clés valides les plus proches, puis la corrige
(3 tours au plus, extraction comprise, dans le budget `AUTOREPORT_MAX_APPELS`). La
trace gagne les sections « Boucle de correction » et « Budget ».

```bash
python -m generator --fixture 1 --sortie out/ --corriger --champs-modele data/telco_churn_fr.csv
python -m nlu --fixture 1 --corriger --max-tours 2
```

Mode agent (le défaut ; le pipeline reste disponible avec `--mode pipeline`) : un agent Concepteur construit la
spec par outils (index compact du dictionnaire, `rechercher_dictionnaire`,
`charger_skill`, `ajouter_visuel`, `ajouter_filtre`…), puis un Critique fait les contrôles
déterministes (`valider_spec`, règles de conception, binding, génération d'essai,
schémas PBIR) et lui renvoie des correctifs concrets, 3 boucles au plus, dans le budget
`AUTOREPORT_MAX_APPELS`. Le LLM n'écrit jamais de JSON PBIR. La trace gagne les sections
« Étapes de l'agent », « Boucles de correction » et « Budget ».

```bash
python -m generator --fixture 1 --sortie out/ --sans-questions
python -m generator "Taux de resiliation par type de contrat" --sortie out/ --sans-schemas-pbir
```

### Lire le modèle Power BI directement (sans dictionnaire)

```bash
python -m generator "Taux de résiliation par opérateur" --sortie out/ \
    --modele-semantique demo-autoReport2/TelecomChurn.SemanticModel
# facultatif : les CSV source, profilés localement, pour les types et les valeurs
python -m generator "..." --sortie out/ --modele-semantique <Nom>.SemanticModel \
    --csv clients=data/telecom_clients.csv --csv operateurs=data/telecom_operateurs.csv
```

Le dossier `<Nom>.SemanticModel` (TMDL) devient la source de vérité, sans fichier JSON à
tenir à jour : tables, colonnes et types, mesures (nom réel, DAX, format), relations,
et ce que l'équipe a écrit dans le modèle : descriptions (`///`) et synonymes Q&A. Aucun
appel LLM, aucune donnée lue : seule la structure du modèle. Les objets masqués et les
tables de dates automatiques sont ignorés ; le nom du modèle et les champs du binding
viennent du modèle. Les valeurs des colonnes (ex. « Mensuel » pour un filtre) ne sont
pas dans le modèle : `--csv` les ajoute. Pour de meilleurs résultats sur des besoins
vagues, décrire mesures et colonnes et ajouter des synonymes dans Power BI.
Le dictionnaire JSON (`--dictionnaire`) reste possible. L'interface web propose les
dossiers `.SemanticModel` du projet comme sources.

### Modifier un rapport généré

`--modifier` relit un dossier `<Nom>.Report/` en spec (`generator/lecture.py`), fait
appliquer la demande par les agents (Concepteur + Critique, sans Analyste ni revue
LLM : 2 à 4 appels), puis régénère le rapport dans le même dossier. L'ancienne version
est copiée dans `<Nom>.Report.bak/` et la trace commence par une section
« Modifications » (visuels modifiés, ajoutés ou retirés, filtres). Le Critique ne
renvoie que les problèmes nouveaux : le reste du rapport n'est pas retouché.

```bash
python -m generator --modifier out/churn_contrat.Report "transforme le bar chart en line chart"
python -m generator --modifier out/churn_contrat.Report "limite le rapport aux clients seniors" --champs-modele data/telco_churn_fr.csv
```

Ce que la relecture ne comprend pas (visuel d'un type non géré, champ absent du
dictionnaire, filtre manuel de l'ancienne trace) arrête la commande, car la
régénération le perdrait ; `--forcer` continue sans ces éléments et les liste dans la
trace. Les positions des visuels sont recalculées par `mise_en_page`.

### Proposer les mesures manquantes

Quand le besoin demande un KPI que le dictionnaire n'a pas (« part des contrats
mensuels », « taux d'adoption de la fibre »), `--mesures` fait écrire son DAX par
l'agent des mesures, après le rapport. Les propositions vont dans
`<Nom>.mesures_proposees.md`, à relire par l'équipe Power BI : elles ne sont jamais
utilisées par le rapport ni créées dans le modèle. Chaque proposition passe d'abord des
contrôles gratuits (colonnes et mesures du dictionnaire, valeurs stockées, `DIVIDE`
pour un taux, pas d'axe d'analyse déguisé en mesure, pas de doublon d'une mesure
existante) ; une erreur déclenche une correction. Budget à part :
`AUTOREPORT_MAX_APPELS_MESURES` (3 par défaut, en général 1 appel).

Avec un modèle à plusieurs tables (dictionnaire v3, `--dictionnaire`), l'agent voit les
colonnes de chaque table et les relations, qualifie chaque colonne par sa propre table
(`'usage'[data_used]`) et indique la table où créer la mesure ; les contrôles refusent
une colonne citée avec la mauvaise table et indiquent la bonne. Un modèle à une table
garde exactement le même prompt.

```bash
python -m generator "Part des contrats mensuels selon le mode de paiement" --sortie out/ --mesures
python -m generator --fixture 1 --sortie out/ --mesures --modele-desktop telco
```

`--modele-desktop <nom du fichier ouvert>` (ou `auto`) valide en plus le DAX sur le
modèle ouvert dans Power BI Desktop, par le serveur MCP Power BI Modeling de Microsoft
(`@microsoft/powerbi-modeling-mcp`, Node.js requis, Windows) :

- le serveur tourne toujours en `--readonly` ; Python n'appelle que trois opérations
  (lister les instances locales, s'y connecter, valider une requête) et le LLM ne voit
  pas ses outils ;
- l'opération `Validate` analyse la requête sans l'exécuter : aucune donnée ne revient,
  seul le message d'erreur est renvoyé au LLM pour correction ;
- la licence du serveur (https://go.microsoft.com/fwlink/?LinkId=2381247) est à lire et
  à accepter **vous-même** (`PBI_MODELING_MCP_ACCEPT_EULA=true` dans `.env`) ;
  AutoReport ne l'accepte jamais à votre place. Sans elle, sans Node.js ou sans Desktop
  ouvert, les propositions sont simplement marquées « non validée sur le modèle ».

Pour un modèle différent, fournir son dictionnaire et son nom PBIP :

```powershell
python -m generator `
  "Analysez le taux de resiliation et la consommation moyenne de donnees par operateur telecom." `
  --dictionnaire "out/telecom_churn_dictionary.draft.json" `
  --sortie "demo-autoReport2" `
  --nom "Analyse churn telecom" `
  --modele TelecomChurn
```

Le texte métier doit correspondre aux concepts présents dans le dictionnaire utilisé.
Les fixtures historiques concernent le modèle Telco et ne sont pas interchangeables
avec le modèle TelecomChurn.

### Construire un dictionnaire depuis un modèle ou des CSV

Le constructeur lit un modèle sémantique TMDL, ses CSV de profilage facultatifs,
ou un jeu de CSV sans modèle. Il produit un brouillon JSON et un rapport de contrôle :

```bash
python -m dictionary_builder --modele demo-autoReport/Teleco.SemanticModel `
  --sortie out/ --nom telco

python -m dictionary_builder `
  --modele demo-autoReport2/TelecomChurn.SemanticModel `
  --csv clients=data/telecom_clients.csv `
  --csv usage=data/telecom_usage.csv `
  --csv operateurs=data/telecom_operateurs.csv `
  --sortie out/ --nom telecom_churn --langue-donnees en

python -m dictionary_builder --csv clients=data/clients.csv `
  --sortie out/ --nom clients --langue-donnees en
```

Les fichiers `*_dictionary.draft.json` et `*_dictionary.rapport.md` sont destinés
à une relecture humaine avant utilisation dans le pipeline NLU.

### Evaluer la qualité du dictionnaire généré

Le scoreur compare un dictionnaire généré à une référence de référence (par défaut
`data_dictionary/telco_dictionary.json`) et mesure la couverture des dimensions,
des mesures et des tables :

```bash
python scripts/score_dictionnaire.py --draft out/telco_dictionary.draft.json
python scripts/score_dictionnaire.py --draft out/telco_dictionary.draft.json --reference data_dictionary/telco_dictionary.json --json
```

Le script retourne un score global entre 0 et 1 et signale les concepts manquants
ou en trop. Il sert de garde-fou avant de passer à l'étape suivante du pipeline.

Vérifier la conformité aux schémas Microsoft (optionnel, réseau + `jsonschema`) :

```bash
python scripts/valider_pbir.py out/<Nom>.Report
```

## Tests

```bash
pytest                 # suite de tests (LLM simulé, aucun appel réseau)
pytest -m live tests/test_llm_live.py   # 1 appel réel par fournisseur + 1 extraction Groq
pytest -m live         # + score de pertinence sur 10 vrais appels (clés requises)
python scripts/evaluer_agent.py --mode pipeline   # évaluation sur les 10 besoins, rejouée sans réseau
python scripts/evaluer_agent.py --mode agent      # idem pour le mode agent
python scripts/evaluer_agent.py --mode agent --jeu telecomchurn   # 8 besoins sur le modèle à plusieurs tables
python scripts/evaluer_agent.py --mode modification   # 6 demandes de modification, rejouées
python scripts/evaluer_agent.py --mode mesures        # agent des mesures, 8 cas rejoués (3 sur plusieurs tables)
AUTOREPORT_TEST_MCP_DESKTOP=auto pytest -m mcp_powerbi   # DAX validé sur un vrai Power BI Desktop
pytest -m live tests/test_agents_live.py          # un run agent réel (besoin 1, ~5 appels Groq)
PBIR_SCHEMA_VALIDATION=1 pytest -m pbir_schema   # conformité PBIR (réseau + jsonschema)
```

Quotas gratuits (décembre 2026) : Groq ~100 requêtes/jour et 8 000 jetons/minute par
modèle ; Gemini **20 requêtes/jour et par modèle**. Harnais d'évaluation, enregistrements,
chiffres de référence et historique des mesures Gemini :
[docs/evaluation.md](docs/evaluation.md).

## Principe de conception

Le **dictionnaire de données** est spécifique à un modèle sémantique. Un même
dictionnaire peut alimenter plusieurs rapports sur ce modèle ; changer de modèle
implique de fournir ou reconstruire son dictionnaire approuvé. Le code, les
skills et le générateur restent génériques.

- Le LLM raisonne sur des **clés canoniques** et ne peut produire que des champs du
  dictionnaire (garde-fou anti-hallucination).
- Les **noms techniques réels varient** d'une table à l'autre (`prix` vs `prix_eur`…).
  Chaque concept liste ses `alias` ; `nlu/binding.py` rapproche les colonnes du
  modèle ouvert des concepts (exact → normalisé → approché) et signale les
  non-trouvés, ambiguïtés et collisions.
- Chaque type de visuel est un **skill** (`skills/<type>/` : `SKILL.md`,
  `template.json`, `tool.py`). Ajouter un type = un dossier + une valeur de
  `TypeVisuel` (voir `skills/README.md`).
- Le pipeline **ne télécharge aucune donnée** et **ne gère aucune connexion** : le
  modèle sémantique est ouvert manuellement dans Power BI Desktop. Seule exception, sur
  demande (`--modele-desktop`) : une connexion locale, en lecture seule, au modèle déjà
  ouvert, pour valider du DAX sans lire de données.

## Démo multi-table TelecomChurn

Le modèle de démonstration `demo-autoReport2/TelecomChurn.pbip` contient les tables
`clients`, `usage` et `operateurs`, avec les relations :

```text
usage.customer_id -> clients.customer_id
clients.telecom_partner -> operateurs.telecom_partner
```

Le constructeur ignore les tables système cachées générées automatiquement par
Power BI pour les dates et accepte le TMDL avec les CSV afin de combiner mesures,
relations, valeurs et contrôles de qualité.

`python scripts/evaluer_agent.py --mode agent --jeu telecomchurn` rejoue 8 besoins sur ce
modèle (dictionnaire `tests/fixtures/dictionnaire_multi_tables.json`) : 8/8 specs
valides, binding et schémas PBIR conformes, pertinence 1,00 / 1,00 / 1,00, 33 appels
enregistrés. Les visuels prennent l'axe dans la table `operateurs` et les mesures dans
`clients`, à travers les relations du modèle (`docs/evaluation.md`).

Les visualisations supportées sont `carte_kpi`, `bar_chart`, `line_chart`, `table`,
`matrix`, `slicer`, `donut`, `scatter` et `combo` (un skill chacun dans `skills/`).
Le type est choisi selon la demande métier (règle « Choix des visuels », assemblée
par le skill `choix_visuel`) ; un nouveau type demande un dossier de skill et une
valeur de `TypeVisuel` (voir `skills/README.md`).
