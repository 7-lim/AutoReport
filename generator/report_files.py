"""Fichiers PBIR de niveau rapport / page (hors visual.json)."""

from __future__ import annotations

import uuid

from generator.schemas import (
    BASE_THEME_FILE,
    BASE_THEME_NAME,
    BASE_THEME_VERSION_AT_IMPORT,
    DATASET_DEFINITION_VERSION,
    PBIR_VERSION,
    SCHEMA_DEFINITION_PROPERTIES,
    SCHEMA_PAGE,
    SCHEMA_PAGES_METADATA,
    SCHEMA_PLATFORM,
    SCHEMA_REPORT,
    SCHEMA_VERSION_METADATA,
)

PAGE_LARGEUR = 1280
PAGE_HAUTEUR = 720


def definition_pbir(modele_nom: str) -> dict:
    """definition.pbir : reference (byPath) au modele semantique ouvert a cote.

    Le chemin utilise toujours '/' comme separateur (regle PBIR).
    """
    return {
        "$schema": SCHEMA_DEFINITION_PROPERTIES,
        "version": DATASET_DEFINITION_VERSION,
        "datasetReference": {"byPath": {"path": f"../{modele_nom}.SemanticModel"}},
    }


def version_json() -> dict:
    return {"$schema": SCHEMA_VERSION_METADATA, "version": PBIR_VERSION}


def report_json(filtres: list[dict] | None = None) -> dict:
    """report.json ; `filtres` : entrees de filterConfig (niveau rapport)."""
    return {
        "$schema": SCHEMA_REPORT,
        "themeCollection": {
            "baseTheme": {
                "name": BASE_THEME_NAME,
                "reportVersionAtImport": BASE_THEME_VERSION_AT_IMPORT,
                "type": "SharedResources",
            }
        },
        "filterConfig": {"filters": list(filtres or [])},
        "resourcePackages": [
            {
                "name": "SharedResources",
                "type": "SharedResources",
                "items": [
                    {
                        "name": BASE_THEME_NAME,
                        "path": f"BaseThemes/{BASE_THEME_FILE}",
                        "type": "BaseTheme",
                    }
                ],
            }
        ],
        "settings": {
            "useStylableVisualContainerHeader": True,
            "defaultDrillFilterOtherVisuals": True,
            "useEnhancedTooltips": True,
        },
    }


def pages_json(page_names: list[str]) -> dict:
    """pages.json : ordre des pages ; la premiere est ouverte par defaut."""
    return {
        "$schema": SCHEMA_PAGES_METADATA,
        "pageOrder": list(page_names),
        "activePageName": page_names[0],
    }


def page_json(name: str, display_name: str) -> dict:
    return {
        "$schema": SCHEMA_PAGE,
        "name": name,
        "displayName": display_name,
        "displayOption": "FitToPage",
        "height": PAGE_HAUTEUR,
        "width": PAGE_LARGEUR,
    }


def platform_json(display_name: str) -> dict:
    """.platform : metadonnees Fabric/Git. logicalId neuf a chaque generation."""
    return {
        "$schema": SCHEMA_PLATFORM,
        "metadata": {"type": "Report", "displayName": display_name},
        "config": {"version": "2.0", "logicalId": str(uuid.uuid4())},
    }
