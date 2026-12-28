# Architecture du projet AutoReport

## 1. Vue d'ensemble

AutoReport transforme une demande métier en français en une première maquette de
rapport Power BI. Le pipeline ne construit pas le modèle sémantique et ne se
connecte pas aux données de l'entreprise : il génère uniquement la couche rapport
PBIR, qui sera ouverte à côté d'un modèle Power BI existant.

```text
Besoin métier en français
          |
          v
  nlu/ : extraction structurée par un LLM (Groq, Gemini en secours)
          |
          v
  validation contre data_dictionary/
          |
          v
  binding : concepts canoniques -> noms réels du modèle
          |
          v
  generator/ + skills/ (un skill par type de visuel)
          |
          v
  <Nom>.Report/ + <Nom>.trace.md
          |
          v
  Power BI Desktop + modèle .SemanticModel existant
```

Le dictionnaire de données est le point de couplage avec un dataset. Les prompts,
les validations, les skills et le générateur restent génériques. Il vient de l'une de
deux sources :

- **le modèle Power BI lu directement** (`--modele-semantique <Nom>.SemanticModel`,
  `nlu/modele_semantique.py`) : tables, colonnes, mesures, relations, descriptions et
  synonymes Q&A sont convertis en `DataDictionary`, sans appel LLM ni lecture de
  données ; les champs du binding sont ceux du modèle. Les CSV source (`--csv`),
  facultatifs, sont profilés localement pour les types et les valeurs ;
- **un dictionnaire JSON** (`--dictionnaire`, `data_dictionary/telco_dictionary.json`
  par défaut), éventuellement construit par `dictionary_builder/`.

Dans les deux cas, `valider_spec` refuse tout champ absent de cette source.

## 2. Flux détaillé

### Étape 1 : décrire les données

`data_dictionary/telco_dictionary.json` expose les dimensions et mesures que l'IA
est autorisée à utiliser. Une entrée possède une clé canonique, un libellé français,
un type, des synonymes et éventuellement des alias techniques ou une définition DAX.

Pour un nouveau modèle, `dictionary_builder/` peut lire un dossier TMDL et/ou des
CSV, profiler les colonnes, proposer des concepts et produire un brouillon ainsi
qu'un rapport de critique. La relecture humaine reste obligatoire avant d'utiliser
le dictionnaire dans le pipeline principal.

### Étape 2 : comprendre le besoin

`nlu/extractor.py` envoie le besoin et le contexte du dictionnaire au LLM avec une
sortie JSON structurée, via `nlu/llm.py`, la seule couche qui parle aux LLM (Pydantic
AI). Elle parcourt la chaine de modèles `AUTOREPORT_MODELE` puis
`AUTOREPORT_MODELES_SECOURS` (par défaut Groq `openai/gpt-oss-120b`, puis
`gpt-oss-20b`, puis des modèles Gemini) : un modèle hors quota, saturé ou plus lent que
`AUTOREPORT_DELAI_S` passe la main au suivant, et un modèle hors quota n'est plus
sollicité pendant l'exécution. Chaque requête compte dans un budget
(`AUTOREPORT_MAX_APPELS`, 10 par défaut). Le constructeur de dictionnaire
(`dictionary_builder/llm.py`) passe par la même couche. `nlu/schema.py` décrit cette sortie (`RapportSpec`) : titre,
KPIs, dimensions, filtres et visualisations. `nlu/validation.py` refuse les clés qui
n'existent pas dans le dictionnaire.

Avec `--corriger`, `nlu/correction.py` ajoute une boucle d'auto-correction :
extraction, puis `valider_spec`, puis (si `--champs-modele`) rapprochement des
dimensions avec le modèle. Tant qu'il reste un problème (clé hors dictionnaire,
dimension absente, ambiguë ou en collision), le LLM reçoit un prompt de correction :
la spec refusée, chaque problème et les clés valides les plus proches. La boucle
s'arrête au succès, après 3 tours, quand le budget d'appels est épuisé ou quand le
LLM renvoie la même spec. Le premier tour envoie le prompt du pipeline : une spec
correcte coûte un seul appel, comme sans correction. Seules les dimensions sont
rapprochées, comme le fait le générateur : les mesures sont référencées par leur nom
du dictionnaire.

