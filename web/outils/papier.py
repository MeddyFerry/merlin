"""Texture de papier des surfaces crème (lot web v3) : grain très léger, raccordable, sans dépendance.

Écrit `web/static/papier.png` (128 × 128, RGBA 8 bits). Déterministe (graine fixe) : relancer donne
le même fichier. Le grain est borné (alpha ≤ 4 %) ; tests/test_couleurs.py vérifie que chaque texte posé
sur la crème garde 4,5:1 sur le pire grain.

  python3 web/outils/papier.py
"""
import random
import struct
import zlib
from pathlib import Path

COTE = 128
GRAINE = 26112026
SORTIE = Path(__file__).resolve().parents[1] / "static" / "papier.png"


def morceau(type_: bytes, corps: bytes) -> bytes:
    return struct.pack(">I", len(corps)) + type_ + corps + struct.pack(">I", zlib.crc32(type_ + corps) & 0xFFFFFFFF)


def pixels() -> list[bytes]:
    hasard = random.Random(GRAINE)
    lignes = []
    for _ in range(COTE):
        ligne = bytearray()
        for _ in range(COTE):
            t = hasard.random()
            if t < 0.10:  # fibre sombre, brun chaud
                ligne += bytes((150, 120, 90, hasard.randint(4, 10)))
            elif t < 0.16:  # point clair
                ligne += bytes((255, 252, 245, hasard.randint(8, 16)))
            else:
                ligne += bytes((0, 0, 0, 0))
        lignes.append(bytes(ligne))
    return lignes


def ecrire(chemin: Path = SORTIE) -> Path:
    brut = b"".join(b"\x00" + ligne for ligne in pixels())  # filtre 0 sur chaque ligne
    png = (b"\x89PNG\r\n\x1a\n" + morceau(b"IHDR", struct.pack(">IIBBBBB", COTE, COTE, 8, 6, 0, 0, 0))
           + morceau(b"IDAT", zlib.compress(brut, 9)) + morceau(b"IEND", b""))
    chemin.write_bytes(png)
    return chemin


if __name__ == "__main__":
    print(ecrire())
