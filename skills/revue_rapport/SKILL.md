---
name: revue_rapport
description: Grille de relecture d'un rapport genere (titres, doublons, choix des visuels, accessibilite) avant de le rendre.
---

# revue_rapport (connaissance, pas d'outil)

Grille appliquee au rapport avant de le rendre a l'equipe Power BI. Les points
marques **[Critique]** sont deja verifies sans LLM par `agents/critique.py` ;
la revue LLM du Critique relit le reste.

## Contenu

- **[Critique]** Chaque mesure et chaque axe du besoin (analyse de l'Analyste)
  apparaissent dans au moins un visuel.
- Rien n'est ajoute qui ne serve le besoin.
- **[Critique]** Pas de doublon : deux visuels ne montrent pas la meme mesure sur le
  meme axe.
- **[Critique]** Pas de table qui repete un graphique (meme axe, memes mesures).
- **[Critique]** 1 a 3 graphiques ; les cartes KPI ne comptent pas, mais ne servent
  que pour une valeur globale (vue d'ensemble, chiffres cles).
- Les filtres restreignent la population ; un "A versus B" est un axe, pas un filtre.

## Choix des visuels

- Barres pour des categories sans ordre, courbe pour une dimension ordonnee.
- **[Critique]** Pas de taux (%), de montant (EUR) et de nombre sur un meme axe de
  valeurs ; un combo, un nuage de points, une table ou une matrice les separent.
- Une legende (`Series`) a peu de valeurs ; sinon, un visuel par valeur ou une table.

## Titres

- **[Critique]** En francais, explicites : "<mesure> par <axe>" ("Taux de resiliation par type de
  contrat"), sans cle technique (`taux_resiliation`) ni abreviation obscure.
- Le titre du rapport resume le besoin ; **[Critique]** deux visuels n'ont pas le
  meme titre.

## Accessibilite

- Le titre affiche du visuel sert de premiere description : il doit se comprendre
  seul.
- Un texte alternatif (alt text) par visuel est recommande ; il n'est pas encore
  genere : a ajouter dans Power BI Desktop (Format > General > Texte de remplacement).
- Ne pas compter sur la couleur seule pour porter une information.