Par défaut (mode agent), `agents/` remplace l'extraction en un appel ; le pipeline
reste disponible avec `--mode pipeline`, et `--corriger` seul le choisit aussi :

- `agents/orchestrateur.py` tient l'état partagé (`EtatAgent`, `agents/etat.py`),
  enchaîne Concepteur puis Critique, 3 boucles au plus, et s'arrête au succès, quand
  la spec ne change plus, quand le budget d'appels est épuisé ou à la dernière boucle ;
- `agents/analyste.py` (un appel LLM) dit ce que le rapport doit montrer : mesures,
  axes, restrictions, 2 ambiguïtés au plus et 3 hypothèses au plus. Une hypothèse est
  structurée : les mots du besoin et la clé retenue («fidélité» → anciennete_moyenne),
  jamais une phrase libre. Le code écarte les clés inconnues, les hypothèses que le
  dictionnaire tranche déjà, les questions dont le rapport montre déjà toutes les
  options et les mesures qui n'agrègent que l'axe (moyenne de X par X) ; il retire un
  axe de type date quand le besoin ne cite aucune période et qu'un autre axe porte
  l'analyse (« évolution du taux selon X » décrit X). Sans question
  (`--sans-questions`, ou hors terminal), un choix entre mesures les montre toutes et
  un choix d'axe prend l'hypothèse par défaut. Les axes ordonnés (tranches, entiers)
  sont signalés au Concepteur (`line_chart`) ;
- `agents/concepteur.py` est un agent Pydantic AI. Il reçoit le besoin et un index
  compact du dictionnaire (clés et libellés, environ 1 500 caractères), et construit la
  spec par outils (`agents/outils.py`) : `rechercher_dictionnaire`,
  `valeurs_dimension`, `charger_skill` (le `SKILL.md` d'un skill, en cas de doute ;
  ses instructions listent les noms des skills de conception), `ajouter_visuel`, `ajouter_cartes_kpi` (toutes les cartes en un
  appel), `retirer_visuel`, `ajouter_filtre`, `retirer_filtre`, puis
  `terminer(titre, reformulation)`. Chaque outil vérifie les clés
  contre le dictionnaire et renvoie une erreur lisible avec les clés proches ;
- `agents/critique.py` ne fait aucun appel LLM : `valider_spec`, règles de conception
  (doublons, table qui répète un graphique, plus de 3 graphiques), règles de relecture
  du skill `revue_rapport` (titres en double, clé technique dans un titre, unités
  mélangées sur un axe, légende qui donne une série par valeur : date, identifiant,
  nombre continu), rapprochement des
  dimensions avec le modèle, génération d'essai et schémas PBIR. Ses correctifs
  repartent au Concepteur dans la même conversation.

Groq `openai/gpt-oss-120b` ne fait pas d'appels d'outils parallèles : chaque appel
d'outil coûte une requête. D'où `ajouter_cartes_kpi` (toutes les cartes en un appel)
et le titre passé à `terminer` : 2 à 4 requêtes par besoin quand la première
proposition passe la Critique. Les outils sont séquentiels : l'ordre des visuels
suit l'ordre des appels.

Sans clé API, les deux modes s'arrêtent avec un message clair. Pour une démonstration
sans réseau, `python scripts/evaluer_agent.py --mode agent` rejoue les réponses
enregistrées des dix besoins (`tests/enregistrements/`).

Mode modification (`python -m generator --modifier <Nom>.Report "<demande>"`,
`generator/modification.py`) :

- `generator/lecture.py` relit le dossier en `RapportSpec` : chaque `visual.json` est
  rattaché au skill de son `visualType`, et les rôles de sa query redeviennent axe,
  légende et mesures d'après la constante `ROLES` du `tool.py` du skill ; les noms
  réels redeviennent des clés du dictionnaire ; les filtres de `report.json` sont lus
  à l'inverse du skill `filtres_pbir`. Ce qui n'est pas compris est listé (`ignores`) ;
