"""Tests de la web app : rend importables `merlin_web` et `merlin_catalogue`."""
import sys
from pathlib import Path

RACINE = Path(__file__).resolve().parents[2]
for _p in (RACINE / "web", RACINE / "catalogue"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))
