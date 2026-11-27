"""Export du journal et des pesées : CSV pour Excel français et classeur .xlsx (zip + XML).

Jeu connu : 4 lignes de journal sur 3 jours (Ciqual, OFF, USDA) et 2 pesées, horodatages fixés.
Contenu exact des deux formats, filtres combinés, classeur lisible (zip, XML bien formé, liens internes).
"""
import io
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
import zipfile
from datetime import date
from pathlib import Path
from xml.etree import ElementTree as ET
from zoneinfo import ZoneInfo

from merlin_web import serveur
from merlin_web.donnees import Donnees
from merlin_web.recherche import Catalogue

from .fabrique import CODE_NUTELLA, construire

PARIS = ZoneInfo("Europe/Paris")
NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
      "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
      "pr": "http://schemas.openxmlformats.org/package/2006/relationships",
      "ct": "http://schemas.openxmlformats.org/package/2006/content-types"}

# colonne « Prévu » en dernier depuis le lot web v5 (repas prévu pour un jour à venir : « oui »)
EN_TETE = ("Date;Heure;Repas;Aliment;Marque;Grammes;kcal;Protéines (g);Glucides (g);Lipides (g);Source;Identifiant source;"
           "Unité;Prévu")
# identifiant de source en ="…" : Excel le lit en texte, zéros de tête gardés (relecture v2, m4)
ID = lambda s: f'"=""{s}"""'  # noqa: E731
L1 = f"24/11/2026;12:05;Midi;Saumon, cuit au four;;150;307,5;33,8;0;19,1;Ciqual;{ID('26037')};g;"
L2 = f"24/11/2026;20:30;Soir;Nutella pâte à tartiner;Nutella;15;80,9;0,9;8,6;4,6;OFF;{ID(CODE_NUTELLA)};g;"
L3 = f"25/11/2026;07:45;Matin;Skyr, nature;;100;61;10,5;4;0,2;Ciqual;{ID('19024')};g;"
L4 = f"26/11/2026;16:00;Collation;SMOKED SALMON;Acme;50;58,5;9;;;USDA;{ID('900001')};g;"
T1 = "24/11/2026;;Total du jour;;;165;388,4;34,7;8,6;23,7;;;;"
T2 = "25/11/2026;;Total du jour;;;100;61;10,5;4;0,2;;;;"
T3 = "26/11/2026;;Total du jour;;;50;58,5;9;;;;;;"


def csv_attendu(*lignes: str) -> bytes:
    return ("\ufeff" + "".join(x + "\r\n" for x in (EN_TETE, *lignes))).encode("utf-8")


def remplir(db: Donnees, cat: Catalogue) -> None:
    aj = db.ajouter
    aj(1, cat.aliment("ciqual:26037"), 150, "midi", date(2026, 11, 24), cree_le="2026-11-24T11:05:00+00:00")
    aj(1, cat.aliment(f"off:{CODE_NUTELLA}"), 15, "soir", date(2026, 11, 24), cree_le="2026-11-24T19:30:00+00:00")
    aj(1, cat.aliment("ciqual:19024"), 100, "matin", date(2026, 11, 25), cree_le="2026-11-25T06:45:00+00:00")
    aj(1, cat.aliment("usda:900001"), 50, "collation", date(2026, 11, 26), cree_le="2026-11-26T15:00:00+00:00")
    db.ajouter_pesee(1, 87.0, date(2026, 11, 24), cree_le="2026-11-24T08:00:00+00:00")
    db.ajouter_pesee(1, 86.4, date(2026, 11, 26), cree_le="2026-11-26T06:30:00+00:00")


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        d = Path(cls.tmp.name)
        cls.cat = Catalogue(construire(d))
        cls.db = Donnees(d / "merlin.db")
        remplir(cls.db, cls.cat)

    @classmethod
    def tearDownClass(cls):
        cls.cat.fermer()
        cls.db.fermer()
        cls.tmp.cleanup()


