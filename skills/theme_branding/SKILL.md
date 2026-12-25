---
name: theme_branding
description: Theme visuel des rapports generes (theme de base CY24SU10) et regles de couleur.
---

# theme_branding (connaissance, pas d'outil)

## Theme actuel

- Chaque rapport embarque le theme de base Microsoft `CY24SU10`
  (`StaticResources/SharedResources/BaseThemes/`, reference dans `report.json`).
- Couleurs des series, dans l'ordre : `#118DFF`, `#12239E`, `#E66C37`, `#6B007B`,
  `#E044A7`, `#744EC2`, `#D9B300`, `#D64550`...
- Couleurs semantiques : bon `#1AAB40`, neutre `#D9B300`, mauvais `#D64554` ;
  texte `#252423` sur fond `#FFFFFF`.
- Les visuels generes n'ont pas de couleur en dur : ils suivent le theme. Titre
  affiche et bordure sont actives par les templates.

## Regles

- Garder les couleurs du theme : une couleur fixee dans un visuel ne suit plus un
  changement de theme.
- Une meme dimension garde les memes couleurs d'un visuel a l'autre (meme legende,
  meme ordre de valeurs).
- Rouge = mauvais : pour le churn, une hausse est une mauvaise nouvelle. Ne pas
  utiliser la couleur "bon" pour un taux de resiliation eleve.
- Un graphique a une seule mesure n'a pas besoin de legende.

## Charte d'entreprise (a venir)

Un theme personnalise (fichier JSON de theme Power BI : `dataColors`, polices,
couleurs semantiques) pourra remplacer le theme de base, embarque au meme endroit et
reference dans `report.json`. Rien a changer dans les visuels s'ils suivent le theme.
