"""Portions usuelles (pot, tranche, c. à soupe…) quand la source les donne.

Fichier SQLite séparé ``portions.db`` : rien n'est jamais écrit dans catalogue.db ni merlin.db.
La construction se fait d'un bloc dans un fichier temporaire du même dossier, mis en place par
``os.replace`` : un lecteur voit l'ancien fichier ou le nouveau, jamais un fichier à moitié écrit.

Sources (fichiers bruts lus en flux, Python standard seulement) :

- Open Food Facts, export CSV : ``serving_size`` (texte libre, ex. « 1 pot (125 g) ») et
  ``serving_quantity`` (nombre). L'export ne donne pas l'unité de ``serving_quantity`` : la ligne
  n'est gardée que si le texte contient une quantité métrique égale à ce nombre (g, kg, ml, cl,
  dl, l), qui fixe l'unité ; sinon l'unité n'est pas sûre et la ligne est ignorée.
- USDA Branded : ``servingSize`` + ``servingSizeUnit`` (g ou ml) + ``householdServingFullText``.
- USDA SR Legacy et Foundation : ``foodPortions`` (amount, modifier ou measureUnit.name,
  portionDescription, gramWeight).
- Ciqual ne donne pas de portions.

Garde-fous : quantité entre 1 et 2000 (g ou ml) ; libellé nettoyé (espaces, au plus 60
caractères, aucun caractère de contrôle, aucun chevron « < » ou « > » : un texte comme
« <<the image has th… » n'est pas une mesure) de la forme « <mesure> (<quantité> <unité>) » ; mesures
courantes traduites en français (cup → tasse, tbsp → c. à soupe…), le reste gardé tel quel ;
au plus 4 portions par aliment, sans doublon ; une portion sans mesure de 100 g (ou 100 ml)
pile n'apporte rien (c'est la base des valeurs) : ignorée.
"""
from __future__ import annotations

import csv
import math
import os
import re
import sqlite3
import sys
import time
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterable, Iterator, Optional

from .sources import off as source_off
from .sources import usda as source_usda
from .valeurs import code_barres, nombre

QTE_MIN = 1.0
QTE_MAX = 2000.0
LONGUEUR_MAX = 60
PAR_ALIMENT = 4
VERSION_SCHEMA = "1"

SCHEMA = """
CREATE TABLE portion (
  cle TEXT NOT NULL,
  libelle TEXT NOT NULL,
  quantite REAL NOT NULL,
  unite TEXT NOT NULL CHECK (unite IN ('g','ml')),
  source TEXT NOT NULL,
  PRIMARY KEY (cle, libelle)
) WITHOUT ROWID;
CREATE TABLE meta (
  cle TEXT PRIMARY KEY,
  valeur TEXT NOT NULL
);
"""

# Clé de liste en tête du JSON USDA -> nom de la source (mêmes noms que les lots du catalogue).
SOURCES_USDA = {
    "FoundationFoods": "usda_foundation",
    "SRLegacyFoods": "usda_sr_legacy",
    "BrandedFoods": "usda_branded",
    "SurveyFoods": "usda_survey",
}
UNITES_USDA = {"g": "g", "grm": "g", "gm": "g", "ml": "ml", "mlt": "ml"}

# --- Nettoyage du texte -------------------------------------------------------------------

_CONTROLE = re.compile(r"[\x00-\x1f\x7f-\x9f\u200b-\u200f\u2028-\u202e\u2060-\u2064\ufeff]")
_LETTRE = re.compile(r"[^\W\d_]")
_FRACTIONS_UNICODE = {"½": " 1/2", "¼": " 1/4", "¾": " 3/4", "⅓": " 1/3", "⅔": " 2/3", "⅛": " 1/8"}


def propre(texte) -> str:
    """Texte sur une ligne : NFC, caractères de contrôle et espaces multiples remplacés."""
    t = unicodedata.normalize("NFC", "" if texte is None else str(texte))
    t = _CONTROLE.sub(" ", t)
    return " ".join(t.split())


def _flottant(v) -> Optional[float]:
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        x = float(v)
    else:
        x = nombre(str(v))
        if x is None:
            return None
    return x if math.isfinite(x) else None


def nombre_fr(x: float) -> str:
    """125.0 -> « 125 », 62.5 -> « 62,5 » (une décimale au plus)."""
    x = round(x, 1)
    return str(int(x)) if x == int(x) else f"{x:.1f}".replace(".", ",")


