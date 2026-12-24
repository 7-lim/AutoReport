# Évaluation des modes de génération

Chaque phase doit montrer qu'elle fait mieux, pas seulement autrement.
`scripts/evaluer_agent.py` fait tourner un mode sur les 10 besoins de référence
(`tests/fixtures/`) et écrit un tableau comparable d'une phase à l'autre.

## Lancer

```bash
python scripts/evaluer_agent.py --mode pipeline                 # rejeu : aucun appel réseau
python scripts/evaluer_agent.py --mode pipeline --enregistrer   # appels réels, sauvegardés
python scripts/evaluer_agent.py --mode pipeline --enregistrer --fixtures 1,4
```

Sorties :

- `out/evaluation_<mode>_<date>.md` : le tableau ;
- `out/evaluation_<mode>_<date>/` : le rapport PBIR et la trace de chaque besoin,
  nommés par numéro (`01.Report`, `01.trace.md`) pour rester sous la limite de
  260 caractères des chemins Windows.

Modes : `pipeline` (chemin historique, une extraction sans boucle). Les modes
`correction` (Phase 1) et `agent` (Phase 2) s'ajouteront dans `EXECUTEURS`.

## Ce qui est mesuré

| Colonne | Mesure |
| --- | --- |
| Spec valide | `valider_spec` sans erreur (garde-fou anti-hallucination) |
| Binding OK | dimensions de la spec rapprochées des champs du modèle, comme le fait `generer_rapport` |
| Schéma PBIR OK | rapport généré conforme aux schémas Microsoft (`scripts/valider_pbir.py`) ; `n/d` si les schémas sont inaccessibles |
| Tours de correction | 0 pour `pipeline` |
| Appels LLM | requêtes auxquelles un modèle a répondu, donc ce qui consomme le quota ; les erreurs 429/503 ne comptent pas |
| Pertinence | indice de Jaccard KPIs / dimensions / types de visuel par rapport à `spec_attendu`, même méthode que `scripts/score_extraction.py` |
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
  JSON imposé), durée, date,
  fin du prompt, réponse. **Jamais de clé API** : l'écriture est refusée si la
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
