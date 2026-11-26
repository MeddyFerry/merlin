import io
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from merlin_catalogue import stockage
from merlin_catalogue.modele import Aliment, quantite, valider
from merlin_catalogue.sources import ciqual, off, usda
from merlin_catalogue.valeurs import code_barres, nombre

ALIM = """<?xml version="1.0" encoding="utf-8"?><TABLE>
<ALIM><alim_code> 26037 </alim_code><alim_nom_fr> Saumon, cuit au four </alim_nom_fr>
<alim_nom_eng> Salmon, baked </alim_nom_eng><alim_grp_code> 04 </alim_grp_code></ALIM>
<ALIM><alim_code> 9999 </alim_code><alim_nom_fr> Aliment sans compo </alim_nom_fr><alim_grp_code> 04 </alim_grp_code></ALIM>
</TABLE>"""
GRP = """<?xml version="1.0" encoding="utf-8"?><TABLE>
<ALIM_GRP><alim_grp_code> 04 </alim_grp_code><alim_grp_nom_fr> viandes, oeufs, poissons </alim_grp_nom_fr></ALIM_GRP>
</TABLE>"""
COMPO = """<?xml version="1.0" encoding="utf-8"?><TABLE>
<COMPO><alim_code> 26037 </alim_code><const_code> 328 </const_code><teneur> 205 </teneur></COMPO>
<COMPO><alim_code> 26037 </alim_code><const_code> 25000 </const_code><teneur> 22,5 </teneur></COMPO>
<COMPO><alim_code> 26037 </alim_code><const_code> 31000 </const_code><teneur> traces </teneur></COMPO>
<COMPO><alim_code> 26037 </alim_code><const_code> 40000 </const_code><teneur> 12,7 </teneur></COMPO>
<COMPO><alim_code> 26037 </alim_code><const_code> 32000 </const_code><teneur> &lt; 0,5 </teneur></COMPO>
<COMPO><alim_code> 26037 </alim_code><const_code> 34100 </const_code><teneur> - </teneur></COMPO>
<COMPO><alim_code> 26037 </alim_code><const_code> 10110 </const_code><teneur> 60 </teneur></COMPO>
<COMPO><alim_code> 26037 </alim_code><const_code> 99999 </const_code><teneur> 1 </teneur></COMPO>
</TABLE>"""


class Valeurs(unittest.TestCase):
    def test_nombres(self):
        self.assertEqual(nombre("12,5"), 12.5)
        self.assertEqual(nombre(" 3.0 "), 3.0)
        self.assertEqual(nombre("traces"), 0.0)
        self.assertEqual(nombre("< 0,5"), 0.25)
        self.assertEqual(nombre("< 0,5", inferieur_a="zero"), 0.0)
        self.assertEqual(nombre("< 0,5", inferieur_a="borne"), 0.5)
        self.assertIsNone(nombre("-"))
        self.assertIsNone(nombre(""))
        self.assertIsNone(nombre(None))
        self.assertIsNone(nombre("abc"))

    def test_code_barres(self):
        self.assertEqual(code_barres("3017620422003"), "3017620422003")  # EAN-13 valide
        self.assertEqual(code_barres("301 7620 422003"), "3017620422003")
        self.assertIsNone(code_barres("3017620422004"))  # clé fausse
        self.assertIsNone(code_barres("123"))
        self.assertIsNone(code_barres(None))
        self.assertEqual(code_barres("012345678905"), "0012345678905")  # UPC-A -> 13 chiffres
        self.assertEqual(code_barres("96385074"), "96385074")  # EAN-8


class Modele(unittest.TestCase):
    def test_validation(self):
        ok = Aliment("ciqual", "1", "Pomme", energie_kcal=52, proteines_g=0.3, glucides_g=11, lipides_g=0.2)
        self.assertEqual(valider(ok), [])
        mauvais = Aliment("ciqual", "2", "X", energie_kcal=1200, proteines_g=-1, glucides_g=80, lipides_g=50)
        pb = valider(mauvais)
        self.assertIn("proteines_g négatif", pb)
        self.assertIn("énergie > 910 kcal pour 100 g", pb)
        self.assertTrue(any("105" in p for p in pb))
        self.assertIn("aucun nom", valider(Aliment("off", "3", None)))
        self.assertIn("source inconnue : x", valider(Aliment("x", "4", "Y")))

    def test_graisse_pure_acceptee(self):
        # huiles et saindoux : 902 kcal (facteurs d'Atwater), donnée réelle de l'USDA
        self.assertEqual(valider(Aliment("usda", "171401", None, nom_en="Lard", energie_kcal=902, lipides_g=100)), [])
        self.assertIn("énergie > 910 kcal pour 100 g", valider(Aliment("usda", "x", "X", energie_kcal=950)))

    def test_quantite(self):
        a = Aliment("ciqual", "1", "Saumon", energie_kcal=205, proteines_g=22.5, lipides_g=None)
        q = quantite(a, 150)
        self.assertAlmostEqual(q["energie_kcal"], 307.5)
        self.assertAlmostEqual(q["proteines_g"], 33.75)
        self.assertIsNone(q["lipides_g"])
        with self.assertRaises(ValueError):
            quantite(a, -1)


