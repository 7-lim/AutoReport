# Script de démo

Durée cible : ~10 min. Public : recruteur, jury ou équipe Power BI.

Ce qu'il faut faire passer : AutoReport écrit la **première ébauche** d'un rapport
Power BI à partir d'une demande en français, avec des agents qui se vérifient entre eux,
sans jamais laisser le LLM écrire le JSON PBIR ni inventer un champ.

## 0. La veille

- `pytest` : suite verte, sans réseau ni clé.
- Une seule requête pour vérifier la clé Groq et le quota : `python -m nlu --fixture 1`.
- Quota gratuit Groq : ~100 requêtes/jour par modèle. La démo ci-dessous coûte une
  vingtaine d'appels : mode agent 4 à 10 par rapport, modification 2 à 4, mesures 1 à 3.
- Ouvrir `demo-autoReport/Teleco.pbip` dans Power BI Desktop. Pour l'étape 5, la licence
  du serveur MCP doit avoir été lue et acceptée par vous-même
  (`PBI_MODELING_MCP_ACCEPT_EULA=true` dans `.env`).

## 1. Le problème (1 min)

La première ébauche d'un rapport (choisir les KPI, les axes d'analyse, poser les
visuels) est faite à la main à partir d'une demande écrite. AutoReport fait cette
première passe ; l'équipe Power BI relit, corrige et publie.

## 2. Un rapport en mode agent (3 min)

```bash
python -m generator "Taux de résiliation par type de contrat, avec le revenu mensuel moyen associé." --sortie demo-autoReport --modele Teleco --sans-questions
```

Montrer dans `demo-autoReport/<Nom>.trace.md` :

- **Hypothèses** : ce que l'Analyste a compris, terme par terme ;
- **Étapes de l'agent** : l'Analyste, les outils appelés par le Concepteur
  (`ajouter_visuel`, `ajouter_filtre`…), les contrôles du Critique et ses correctifs ;
- **Budget** : appels LLM utilisés sur la limite, modèle qui a répondu.

Puis :

- `python scripts/valider_pbir.py demo-autoReport/<Nom>.Report` : 0 erreur de schéma ;
- ouvrir le rapport dans Power BI Desktop (vraies valeurs du modèle).

Sans `--sans-questions`, sur un besoin ambigu, l'Analyste pose au plus 2 questions dans
le terminal.

## 3. Modifier le rapport (1 min)

```bash
python -m generator --modifier demo-autoReport/<Nom>.Report "transforme le bar chart en line chart"
```

L'ancienne version est gardée dans `<Nom>.Report.bak/` ; la trace commence par la
section « Modifications » ; le reste du rapport n'est pas retouché.

## 4. Le garde-fou (30 s)

Le LLM ne peut citer que des clés du dictionnaire de données : une clé inventée est
refusée par `valider_spec`, puis corrigée par le Concepteur sur les indications du
Critique. Les noms réels des colonnes sont rapprochés par `nlu/binding.py`.

## 5. Mesures manquantes, validées sur Power BI Desktop (2 min)

```bash
python -m generator "Quelle part de nos clients est en contrat mensuel, selon le mode de paiement ?" --sortie demo-autoReport --modele Teleco --mesures --modele-desktop teleco
```

Montrer `<Nom>.mesures_proposees.md` : le DAX proposé, « validée sur le modèle ».
Points à dire :

- le serveur MCP Microsoft tourne en lecture seule ; AutoReport n'appelle que
  « valider une requête », qui analyse le DAX sans l'exécuter ni lire de données ;
- les mesures proposées ne sont jamais créées ni utilisées par le rapport : un humain
  les relit d'abord.

## 6. Plusieurs tables : TelecomChurn (1 min)

```bash
python -m generator "Taux de resiliation selon que l'operateur est public ou prive." --dictionnaire tests/fixtures/dictionnaire_multi_tables.json --sortie demo-autoReport2 --modele TelecomChurn --sans-questions
```

Le visuel croise la table `operateurs` (statut public / privé) et la mesure de la table
`clients`, à travers la relation du modèle.

## 7. La preuve : l'évaluation (1 min)

```bash
python scripts/evaluer_agent.py --mode agent
```

Rejoue sans réseau les réponses enregistrées sur les 10 besoins de référence :
10/10 specs valides, pertinence 0,93 / 1,00 / 1,00 (KPI / dimensions / visuels) contre
0,78 / 0,90 / 0,60 pour l'ancien pipeline en un appel. Le badge du README montre la
suite de tests lancée à chaque push.

## 8. Limites (1 min)

- C'est une ébauche à relire, pas un rapport publié (pas de publication vers Power BI
  Service).
- Paliers gratuits : quelques dizaines de rapports par jour au plus.
- PBIR est encore un format en préversion chez Microsoft.
- Le dictionnaire de données doit exister et être relu pour chaque modèle (le
  constructeur `dictionary_builder` en écrit un brouillon).

## Filet de sécurité

- Quota épuisé : `--mode pipeline` (un seul appel), ou montrer les rapports déjà
  générés par les rejeux dans `out/evaluation_agent_<date>/`.
- Power BI Desktop fermé ou licence non acceptée : les mesures sont marquées « non
  validée sur le modèle », la commande ne plante pas.

Chiffres détaillés et historique : [evaluation.md](evaluation.md).
