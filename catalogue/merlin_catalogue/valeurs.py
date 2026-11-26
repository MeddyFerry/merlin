"""Lecture des valeurs numériques telles que les sources les écrivent."""
from __future__ import annotations

import re
from typing import Optional

_INF = re.compile(r"^<\s*(?P<v>[0-9]+(?:[.,][0-9]+)?)$")


def nombre(brut: Optional[str], *, inferieur_a: str = "moitie") -> Optional[float]:
    """Convertit une valeur de table en nombre.

    - ``"12,5"`` ou ``"12.5"`` : 12.5
    - ``"traces"`` : 0.0 (présence non quantifiable, négligeable)
    - ``"< 0,5"`` : selon ``inferieur_a`` : ``"moitie"`` (0.25, convention des
      tables de composition), ``"zero"`` ou ``"borne"`` (0.5)
    - ``"-"``, vide, ``None`` : ``None`` (donnée absente)
    """
    if brut is None:
        return None
    s = str(brut).strip().replace("\u00a0", " ")
    if s in ("", "-", "nd", "NA", "n/a"):
        return None
    if s.lower() == "traces":
        return 0.0
    m = _INF.match(s)
    if m:
        borne = float(m.group("v").replace(",", "."))
        if inferieur_a == "zero":
            return 0.0
        if inferieur_a == "borne":
            return borne
        return borne / 2
    try:
        return float(s.replace(",", "."))
    except ValueError:
        return None


def code_barres(brut: Optional[str]) -> Optional[str]:
    """Normalise un EAN/UPC : chiffres seuls, 8 à 14 chiffres, clé de contrôle juste."""
    if not brut:
        return None
    s = re.sub(r"\D", "", str(brut))
    if not 8 <= len(s) <= 14:
        return None
    corps, cle = s[:-1], int(s[-1])
    total = sum(int(c) * (3 if i % 2 == 0 else 1) for i, c in enumerate(reversed(corps)))
    if (10 - total % 10) % 10 != cle:
        return None
    return s.zfill(13) if len(s) in (12, 13) else s