class Ciqual(unittest.TestCase):
    def test_lecture(self):
        with tempfile.TemporaryDirectory() as d:
            for nom, txt in (("alim.xml", ALIM), ("alim_grp.xml", GRP), ("compo.xml", COMPO)):
                Path(d, nom).write_text(txt, encoding="utf-8")
            res = {a.source_id: a for a in ciqual.lire(Path(d))}
        s = res["26037"]
        self.assertEqual(s.nom_fr, "Saumon, cuit au four")
        self.assertEqual(s.groupe, "viandes, oeufs, poissons")
        self.assertEqual(s.energie_kcal, 205)
        self.assertEqual(s.proteines_g, 22.5)
        self.assertEqual(s.glucides_g, 0.0)
        self.assertEqual(s.sucres_g, 0.25)
        self.assertIsNone(s.fibres_g)
        self.assertEqual(s.autres, {"sodium_mg": 60.0})
        self.assertIn("Etalab", s.licence)
        self.assertIsNone(res["9999"].energie_kcal)


USDA_JSON = {"SRLegacyFoods": [
    {"fdcId": 175168, "description": "Fish, salmon, Atlantic, farmed, cooked, dry heat",
     "foodCategory": {"description": "Finfish and Shellfish Products"},
     "foodNutrients": [
         {"nutrient": {"number": "208", "unitName": "kcal"}, "amount": 206},
         {"nutrient": {"number": "268", "unitName": "kJ"}, "amount": 862},
         {"nutrient": {"number": "203", "unitName": "g"}, "amount": 22.1},
         {"nutrient": {"number": "204", "unitName": "g"}, "amount": 12.35},
         {"nutrient": {"number": "205", "unitName": "g"}, "amount": 0},
         {"nutrient": {"number": "307", "unitName": "mg"}, "amount": 61}]},
    {"fdcId": 2, "description": "Foundation sans 208",
     "foodNutrients": [{"nutrient": {"number": "958", "unitName": "kcal"}, "amount": 100},
                       {"nutrient": {"number": "957", "unitName": "kcal"}, "amount": 99}]},
    {"description": "sans identifiant"},
]}


class Usda(unittest.TestCase):
    def test_flux_petits_blocs(self):
        txt = json.dumps(USDA_JSON)
        objs = list(usda._objets(io.StringIO(txt), taille_bloc=37))
        self.assertEqual(len(objs), 3)

    def test_conversion(self):
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
            json.dump(USDA_JSON, f)
        res = list(usda.lire(Path(f.name)))
        self.assertEqual(len(res), 2)
        s = res[0]
        self.assertEqual((s.source, s.source_id), ("usda", "175168"))
        self.assertEqual(s.energie_kcal, 206)
        self.assertEqual(s.proteines_g, 22.1)
        self.assertAlmostEqual(s.sel_g, 61 * 2.5 / 1000)
        self.assertEqual(s.groupe, "Finfish and Shellfish Products")
        self.assertEqual(res[1].energie_kcal, 100)  # Atwater spécifique préféré au général

    def test_glucides_par_difference_legerement_negatifs(self):
        # l'USDA calcule les glucides « par différence » : un petit négatif vaut 0
        a = usda.convertir({"fdcId": 2727569, "description": "Chicken breast", "foodNutrients": [
            {"nutrient": {"number": "205", "unitName": "g"}, "amount": -0.428}]})
        self.assertEqual(a.glucides_g, 0.0)
        b = usda.convertir({"fdcId": 9, "description": "Erreur", "foodNutrients": [
            {"nutrient": {"number": "205", "unitName": "g"}, "amount": -5}]})
        self.assertEqual(b.glucides_g, -5)  # vrai défaut : laissé tel quel, la validation le rejettera

    def test_branded_code_barres(self):
        a = usda.convertir({"fdcId": 5, "description": "Choc", "gtinUpc": "012345678905", "brandOwner": "ACME",
                            "brandedFoodCategory": "Candy", "foodNutrients": []})
        self.assertEqual(a.code_barres, "0012345678905")
        self.assertEqual(a.marque, "ACME")
        self.assertEqual(a.groupe, "Candy")


OFF_TSV = ("code\tproduct_name\tproduct_name_fr\tlang\tbrands\tcountries_tags\tmain_category_fr\t"
           "energy-kcal_100g\tenergy_100g\tproteins_100g\tcarbohydrates_100g\tfat_100g\tsugars_100g\t"
           "fiber_100g\tsaturated-fat_100g\tsalt_100g\tnutriscore_grade\n"
           "3017620422003\tNutella\tNutella\tfr\tFerrero,Nutella\ten:france\tPâtes à tartiner\t539\t2252\t6.3\t57.5"
           "\t30.9\t56.3\t\t10.6\t0.107\te\n"
           "3017620422004\tClé fausse\t\tfr\t\t\t\t100\t\t1\t1\t1\t\t\t\t\t\n"
           "96385074\tSkyr\t\ten\tBrand\t\t\t\t259\t11\t4\t0.2\t\t\t\t\t\n"
           "3560070048908\t\t\tfr\t\t\t\t50\t\t1\t1\t1\t\t\t\t\t\n")