# --- Quantités métriques dans un texte libre ----------------------------------------------

_UNITES_METRIQUES = {
    **{u: ("g", 1.0) for u in ("g", "gr", "grs", "grm", "gm", "gms", "gram", "grams", "gramm", "gramme",
                               "grammes", "grammi", "gramos")},
    **{u: ("g", 1000.0) for u in ("kg", "kgs")},
    **{u: ("ml", 1.0) for u in ("ml", "mlt", "millilitre", "millilitres", "milliliter", "milliliters")},
    "cl": ("ml", 10.0),
    "dl": ("ml", 100.0),
    **{u: ("ml", 1000.0) for u in ("l", "lt", "litre", "litres", "liter", "liters")},
}
_QTE = re.compile(
    r"(?<![\w.,/])(\d+(?:[.,]\d+)?)\s*("
    + "|".join(sorted(_UNITES_METRIQUES, key=len, reverse=True))
    + r")(?![^\W\d_])\.?",
    re.I,
)


def jeton_quantite(texte: str, q: float) -> Optional[tuple[str, int, int]]:
    """Cherche dans ``texte`` une quantité métrique égale à ``q`` (à 1 % près) ;
    rend (unité g|ml, début, fin) du premier jeton trouvé, sinon None."""
    for m in _QTE.finditer(texte):
        connue = _UNITES_METRIQUES.get(m.group(2).lower())
        if connue is None:  # re.I apparie aussi des lettres non ASCII (« K » Kelvin…) : on écarte
            continue
        unite, facteur = connue
        v = float(m.group(1).replace(",", "."))
        if abs(v * facteur - q) <= max(0.01 * q, 0.05):
            return unite, m.start(), m.end()
    return None


# --- Mesure : épuration, montant, traduction ----------------------------------------------

_MOTS_VIDES_FIN = {"de", "d'", "of", "soit", "env", "env.", "environ", "approx", "approx.", "about", "ca", "ca.",
                   "per", "par", "pour", "for", "ou", "or", "x", "=", "net", "e", "℮", "à", "a"}
_MOTS_VIDES_DEBUT = {"soit", "env", "env.", "environ", "approx", "approx.", "about", "ca", "ca.", "per", "par",
                     "pour", "for", "=", "x"}
_BORD_DEBUT = re.compile(r"^[\s=:;,/\-–—~≈+*.|]+")
_BORD_FIN = re.compile(r"[\s=:;,/\-–—~≈+*|(\[]+$")
_PAREN_VIDE = re.compile(r"\(\s*[=:;,/\-–—~.]*\s*\)|\[\s*\]")


def _epurer(m: str) -> str:
    """Retire les restes laissés par l'ablation de la quantité : parenthèses vides,
    séparateurs et petits mots (« de », « soit », « per »…) en bordure."""
    for _ in range(5):
        avant = m
        m = " ".join(_PAREN_VIDE.sub(" ", m).split())
        m = _BORD_FIN.sub("", _BORD_DEBUT.sub("", m))
        mots = m.split(" ") if m else []
        while mots and mots[-1].casefold() in _MOTS_VIDES_FIN:
            mots.pop()
        while mots and mots[0].casefold() in _MOTS_VIDES_DEBUT:
            mots.pop(0)
        m = " ".join(mots)
        if m.startswith("(") and m.endswith(")") and m.count("(") == 1:
            m = m[1:-1].strip()
        if m == avant:
            break
    if m.count("(") != m.count(")"):
        m = " ".join(m.replace("(", " ").replace(")", " ").split())
    return m


_MONTANT = re.compile(
    r"^(?:(?P<e>\d+)\s+(?P<n1>\d+)/(?P<d1>\d+)|(?P<n2>\d+)/(?P<d2>\d+)|(?P<x>\d+(?:[.,]\d+)?|[.,]\d+))"
    r"(?![\d/.,])\s*"
)
_FRACTIONS = ((0.125, "1/8"), (0.25, "1/4"), (1 / 3, "1/3"), (0.5, "1/2"), (2 / 3, "2/3"), (0.75, "3/4"))


