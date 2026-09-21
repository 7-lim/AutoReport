"""Orchestrateur du constructeur de dictionnaire."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from nlu.config import Settings, load_settings
from dictionary_builder.critic import ResultatCritique, boucle_correction
from dictionary_builder.model_reader import inventaire_depuis_csv, lire_modele
from dictionary_builder.profiler import profiler_tables


@dataclass(frozen=True)
class ResultatConstruction:
    critique: ResultatCritique
    dictionnaire: Path
    rapport: Path


def _nom_sain(nom: str) -> str:
    nom = nom.strip()
    if not nom or Path(nom).name != nom or nom in {".", ".."}:
        raise ValueError("Le nom du dictionnaire doit etre un simple nom non vide.")
    return nom


def _rapport(resultat: ResultatCritique, *, source: str, trace: dict) -> str:
    dico = resultat.dico
    lignes = [
        "# Rapport de construction du dictionnaire",
        "",
        f"- Source de l'inventaire : `{source}`",
        f"- Modele semantique : `{dico.modele_semantique.nom or '(sans nom)'}`",
        f"- Tours Linguiste-Critique : {resultat.tours}",
        f"- Tables : {len(dico.modele_semantique.tables)}",
        f"- Dimensions : {len(dico.dimensions)}",
        f"- Mesures : {len(dico.mesures)}",
        f"- Relations : {len(dico.modele_semantique.relations)}",
        f"- Verdict structurel : {'OK' if resultat.ok else 'ERREURS'}",
        "",
        "## Tables",
        "",
    ]
    for table in dico.modele_semantique.tables:
        cle = f", cle `{table.cle}`" if table.cle else ""
        lignes.append(f"- **{table.nom}** ({table.role}{cle})")
    lignes.extend(["", "## Problemes signales", ""])
    if resultat.problemes:
        lignes.extend(f"- {probleme}" for probleme in resultat.problemes)
    else:
        lignes.append("- Aucun probleme.")
    if trace.get("tables"):
        lignes.extend(["", "## Traces des agents", ""])
        lignes.extend(
            f"- **{table}** : {details.get('mode', 'inconnu')}"
            for table, details in trace["tables"].items()
        )
    return "\n".join(lignes) + "\n"


def construire_dictionnaire(
    *,
    modele: str | Path | None = None,
    csv: dict[str, str | Path] | None = None,
    sortie: str | Path = ".",
    nom: str = "dataset",
    langue_donnees: str = "fr",
    settings: Settings | None = None,
    max_tours: int = 2,
) -> ResultatConstruction:
    """Construit le brouillon JSON et le rapport Markdown."""
    if modele is None and not csv:
        raise ValueError("Fournir un modele TMDL, des CSV, ou les deux.")
    if max_tours < 1:
        raise ValueError("max_tours doit etre au moins egal a 1")

    csv_paths = {table: Path(path) for table, path in (csv or {}).items()}
    if modele is not None:
        modele_path = Path(modele)
        if not modele_path.is_dir():
            raise FileNotFoundError(f"Modele introuvable : {modele_path}")
        inventaire = lire_modele(modele_path)
        source = str(modele_path)
    else:
        for path in csv_paths.values():
            if not path.is_file():
                raise FileNotFoundError(f"CSV introuvable : {path}")
        inventaire = inventaire_depuis_csv(csv_paths)

    for path in csv_paths.values():
        if not path.is_file():
            raise FileNotFoundError(f"CSV introuvable : {path}")
    source_parts = ([str(modele)] if modele is not None else [])
    source_parts.extend(f"{table}={path}" for table, path in csv_paths.items())
    source = ", ".join(source_parts)

    profils = profiler_tables(csv_paths) if csv_paths else {}
    trace: dict = {}
    critique = boucle_correction(
        inventaire,
        profils,
        nom_modele=_nom_sain(nom),
        langue_donnees=langue_donnees,
        settings=settings or load_settings(),
        max_tours=max_tours,
        trace=trace,
    )
    destination = Path(sortie)
    destination.mkdir(parents=True, exist_ok=True)
    prefix = _nom_sain(nom)
    dictionnaire = destination / f"{prefix}_dictionary.draft.json"
    rapport = destination / f"{prefix}_dictionary.rapport.md"
    dictionnaire.write_text(
        json.dumps(critique.dico.model_dump(mode="json"), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    rapport.write_text(_rapport(critique, source=source, trace=trace), encoding="utf-8")
    return ResultatConstruction(critique=critique, dictionnaire=dictionnaire, rapport=rapport)


build_dictionary = construire_dictionnaire
