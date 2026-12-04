"""Export du journal et des pesées, filtré : CSV pour Excel français et classeur .xlsx.

- Lot web v5 : toute la période choisie, passé et futur ; colonne « Prévu » (« oui » pour un repas prévu, pas
  encore confirmé) ; une feuille « Jours » (CSV : `quoi=jours`), une ligne par jour noté : kcal et macros mangées,
  cibles, poids, énergie active et au repos, pas. Les jours viennent de `service.journal`, comme l'API ; la feuille
  « Jours » donne la journée entière (les filtres de repas, de source et d'aliment ne s'appliquent qu'au journal).

- CSV : UTF-8 avec BOM (Excel reconnaît l'encodage), séparateur point-virgule, virgule décimale,
  dates JJ/MM/AAAA, fins de ligne CRLF. Un texte venu d'un tiers (nom de produit Open Food Facts…)
  qui commence par = + - @, tabulation, retour chariot, saut de ligne ou l'un de ＝ ＋ － ＠ (pleine
  chasse) est préfixé d'une apostrophe : Excel ne l'exécute jamais comme une formule (OWASP « CSV
  Injection », liste du 26/11/2026 ; relecture v2, m4).
- CSV, identifiant de source fait de chiffres (code-barres, code Ciqual, identifiant USDA) : écrit
  ="0012345678905". Excel ouvre un CSV en format Standard et lit un champ de chiffres comme un nombre,
  guillemets ou non : zéro de tête perdu, 3,01E+12 au-delà de 11 chiffres (relecture v2, m4). Ce n'est
  pas un texte de tiers : seulement des chiffres, contrôlés ici.
- .xlsx : écrit avec la bibliothèque standard (zipfile + XML SpreadsheetML, ECMA-376) ; feuilles
  « Journal » et « Pesées », en-têtes figés (volet ySplit=1), filtre automatique, dates et heures en
  vraies valeurs Excel (formats jj/mm/aaaa et hh:mm), nombres en nombres, textes en chaînes en
  ligne (jamais de formule). Zip reproductible (dates des entrées fixées).
- Arrondi : CSV, 1 décimale au demi supérieur ; les totaux par jour additionnent les valeurs exactes
  puis arrondissent. .xlsx : valeur exacte (6 décimales) affichée au format 0.0, pour que la somme des
  cellules égale le total du jour (relecture v2, Q4). Valeur absente = cellule vide, jamais 0.
"""
from __future__ import annotations

import csv
import io
import re
import unicodedata
import zipfile
from dataclasses import dataclass
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Iterable, Optional
from xml.sax.saxutils import escape

REPAS = {"matin": "Matin", "midi": "Midi", "soir": "Soir", "collation": "Collation"}
SOURCES = {"ciqual": "Ciqual", "usda": "USDA", "off": "OFF"}
COLONNES = ("Date", "Heure", "Repas", "Aliment", "Marque", "Grammes", "kcal", "Protéines (g)", "Glucides (g)",
            "Lipides (g)", "Source", "Identifiant source", "Unité", "Prévu")
COLONNES_PESEES = ("Date", "Heure", "Poids (kg)")
COLONNES_JOURS = ("Date", "Prévu", "kcal", "Protéines (g)", "Glucides (g)", "Lipides (g)", "Cible kcal",
                  "Cible protéines (g)", "Cible glucides (g)", "Cible lipides (g)", "Poids (kg)", "Énergie active (kcal)",
                  "Énergie au repos (kcal)", "Pas",
                  # lot web v7 : ce qui fait la cible du jour (« Cible kcal » = budget du jour)
                  "Objectif de base (kcal)", "Rattrapage (kcal)", "Bonus activité (kcal)", "Coefficient d'activité")
CIBLES = ("cible_kcal", "cible_proteines_g", "cible_glucides_g", "cible_lipides_g")
SANTE = ("energie_active_kcal", "energie_repos_kcal", "pas")
OUI = "oui"
NUTRIMENTS = ("energie_kcal", "proteines_g", "glucides_g", "lipides_g")
TOTAL = "Total du jour"
TEXTE_MAX = 80
TYPE_XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
_DANGEREUX = ("=", "+", "-", "@", "\t", "\r", "\n", "\uff1d", "\uff0b", "\uff0d", "\uff20")
_CHIFFRES = re.compile(r"[0-9]{1,32}")
_HORS_XML = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")