def _montant(m: str) -> tuple[Optional[float], str]:
    """« 1/2 cup » -> (0.5, « cup ») ; sans montant en tête : (None, texte)."""
    r = _MONTANT.match(m)
    if not r:
        return None, m
    if r.group("e"):
        d = int(r.group("d1"))
        v = int(r.group("e")) + int(r.group("n1")) / d if d else None
    elif r.group("n2"):
        d = int(r.group("d2"))
        v = int(r.group("n2")) / d if d else None
    else:
        v = float(r.group("x").replace(",", "."))
    if v is None or not math.isfinite(v):
        return None, m
    return v, m[r.end():]


def montant_fr(v: float) -> str:
    """1.0 -> « 1 » ; 0.5 -> « 1/2 » ; 0.333 -> « 1/3 » ; 1.5 -> « 1,5 »."""
    if abs(v - round(v)) < 1e-6:
        return str(int(round(v)))
    if v < 1:
        for f, t in _FRACTIONS:
            if abs(v - f) < 0.01:
                return t
    return f"{v:.2f}".rstrip("0").rstrip(".").replace(".", ",")


_SOUPE = ("c. à soupe", "c. à soupe", "f")
_CAFE = ("c. à café", "c. à café", "f")
# Mesures dont la traduction est sûre : (singulier, pluriel, genre). Le reste est gardé tel quel.
MESURES = {
    **{k: ("tasse", "tasses", "f") for k in ("cup", "cups")},
    **{k: _SOUPE for k in ("tablespoon", "tablespoons", "tbsp", "tbsps", "tbs", "tbl", "tblsp")},
    **{k: _CAFE for k in ("teaspoon", "teaspoons", "tsp", "tsps")},
    **{k: ("tranche", "tranches", "f") for k in ("slice", "slices")},
    **{k: ("pièce", "pièces", "f") for k in ("piece", "pieces", "pc", "pcs")},
    **{k: ("portion", "portions", "f") for k in ("serving", "servings", "nlea serving")},
    "racc": ("portion de référence", "portions de référence", "f"),
    "each": ("unité", "unités", "f"),
    **{k: ("bouteille", "bouteilles", "f") for k in ("bottle", "bottles")},
    **{k: ("barre", "barres", "f") for k in ("bar", "bars")},
    **{k: ("boîte", "boîtes", "f") for k in ("can", "cans", "box", "boxes")},
    **{k: ("paquet", "paquets", "m") for k in ("package", "packages", "pkg")},
    **{k: ("sachet", "sachets", "m") for k in ("packet", "packets", "bag", "bags")},
    **{k: ("pot", "pots", "m") for k in ("jar", "jars")},
    **{k: ("contenant", "contenants", "m") for k in ("container", "containers")},
    **{k: ("œuf", "œufs", "m") for k in ("egg", "eggs")},
    **{k: ("biscuit", "biscuits", "m") for k in ("cookie", "cookies")},
    **{k: ("filet", "filets", "m") for k in ("fillet", "fillets")},
    **{k: ("feuille", "feuilles", "f") for k in ("leaf", "leaves")},
    **{k: ("gousse", "gousses", "f") for k in ("clove", "cloves")},
    **{k: ("quartier", "quartiers", "m") for k in ("wedge", "wedges")},
    **{k: ("verre", "verres", "m") for k in ("glass", "glasses")},
    **{k: ("bol", "bols", "m") for k in ("bowl", "bowls")},
    **{k: ("saucisse", "saucisses", "f") for k in ("link", "links")},
    **{k: ("côtelette", "côtelettes", "f") for k in ("chop", "chops")},
    **{k: ("rôti", "rôtis", "m") for k in ("roast", "roasts")},
    **{k: ("sachet de thé", "sachets de thé", "m") for k in ("tea bag", "tea bags")},
    "medium": ("de taille moyenne", "de taille moyenne", "f"),
    "large": ("de grande taille", "de grande taille", "f"),
    "extra large": ("de très grande taille", "de très grande taille", "f"),
    "small": ("de petite taille", "de petite taille", "f"),
}
# Adjectifs de taille : traduits seulement s'ils sont seuls (« 1 large »), pas dans « 1 large tranche ».
TAILLES = {"medium", "large", "extra large", "small"}
# Précisions sur l'aliment (« 1 tasse, haché ») : forme neutre (masculin), le genre de l'aliment est inconnu.
MODIFS = {
    "chopped": "haché", "chopped or diced": "haché ou en dés", "diced": "en dés", "cubed": "en cubes",
    "cubes": "en cubes", "sliced": "en tranches", "slices": "en tranches", "shredded": "râpé",
    "grated": "râpé", "mashed": "en purée", "pureed": "en purée", "halves": "en moitiés",
    "pieces": "en morceaux", "chunks": "en morceaux", "raw": "cru", "cooked": "cuit", "drained": "égoutté",
    "drained solids": "égoutté", "whole": "entier", "packed": "tassé", "sifted": "tamisé",
    "unsifted": "non tamisé", "melted": "fondu", "boneless": "sans os", "with skin": "avec peau",
    "without skin": "sans peau", "peeled": "pelé", "pitted": "dénoyauté", "thawed": "décongelé",
    "crushed": "écrasé", "frozen": "surgelé", "canned": "en conserve",
}
# Précisions sur la mesure elle-même (« slice, thick ») : accord avec le genre de la mesure (f, m).
MODIFS_MESURE = {
    "thin": ("fine", "fin"), "thick": ("épaisse", "épais"), "small": ("petite", "petit"),
    "medium": ("moyenne", "moyen"), "large": ("grande", "grand"), "extra large": ("très grande", "très grand"),
}
# Texte de remplissage au lieu d'une mesure (USDA Branded : « none »…).
_VIDES = {"none", "n/a", "na", "null", "nan", "not applicable", "-"}
_REF_NDB = re.compile(r"\s*\bfrom \d{4,6}\b", re.I)  # « cup From 19191 » : renvoi à une autre fiche
_TETE = re.compile(
    r"^(?P<t>" + "|".join(re.escape(k) for k in sorted(MESURES, key=len, reverse=True)) + r")\.?(?=$|[\s,(;:])",
    re.I,
)
# Mesure qui n'est qu'un poids ou un volume (« 1 oz », « 8 OZA », « 100 GRM ») : pas une portion en soi.
_POIDS = re.compile(
    r"^(?:fl\.?\s*oz|ounces?|onz|oza|oz|lbs?|pounds?|kgs?|grams?|grammes?|grm|grs?|gms?|g|"
    r"millilit(?:re|er)s?|mlt|ml|cl|dl|l)\.?(?=$|[\s,(;:])",
    re.I,
)
_PAREN_OZ = re.compile(r"\(\s*(?:\d+(?:[.,]\d+)?\s*)?(?:fl\.?\s*)?oz\.?\s*\)", re.I)
_PAREN_NLEA = re.compile(r"\(\s*1?\s*nlea serving\s*\)", re.I)
_MODIF_POIDS = re.compile(r"^\d+(?:[.,]\d+)?\s*(?:fl\.?\s*)?(?:oz|g|ml)\.?$", re.I)


