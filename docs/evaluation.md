# Évaluation des modes de génération

Chaque phase doit montrer qu'elle fait mieux, pas seulement autrement.
`scripts/evaluer_agent.py` fait tourner un mode sur les 10 besoins de référence
(`tests/fixtures/`) et écrit un tableau comparable d'une phase à l'autre.

## Lancer

```bash
python scripts/evaluer_agent.py --mode pipeline                 # rejeu : aucun appel réseau
python scripts/evaluer_agent.py --mode pipeline --enregistrer   # appels réels, sauvegardés
python scripts/evaluer_agent.py --mode pipeline --enregistrer --fixtures 1,4
python scripts/evaluer_agent.py --mode agent --jeu telecomchurn  # modèle à plusieurs tables
```

Sorties :

- `out/evaluation_<mode>_<date>.md` : le tableau ;
- `out/evaluation_<mode>_<date>/` : le rapport PBIR et la trace de chaque besoin,
  nommés par numéro (`01.Report`, `01.trace.md`) pour rester sous la limite de
  260 caractères des chemins Windows.

Modes (`EXECUTEURS`) : `pipeline` (chemin historique, une extraction sans boucle),
`correction` (boucle d'auto-correction, Phase 1) et `agent` (Concepteur + Critique,
Phase 2).

## Ce qui est mesuré

| Colonne | Mesure |
| --- | --- |
| Spec valide | `valider_spec` sans erreur (garde-fou anti-hallucination) |
| Binding OK | dimensions de la spec rapprochées des champs du modèle, comme le fait `generer_rapport` |
| Schéma PBIR OK | rapport généré conforme aux schémas Microsoft (`scripts/valider_pbir.py`) ; `n/d` si les schémas sont inaccessibles |
| Tours de correction | 0 pour `pipeline` ; pour `agent`, boucles Concepteur → Critique au-delà de la première |
| Appels LLM | requêtes auxquelles un modèle a répondu, donc ce qui consomme le quota ; les erreurs 429/503 ne comptent pas |
| Pertinence | indice de Jaccard KPIs / dimensions / types de visuel par rapport à `spec_attendu`, moyenné sur les besoins |
| Temps | durée du mode ; en rejeu, latence LLM enregistrée + traitement local |

Champs du modèle : par défaut `tests/fixtures/champs_modele_telco.txt`, la liste
des champs du modèle Telco (21 colonnes du CSV, 2 colonnes calculées,
9 mesures). Des noms seulement, aucune donnée. `--champs-modele` accepte un
autre `.csv` (en-tête), `.txt` ou une liste séparée par des virgules ;
`--champs-modele ""` désactive le contrôle.

## Enregistrements

- Une fiche par besoin : `tests/enregistrements/<NN>_<nom>.json`, versionnée.
- Indexée par l'empreinte du prompt (SHA-256 tronqué). Deux modes qui envoient
  le même prompt partagent la réponse : le premier tour de `correction`
  rejouera la réponse du `pipeline`, ce qui rend la comparaison plus juste et
  économise le quota.
- Pour un même prompt, les réponses sont gardées dans l'ordre d'appel : une
  réponse non conforme suivie d'une réponse conforme est rejouée telle quelle.
- Les requêtes passent par la couche LLM (`nlu/llm.py`) : le harnais enveloppe
  chaque modèle qu'elle construit, et le rejeu ne contacte aucun fournisseur.
  Une réponse rejouée est servie par le premier modèle de la chaîne mais garde,
  dans le tableau, le modèle qui l'avait donnée.