@dataclass(frozen=True)
class Filtres:
    du: Optional[date] = None
    au: Optional[date] = None
    repas: Optional[frozenset] = None
    sources: Optional[frozenset] = None
    texte: str = ""
    totaux: bool = False

    def nom_fichier(self, quoi: str, extension: str) -> str:
        periode = f"{self.du or 'debut'}_{self.au or 'fin'}" if (self.du or self.au) else "tout"
        return f"merlin_{quoi}_{periode}.{extension}"


def _date(v: Optional[str], nom: str) -> Optional[date]:
    if v in (None, ""):
        return None
    if not isinstance(v, str) or not _DATE.fullmatch(v):
        raise ValueError(f"{nom} : AAAA-MM-JJ")
    try:
        return date.fromisoformat(v)
    except ValueError:
        raise ValueError(f"{nom} : date impossible") from None


def _liste(v: Optional[str], permis: dict, nom: str) -> Optional[frozenset]:
    if v in (None, ""):
        return None
    valeurs = frozenset(x.strip() for x in str(v).split(",") if x.strip())
    if not valeurs or not valeurs <= set(permis):
        raise ValueError(f"{nom} : " + ", ".join(permis))
    return valeurs


def lire_filtres(q: dict) -> Filtres:
    """Filtres de la requête (du, au, repas, source, texte, totaux) ; les autres clés sont ignorées."""
    du, au = _date(q.get("du"), "du"), _date(q.get("au"), "au")
    if du and au and du > au:
        raise ValueError("période : « du » après « au »")
    texte = str(q.get("texte") or "").strip()
    if len(texte) > TEXTE_MAX:
        raise ValueError(f"texte : {TEXTE_MAX} caractères au plus")
    totaux = q.get("totaux") or "0"
    if totaux not in ("0", "1"):
        raise ValueError("totaux : 0 ou 1")
    return Filtres(du, au, _liste(q.get("repas"), REPAS, "repas"), _liste(q.get("source"), SOURCES, "source"),
                   texte, totaux == "1")


def _sans_accents(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c)).casefold()


def filtrer(lignes: Iterable[dict], f: Filtres) -> list[dict]:
    texte = _sans_accents(f.texte)
    out = []
    for x in lignes:
        j = date.fromisoformat(x["jour"])
        if (f.du and j < f.du) or (f.au and j > f.au):
            continue
        if f.repas and x["repas"] not in f.repas:
            continue
        if f.sources and x["source"] not in f.sources:
            continue
        if texte and texte not in _sans_accents(x.get("nom") or ""):
            continue
        out.append(x)
    return out


# --- valeurs
def arrondi(v: Optional[float]) -> Optional[Decimal]:
    """1 décimale au demi supérieur ; 6 décimales d'abord pour effacer le bruit des flottants
    (12,7 × 1,5 = 19,049999… → 19,05 → 19,1)."""
    if v is None:
        return None
    return Decimal(f"{v:.6f}").quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)


def _chiffre(d: Optional[Decimal]) -> str:
    if d is None:
        return ""
    s = format(d, "f")
    return s[:-2] if s.endswith(".0") else s


def _fr(d: Optional[Decimal]) -> str:
    return _chiffre(d).replace(".", ",")


def _texte_sur(s: Optional[str]) -> str:
    s = s or ""
    return "'" + s if s.startswith(_DANGEREUX) else s


def _identifiant_csv(s: str) -> str:
    """Identifiant fait de chiffres : ="…" (texte pour Excel, zéros de tête gardés) ; sinon texte protégé."""
    return f'="{s}"' if _CHIFFRES.fullmatch(s) else _texte_sur(s)


def _heure_locale(cree_le: str, fuseau) -> datetime:
    return datetime.fromisoformat(cree_le).astimezone(fuseau)


def _identifiant(cle: str) -> str:
    return cle.split(":", 1)[1] if ":" in cle else cle


def _somme(valeurs) -> Optional[float]:
    vs = [v for v in valeurs if v is not None]
    return sum(vs) if vs else None


def lignes_tableau(lignes: list[dict], f: Filtres, fuseau) -> list[dict]:
    """Lignes de l'export (après filtres), avec une ligne « Total du jour » après chaque jour si demandé.
    Chaque élément : {total, jour, heure (datetime|None), repas, aliment, marque, quantite, valeurs…}."""
    out, par_jour = [], {}
    for x in filtrer(lignes, f):
        par_jour.setdefault(x["jour"], []).append(x)
    for jour in sorted(par_jour):
        groupe = par_jour[jour]
        for x in groupe:
            out.append({"total": False, "jour": date.fromisoformat(jour), "heure": _heure_locale(x["cree_le"], fuseau),
                        "repas": REPAS.get(x["repas"], x["repas"]), "aliment": x.get("nom") or "",
                        "marque": x.get("marque") or "", "quantite": x["quantite"],
                        **{n: x.get(n) for n in NUTRIMENTS},
                        "source": SOURCES.get(x["source"], x["source"]), "identifiant": _identifiant(x["cle"]),
                        "unite": x.get("unite") or "g", "prevu": OUI if x.get("prevu") else ""})
        if f.totaux:
            out.append({"total": True, "jour": date.fromisoformat(jour), "heure": None, "repas": TOTAL,
                        "aliment": "", "marque": "", "quantite": _somme(x["quantite"] for x in groupe),
                        **{n: _somme(x.get(n) for x in groupe) for n in NUTRIMENTS},
                        "source": "", "identifiant": "", "unite": "", "prevu": ""})
    return out