def _traduire(m: str) -> tuple[str, bool, bool]:
    """Rend (mesure en français si possible, traduite ?, n'est qu'un poids/volume ?)."""
    for k, v in _FRACTIONS_UNICODE.items():
        m = m.replace(k, v)
    m = " ".join(_PAREN_NLEA.sub(" ", _PAREN_OZ.sub(" ", m)).split())
    if _LETTRE.search(m) and m == m.upper():
        m = m.lower()  # « 1 BOTTLE » -> « 1 bottle »
    v, reste = _montant(m)
    txt_montant = montant_fr(v) if v is not None else ""
    if _POIDS.match(reste):
        return "", False, True
    t = _TETE.match(reste)
    apres = reste[t.end():].strip() if t else ""
    # re.I apparie aussi « PıECE » (i sans point) : seule une clé exacte du dictionnaire compte
    cle_tete = t.group("t").lower() if t else ""
    traduction = MESURES.get(cle_tete)
    if cle_tete in TAILLES and apres and apres[0] not in ",(":
        traduction = None
    if traduction is None:
        texte = f"{txt_montant} {reste}".strip() if v is not None else m
        return texte, False, False
    sing, plur, genre = traduction
    pluriel = v is not None and v >= 2
    tete = plur if pluriel else sing
    if apres.startswith(","):
        modif, sep = apres[1:].strip(), ", "
    else:
        modif, sep = apres, " "
    cle = modif.casefold().strip(" .;:")
    if not cle or _MODIF_POIDS.match(cle):
        suffixe = ""
    elif cle in MODIFS:
        suffixe = ", " + MODIFS[cle]
    elif cle in MODIFS_MESURE and cle_tete not in TAILLES:
        adj = MODIFS_MESURE[cle][0 if genre == "f" else 1]
        suffixe = ", " + (adj + "s" if pluriel and not adj.endswith("s") else adj)
    else:
        suffixe = sep + modif  # traduction pas sûre : texte d'origine
    return f"{txt_montant} {tete}{suffixe}".strip(), True, False


