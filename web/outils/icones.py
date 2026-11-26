"""Rend les icônes de l'appli à partir du logo, sans le retoucher.

Le fichier `design/Merlin_Logo.svg` est lu octet pour octet et affiché tel quel
(image SVG) sur le fond crème du médaillon de la maquette (#f4f1ea), calé en bas
comme sur l'écran d'ouverture ; Chromium sans fenêtre en fait une capture PNG.

  PLAYWRIGHT_BROWSERS_PATH=/opt/data/ms-playwright \
    /opt/data/venvs/scrapling/bin/python web/outils/icones.py
"""
from __future__ import annotations

import base64
import hashlib
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

RACINE = Path(__file__).resolve().parents[2]
LOGO = RACINE / "design" / "Merlin_Logo.svg"
SORTIE = RACINE / "web" / "static" / "icones"
TAILLES = {"apple-touch-icon.png": 180, "icone-192.png": 192, "icone-512.png": 512}
FOND = "#f4f1ea"


def main() -> int:
    octets = LOGO.read_bytes()
    print(f"logo {LOGO.relative_to(RACINE)} sha256={hashlib.sha256(octets).hexdigest()}")
    src = "data:image/svg+xml;base64," + base64.b64encode(octets).decode()
    SORTIE.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        nav = p.chromium.launch()
        for nom, cote in TAILLES.items():
            page = nav.new_page(viewport={"width": cote, "height": cote}, device_scale_factor=1)
            haut = round(cote * 0.9)  # le logo garde ses proportions (240 × 260)
            page.set_content(
                f"<html><body style='margin:0;width:{cote}px;height:{cote}px;background:{FOND};"
                f"display:flex;align-items:flex-end;justify-content:center;overflow:hidden'>"
                f"<img src='{src}' style='height:{haut}px;width:auto;display:block'></body></html>")
            page.wait_for_function("document.images[0].complete && document.images[0].naturalWidth > 0")
            page.screenshot(path=str(SORTIE / nom), clip={"x": 0, "y": 0, "width": cote, "height": cote})
            page.close()
            print(f"{nom} {cote}×{cote}")
        nav.close()
    assert hashlib.sha256(LOGO.read_bytes()).digest() == hashlib.sha256(octets).digest(), "logo modifié !"
    return 0


if __name__ == "__main__":
    sys.exit(main())