# --- CSV (Excel français)
def _csv(entete: tuple, rangs: Iterable[list]) -> bytes:
    tampon = io.StringIO()
    w = csv.writer(tampon, delimiter=";", lineterminator="\r\n", quoting=csv.QUOTE_MINIMAL)
    w.writerow(entete)
    for r in rangs:
        w.writerow(r)
    return ("\ufeff" + tampon.getvalue()).encode("utf-8")


def vers_csv(lignes: list[dict], f: Filtres, fuseau) -> bytes:
    rangs = []
    for x in lignes_tableau(lignes, f, fuseau):
        rangs.append([x["jour"].strftime("%d/%m/%Y"), "" if x["total"] else x["heure"].strftime("%H:%M"),
                      x["repas"], _texte_sur(x["aliment"]), _texte_sur(x["marque"]), _fr(arrondi(x["quantite"])),
                      *(_fr(arrondi(x[n])) for n in NUTRIMENTS), x["source"], _identifiant_csv(x["identifiant"]),
                      x["unite"], x["prevu"]])
    return _csv(COLONNES, rangs)


def _valeurs_jour(j: dict) -> list:
    """Une ligne de la feuille « Jours » (valeurs brutes, None = cellule vide, jamais 0)."""
    note = j.get("nb_lignes", 0) > 0
    sante = j.get("sante") or {}
    ajustement = j.get("ajustement_kcal")
    return [date.fromisoformat(j["date"]), OUI if j.get("prevu") else "",
            *((j[n] if note else None) for n in NUTRIMENTS), *(j.get(c) for c in CIBLES), j.get("poids_kg"),
            *(sante.get(c) for c in SANTE),
            # lot web v7 : objectif de base, kcal retirées par un rattrapage, bonus d'activité, coefficient du jour
            j.get("cible_base_kcal"), (-ajustement if ajustement else 0.0) if j.get("cible_kcal") is not None else None,
            j.get("bonus_kcal") if j.get("cible_kcal") is not None else None, j.get("coefficient")]


def _coefficient_fr(v) -> str:
    """Coefficient d'activité tel quel (« 1,375 »), jamais arrondi à une décimale."""
    return "" if v is None else format(Decimal(str(v)).normalize(), "f").replace(".", ",")


def jours_csv(jours: list[dict]) -> bytes:
    """CSV des jours (lot web v5) : une ligne par jour, toutes les métriques."""
    rangs = []
    for j in jours:
        d, prevu, *nombres, coef = _valeurs_jour(j)
        rangs.append([d.strftime("%d/%m/%Y"), prevu, *(_fr(arrondi(v)) for v in nombres), _coefficient_fr(coef)])
    return _csv(COLONNES_JOURS, rangs)


def pesees_csv(pesees: list[dict], fuseau) -> bytes:
    rangs = [[date.fromisoformat(p["jour"]).strftime("%d/%m/%Y"), _heure_locale(p["cree_le"], fuseau).strftime("%H:%M"),
              _fr(arrondi(p["poids_kg"]))] for p in pesees]
    return _csv(COLONNES_PESEES, rangs)