class Fichiers(Base):
    """Module `export` seul : filtres et formats, sans serveur."""

    def exporter(self, **q):
        from merlin_web import export
        f = export.lire_filtres(q)
        lignes = self.db.journal_periode(1, f.du, f.au)
        pesees = self.db.pesees(1, f.du, f.au)
        return export, f, lignes, pesees

    def test_csv_exact_avec_totaux(self):
        export, f, lignes, _ = self.exporter(totaux="1")
        self.assertEqual(export.vers_csv(lignes, f, PARIS), csv_attendu(L1, L2, T1, L3, T2, L4, T3))

    def test_csv_exact_sans_totaux(self):
        export, f, lignes, _ = self.exporter()
        self.assertEqual(export.vers_csv(lignes, f, PARIS), csv_attendu(L1, L2, L3, L4))

    def test_filtres_combines(self):
        cas = [
            (dict(du="2026-11-24", au="2026-11-25", repas="midi,soir,matin", source="ciqual", texte="SAUMON"), [L1]),
            (dict(texte="pate a"), [L2]),  # sans accents ni casse
            (dict(source="off,usda"), [L2, L4]),
            (dict(du="2026-11-26", au="2026-11-26", repas="collation"), [L4]),
            (dict(du="2026-11-25", repas="matin,collation", source="ciqual"), [L3]),
            (dict(au="2026-11-24", texte="saumon", source="usda"), []),
        ]
        for q, attendu in cas:
            with self.subTest(q=q):
                export, f, lignes, _ = self.exporter(**q)
                self.assertEqual(export.vers_csv(lignes, f, PARIS), csv_attendu(*attendu))

    def test_filtres_invalides(self):
        from merlin_web import export
        for q in (dict(du="2026-13-01"), dict(du="24/11/2026"), dict(du="2026-11-26", au="2026-11-24"),
                  dict(repas="nuit"), dict(source="autre"), dict(texte="x" * 81), dict(totaux="oui")):
            with self.subTest(q=q), self.assertRaises(ValueError):
                export.lire_filtres(q)

    def test_pesees_csv(self):
        export, f, _, pesees = self.exporter()
        attendu = "\ufeffDate;Heure;Poids (kg)\r\n24/11/2026;09:00;87\r\n26/11/2026;07:30;86,4\r\n"
        self.assertEqual(export.pesees_csv(pesees, PARIS), attendu.encode("utf-8"))
        export, f, _, pesees = self.exporter(du="2026-11-25")
        self.assertEqual(len(pesees), 1)

    def test_formule_neutralisee(self):
        """Un nom de produit venu d'un tiers ne doit jamais devenir une formule dans Excel."""
        from merlin_web import export
        piege = dict(self.cat.aliment("ciqual:19024"), cle="ciqual:x1", nom="=HYPERLINK(\"http://x\";\"y\")",
                     marque="+33 @moi")
        tmp = tempfile.TemporaryDirectory()
        db = Donnees(Path(tmp.name) / "m.db")
        try:
            db.ajouter(1, piege, 10, "midi", date(2026, 11, 26), cree_le="2026-11-26T11:00:00+00:00")
            f = export.lire_filtres({})
            lignes = db.journal_periode(1, None, None)
            texte = export.vers_csv(lignes, f, PARIS).decode("utf-8-sig")
            ligne = texte.splitlines()[1]
            self.assertIn(";\"'=HYPERLINK(\"\"http://x\"\";\"\"y\"\")\";'+33 @moi;", ligne)
            classeur = export.vers_xlsx(lignes, [], f, PARIS)
            with zipfile.ZipFile(io.BytesIO(classeur)) as z:
                xml = z.read("xl/worksheets/sheet1.xml").decode()
            self.assertNotIn("<f>", xml)
            self.assertIn("=HYPERLINK(&quot;http://x&quot;;&quot;y&quot;)", xml.replace('"', "&quot;"))
        finally:
            db.fermer()
            tmp.cleanup()

    # --- classeur .xlsx
    def classeur(self, **q):
        export, f, lignes, pesees = self.exporter(**q)
        return zipfile.ZipFile(io.BytesIO(export.vers_xlsx(lignes, pesees, f, PARIS)))

    @staticmethod
    def cellules(xml: bytes) -> list:
        """Lignes de la feuille : liste de listes (référence, type, style, valeur)."""
        racine = ET.fromstring(xml)
        out = []
        for row in racine.find("m:sheetData", NS):
            ligne = []
            for c in row:
                t = c.get("t")
                if t == "inlineStr":
                    v = "".join(x.text or "" for x in c.iter(f"{{{NS['m']}}}t"))
                else:
                    e = c.find("m:v", NS)
                    v = None if e is None else e.text
                ligne.append((c.get("r"), t, c.get("s"), v))
            out.append(ligne)
        return out

    def test_xlsx_lisible(self):
        with self.classeur(totaux="1") as z:
            self.assertIsNone(z.testzip())
            noms = set(z.namelist())
            for attendu in ("[Content_Types].xml", "_rels/.rels", "xl/workbook.xml", "xl/_rels/workbook.xml.rels",
                            "xl/styles.xml", "xl/worksheets/sheet1.xml", "xl/worksheets/sheet2.xml"):
                self.assertIn(attendu, noms)
            for nom in noms:  # tout le XML est bien formé
                if nom.endswith(".xml") or nom.endswith(".rels"):
                    ET.fromstring(z.read(nom))
            # liens internes : chaque cible existe, chaque partie a son type
            ct = ET.fromstring(z.read("[Content_Types].xml"))
            surcharges = {o.get("PartName") for o in ct.findall("ct:Override", NS)}
            for nom in ("/xl/workbook.xml", "/xl/styles.xml", "/xl/worksheets/sheet1.xml", "/xl/worksheets/sheet2.xml"):
                self.assertIn(nom, surcharges)
            rels = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
            cibles = {r.get("Id"): r.get("Target") for r in rels.findall("pr:Relationship", NS)}
            for cible in cibles.values():
                self.assertIn("xl/" + cible, noms)
            wb = ET.fromstring(z.read("xl/workbook.xml"))
            feuilles = wb.findall("m:sheets/m:sheet", NS)
            self.assertEqual([s.get("name") for s in feuilles], ["Journal", "Pesées", "Jours"])  # « Jours » : lot v5
            for s in feuilles:
                self.assertIn(s.get(f"{{{NS['r']}}}id"), cibles)

    def test_xlsx_en_tetes_figes(self):
        with self.classeur() as z:
            for feuille in ("sheet1", "sheet2"):
                ws = ET.fromstring(z.read(f"xl/worksheets/{feuille}.xml"))
                pane = ws.find("m:sheetViews/m:sheetView/m:pane", NS)
                self.assertIsNotNone(pane, feuille)
                self.assertEqual((pane.get("ySplit"), pane.get("topLeftCell"), pane.get("state")), ("1", "A2", "frozen"))
                self.assertIsNotNone(ws.find("m:autoFilter", NS))

    def test_xlsx_contenu_exact(self):
        from datetime import date as d
        serie = lambda j: str((j - d(1899, 12, 30)).days)  # noqa: E731 - date Excel (calendrier 1900)
        with self.classeur(totaux="1") as z:
            journal = self.cellules(z.read("xl/worksheets/sheet1.xml"))
            pesees = self.cellules(z.read("xl/worksheets/sheet2.xml"))
        self.assertEqual([c[3] for c in journal[0]], EN_TETE.split(";"))
        self.assertEqual(len(journal), 1 + 4 + 3)
        valeurs = [[c[3] for c in ligne] for ligne in journal[1:]]
        # valeurs exactes, affichées au format 0.0 : la somme des cellules égale le total (relecture v2, Q4)
        self.assertEqual(valeurs[0], [serie(d(2026, 11, 24)), repr((12 * 60 + 5) / 1440), "Midi", "Saumon, cuit au four",
                                      None, "150", "307.5", "33.75", "0", "19.05", "Ciqual", "26037", "g", None])
        self.assertEqual(valeurs[1][3:7], ["Nutella pâte à tartiner", "Nutella", "15", "80.85"])
        self.assertEqual(valeurs[2], [serie(d(2026, 11, 24)), None, "Total du jour", None, None, "165", "388.35",
                                      "34.695", "8.625", "23.685", None, None, None, None])
        self.assertEqual(valeurs[5][:8], [serie(d(2026, 11, 26)), repr(16 / 24), "Collation", "SMOKED SALMON", "Acme",
                                          "50", "58.5", "9"])
        self.assertEqual(valeurs[5][8:10], [None, None])  # valeur absente : cellule vide, jamais 0
        # types : dates et nombres en nombres (filtrables dans Excel), textes en chaînes
        premiere = journal[1]
        self.assertEqual([c[1] for c in premiere[:6]], [None, None, "inlineStr", "inlineStr", None, None])
        self.assertEqual([[c[3] for c in ligne] for ligne in pesees],
                         [["Date", "Heure", "Poids (kg)"],
                          [serie(d(2026, 11, 24)), repr(9 / 24), "87"],
                          [serie(d(2026, 11, 26)), repr(7.5 / 24), "86.4"]])

    def test_xlsx_formats_de_cellule(self):
        with self.classeur() as z:
            styles = ET.fromstring(z.read("xl/styles.xml"))
            journal = self.cellules(z.read("xl/worksheets/sheet1.xml"))
        formats = {f.get("numFmtId"): f.get("formatCode") for f in styles.findall("m:numFmts/m:numFmt", NS)}
        xfs = styles.findall("m:cellXfs/m:xf", NS)
        fmt = lambda s: formats.get(xfs[int(s)].get("numFmtId"))  # noqa: E731
        self.assertEqual(fmt(journal[1][0][2]), "dd/mm/yyyy")
        self.assertEqual(fmt(journal[1][1][2]), "hh:mm")