- `orchestrer(..., spec_depart=...)` part de cette spec : le Concepteur reçoit le
  rapport actuel et la demande, et dispose en plus de `modifier_visuel` (change un
  visuel sur place). Le Critique calcule d'abord les problèmes déjà présents
  (`problemes_connus`) et ne renvoie que les nouveaux, sauf les erreurs bloquantes ;
  la limite de 3 graphiques ne s'applique pas. Analyste et revue LLM sont coupés ;
- l'ancienne version est copiée dans `<Nom>.Report.bak/`, le rapport est régénéré dans
  le même dossier, et la trace commence par la section « Modifications »
  (`decrire_modifications`).

Agent des mesures (`--mesures`, mode agent, `agents/mesures.py`), après le rapport :

- un appel LLM (sortie structurée `PropositionsMesures`) reçoit le besoin, les mesures
  déjà dans le rapport, et le dictionnaire : colonnes de la table avec leurs valeurs
  stockées, mesures existantes avec leur DAX. Il propose 0 à 3 mesures pour les notions
  qu'aucune mesure ne couvre ;
- contrôles déterministes (`verifier_proposition`) : clé et nom nouveaux, pas d'axe
  d'analyse dans le nom (« par contrat »), colonnes qualifiées et connues, mesures
  citées par leur nom d'affichage, valeurs comparées parmi les valeurs stockées,
  syntaxe minimale, pas de `DEFINE`/`EVALUATE`, pas de copie d'une mesure existante ;
- validation optionnelle sur le modèle (`--modele-desktop`,
  `generator/mcp_powerbi.py`) : le serveur MCP Power BI Modeling, lancé en
  `--readonly`, liste les instances locales de Power BI Desktop, s'y connecte et
  valide `DEFINE MEASURE … EVALUATE ROW(…)` par l'opération `Validate`, qui n'exécute
  rien. Python seul appelle ces trois opérations (liste blanche) ;
- une erreur (contrôle ou modèle) renvoie toutes les propositions et leurs erreurs au
  LLM, dans le budget `AUTOREPORT_MAX_APPELS_MESURES` (3), séparé du budget principal ;
- les propositions vont dans `<Nom>.mesures_proposees.md` et dans la section
  « Mesures proposées » de la trace. Elles ne sont jamais utilisées par le rapport :
  le dictionnaire reste la source de vérité, l'équipe Power BI les crée après
  relecture puis les ajoute au dictionnaire.

### Étape 3 : réconcilier les noms

Le LLM travaille avec des clés canoniques comme `taux_resiliation` ou `contrat`.
Le modèle Power BI peut employer d'autres noms. `nlu/binding.py` rapproche donc les
clés des champs réels, dans l'ordre exact, normalisé puis approché. Les champs
introuvables, ambigus ou en collision sont signalés avant la génération.

### Étape 4 : générer la couche rapport

`generator/build.py` orchestre la création. `generator/visuals.py` délègue chaque
visuel au skill de son type (`skills/<type>/` : `carte_kpi`, `bar_chart`,
`line_chart`, `table`, `matrix`, `slicer`, `donut`, `scatter`, `combo`), qui injecte les projections de champs dans son template. Le skill
`mise_en_page` répartit les visuels en pages (4 au plus par page) et les place, tandis
que `generator/report_files.py` écrit les fichiers PBIR et la référence au modèle
sémantique.

La sortie contient un dossier `<Nom>.Report/` et une trace Markdown. La trace permet
de vérifier les choix de l'IA et les fichiers produits avant ouverture dans Power BI.
Les filtres de la spec sont écrits dans `report.json` (filtres de niveau rapport,
skill `filtres_pbir`). Une comparaison sur une dimension non numérique reste dans
la trace, à ajouter à la main, avec la raison.

## 3. Rôle des dossiers

| Dossier | Responsabilité |
| --- | --- |
| `data/` | CSV source, dataset francisé et jeux de données de test. |
| `data_dictionary/` | Dictionnaire métier utilisé comme contrat d'extraction. |
| `dictionary_builder/` | Construction et contrôle de dictionnaires depuis TMDL ou CSV. |
| `nlu/` | Compréhension du langage naturel, validation et réconciliation. |
| `agents/` | Mode agent : orchestrateur, Analyste, Concepteur (outils), Critique, agent des mesures. |
| `skills/` | Registre des skills : un dossier par type de visuel (`SKILL.md`, `template.json`, `tool.py`). |
| `generator/` | Assemblage des pages, visuels et métadonnées PBIR. |
| `scripts/` | Conversion, validation, scoring et vérifications de bout en bout. |
| `tests/` | Tests unitaires, fixtures métier et contrôles de génération. |
| `docs/` | Cadrage, installation Power BI, démonstration et architecture. |
| `demo-autoReport*/` | Artefacts locaux de démonstration : PBIP, modèle et rapports générés. |