# --- .xlsx (SpreadsheetML écrit à la main)
NS_MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
NS_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_EPOQUE = date(1899, 12, 30)  # calendrier 1900 d'Excel
# styles (index dans cellXfs) : 0 normal, 1 en-tête gras, 2 date, 3 heure, 4 nombre 0,0, 5 total gras,
# 6 date du total en gras, 7 nombre du total en gras
S_ENTETE, S_DATE, S_HEURE, S_NOMBRE, S_TOTAL, S_DATE_TOTAL, S_NOMBRE_TOTAL = 1, 2, 3, 4, 5, 6, 7
STYLES = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<styleSheet xmlns="{NS_MAIN}">
<numFmts count="3"><numFmt numFmtId="164" formatCode="dd/mm/yyyy"/><numFmt numFmtId="165" formatCode="hh:mm"/><numFmt numFmtId="166" formatCode="0.0"/></numFmts>
<fonts count="2"><font><sz val="11"/><name val="Calibri"/><family val="2"/></font><font><b/><sz val="11"/><name val="Calibri"/><family val="2"/></font></fonts>
<fills count="2"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill></fills>
<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>
<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>
<cellXfs count="8">
<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>
<xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0" applyFont="1"/>
<xf numFmtId="164" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>
<xf numFmtId="165" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>
<xf numFmtId="166" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>
<xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0" applyFont="1"/>
<xf numFmtId="164" fontId="1" fillId="0" borderId="0" xfId="0" applyNumberFormat="1" applyFont="1"/>
<xf numFmtId="166" fontId="1" fillId="0" borderId="0" xfId="0" applyNumberFormat="1" applyFont="1"/>
</cellXfs>
<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>
</styleSheet>"""


def _col(i: int) -> str:
    s = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


class _Nombre(str):
    """Valeur numérique déjà écrite en notation XML (point décimal) : cellule nombre, pas texte."""


def _xml_texte(s: str) -> str:
    return escape(_HORS_XML.sub("", s), {'"': "&quot;"})


def _cellule(ref: str, valeur, style: int = 0) -> str:
    s = f' s="{style}"' if style else ""
    if valeur is None or valeur == "":
        return f'<c r="{ref}"{s}/>'
    if isinstance(valeur, _Nombre):
        return f'<c r="{ref}"{s}><v>{valeur}</v></c>'
    # texte (jamais une formule, même s'il commence par « = ») : chaîne en ligne
    return f'<c r="{ref}"{s} t="inlineStr"><is><t xml:space="preserve">{_xml_texte(str(valeur))}</t></is></c>'


def _nombre(v: Optional[float]) -> Optional[_Nombre]:
    """Valeur exacte (6 décimales, bruit des flottants effacé) ; la cellule l'affiche au format 0.0."""
    if v is None:
        return None
    d = Decimal(f"{v:.6f}").normalize()
    texte = format(d, "f")
    return _Nombre("0" if texte in ("-0", "0") else texte)


def _serie(j: date) -> _Nombre:
    return _Nombre(str((j - _EPOQUE).days))


def _fraction(h: datetime) -> _Nombre:
    return _Nombre(repr((h.hour * 60 + h.minute) / 1440))


def _feuille(entete: tuple, rangs: list[list], largeurs: tuple) -> str:
    n = len(rangs) + 1
    derniere = _col(len(entete) - 1)
    xml = [f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<worksheet xmlns="{NS_MAIN}" xmlns:r="{NS_R}">',
           f'<dimension ref="A1:{derniere}{n}"/>',
           '<sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" '
           'state="frozen"/><selection pane="bottomLeft" activeCell="A2" sqref="A2"/></sheetView></sheetViews>',
           '<sheetFormatPr defaultRowHeight="15"/><cols>']
    xml += [f'<col min="{i + 1}" max="{i + 1}" width="{w}" customWidth="1"/>' for i, w in enumerate(largeurs)]
    xml.append("</cols><sheetData>")
    xml.append('<row r="1">' + "".join(_cellule(f"{_col(i)}1", t, S_ENTETE) for i, t in enumerate(entete)) + "</row>")
    for k, rang in enumerate(rangs, start=2):
        xml.append(f'<row r="{k}">' + "".join(_cellule(f"{_col(i)}{k}", v, st) for i, (v, st) in enumerate(rang))
                   + "</row>")
    xml.append(f'</sheetData><autoFilter ref="A1:{derniere}{n}"/></worksheet>')
    return "".join(xml)


def _rangs_journal(lignes: list[dict], f: Filtres, fuseau) -> list[list]:
    rangs = []
    for x in lignes_tableau(lignes, f, fuseau):
        t = x["total"]
        nombre = S_NOMBRE_TOTAL if t else S_NOMBRE
        rangs.append([(_serie(x["jour"]), S_DATE_TOTAL if t else S_DATE),
                      (None, 0) if t else (_fraction(x["heure"]), S_HEURE),
                      (x["repas"], S_TOTAL if t else 0), (x["aliment"], 0), (x["marque"], 0),
                      (_nombre(x["quantite"]), nombre), *((_nombre(x[n]), nombre) for n in NUTRIMENTS),
                      (x["source"], 0), (x["identifiant"], 0), (x["unite"], 0), (x["prevu"], 0)])
    return rangs


