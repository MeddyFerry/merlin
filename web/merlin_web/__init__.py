"""Web app Merlin (PWA) : serveur Python standard, sans dépendance.

Rend le paquet du catalogue (`catalogue/merlin_catalogue`) importable quand le
serveur est lancé depuis `web/` (`python3 -m merlin_web`).
"""
import sys
from pathlib import Path

RACINE_DEPOT = Path(__file__).resolve().parents[2]
_CATALOGUE = RACINE_DEPOT / "catalogue"
if str(_CATALOGUE) not in sys.path:
    sys.path.insert(0, str(_CATALOGUE))