- Contenu : fournisseur (`groq`, `google`), modèle, sortie (`native` : schéma
  JSON imposé ; `outils` : réponse d'agent), durée, date,
  fin du prompt, réponse. Format 2 : une réponse d'agent est gardée en entier
  (`message`, tous ses appels d'outils) ; les fiches au format 1 restent lisibles.
- Pour un agent, l'empreinte couvre aussi ses instructions et la définition de ses
  outils : les modifier invalide ses enregistrements. Pour le pipeline, elle reste
  celle du prompt seul. **Jamais de clé API** : l'écriture est refusée si la
  valeur d'une variable `*_API_KEY` ou un motif de clé apparaît, et
  `tests/test_evaluer_agent.py` vérifie les fiches versionnées.
- `--enregistrer` rejoue d'abord ce qui existe et n'appelle le vrai LLM que pour
  les prompts sans réponse. `--max-appels-reels` (15 par défaut) plafonne les
  appels réels d'une exécution : les besoins suivants sont marqués « budget
  atteint » et s'enregistreront à l'exécution suivante.
- Un changement de prompt ou de dictionnaire change les empreintes : le rejeu
  affiche alors « sans enregistrement ». Ré-enregistrer avec
  `--enregistrer --fixtures N`. Les anciennes réponses restent dans la fiche ;
  la supprimer pour repartir de zéro.

## Référence (Phase 0)

Mode `pipeline` (une extraction, sans boucle de correction), enregistré le
2026-12-24 sur Groq `openai/gpt-oss-120b`. Les 10 réponses viennent du modèle
principal, sans repli ni erreur d'API. Rejeu : `python scripts/evaluer_agent.py --mode pipeline`.

| # | Besoin | Spec valide | Binding OK | Schéma PBIR OK | Tours | Appels LLM | Pertinence KPI / dim / visuel | Temps (s) |
|---|---|---|---|---|---|---|---|---|
| 01 | churn_par_type_de_contrat | oui | oui | oui | 0 | 1 | 1.00 / 1.00 / 1.00 | 5.0 |
| 02 | churn_selon_anciennete | oui | oui | oui | 0 | 1 | 1.00 / 0.00 / 0.50 | 13.2 |
| 03 | churn_par_mode_de_paiement | oui | oui | oui | 0 | 1 | 0.67 / 1.00 / 0.50 | 36.1 |
| 04 | revenu_par_type_internet | oui | oui | oui | 0 | 1 | 1.00 / 1.00 / 1.00 | 3.2 |
| 05 | adoption_services_par_contrat | oui | oui | oui | 0 | 1 | 1.00 / 1.00 / 1.00 | 36.0 |
| 06 | churn_seniors_vs_non_seniors | oui | oui | oui | 0 | 1 | 1.00 / 1.00 / 0.50 | 3.9 |
| 07 | services_et_fidelite | oui | oui | oui | 0 | 1 | 0.33 / 1.00 / 0.00 | 2.8 |
| 08 | facturation_dematerialisee_et_churn | oui | oui | oui | 0 | 1 | 1.00 / 1.00 / 1.00 | 4.0 |
| 09 | foyer_et_revenu | oui | oui | oui | 0 | 1 | 0.50 / 1.00 / 1.00 | 4.1 |
| 10 | vue_d_ensemble | oui | oui | oui | 0 | 1 | 1.00 / 1.00 / 0.00 | 36.5 |
|  | **Total** | **10/10** | 10/10 | 10/10 | 0 | 10 | 0.85 / 0.90 / 0.65 | 144.9 |

Ce que les phases suivantes doivent battre :

- Les contrôles déterministes passent déjà partout (spec, binding, PBIR). Le
  gain attendu est sur la **pertinence**, surtout les types de visuel (0.65).
- Écarts récurrents : une carte KPI ajoutée sans être demandée (02, 03, 06),
  un mauvais type de visuel (07 : bar au lieu de line ; 10 : table au lieu de
  cartes KPI), une dimension brute au lieu de la tranche (02 :
  `anciennete_mois` au lieu de `tranche_anciennete`), un KPI manquant ou en trop
  (03, 07, 09).
- Temps : 3 à 5 s par extraction, jusqu'à 36 s quand Groq impose d'attendre
  (limite de 8 000 jetons/minute du palier gratuit).

## Phase 1 : boucle d'auto-correction

`python scripts/evaluer_agent.py --mode correction` (rejeu, 2026-12-24) : **mêmes
résultats que la référence**, 10/10 partout, 0 tour de correction, 10 appels,
pertinence 0.85 / 0.90 / 0.65. Le premier tour envoie le prompt du pipeline et
rejoue donc ses enregistrements ; aucune spec de référence n'ayant d'erreur ni de
dimension absente du modèle, la boucle ne relance jamais le LLM.

La boucle est donc sans coût quand tout va bien, et ne corrige que la validité
(clés, binding), pas la pertinence. Vérification en ligne (fixture 1, modèle sans la
colonne du type de contrat) : 2 tours, 2 appels Groq, 23 s ; le second tour remplace
`contrat` par une dimension présente (`tranche_anciennete`), et la trace le montre.
Ce remplacement change le sens du besoin : en Phase 5, l'Analyste devra plutôt poser
la question ou noter une hypothèse explicite.

## Phase 2 : mode agent (Concepteur + Critique)

`python scripts/evaluer_agent.py --mode agent` (rejeu, enregistré le 2026-12-25,
Groq `openai/gpt-oss-120b` pour les 32 requêtes) :

| Mesure | Référence (pipeline) | Agent |
| --- | --- | --- |
| Spec valide / binding / PBIR | 10/10 / 10/10 / 10/10 | 10/10 / 10/10 / 10/10 |
| Pertinence KPI / dim / visuel | 0.85 / 0.90 / 0.65 | **0.90 / 1.00 / 0.90** |
| Appels LLM | 10 | 32 (2 à 4 par besoin, 8 pour 09) |
| Boucles du Critique au-delà de la première | — | 0 (une boucle déclenchée en 09) |

Le mode agent atteint la référence sur les 10 besoins (critère d'acceptation de la
Phase 2).

- Mieux : les dimensions sont toutes justes (02 prend `tranche_anciennete`), la vue
  d'ensemble (10) donne les 4 cartes KPI attendues, et le type de visuel passe de
  0.65 à 0.90.
- Restent : 03 (« analyse du churn ») n'ajoute pas le nombre de clients attendu ;
  07 (« fidélité ») ne prend que le taux de résiliation, en barres au lieu d'une
  courbe.
- 09 : deux mesures sur deux axes donnent 4 graphiques ; le Critique demande d'en
  garder 3 au plus, le Concepteur en retire deux puis le budget de 8 appels est
  épuisé. La dernière spec valide est gardée (score 1.00), mais la boucle coûte
  4 requêtes : une piste est de grouper les mesures d'un même axe dans un visuel.
- Historique des instructions, évaluées chacune par un nouvel enregistrement :
  1. 2026-12-24 : 0.87 / 1.00 / 0.60. Le Concepteur ajoutait une carte KPI à presque
     tous les besoins « X par Y » (la méthode citait `ajouter_cartes_kpi` en premier).
  2. Graphiques d'abord, cartes seulement sans axe d'analyse : 0.75 / 0.90 / 0.90.
     Les cartes ne masquent plus les mesures oubliées : « charges mensuelles
     moyennes » (04, trouvée par `rechercher_dictionnaire` puis pas utilisée),
     « répartition / suivi des clients » (08, 09).
  3. Mesures implicites (le nombre de clients quand le besoin parle des clients,
     plusieurs mesures pour une notion large), utiliser la mesure trouvée par la
     recherche, et `terminer` seulement quand chaque mesure a son visuel :
     0.90 / 1.00 / 0.90.
- Coût : sans appels d'outils parallèles chez Groq pour ce modèle, chaque appel
  d'outil est une requête. Un premier essai (titre par `definir_rapport`, une carte
  par appel) coûtait 3 à 8 requêtes et épuisait le budget de 8 sur la vue d'ensemble ;
  `ajouter_cartes_kpi` et le titre passé à `terminer` ramènent à 2 à 4.
- Jetons : 64 938 en entrée, dont 49 920 servis depuis le cache de Groq (préfixe
  identique d'une requête à l'autre : instructions et définitions d'outils), et 3 672
  en sortie. Chez Groq, les jetons en cache ne comptent pas dans les limites : l'enregistrement
  des 10 besoins pèse environ 19 000 jetons sur le quota journalier (200 000), soit
  moins de 2 000 par rapport. La limite qui compte est celle des requêtes (100 par jour). Pour
  garder le cache : ne rien mettre de variable (date, identifiant) dans les instructions,
  et laisser le besoin dans le message utilisateur, après le préfixe fixe. Le tableau
  et la section « Budget » de la trace affichent ces jetons.
- Le Critique est surtout un filet : les outils refusent déjà les clés inconnues et
  les doublons. Ses boucles sont couvertes par les tests (`tests/test_agents.py`).

## Phase 4 : nouveaux skills

La règle de choix des visuels est désormais assemblée depuis la ligne `regle` de
chaque skill, et le Concepteur reçoit la liste des skills et l'outil `charger_skill` :
les prompts du pipeline et de l'agent ont changé, donc tout a été réenregistré le
2026-12-26 (Groq `openai/gpt-oss-120b`). Ces enregistrements remplacent ceux des
phases 0 à 2 : les tableaux ci-dessus restent comme historique (anciens
enregistrements dans l'historique git).

| Mesure | Avant (Phases 0 à 2) | Phase 4 |
| --- | --- | --- |
| Spec valide / binding / PBIR, tous modes | 10/10 / 10/10 / 10/10 | 10/10 / 10/10 / 10/10 |
| Pertinence pipeline et correction | 0.85 / 0.90 / 0.65 | 0.78 / 0.90 / 0.60 |
| Pertinence agent | 0.90 / 1.00 / 0.90 | 0.85 / 1.00 / 0.90 |
| Appels LLM agent | 32 | 34 (2 à 5 par besoin, 8 pour 09) |

- Types RARES : avec la seule règle, le besoin 01 (« taux de résiliation par type de
  contrat, avec le revenu mensuel moyen associé ») donnait un `combo` au lieu de deux
  `bar_chart`, au pipeline puis à l'agent même après une règle plus stricte. Les
  skills `combo`, `scatter`, `donut`, `matrix` et `slicer` portent maintenant des
  `declencheurs` (en-tête du SKILL.md) : `ajouter_visuel` refuse le type si aucun de
  ces mots n'est dans le besoin et propose un `bar_chart` par mesure. Sur 01, l'agent
  a alors construit les deux barres attendues (3 requêtes de plus). Le pipeline n'a
  pas cette garde ; la règle plus stricte (« avec », « et », « associé » ne suffisent
  pas) y a suffi. Aucun des 10 besoins n'utilise plus un nouveau type.
- Pipeline : les écarts sont ceux de la référence (cartes KPI non demandées en 03,
  06, 08, 09 ; nombre de clients implicite manquant en 08 et 09, remplacé par `nb_clients_resilies` en 03 ; 07 et 10 comme
  avant). Un premier enregistrement du même jour, avec un prompt presque identique,
  donnait 0.83 / 0.90 / 0.70 : une seule extraction varie de 0.05 à 0.10 d'un
  enregistrement à l'autre.
- Agent : mêmes écarts qu'avant en 03 (nombre de clients) et 07 (fidélité). Un
  nouvel écart en 04 : le modèle appelle `rechercher_dictionnaire` avec un paramètre
  `notion` au lieu de `requete`, reçoit l'erreur de validation, puis appelle
  `terminer` sans le visuel des charges mensuelles moyennes (la recherche, elle,
  renvoie bien `arpu`). Piste pour la Phase 5 : un contrôle du Critique qui vérifie
  que chaque mesure citée par le besoin a son visuel.
- Jetons de l'agent : 78 425 en entrée, dont 53 248 en cache, 3 485 en sortie
  (28 662 hors cache).

## Phase 5 : Analyste et boucle du Critique

L'agent commence par un Analyste (1 appel structuré : mesures, axes, restrictions,
ambiguïtés, hypothèses, clés vérifiées dans le dictionnaire) et se termine par une
revue LLM (1 appel, seulement si les contrôles déterministes passent et qu'il reste
au moins 2 appels). Le Critique vérifie aussi que chaque mesure et chaque axe de
l'analyse a son visuel, et les règles automatisables de `revue_rapport` (titres en
double, clé technique dans un titre, unités mélangées sur un même axe). Les prompts
du Concepteur ayant changé, le mode agent a été réenregistré le 2026-12-26 : besoins
01 à 07 sur Groq `openai/gpt-oss-120b`, puis le quota Groq du jour épuisé, 08 à 10
sur Gemini (`gemini-3.5-flash`, `gemini-3.6-flash` sur deux 503). Le pipeline n'a
pas changé (rejeu 0.78 / 0.90 / 0.60).

| Mesure | Phase 4 | Phase 5 |
| --- | --- | --- |
| Spec valide / binding / PBIR | 10/10 / 10/10 / 10/10 | 10/10 / 10/10 / 10/10 |
| Pertinence agent | 0.85 / 1.00 / 0.90 | 0.97 / 1.00 / 0.95 |
| Appels LLM agent | 34 | 58 (4 à 8 par besoin : 7, 5, 6, 8, 7, 4, 8, 5, 4, 4) |
| Jetons agent hors cache | 28 662 | 43 171 (89 207 en entrée dont 49 152 en cache, 3 116 en sortie) |

- L'analyse corrige les écarts de la Phase 4 : le nombre de clients en 03 et `arpu`
  pour « charges mensuelles moyennes » en 04 sont maintenant dans la spec.
- Seul écart restant : 07 (`nb_clients` en plus, un `bar_chart` sur `nombre_services`
  au lieu d'un `line_chart`). La revue LLM l'a bien vu (« remplace bar_chart par
  line_chart, l'axe nombre_services est ordonné »), mais 07 avait déjà utilisé ses 8
  appels : le correctif n'a pas été appliqué. Même chose en 04 (titre « ARPU »).
  Piste : budget par défaut à 10, ou plus d'appels restants exigés avant la revue.
- Les hypothèses de l'Analyste sont parfois des phrases générales plutôt que des
  choix d'interprétation ; ses consignes peuvent être resserrées (demande un
  réenregistrement).
- Deux modèles dans une même évaluation : les chiffres de 08 à 10 ne sont pas
  strictement comparables à ceux de 01 à 07.

### Suivi (2026-12-27) : budget par défaut à 10 appels

`AUTOREPORT_MAX_APPELS` passe de 8 à 10. Seuls 04 et 07 dépassaient 8 appels ;
leurs appels manquants ont été enregistrés sur Groq (3 appels réels), les autres
enregistrements sont inchangés.

- 04 : le correctif de la revue est appliqué (titre « Revenu moyen par type de
  connexion internet » au lieu de « ARPU… »), 9 appels.
- 07 : le `bar_chart` sur `nombre_services` devient un `line_chart`, 10 appels. Le
  score ne bouge pas : 07 garde `nb_clients` en plus et un second `bar_chart`.
- Total : 10/10 valides, 0.97 / 1.00 / 0.95, 61 appels (58 avant).

## Phase 6 : mode modification

`python scripts/evaluer_agent.py --mode modification` rejoue 6 demandes de
modification (`tests/fixtures/modifications/`). Chaque cas part d'une spec de
référence : le rapport est généré, relu (`generator/lecture.py`), puis les agents
appliquent la demande (Concepteur + Critique, sans Analyste ni revue LLM). Deux
colonnes s'ajoutent au tableau : *Modification appliquée* (ce que la demande ajoute
est là, ce qu'elle retire n'y est plus) et *Reste inchangé* (les autres visuels et
filtres sont intacts, rien d'autre n'est apparu ; titres comparés seulement pour le
renommage). Enregistré le 2026-12-27 sur Groq `openai/gpt-oss-120b`
(`tests/enregistrements/modifications/`).

| # | Demande | Appels | Appliquée | Reste inchangé |
| --- | --- | --- | --- | --- |
| 01 | deux bar charts en line charts | 4 | oui | oui |
| 02 | filtre sur les clients seniors | 2 | oui | oui |
| 03 | retirer une carte KPI | 2 | oui | oui |
| 04 | légende par contrat sur un graphique | 3 | oui | oui |
| 05 | renommer un visuel | 2 | oui | oui |
| 06 | ajouter une mesure (nouveau graphique) | 2 | oui | oui |
| | **Total** | **15** | **6/6** | **6/6** |

- Spec valide, binding et schéma PBIR : 6/6. Le chemin historique et le mode agent ne
  changent pas (rejeux identiques : pipeline 0.78 / 0.90 / 0.60, agent 0.97 / 1.00 / 0.95) ;
  l'outil `modifier_visuel` n'existe que pour le Concepteur de modification, pour ne
  pas changer les empreintes des enregistrements du mode agent.
- Groq n'appelle qu'un outil par requête : une demande qui touche deux éléments coûte
  2 appels de plus que `terminer` (01 : 4 appels).
- La relecture est vérifiée par un aller-retour sur les 13 specs du golden test
  (générer puis relire redonne les mêmes visuels, dans le même ordre, et les mêmes
  filtres).

## Phase 7 : agent des mesures

`python scripts/evaluer_agent.py --mode mesures` rejoue l'agent des mesures seul
(`agents/mesures.py`, sans rapport ni validation sur un modèle) sur 5 cas
(`tests/fixtures/mesures/`). Quatre demandent un KPI absent du dictionnaire ; le
cinquième est déjà couvert par des mesures existantes et ne doit rien proposer.
Enregistré le 2026-12-27 sur Groq `openai/gpt-oss-120b`
(`tests/enregistrements/mesures/`).

| # | Cas | Mesure proposée | Contrôles | Colonnes attendues | Appels |
| --- | --- | --- | --- | --- | --- |
| 01 | part des contrats mensuels | `DIVIDE(CALCULATE(COUNTROWS('Clients'), 'Clients'[contrat] = "Mensuel"), [Nombre de clients])` | oui | oui | 1 |
| 02 | taux d'adoption de la fibre | `DIVIDE(CALCULATE(COUNTROWS('Clients'), 'Clients'[service_internet] = "Fibre optique"), COUNTROWS('Clients'))` | oui | oui | 1 |
| 03 | taux d'abonnés au support technique | `DIVIDE(CALCULATE(COUNTROWS('Clients'), 'Clients'[support_technique] = "Oui"), COUNTROWS('Clients'))` | oui | oui | 1 |
| 04 | revenu mensuel récurrent | `SUM('Clients'[charges_mensuelles])` | oui | oui | 2 |
| 05 | déjà couvert (taux de résiliation, revenu moyen) | aucune | — | — | 2 |
| | **Total** | **5/5 attendus** | 4/4 | 4/4 | 7 |

- 04 : la première proposition s'appelait `total_charges_mensuelles_par_internet`.
  Le contrôle « axe dans le nom » l'a refusée, et la correction l'a renommée
  `total_charges_mensuelles`.
- 05 : la première réponse proposait « taux de résiliation par contrat » et « revenu
  mensuel moyen par contrat », des copies des mesures existantes découpées par un
  axe. Le même contrôle les a refusées, et la correction n'a rien proposé.
- Un premier enregistrement, avant ce contrôle et la consigne correspondante, donnait
  4/5 (05 en échec). Ces 5 appels ont été remplacés.
- Sans licence acceptée, le serveur MCP (version 1.0.2, 22 outils) refuse tout appel
  d'outil et l'agent marque ses propositions « non validée sur le modèle ».

### Suivi (2026-12-28) : validation sur Power BI Desktop

Power BI Desktop ouvert sur `Teleco.pbip`, licence du serveur acceptée par
l'utilisateur (`PBI_MODELING_MCP_ACCEPT_EULA=true` dans `.env`).

- Correctif : le client MCP ne transmet au serveur qu'un environnement minimal
  (PATH, APPDATA…). La licence acceptée dans `.env` ne lui parvenait pas ;
  `environnement_serveur()` la transmet, seule (jamais les clés API).
- `AUTOREPORT_TEST_MCP_DESKTOP=auto pytest -m mcp_powerbi` : réussi. La mesure correcte
  est validée (`isValid: true`), la mesure cassée refusée.
- Réponses réelles lues : `ListLocalInstances` rend `port`, `connectionString` et
  `parentWindowTitle` ; `Validate` rend `isValid` et `errorMessage`. Une colonne
  inconnue est refusée avec le message du moteur (« La colonne 'xyz' de la table
  'Clients' est introuvable… »), une parenthèse manquante aussi.
- Correctif d'affichage : la trace nomme l'instance par le titre de sa fenêtre
  (« Power BI Desktop, Teleco ») au lieu de tous ses champs.
- Bout en bout, besoin « Quelle part de nos clients est en contrat mensuel, selon le
  mode de paiement ? » (`--mesures --modele-desktop auto --sans-questions`) : rapport
  valide (0 erreur de schéma PBIR), 10 / 10 appels pour le rapport, 1 / 3 pour les
  mesures. `part_clients_contrat_mensuel` =
  `DIVIDE(CALCULATE(COUNTROWS('Clients'), 'Clients'[contrat] = "Mensuel"), [Nombre de clients])`,
  « validée sur le modèle ».
- Modèle à plusieurs tables : Power BI Desktop ouvert sur `TelecomChurn.pbip`
  (instance `telecomchurn`). Les propositions des cas 06 à 08 du mode mesures, rejouées
  depuis les enregistrements (aucun appel au modèle de langage), passent par
  `Validate` :

  | Cas | Mesure proposée | Desktop |
  | --- | --- | --- |
  | 06 | `DIVIDE(AVERAGE('usage'[data_used]), AVERAGE('usage'[calls_made]))` | valide |
  | 07 (retenue) | `DIVIDE(CALCULATE(COUNTROWS('clients'), 'operateurs'[operator_status] = "Public"), [Nombre de clients])` | valide |
  | 07 (première réponse) | même formule avec `RELATED('operateurs'[operator_status]) = "Public"` | refusée |
  | 08 | `AVERAGEX(VALUES('clients'[customer_id]), CALCULATE(SUM('usage'[calls_made]) + SUM('usage'[sms_sent])))` | valide |

  Le moteur refuse la première réponse de 07 (« La colonne 'operateurs[operator_status]'
  n'existe pas ou n'a pas de relation avec une table disponible dans le contexte
  actuel »), ce qui confirme le contrôle déterministe qui l'avait fait corriger.
  Le cas 08 reste un échec de l'évaluation : sa mesure est du DAX valide, mais le
  dictionnaire couvre déjà appels et SMS.

## Suivi (2026-12-28) : le modèle Power BI lu directement, sans dictionnaire

`python scripts/evaluer_agent.py --mode agent --jeu telecomchurn-modele` : les 8 besoins
TelecomChurn, mêmes specs attendues, mais les agents lisent le modèle
(`tests/fixtures/modele_tmdl/TelecomChurn.SemanticModel`, structure seule, sans CSV)
au lieu de `dictionnaire_multi_tables.json`. Enregistré le 2026-12-28 sur Groq :
35 appels, dont 31 de `openai/gpt-oss-20b` (quota du jour de `openai/gpt-oss-120b`
épuisé après 4 réponses ; le jeu au dictionnaire JSON a été enregistré avec
`gpt-oss-120b`).

| Source | Specs valides | Binding | PBIR | Pertinence KPIs / dimensions / visuels | Appels |
| --- | --- | --- | --- | --- | --- |
| Dictionnaire JSON écrit à la main | 8/8 | 8/8 | 8/8 | 1,00 / 1,00 / 1,00 | 33 |
| Modèle lu directement (aucune description ni synonyme) | 8/8 | 8/8 | 8/8 | 0,92 / 1,00 / 1,00 | 35 |

Seul écart : 06 (« Evolution du taux de resiliation selon le nombre de personnes a
charge ») ajoute le nombre de clients et le nombre de résiliés au taux attendu (KPIs
0,33) ; dimensions et visuels restent justes. Le modèle ne contient ni descriptions ni
synonymes ni valeurs de colonnes : les noms français de ses mesures suffisent ici.
Ajouter descriptions et synonymes dans Power BI est la piste pour les besoins vagues.

## Suivi (2026-12-28) : hypothèses de l'Analyste resserrées

`python scripts/evaluer_agent.py --mode agent` (rejeu, réenregistré le 2026-12-28 :
Groq `openai/gpt-oss-120b`, 2 appels de `openai/gpt-oss-20b` pour 09 après le quota
du 120b).

| | Avant | Après |
|---|---|---|
| Specs valides | 10/10 | 10/10 |
| Pertinence KPI / dim / visuel | 0,97 / 1,00 / 0,95 | 0,93 / 1,00 / 1,00 |
| Appels LLM (10 besoins) | 61 | 55 |
| Lignes « hypothese » dans le tableau | 20 | 2 |

Changements (`agents/analyste.py`, `agents/outils.py`) :

- Une hypothèse est structurée (mots du besoin → clé du dictionnaire), plus une phrase
  libre : les reformulations du besoin et les suppositions métier disparaissent.
  Le code écarte les clés inconnues, les hypothèses que le dictionnaire tranche déjà,
  et garde 3 hypothèses au plus.
- Une question dont le rapport montre déjà toutes les options est retirée (07 : sa
  réponse par défaut retirait `taux_resiliation` ; 09 : elle retirait l'axe
  `partenaire`).
- Sans question, un choix entre mesures les montre toutes (07 : ancienneté et
  résiliation) ; un choix d'axe garde l'hypothèse par défaut.
- Une mesure qui n'agrège que l'axe est retirée (07 : `nb_moyen_services` par
  `nombre_services`).
- « Répartition des clients » ajoute la mesure de comptage si l'Analyste l'oublie (09).
- Les entiers discrets sont des axes ordonnés (`[ordonnee]` dans l'index) ; les axes
  ordonnés et la consigne « deux axes : un visuel par mesure, le second en légende »
  sont donnés au Concepteur.

Résultats par besoin :

- 07 : 0,67 / 1,00 / 0,50 → 1,00 / 1,00 / 1,00 (deux `line_chart`, plus de
  `nb_clients` ni de `bar_chart` en trop), 10 → 6 appels.
- 09 : 1,00 / 1,00 / 1,00, un visuel par mesure avec `partenaire` en légende.
- 03 : 1,00 → 0,33 en KPI. L'Analyste a lu « analyse du churn » comme
  `nb_clients_resilies` + `taux_resiliation` au lieu de `nb_clients` +
  `taux_resiliation`. Lecture défendable, variation d'un enregistrement à l'autre ;
  aucune règle n'a été ajoutée pour ce seul cas.

Le mode modification partage les instructions du Concepteur (index compact) : ses 6 cas
ont été réenregistrés le même jour avec Gemini (`gemini-3.5-flash`, 2 appels de
`gemini-3.6-flash`), le quota Groq du jour étant épuisé. `--mode modification` :
6/6 appliquées, 6/6 reste inchangé, 13 appels (15 avant).

## Suivi (2026-12-28) : agent des mesures sur un modèle à plusieurs tables

`python scripts/evaluer_agent.py --mode mesures` (rejeu, réenregistré le 2026-12-28,
Groq `openai/gpt-oss-120b`, 10 appels pour les 8 cas). Les cas 06 à 08 utilisent
`tests/fixtures/dictionnaire_multi_tables.json`, calqué sur le modèle TelecomChurn
(tables `clients`, `usage`, `operateurs` et leurs relations ; noms de tables et de
colonnes seulement, quelques listes de valeurs courtes).

| # | Cas | Attendu | Mesure retenue |
|---|---|---|---|
| 01-05 | modèle à une table | 5/5 | inchangé |
| 06 | data par appel | oui | `DIVIDE(AVERAGE('usage'[data_used]), AVERAGE('usage'[calls_made]))` |
| 07 | part des clients sur un opérateur public | oui | `DIVIDE(CALCULATE(COUNTROWS('clients'), 'operateurs'[operator_status] = "Public"), [Nombre de clients])` |
| 08 | déjà couvert (moyenne des appels et des SMS) | **non** | fusion appels + SMS en une nouvelle mesure |
| | **Total** | **7/8** | |

- 07 : la première réponse filtrait `RELATED('operateurs'[operator_status]) = "Public"`
  dans `CALCULATE`, ce que Power BI refuse. Nouveau contrôle : `RELATED` sans
  itérateur (`SUMX`, `FILTER`...) est refusé ; la correction filtre directement la
  colonne de la table reliée.
- 08 : « moyenne des appels et des SMS » couvre deux mesures existantes ; l'agent les
  fusionne en une mesure « communications ». Une consigne ajoutée à la règle 1 (« "X et
  Y" cite deux notions... ne fusionne jamais deux mesures existantes ») n'a pas suffi
  sur deux enregistrements. Aucun contrôle de code fiable ne reconnaît une fusion de
  mesures existantes : échec laissé tel quel, la proposition reste soumise à relecture.
- Table de rangement : l'agent range ses mesures dans `clients`, la table principale.
  Le modèle TelecomChurn fait de même (`Moyenne appels = AVERAGE('usage'[calls_made])`
  dans `clients`) et la table de rangement ne change pas le résultat : l'attente
  « rangée dans `usage` » du cas 06 a été retirée.
- La consigne de la règle 1 change le prompt des cas à une table : 01 à 05 ont été
  réenregistrés, toujours 5/5.

## Suivi (2026-12-28) : mode agent sur un modèle à plusieurs tables (TelecomChurn)

`python scripts/evaluer_agent.py --mode agent --jeu telecomchurn` (rejeu, enregistré le
2026-12-28, Groq `openai/gpt-oss-120b`). Le jeu `telecomchurn` réunit 8 besoins
(`tests/fixtures/telecomchurn/`), le dictionnaire `tests/fixtures/dictionnaire_multi_tables.json`
et les 23 champs du modèle TelecomChurn (15 colonnes et 8 mesures, relevées dans son TMDL)
pour le binding. Les enregistrements sont dans `tests/enregistrements/telecomchurn/`.

| # | Besoin | Ce qu'il vérifie | Spec / binding / PBIR | Pertinence | Appels |
|---|---|---|---|---|---|
| 01 | taux de résiliation par opérateur | axe de la table `operateurs`, mesure de `clients` | oui / oui / oui | 1.00 / 1.00 / 1.00 | 4 |
| 02 | data moyenne selon le genre | mesure qui agrège `usage`, axe de `clients` | oui / oui / oui | 1.00 / 1.00 / 1.00 | 4 |
| 03 | appels et SMS moyens par opérateur | deux mesures qui agrègent `usage`, filtrées depuis `operateurs` à travers les deux relations | oui / oui / oui | 1.00 / 1.00 / 1.00 | 5 |
| 04 | vue d'ensemble | trois cartes KPI | oui / oui / oui | 1.00 / 1.00 / 1.00 | 4 |
| 05 | opérateur public ou privé | `operator_status`, colonne de la seule table `operateurs` | oui / oui / oui | 1.00 / 1.00 / 1.00 | 4 |
| 06 | évolution selon les personnes à charge | axe ordonné : `line_chart` | oui / oui / oui | 1.00 / 1.00 / 1.00 | 4 |
| 07 | salaire des résiliés et non résiliés | axe booléen `churn` | oui / oui / oui | 1.00 / 1.00 / 1.00 | 4 |
| 08 | répartition des clients par état | comptage ajouté (« répartition des clients ») | oui / oui / oui | 1.00 / 1.00 / 1.00 | 4 |
| | **Total** | | **8/8** / 8/8 / 8/8 | **1.00 / 1.00 / 1.00** | 33 |

- Aucun tour de correction : le Critique valide chaque spec au premier passage, puis
  fait sa revue LLM. Les visuels pointent la bonne table (`operateurs` pour
  `telecom_partner` et `operator_status`, `clients` pour les mesures).
- 06, premier enregistrement : l'Analyste lisait « évolution » comme un axe temporel et
  ajoutait `date_of_registration`, que le Concepteur mettait en légende (une ligne par
  date d'inscription, illisible ; pertinence des dimensions 0,50). Deux garde-fous en
  code : le Critique refuse en légende une date, un identifiant ou un nombre continu
  (règle déjà écrite dans le skill `revue_rapport`, désormais vérifiée) ; l'Analyste
  retire un axe de type date quand le besoin ne cite aucune période et qu'un autre axe
  porte l'analyse (« évolution du taux selon X » décrit X). Avec le seul contrôle de
  légende, le Concepteur oscillait entre l'indication « deux axes : axe A et légende B »
  et la couverture de l'analyse (budget atteint) : c'est bien l'analyse qu'il fallait
  corriger. 06 a été réenregistré à partir de la même réponse de l'Analyste (3 appels).
- Le modèle Telco n'a pas de dimension de type date : les rejeux des autres modes sont
  inchangés.
- Coût de l'enregistrement : 42 appels Groq (33, puis 6 pour l'essai du seul contrôle de
  légende, puis 3), aucun repli sur Gemini.

## Suivi (2026-12-30) : le rapport suit la langue du besoin

`nlu/langue.py` détecte la langue du besoin (mots outils français, anglais ou d'autres
langues ; aucun appel LLM). Un besoin français garde des prompts identiques, octet pour
octet : tous les enregistrements ci-dessus se rejouent sans changement. Pour une autre
langue, une ligne demande d'écrire les textes affichés (titre, reformulation, titres des
visuels, questions, hypothèses) dans cette langue ; les noms de champs restent ceux du
modèle.

`python scripts/evaluer_agent.py --mode agent --jeu telco-en` : 5 besoins Telco (01, 02,
03, 04, 06) écrits en anglais, mêmes specs attendues, dictionnaire Telco en français.
Enregistré le 2026-12-30 sur Groq (`openai/gpt-oss-120b`, 30 appels).

| Langue du besoin | Specs valides | Binding | PBIR | Pertinence KPIs / dimensions / visuels | Appels |
| --- | --- | --- | --- | --- | --- |
| Français (mêmes 5 besoins, jeu `telco`) | 5/5 | 5/5 | 5/5 | 0,87 / 1,00 / 1,00 | 30 |
| Anglais (`telco-en`) | 5/5 | 5/5 | 5/5 | 0,87 / 1,00 / 1,00 | 30 |

Les titres sortent en anglais (« Churn rate by payment method ») et les mesures gardent
leur nom du modèle (« Taux de resiliation »). Seul écart, le même qu'en français : 03 lit
« churn » comme le nombre de clients résiliés plutôt que le nombre de clients (KPIs 0,33).

## Historique : mesures Gemini (août 2026)

Avant le harnais, l'ancien script `score_extraction.py` (10 appels réels, remplacé
par `--mode pipeline`) mesurait la même pertinence avec Gemini :

| Configuration | KPIs | Dimensions | Types de visuel | Latence / besoin |
| --- | --- | --- | --- | --- |
| `gemini-3.6-flash`, réflexion par défaut | 0,84 | 0,85 | 0,42 | 11 – 108 s |
| `gemini-3.5-flash`, réflexion désactivée | 0,97 | 0,90 | 0,68 | ~7,5 s |

- Aucune hallucination de champ : le garde-fou n'a jamais eu à rejeter une spec.
- Sans réflexion, le modèle est environ 12 fois plus rapide pour une qualité égale
  ou meilleure sur cette tâche guidée par un schéma strict : d'où
  `AUTOREPORT_REFLEXION=0` par défaut.
- Le type de visuel est le score le plus bas parce que le modèle ajoute des visuels
  que les fixtures, volontairement minimales, n'attendent pas (carte KPI de
  synthèse, table de détail).
