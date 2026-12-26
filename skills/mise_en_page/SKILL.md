---
name: mise_en_page
description: Repartir les visuels en pages et les placer (cartes KPI en haut, grille 2 colonnes, 4 visuels par page).
---

# mise_en_page (pages 1280 x 720)

## Regles

- Par page : les cartes KPI sur une rangee en haut (hauteur 120), les autres
  visuels dans une grille 2 colonnes en dessous (1 colonne s'il n'y en a qu'un).
  Marges de 24, gouttieres de 16 ; un graphique fait au moins 180 de haut.
- 4 visuels au plus par page. Au-dela, plusieurs pages : les cartes KPI d'abord
  (premiere page), puis les autres visuels dans l'ordre de la spec, 4 par page.
- Noms des pages : la premiere garde le nom du rapport, les suivantes prennent le
  suffixe `_p2`, `_p3`... ; avec plusieurs pages, le nom affiche porte `(k/n)`.
- L'ordre de tabulation (`tabOrder`) suit l'ordre de placement : cartes, puis
  graphiques ligne par ligne.

## Pieges

- La spec ne decide pas des pages : un besoin de 1 a 3 visuels (regle d'economie)
  tient toujours sur une page.
- Plus de 4 cartes KPI : la premiere page n'a que des cartes, les graphiques
  commencent page 2. Mieux vaut moins de cartes.

## Exemple

6 visuels : 2 cartes KPI + 4 graphiques.
- page 1 : les 2 cartes en haut, puis les 2 premiers graphiques cote a cote ;
- page 2 (`<nom>_p2`) : les 2 graphiques restants.