class Off(unittest.TestCase):
    def test_lecture(self):
        with tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False, encoding="utf-8") as f:
            f.write(OFF_TSV)
        res = list(off.lire(Path(f.name)))
        self.assertEqual([a.source_id for a in res], ["3017620422003", "96385074"])
        n = res[0]
        self.assertEqual(n.nom_fr, "Nutella")
        self.assertEqual(n.marque, "Ferrero")
        self.assertEqual(n.energie_kcal, 539)
        self.assertEqual(n.autres["nutriscore"], "e")
        self.assertIsNone(n.fibres_g)
        s = res[1]
        self.assertIsNone(s.nom_fr)
        self.assertEqual(s.nom_en, "Skyr")
        self.assertAlmostEqual(s.energie_kcal, 259 / 4.184)  # kJ converti


class Stockage(unittest.TestCase):
    def setUp(self):
        self.cx = stockage.ouvrir(":memory:")

    def test_charger_chercher_classement(self):
        stockage.charger(self.cx, [Aliment("off", "3017620422003", "Saumon fumé Marque", marque="M",
                                           code_barres="3017620422003", energie_kcal=170)], source="off", version="t")
        r = stockage.charger(self.cx, [
            Aliment("ciqual", "26037", "Saumon, cuit au four", energie_kcal=205),
            Aliment("ciqual", "bad", "Mauvais", energie_kcal=-5),
        ], source="ciqual", version="2025")
        self.assertEqual((r["lus"], r["ecrits"], r["rejetes"]), (2, 1, 1))
        res = stockage.chercher(self.cx, "SAUMON")
        self.assertEqual([x["cle"] for x in res], ["ciqual:26037", "off:3017620422003"])  # Ciqual d'abord
        self.assertEqual(stockage.chercher(self.cx, "saum"), res)  # préfixe
        self.assertEqual(len(stockage.chercher(self.cx, "fume")), 1)  # sans accent
        self.assertEqual(stockage.chercher(self.cx, '  "" '), [])
        self.assertEqual(stockage.par_code_barres(self.cx, "3017620422003")["cle"], "off:3017620422003")
        self.assertIsNone(stockage.par_code_barres(self.cx, "000"))

    def test_rechargement_remplace_seulement_le_lot(self):
        stockage.charger(self.cx, [Aliment("usda", "1", None, nom_en="Apple", energie_kcal=52)],
                         source="usda", version="a", lot="usda_sr")
        stockage.charger(self.cx, [Aliment("usda", "2", None, nom_en="Apple bar", energie_kcal=300)],
                         source="usda", version="a", lot="usda_branded")
        stockage.charger(self.cx, [Aliment("usda", "3", None, nom_en="Pear", energie_kcal=57)],
                         source="usda", version="b", lot="usda_sr")
        cles = sorted(x["cle"] for x in stockage.chercher(self.cx, "apple"))
        self.assertEqual(cles, ["usda:2"])
        self.assertEqual(len(stockage.chercher(self.cx, "pear")), 1)


class LectureConcurrente(unittest.TestCase):
    """Constat du 26/11 : une lecture pendant le chargement OFF rendait « database is locked »."""

    def test_lecture_pendant_un_chargement(self):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d, "catalogue.db")
            cx = stockage.ouvrir(base)
            stockage.charger(cx, [Aliment("ciqual", "26037", "Saumon, cuit au four", energie_kcal=205)],
                             source="ciqual", version="t")
            self.assertEqual(cx.execute("PRAGMA journal_mode").fetchone()[0], "wal")
            # un chargement tient le verrou d'écriture (transaction exclusive en cours)
            ecrivain = stockage.ouvrir(base)
            ecrivain.execute("BEGIN EXCLUSIVE")
            ecrivain.execute("DELETE FROM aliment")
            try:
                for lecteur in (stockage.ouvrir(base, delai_s=0.5), stockage.ouvrir_lecture(base, delai_s=0.5)):
                    with self.subTest(lecteur=lecteur):
                        self.assertEqual(len(stockage.chercher(lecteur, "saumon")), 1)  # état validé
                        lecteur.close()
            finally:
                ecrivain.rollback()
                ecrivain.close()
                cx.close()

    def test_connexion_de_lecture_refuse_d_ecrire(self):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d, "catalogue.db")
            stockage.ouvrir(base).close()
            lecteur = stockage.ouvrir_lecture(base)
            with self.assertRaises(sqlite3.OperationalError):
                lecteur.execute("DELETE FROM aliment")
            lecteur.close()


if __name__ == "__main__":
    unittest.main()
