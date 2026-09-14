"""Constructeur de dictionnaire de donnees (multi-agents).

A partir d'un modele semantique Power BI (TMDL sur disque) et d'echantillons CSV,
produit une *ebauche* de dictionnaire de donnees FR (`data_dictionary/*.json`),
relue ensuite a la main. Automatise l'unique fichier couple au dataset.

Agents :
  - lecteur de modele   (`model_reader`)  : TMDL -> inventaire (deterministe)
  - profileur           (`profiler`)      : CSV  -> stats par colonne (deterministe)
  - linguiste           (`enrich`)        : libelles / alias / synonymes FR (LLM)
  - critique            (`critic`)        : coherence du dictionnaire assemble
  - orchestrateur       (`build`)         : enchaine + boucle linguiste <-> critique

Sortie : `<nom>_dictionary.draft.json` + `<nom>_dictionary.rapport.md`.
"""

from __future__ import annotations

from dictionary_builder.scorer import ResultatScore, evaluer_dictionnaire, score_dictionnaire

__all__ = ["__version__", "ResultatScore", "evaluer_dictionnaire", "score_dictionnaire"]

__version__ = "0.1.0"