def libelle(mesure: str, quantite: float, unite: str, *, poids: str = "portion") -> Optional[tuple[str, bool]]:
    """Libellé final « <mesure> (<quantité> <unité>) » et drapeau « traduit », ou None si la
    portion est à écarter. ``poids`` : sort d'une mesure qui n'est qu'un poids (« 1 oz ») :
    « portion » (portion du fabricant : on garde la quantité sous le nom « portion ») ou
    « ignorer » (simple conversion d'unité, USDA foodPortions)."""
    texte = _epurer(propre(mesure))
    if "\ufffd" in texte:
        return None  # caractère de remplacement : texte source mal encodé, illisible
    if texte.casefold() in _VIDES:
        texte = ""
    texte, traduit, est_poids = _traduire(texte)
    if est_poids:
        if poids == "ignorer":
            return None
        texte, traduit = "", False
    texte = _epurer(texte)
    if not _LETTRE.search(texte):
        texte = ""
    if texte.casefold() in ("", "portion", "1 portion") and round(quantite, 1) == 100:
        return None  # 100 g / 100 ml : la base des valeurs, rien à apprendre
    lib = f"{texte or 'portion'} ({nombre_fr(quantite)} {unite})"
    if len(lib) > LONGUEUR_MAX or _CONTROLE.search(lib) or "<" in lib or ">" in lib:
        return None  # chevrons : texte de la source qui n'est pas une mesure (relecture t_7c6e5b36, m4)
    return lib, traduit


# --- Open Food Facts ----------------------------------------------------------------------

def portion_off(serving_size, serving_quantity) -> Optional[tuple[str, float, str]]:
    """(libellé, quantité, unité) d'une ligne OFF, ou None (unité pas sûre, hors bornes…)."""
    q = _flottant(serving_quantity)
    if q is None:
        return None
    q = round(q, 1)
    if not QTE_MIN <= q <= QTE_MAX:
        return None
    texte = propre(serving_size)
    trouve = jeton_quantite(texte, q) if texte else None
    if trouve is None:
        return None
    unite, debut, fin = trouve
    r = libelle(f"{texte[:debut]} {texte[fin:]}", q, unite, poids="portion")
    return (r[0], q, unite) if r else None


def lire_off(fichier: Path) -> Iterator[tuple[str, str, float, str, str]]:
    """(cle, libellé, quantité, unité, source) pour chaque produit OFF qui donne une portion."""
    csv.field_size_limit(sys.maxsize)
    with source_off._ouvrir(fichier) as f:
        lecteur = csv.reader(f, delimiter="\t", quoting=csv.QUOTE_NONE)
        entete = next(lecteur, None) or []
        idx = {nom: i for i, nom in enumerate(entete)}
        if not {"code", "serving_size", "serving_quantity"} <= idx.keys():
            raise ValueError(f"{fichier} : colonnes code / serving_size / serving_quantity absentes")
        i_code, i_taille, i_qte = idx["code"], idx["serving_size"], idx["serving_quantity"]
        i_noms = [idx[c] for c in ("product_name_fr", "product_name") if c in idx]
        for ligne in lecteur:
            n = len(ligne)
            taille = ligne[i_taille] if i_taille < n else ""
            qte = ligne[i_qte] if i_qte < n else ""
            if not taille or not qte:
                continue
            # même règle que le chargement du catalogue : un produit sans nom n'y entre pas
            if i_noms and not any(i < n and ligne[i].strip() for i in i_noms):
                continue
            code = code_barres(ligne[i_code] if i_code < n else None)
            if code is None:
                continue
            p = portion_off(taille, qte)
            if p is not None:
                yield (f"off:{code}", p[0], p[1], p[2], "off")


# --- USDA FoodData Central ----------------------------------------------------------------

