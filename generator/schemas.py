"""Versions de schema PBIR utilisees par le generateur.

Jeu coherent repris d'un export reel recent de Power BI Desktop (decembre 2025).
Les schemas PBIR evoluent ~tous les mois : ne bouger ces constantes que
volontairement, et toutes ensemble (ne pas melanger les versions dans un rapport).
Reference : https://learn.microsoft.com/power-bi/developer/projects/projects-report
"""

from __future__ import annotations

_BASE = "https://developer.microsoft.com/json-schemas/fabric/item/report"

SCHEMA_DEFINITION_PROPERTIES = f"{_BASE}/definitionProperties/2.0.0/schema.json"
SCHEMA_VERSION_METADATA = f"{_BASE}/definition/versionMetadata/1.0.0/schema.json"
SCHEMA_REPORT = f"{_BASE}/definition/report/3.0.0/schema.json"
SCHEMA_PAGES_METADATA = f"{_BASE}/definition/pagesMetadata/1.0.0/schema.json"
SCHEMA_PAGE = f"{_BASE}/definition/page/2.0.0/schema.json"
SCHEMA_VISUAL_CONTAINER = f"{_BASE}/definition/visualContainer/2.4.0/schema.json"
SCHEMA_PLATFORM = (
    "https://developer.microsoft.com/json-schemas/fabric/gitIntegration/"
    "platformProperties/2.0.0/schema.json"
)

# definition.pbir : format de definition du rapport (4.0 = PBIR, dossier /definition).
DATASET_DEFINITION_VERSION = "4.0"
# definition/version.json : version des fichiers PBIR.
PBIR_VERSION = "2.0.0"

# Theme de base Microsoft embarque (StaticResources/SharedResources/BaseThemes/).
BASE_THEME_NAME = "CY24SU10"
BASE_THEME_FILE = f"{BASE_THEME_NAME}.json"
# Valeurs 'reportVersionAtImport' de l'export de reference (gerees par Desktop,
# reecrites a la sauvegarde ; presentes ici pour coller a un export valide).
BASE_THEME_VERSION_AT_IMPORT = {"visual": "1.8.95", "report": "2.0.95", "page": "1.3.95"}
