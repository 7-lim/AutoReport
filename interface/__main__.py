"""python -m interface : lance l'interface web (Streamlit) dans le navigateur."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

APP = Path(__file__).resolve().parent / "app.py"


def main(argv: list[str] | None = None) -> int:
    # localhost seulement : la page appelle le LLM avec les cles de .env et ecrit dans
    # out/ ; elle ne doit pas etre joignable depuis le reseau
    commande = [sys.executable, "-m", "streamlit", "run", str(APP),
                "--server.address=localhost", "--browser.gatherUsageStats=false",
                *(argv if argv is not None else sys.argv[1:])]
    try:
        return subprocess.call(commande)
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