def nature_usda(fichier: Path) -> str:
    """Nom de la source d'après la liste en tête du fichier (usda_branded, usda_sr_legacy…)."""
    with open(fichier, encoding="utf-8") as f:
        tete = f.read(1 << 16)
    vus = [(tete.find(f'"{k}"'), v) for k, v in SOURCES_USDA.items() if f'"{k}"' in tete]
    return min(vus)[1] if vus else "usda"


def _texte_portion_usda(p: dict) -> str:
    montant = _flottant(p.get("amount"))
    if montant is None:
        montant = _flottant(p.get("value"))
    montant = 1.0 if montant is None or montant <= 0 else montant
    unite = propre((p.get("measureUnit") or {}).get("name") if isinstance(p.get("measureUnit"), dict) else "")
    modif = propre(_REF_NDB.sub(" ", propre(p.get("modifier"))))
    desc = propre(_REF_NDB.sub(" ", propre(p.get("portionDescription"))))
    if unite.casefold() in ("", "undetermined"):
        mesure = modif or desc
        if not mesure:
            return ""
        return mesure if _MONTANT.match(mesure) else f"{montant:g} {mesure}"
    nom = unite if unite.isupper() else unite.lower()  # « RACC » reste tel quel
    extras: list[str] = []
    for x in (modif, desc):
        if x and x.casefold() != nom.casefold() and x.casefold() not in (e.casefold() for e in extras):
            extras.append(x)
    return f"{montant:g} {nom}" + "".join(f", {x}" for x in extras)


def portions_usda(obj: dict) -> list[tuple[str, float, str]]:
    """Portions d'un aliment USDA, au plus 4 : la portion du fabricant (Branded) puis les
    foodPortions (SR Legacy, Foundation), les mesures traduites d'abord, dans l'ordre source."""
    candidats: list[tuple[int, int, str, float, str]] = []
    q = _flottant(obj.get("servingSize"))
    unite = UNITES_USDA.get(str(obj.get("servingSizeUnit") or "").strip().lower())
    if q is not None and unite:
        q = round(q, 1)
        if QTE_MIN <= q <= QTE_MAX:
            texte = propre(obj.get("householdServingFullText"))
            j = jeton_quantite(texte, q)
            if j is not None and j[0] == unite:
                texte = f"{texte[:j[1]]} {texte[j[2]:]}"  # « 1 bar (25g) » : 25 g déjà dans la quantité
            r = libelle(texte, q, unite, poids="portion")
            if r:
                candidats.append((0 if r[1] else 1, 0, r[0], q, unite))
    for i, p in enumerate(obj.get("foodPortions") or []):
        if not isinstance(p, dict):
            continue
        g = _flottant(p.get("gramWeight"))
        if g is None:
            continue
        g = round(g, 1)
        if not QTE_MIN <= g <= QTE_MAX:
            continue
        texte = _texte_portion_usda(p)
        if not texte or "recipe" in texte.casefold() or "yield" in texte.casefold():
            continue  # rendement d'une recette ou de la viande crue : pas une portion
        r = libelle(texte, g, "g", poids="ignorer")
        if r:
            candidats.append((0 if r[1] else 1, i + 1, r[0], g, "g"))
    candidats.sort(key=lambda c: (c[0], c[1]))
    vus: set[str] = set()
    res: list[tuple[str, float, str]] = []
    for _, _, lib, qte, u in candidats:
        if lib.casefold() in vus:
            continue
        vus.add(lib.casefold())
        res.append((lib, qte, u))
        if len(res) == PAR_ALIMENT:
            break
    return res


def lire_usda(fichier: Path, source: Optional[str] = None) -> Iterator[tuple[str, str, float, str, str]]:
    source = source or nature_usda(fichier)
    with open(fichier, encoding="utf-8") as f:
        for obj in source_usda._objets(f):
            fdc = obj.get("fdcId")
            if fdc is None:
                continue
            for lib, q, u in portions_usda(obj):
                yield (f"usda:{fdc}", lib, q, u, source)


# --- Construction -------------------------------------------------------------------------

_DATE_NOM = re.compile(r"(\d{4}-\d{2}(?:-\d{2})?)")


def _version_du_nom(nom: str) -> str:
    m = _DATE_NOM.search(nom)
    return m.group(1) if m else ""