class Api(Base):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.srv = serveur.creer_serveur("127.0.0.1", 0, cls.cat, cls.db, journal=False)
        cls.base = f"http://127.0.0.1:{cls.srv.server_address[1]}"
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        super().tearDownClass()

    def get(self, chemin):
        try:
            with urllib.request.urlopen(self.base + chemin, timeout=10) as r:
                return r.status, dict(r.headers), r.read()
        except urllib.error.HTTPError as e:
            return e.code, dict(e.headers), e.read()

    def test_csv_par_l_api(self):
        code, h, brut = self.get("/api/export?format=csv&du=2026-11-24&au=2026-11-26&totaux=1")
        self.assertEqual(code, 200)
        self.assertEqual(h["Content-Type"], "text/csv; charset=utf-8")
        self.assertIn('attachment; filename="merlin_journal_2026-11-24_2026-11-26.csv"', h["Content-Disposition"])
        self.assertEqual(h["Cache-Control"], "no-store")
        self.assertEqual(brut, csv_attendu(L1, L2, T1, L3, T2, L4, T3))
        code, h, brut = self.get("/api/export?format=csv&quoi=pesees")
        self.assertEqual(brut.decode("utf-8-sig").splitlines()[0], "Date;Heure;Poids (kg)")

    def test_xlsx_par_l_api(self):
        code, h, brut = self.get("/api/export?format=xlsx&repas=midi")
        self.assertEqual(code, 200)
        self.assertEqual(h["Content-Type"], "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        self.assertIn('filename="merlin_journal_tout.xlsx"', h["Content-Disposition"])
        with zipfile.ZipFile(io.BytesIO(brut)) as z:
            self.assertIsNone(z.testzip())
            self.assertEqual(len(Fichiers.cellules(z.read("xl/worksheets/sheet1.xml"))), 2)

    def test_apercu(self):
        code, _, brut = self.get("/api/export?format=apercu&source=ciqual")
        # lot v5 : lignes prévues et jours de la période en plus
        self.assertEqual((code, json.loads(brut)), (200, {"lignes": 2, "pesees": 2, "prevues": 0, "jours": 3}))

    def test_refus(self):
        for q in ("format=pdf", "format=csv&du=2026-02-30", "format=csv&repas=nuit", "format=csv&source=x"):
            with self.subTest(q=q):
                self.assertEqual(self.get("/api/export?" + q)[0], 400)

    def test_json_complet(self):
        code, h, brut = self.get("/api/export")
        d = json.loads(brut)
        self.assertEqual((code, len(d["journal"]), len(d["pesees"])), (200, 4, 2))


if __name__ == "__main__":
    unittest.main()
