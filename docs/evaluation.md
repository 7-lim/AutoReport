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