def _inserer(cx: sqlite3.Connection, lignes: Iterable[tuple], journal: Callable[[str], None], nom: str,
             taille_lot: int = 20000) -> int:
    sql = "INSERT OR IGNORE INTO portion(cle, libelle, quantite, unite, source) VALUES (?, ?, ?, ?, ?)"
    n, tampon, t0 = 0, [], time.monotonic()
    for ligne in lignes:
        tampon.append(ligne)
        if len(tampon) >= taille_lot:
            cx.executemany(sql, tampon)
            n += len(tampon)
            tampon = []
            if n % 500000 == 0:
                journal(f"{nom} : {n} portions ({time.monotonic() - t0:.0f} s)")
    if tampon:
        cx.executemany(sql, tampon)
        n += len(tampon)
    journal(f"{nom} : {n} portions lues en {time.monotonic() - t0:.0f} s")
    return n


def _fsync(chemin: Path, dossier: bool = False) -> None:
    try:
        fd = os.open(chemin, os.O_RDONLY | (getattr(os, "O_DIRECTORY", 0) if dossier else 0))
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def construire(sortie: Path | str, *, off: Optional[Path] = None, usda: Iterable[Path] = (),
               version_off: str = "", journal: Optional[Callable[[str], None]] = None) -> dict:
    """Construit ``sortie`` (portions.db) à partir des fichiers bruts donnés.

    Écrit dans un fichier temporaire du même dossier puis ``os.replace`` : en cas d'erreur, ou
    si aucune portion n'est lue, l'ancien fichier reste en place, intact."""
    journal = journal or (lambda _m: None)
    sortie = Path(sortie)
    usda = [Path(u) for u in usda]
    if off is None and not usda:
        raise ValueError("aucun fichier source (OFF ou USDA)")
    debut = time.monotonic()
    tmp = sortie.with_name(f".{sortie.name}.{os.getpid()}.tmp")
    for f in (tmp, Path(f"{tmp}-journal")):
        f.unlink(missing_ok=True)
    meta = {"schema": VERSION_SCHEMA,
            "date_construction": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    cx = sqlite3.connect(tmp)
    try:
        cx.execute("PRAGMA journal_mode=OFF")  # fichier neuf et jetable : pas de journal
        cx.execute("PRAGMA synchronous=OFF")
        cx.executescript(SCHEMA)
        if off is not None:
            off = Path(off)
            meta.update({"off_fichier": off.name, "off_taille": str(off.stat().st_size),
                         "off_version": version_off or _version_du_nom(off.name),
                         "off_licence": source_off.LICENCE})
            _inserer(cx, lire_off(off), journal, "off")
        for f in usda:
            src = nature_usda(f)
            meta.update({f"{src}_fichier": f.name, f"{src}_taille": str(f.stat().st_size),
                         f"{src}_version": _version_du_nom(f.name), "usda_licence": source_usda.LICENCE})
            _inserer(cx, lire_usda(f, src), journal, src)
        # au plus 4 par aliment, même si un code-barres OFF revient sur plusieurs lignes
        cx.execute(f"""DELETE FROM portion WHERE (cle, libelle) IN (
                         SELECT cle, libelle FROM (
                           SELECT cle, libelle, row_number() OVER (PARTITION BY cle ORDER BY quantite, libelle) AS rang
                           FROM portion) WHERE rang > {PAR_ALIMENT})""")
        par_source = dict(cx.execute("SELECT source, COUNT(*) FROM portion GROUP BY source ORDER BY source"))
        total = sum(par_source.values())
        if total == 0:
            raise ValueError("aucune portion lue : fichier existant conservé")
        aliments = cx.execute("SELECT COUNT(DISTINCT cle) FROM portion").fetchone()[0]
        meta.update({f"n_{s}": str(n) for s, n in par_source.items()})
        meta.update({"n_total": str(total), "n_aliments": str(aliments)})
        cx.executemany("INSERT INTO meta(cle, valeur) VALUES (?, ?)", sorted(meta.items()))
        cx.commit()
        cx.execute("VACUUM")
        cx.close()
        _fsync(tmp)
        os.replace(tmp, sortie)
        _fsync(sortie.parent, dossier=True)
    except BaseException:
        cx.close()
        tmp.unlink(missing_ok=True)
        raise
    return {"sortie": str(sortie), "par_source": par_source, "total": total, "aliments": aliments,
            "octets": sortie.stat().st_size, "duree_s": round(time.monotonic() - debut, 1)}