Les CSV, les clés API et les sorties locales de démonstration ne sont pas des
artefacts applicatifs à versionner. Le fichier `.env` ne doit jamais être commité.

## 4. Fichiers importants

### Entrées et configuration

- `pyproject.toml` définit le paquet Python, Python 3.11+, les dépendances et les
  marqueurs pytest.
- `requirements.txt` fournit l'installation classique des dépendances.
- `README.md` contient le démarrage rapide et les commandes usuelles.
- `CLAUDE.md` contient le cadrage projet, les contraintes Power BI et la feuille de
  route de la démonstration.
- `.env` contient les clés (`GROQ_API_KEY`, `GEMINI_API_KEY`) localement et reste hors du
  contrôle de version ; `.env.example` liste toutes les variables.

### Compréhension et dictionnaire

- `nlu/config.py` centralise les chemins, les clés par fournisseur et la chaine de modèles.
- `nlu/llm.py` : couche LLM unique (Pydantic AI, repli entre fournisseurs, quota, budget).
- `nlu/dictionary.py` charge le dictionnaire et expose ses concepts.
- `nlu/prompt.py` construit le contexte et les consignes en français.
- `nlu/schema.py` définit le contrat JSON de la réponse.
- `nlu/extractor.py` construit le prompt et appelle `nlu/llm.py`.
- `nlu/correction.py` : boucle d'auto-correction (`--corriger`).
- `nlu/validation.py` applique le garde-fou anti-hallucination.
- `nlu/binding.py` résout les noms canoniques vers les champs du modèle.
- `dictionary_builder/model_reader.py` lit l'inventaire d'un modèle TMDL ou de CSV.
- `dictionary_builder/profiler.py` calcule les informations utiles sur les colonnes.
- `dictionary_builder/enrich.py` assemble le dictionnaire proposé.
- `dictionary_builder/critic.py` produit les erreurs et avertissements de qualité.

### Génération PBIR

- `skills/<type>/` : un skill par type de visuel. `SKILL.md` (documentation lue par
  un agent), `template.json` (squelette PBIR) et `tool.py` (`construire`, `valider`,
  `ROLES` pour la relecture).
  `skills/__init__.py` est le registre (`lister_skills`, `charger_skill`).
- `generator/fields.py` construit les projections de colonnes et mesures.
- `generator/visuals.py` transforme une visualisation de la spec en JSON PBIR.
- `skills/mise_en_page/` répartit les visuels en pages et calcule leur disposition.
- `skills/filtres_pbir/` écrit les filtres de la spec dans `report.json`.
- `generator/report_files.py` écrit `definition.pbir`, les pages et les visuels.
- `generator/build.py` expose l'orchestration publique et écrit la trace.
- `generator/lecture.py` relit un dossier `<Nom>.Report/` en `RapportSpec`.
- `generator/modification.py` : mode modification (`modifier_rapport`, sauvegarde,
  section « Modifications » de la trace).
- `generator/mcp_powerbi.py` : validation DAX par le serveur MCP Power BI Modeling
  (lecture seule, liste blanche, licence jamais acceptée par le code).
- `generator/pbir.py` enveloppe la validation des schémas PBIR Microsoft.
- `generator/assets/` contient le thème Power BI réutilisé par les rapports.

### Interface web

- `interface/app.py` (Streamlit, `python -m interface`, `localhost` seulement) affiche ;
  `interface/services.py` contient la logique, sans Streamlit, testée sans navigateur.
- Elle appelle les mêmes fonctions que la ligne de commande (`generer_depuis_besoin`,
  `modifier_rapport`, `construire_dictionnaire`, le harnais) : aucune règle en plus.
