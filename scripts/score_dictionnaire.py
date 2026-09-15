"""Score d'un dictionnaire genere contre un dictionnaire de reference."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from dictionary_builder.scorer import main


if __name__ == "__main__":
    raise SystemExit(main())