def _rangs_jours(jours: list[dict]) -> list[list]:
    rangs = []
    for j in jours:
        d, prevu, *nombres, coef = _valeurs_jour(j)
        rangs.append([(_serie(d), S_DATE), (prevu, 0), *((_nombre(v), S_NOMBRE) for v in nombres),
                      (_nombre(coef), 0)])  # le coefficient au format général : 1,375, pas 1,4
    return rangs


def _rangs_pesees(pesees: list[dict], fuseau) -> list[list]:
    return [[(_serie(date.fromisoformat(p["jour"])), S_DATE), (_fraction(_heure_locale(p["cree_le"], fuseau)), S_HEURE),
             (_nombre(p["poids_kg"]), S_NOMBRE)] for p in pesees]


def vers_xlsx(lignes: list[dict], pesees: list[dict], f: Filtres, fuseau, jours: Optional[list[dict]] = None) -> bytes:
    journal = _feuille(COLONNES, _rangs_journal(lignes, f, fuseau),
                       (11, 7, 13, 38, 18, 9, 8, 13, 13, 12, 9, 17, 6, 7))
    feuille_pesees = _feuille(COLONNES_PESEES, _rangs_pesees(pesees, fuseau), (11, 7, 11))
    feuille_jours = _feuille(COLONNES_JOURS, _rangs_jours(jours or []), (11, 7, 8, 13, 13, 12, 10, 18, 17, 16, 10, 20,
                                                                         22, 8, 22, 17, 20, 20))
    nb_j, nb_p, nb_d = journal.count("<row "), feuille_pesees.count("<row "), feuille_jours.count("<row ")
    der_j, der_d = _col(len(COLONNES) - 1), _col(len(COLONNES_JOURS) - 1)
    parties = {
        "[Content_Types].xml": (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/xl/workbook.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
            '<Override PartName="/xl/worksheets/sheet1.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            '<Override PartName="/xl/worksheets/sheet2.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            '<Override PartName="/xl/worksheets/sheet3.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            '<Override PartName="/xl/styles.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
            '<Override PartName="/docProps/core.xml" '
            'ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>'
            '<Override PartName="/docProps/app.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.extended-properties+xml"/>'
            '</Types>'),
        "_rels/.rels": (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/'
            'officeDocument" Target="xl/workbook.xml"/>'
            '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/'
            'core-properties" Target="docProps/core.xml"/>'
            '<Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/'
            'extended-properties" Target="docProps/app.xml"/>'
            '</Relationships>'),
        "docProps/core.xml": (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
            'xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>Merlin : journal, pesées et jours</dc:title>'
            '<dc:creator>Merlin</dc:creator></cp:coreProperties>'),
        "docProps/app.xml": (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties">'
            '<Application>Merlin</Application></Properties>'),
        "xl/workbook.xml": (
            f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<workbook xmlns="{NS_MAIN}" xmlns:r="{NS_R}">'
            '<bookViews><workbookView/></bookViews><sheets>'
            '<sheet name="Journal" sheetId="1" r:id="rId1"/><sheet name="Pesées" sheetId="2" r:id="rId2"/>'
            '<sheet name="Jours" sheetId="3" r:id="rId4"/></sheets>'
            '<definedNames>'
            f'<definedName name="_xlnm._FilterDatabase" localSheetId="0" hidden="1">Journal!$A$1:${der_j}${nb_j}</definedName>'
            f'<definedName name="_xlnm._FilterDatabase" localSheetId="1" hidden="1">\'Pesées\'!$A$1:$C${nb_p}</definedName>'
            f'<definedName name="_xlnm._FilterDatabase" localSheetId="2" hidden="1">Jours!$A$1:${der_d}${nb_d}</definedName>'
            '</definedNames></workbook>'),
        "xl/_rels/workbook.xml.rels": (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/'
            'worksheet" Target="worksheets/sheet1.xml"/>'
            '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/'
            'worksheet" Target="worksheets/sheet2.xml"/>'
            '<Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/'
            'styles" Target="styles.xml"/>'
            '<Relationship Id="rId4" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/'
            'worksheet" Target="worksheets/sheet3.xml"/>'
            '</Relationships>'),
        "xl/styles.xml": STYLES,
        "xl/worksheets/sheet1.xml": journal,
        "xl/worksheets/sheet2.xml": feuille_pesees,
        "xl/worksheets/sheet3.xml": feuille_jours,
    }
    tampon = io.BytesIO()
    with zipfile.ZipFile(tampon, "w", zipfile.ZIP_DEFLATED) as z:
        for nom, contenu in parties.items():
            info = zipfile.ZipInfo(nom, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, contenu.encode("utf-8"))
    return tampon.getvalue()