- Une génération tourne dans un thread (`Tache`) : la page suit les étapes grâce à un
  observateur facultatif de `EtatAgent.noter` (`agents.etat.SUIVI`, une `ContextVar`)
  et répond aux questions de l'Analyste, que le thread attend (10 min au plus, puis
  hypothèse par défaut).

### Vérification

- `scripts/verifier.py` vérifie tout le projet en une commande, du moins cher au plus
  cher : pytest, schémas PBIR, rejeu de toutes les évaluations comparé aux scores de
  référence ; en option, `--live N` (vrais appels) et `--desktop NOM` (Power BI Desktop).
- `scripts/valider_pbir.py` valide une sortie contre les schémas PBIR Microsoft.
- `scripts/evaluer_agent.py` évalue un mode de génération sur les 10 fixtures, en
  rejouant les réponses LLM de `tests/enregistrements/` (voir `docs/evaluation.md`).
- `scripts/score_dictionnaire.py` compare un dictionnaire généré à une référence.
- `tests/fixtures/*.json` associent un besoin métier à une spec attendue.
- `tests/` vérifie le contrat des schémas, le binding, l'extraction, le générateur et
  le constructeur de dictionnaire.

## 5. Commandes et points d'entrée

```powershell
# Installation
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt

# Tests hors-ligne
pytest

# Extraction d'une fixture
python -m nlu --fixture 1

# Extraction avec réconciliation des champs du CSV
python -m nlu --fixture 1 --champs-modele data/telco_churn_fr.csv

# Génération d'un rapport par les agents (Analyste, Concepteur + Critique ; défaut)
python -m generator --fixture 1 --sortie out/ --nom "Churn contrat"

# Génération en une seule extraction (ancien pipeline, un appel LLM)
python -m generator --fixture 1 --sortie out/ --mode pipeline

# Modification d'un rapport généré (ancienne version dans <Nom>.Report.bak/)
python -m generator --modifier out/churn_contrat.Report "transforme le bar chart en line chart"

# Mesures manquantes proposées en DAX (validées sur Power BI Desktop si ouvert)
python -m generator "Part des contrats mensuels par mode de paiement" --sortie out/ --mesures --modele-desktop auto

# Construction d'un dictionnaire depuis des CSV
python -m dictionary_builder --csv clients=data/telecom_clients.csv `
  --csv usage=data/telecom_usage.csv --sortie out/ --nom telecom

# Vérification PBIR d'un rapport généré
python scripts/valider_pbir.py out/Churn\ contrat.Report
```

Pour une exécution réelle, `GROQ_API_KEY` (ou `GEMINI_API_KEY`) doit être présent dans `.env`.
Pour ouvrir le résultat, placer `<Nom>.Report/` à côté de
`<Nom>.SemanticModel/`, puis ouvrir `definition.pbir` dans Power BI Desktop.

## 6. Limites actuelles

- La spec ne choisit pas les pages : au-delà de 4 visuels, `mise_en_page` en ajoute.
- Les comparaisons (`superieur`, `inferieur`, `entre`) ne sont écrites que sur des
  dimensions numériques ; les autres restent à ajouter à la main (trace).
- Le mode modification régénère tout le dossier : les positions retouchées à la main
  dans Power BI Desktop sont recalculées, et un visuel d'un type non géré est perdu
  (la commande s'arrête, sauf `--forcer`).
- L'agent des mesures lit un modèle à plusieurs tables (dictionnaire v3 : colonnes par
  table, relations, table de rangement de chaque mesure) : `--mode mesures` 7/8, le
  cas 08 fusionne deux mesures existantes au lieu de ne rien proposer.
- La validation sur le modèle a été essayée sur Power BI Desktop avec le serveur MCP
  1.0.2, sur le modèle à une table (Teleco) ; une autre version du serveur peut changer
  le format de ses réponses (lu de façon tolérante, `pytest -m mcp_powerbi` pour
  vérifier).
- Le modèle sémantique et ses connexions sont préparés manuellement dans Power BI.
- La publication Power BI Service est hors périmètre de la licence actuelle.
- Les schémas PBIR évoluent encore ; la validation et l'ouverture dans Power BI
  Desktop restent les contrôles finaux.