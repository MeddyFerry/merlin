"""Portions usuelles : règles de libellé, construction de portions.db à partir de petits
fichiers bruts fabriqués (CSV OFF gz, JSON USDA Branded / SR Legacy / Foundation)."""
import contextlib
import gzip
import io
import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path

from merlin_catalogue import portions
from merlin_catalogue.__main__ import main
from merlin_catalogue.portions import construire, libelle, montant_fr, portion_off, portions_usda, propre


def ean(corps: str) -> str:
    """Complète un corps de 12 chiffres par sa clé de contrôle EAN-13."""
    total = sum(int(c) * (3 if i % 2 == 0 else 1) for i, c in enumerate(reversed(corps)))
    return corps + str((10 - total % 10) % 10)


YAOURT, BASE100, CL, CUP, TBSP, TROP, PETIT, SANS_NOM, CONTROLE, LONG, INVERSE, CAPS, CARRES = (
    ean(f"3760000000{i:02d}") for i in range(1, 14))
INVALIDE = "3760000000999"  # clé de contrôle fausse

OFF_COLONNES = ["code", "lang", "product_name", "product_name_fr", "serving_size", "serving_quantity",
                "energy-kcal_100g"]
OFF_LIGNES = [
    (YAOURT, "fr", "", "Yaourt nature", "1 pot (125 g)", "125"),
    (BASE100, "fr", "", "Riz", "100 g", "100"),
    (CL, "fr", "", "Jus", "25 cl", "250"),
    (CUP, "en", "Cereal", "", "1 cup", "240"),
    (TBSP, "en", "Olive oil", "", "1 tbsp. (15 ml)", "15"),
    (TROP, "fr", "", "Seau", "1 seau (5000 g)", "5000"),
    (PETIT, "fr", "", "Sel", "0,5 g", "0.5"),
    (INVALIDE, "fr", "", "Code faux", "1 pot (125 g)", "125"),
    (SANS_NOM, "fr", "", "", "1 pot (125 g)", "125"),
    (CONTROLE, "fr", "", "Crème", "1 pot\x07 (125 g)", "125"),
    (LONG, "fr", "", "Gâteau", "1 " + "très " * 15 + "grande part (200 g)", "200"),
    (INVERSE, "fr", "", "Compote", "125 g (1 pot)", "125"),
    (CAPS, "en", "Soda", "", "1 BOTTLE (330 ml)", "330"),
] + [(CARRES, "fr", "", "Chocolat", f"{n} carrés ({10 * n} g)", str(10 * n)) for n in range(1, 6)]

BRANDED = {"BrandedFoods": [
    {"fdcId": 1001, "description": "OIL", "servingSize": 14, "servingSizeUnit": "g", "householdServingFullText": "1 Tbsp"},
    {"fdcId": 1002, "description": "HAM", "servingSize": 28, "servingSizeUnit": "g", "householdServingFullText": "1 ONZ"},
    {"fdcId": 1003, "description": "MAYO", "servingSize": 100, "servingSizeUnit": "GRM",
     "householdServingFullText": "100 GRM"},
    {"fdcId": 1004, "description": "VIT", "servingSize": 30, "servingSizeUnit": "IU", "householdServingFullText": "1 cup"},
    {"fdcId": 1005, "description": "BAR", "servingSize": 25, "servingSizeUnit": "g",
     "householdServingFullText": "1 bar (25g)"},
    {"fdcId": 1006, "description": "MILK", "servingSize": 240, "servingSizeUnit": "ml", "householdServingFullText": "1 cup"},
]}


def _fp(modifier: str, grammes: float, montant: float = 1.0) -> dict:
    return {"amount": montant, "modifier": modifier, "gramWeight": grammes,
            "measureUnit": {"id": 9999, "name": "undetermined"}}


SR_LEGACY = {"SRLegacyFoods": [
    {"fdcId": 2001, "description": "Onions, raw", "foodPortions": [
        _fp("oz", 28.35), _fp("cup, chopped", 160), _fp("tbsp", 10), _fp("cup, chopped", 160),
        _fp("recipe yield", 1531), _fp("waffle", 35), _fp("slice", 14), _fp("large", 150), _fp("cup", 80, 0.5)]},
    {"fdcId": 2002, "description": "Beef", "foodPortions": [_fp("lb", 453.6), _fp("oz", 28.35)]},
]}
FOUNDATION = {"FoundationFoods": [
    {"fdcId": 3001, "description": "Cheese", "foodPortions": [
        {"amount": 1, "measureUnit": {"name": "RACC"}, "gramWeight": 50},
        {"amount": 1, "measureUnit": {"name": "cup"}, "portionDescription": "shredded", "gramWeight": 105}]},
]}

ATTENDU = {
    f"off:{YAOURT}": [("1 pot (125 g)", 125.0, "g", "off")],
    f"off:{CL}": [("portion (250 ml)", 250.0, "ml", "off")],
    f"off:{TBSP}": [("1 c. à soupe (15 ml)", 15.0, "ml", "off")],
    f"off:{CONTROLE}": [("1 pot (125 g)", 125.0, "g", "off")],
    f"off:{INVERSE}": [("1 pot (125 g)", 125.0, "g", "off")],
    f"off:{CAPS}": [("1 bouteille (330 ml)", 330.0, "ml", "off")],
    f"off:{CARRES}": [(f"{n} carrés ({10 * n} g)", 10.0 * n, "g", "off") for n in range(1, 5)],
    "usda:1001": [("1 c. à soupe (14 g)", 14.0, "g", "usda_branded")],
    "usda:1002": [("portion (28 g)", 28.0, "g", "usda_branded")],
    "usda:1005": [("1 barre (25 g)", 25.0, "g", "usda_branded")],
    "usda:1006": [("1 tasse (240 ml)", 240.0, "ml", "usda_branded")],
    "usda:2001": [("1 c. à soupe (10 g)", 10.0, "g", "usda_sr_legacy"),
                  ("1 tranche (14 g)", 14.0, "g", "usda_sr_legacy"),
                  ("1 de grande taille (150 g)", 150.0, "g", "usda_sr_legacy"),
                  ("1 tasse, haché (160 g)", 160.0, "g", "usda_sr_legacy")],
    "usda:3001": [("1 portion de référence (50 g)", 50.0, "g", "usda_foundation"),
                  ("1 tasse, râpé (105 g)", 105.0, "g", "usda_foundation")],
}


def ecrire_bruts(dossier: Path) -> dict:
    off = dossier / "products_2026-11-26.csv.gz"
    with gzip.open(off, "wt", encoding="utf-8", newline="") as f:
        f.write("\t".join(OFF_COLONNES) + "\n")
        for ligne in OFF_LIGNES:
            f.write("\t".join(ligne + ("50",)) + "\n")
    chemins: dict = {"off": off}
    for nom, contenu in (("FoodData_Central_branded_food_json_2026-10-29.json", BRANDED),
                         ("FoodData_Central_sr_legacy_food_json_2018-04.json", SR_LEGACY),
                         ("FoodData_Central_foundation_food_json_2026-10-29.json", FOUNDATION)):
        (dossier / nom).write_text(json.dumps(contenu, indent=1), encoding="utf-8")
        chemins[nom.split("_")[2]] = dossier / nom
    chemins["usda"] = [chemins["branded"], chemins["sr"], chemins["foundation"]]
    return chemins


def lire_tout(db: Path) -> tuple[dict, dict]:
    cx = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        lignes: dict = {}
        for cle, lib, q, u, s in cx.execute(
                "SELECT cle, libelle, quantite, unite, source FROM portion ORDER BY cle, quantite, libelle"):
            lignes.setdefault(cle, []).append((lib, q, u, s))
        meta = dict(cx.execute("SELECT cle, valeur FROM meta"))
    finally:
        cx.close()
    return lignes, meta


class Libelles(unittest.TestCase):
    def test_off(self):
        cas = {
            ("1 pot (125 g)", "125"): ("1 pot (125 g)", 125.0, "g"),
            ("125 g (1 pot)", "125"): ("1 pot (125 g)", 125.0, "g"),
            ("Pour 1 pot de 125 g", "125"): ("1 pot (125 g)", 125.0, "g"),
            ("1 portion = 30 g", "30"): ("1 portion (30 g)", 30.0, "g"),
            ("30g", "30"): ("portion (30 g)", 30.0, "g"),
            ("25 cl", "250"): ("portion (250 ml)", 250.0, "ml"),
            ("1 pavé (125 g)", "125"): ("1 pavé (125 g)", 125.0, "g"),
            ("2 tranches (62,5 g)", "62.5"): ("2 tranches (62,5 g)", 62.5, "g"),
            ("0.5 cup (56 g)", "56"): ("1/2 tasse (56 g)", 56.0, "g"),
            ("1 ONZ (28 g)", "28"): ("portion (28 g)", 28.0, "g"),
            ("473.17599999999993g", "473.17599999999993"): ("portion (473,2 g)", 473.2, "g"),
            ("100 g (1 pot)", "100"): ("1 pot (100 g)", 100.0, "g"),
            ("1 large tranche (40 g)", "40"): ("1 large tranche (40 g)", 40.0, "g"),  # pas « large » anglais
        }
        for (texte, q), attendu in cas.items():
            with self.subTest(texte=texte):
                self.assertEqual(portion_off(texte, q), attendu)

    def test_off_ignores(self):
        for texte, q in [("100 g", "100"), ("1 portion (100 g)", "100"), ("per 100g", "100"),
                         ("1 cup", "240"),            # unité pas sûre
                         ("1 pot (125 g)", "150"),    # le texte ne confirme pas la quantité
                         ("1 seau (5000 g)", "5000"), ("0,5 g", "0.5"), ("", "30"), ("1 pot (125 g)", "")]:
            with self.subTest(texte=texte, q=q):
                self.assertIsNone(portion_off(texte, q))

    def test_usda_branded(self):
        def p(texte, q, unite="g"):
            return portions_usda({"fdcId": 1, "servingSize": q, "servingSizeUnit": unite,
                                  "householdServingFullText": texte})
        self.assertEqual(p("2 Tbsp", 30), [("2 c. à soupe (30 g)", 30.0, "g")])
        self.assertEqual(p("0.75 cup", 30), [("3/4 tasse (30 g)", 30.0, "g")])
        self.assertEqual(p("2 SLICES", 56), [("2 tranches (56 g)", 56.0, "g")])
        self.assertEqual(p("1 tsp", 5), [("1 c. à café (5 g)", 5.0, "g")])
        self.assertEqual(p("3 PIECES", 30), [("3 pièces (30 g)", 30.0, "g")])
        self.assertEqual(p("1 serving", 30), [("1 portion (30 g)", 30.0, "g")])
        self.assertEqual(p("12 OZA", 355, "MLT"), [("portion (355 ml)", 355.0, "ml")])
        self.assertEqual(p("23 CRACKERS", 30), [("23 crackers (30 g)", 30.0, "g")])  # pas sûr : texte gardé
        self.assertEqual(p("", 40), [("portion (40 g)", 40.0, "g")])
        self.assertEqual(p("per 100g", 100), [])
        self.assertEqual(p("1 cup", 30, "IU"), [])

    def test_usda_precisions(self):
        def p(modifier, grammes=40.0, montant=1.0):
            return [r[0] for r in portions_usda({"fdcId": 9, "foodPortions": [_fp(modifier, grammes, montant)]})]
        self.assertEqual(p("slice, thick"), ["1 tranche, épaisse (40 g)"])      # accord avec « tranche »
        self.assertEqual(p("package, small"), ["1 paquet, petit (40 g)"])
        self.assertEqual(p("slices, thin", 30, 2), ["2 tranches, fines (30 g)"])
        self.assertEqual(p("cup, pitted"), ["1 tasse, dénoyauté (40 g)"])
        self.assertEqual(p("cup From 19191", 147, 0.5), ["1/2 tasse (147 g)"])  # renvoi à une autre fiche
        self.assertEqual(p("link"), ["1 saucisse (40 g)"])
        self.assertEqual(p("cup, sections no membranes"), ["1 tasse, sections no membranes (40 g)"])  # gardé
        self.assertEqual(p("pint as purchased, yields", 357), [])  # rendement : pas une portion
        branded = portions_usda({"fdcId": 9, "servingSize": 42, "servingSizeUnit": "g",
                                 "householdServingFullText": "NONE"})
        self.assertEqual(branded, [("portion (42 g)", 42.0, "g")])
        self.assertIsNone(portion_off("1 pors. \ufffd 30g (30 g)", "30"))  # texte mal encodé

    def test_usda_portions_au_plus_4_traduites_d_abord(self):
        res = portions_usda(SR_LEGACY["SRLegacyFoods"][0])
        self.assertEqual([r[0] for r in res], ["1 tasse, haché (160 g)", "1 c. à soupe (10 g)",
                                               "1 tranche (14 g)", "1 de grande taille (150 g)"])
        self.assertEqual(portions_usda(SR_LEGACY["SRLegacyFoods"][1]), [])  # lb, oz : conversions

    def test_chevrons_ecartes(self):
        """Relecture t_7c6e5b36, m4 : un libellé qui contient « < » ou « > » (texte de la source qui n'est pas une
        mesure : « <<the image has th… ») est écarté à la construction, quelle que soit la source."""
        self.assertIsNone(libelle("portion, <<the image has th", 10, "g"))
        self.assertIsNone(libelle("1 pot > 125 g", 125, "g"))
        self.assertIsNone(portion_off("<<the image has th (10 g)", "10"))
        self.assertIsNone(portion_off("1 pot (125 g) <", "125"))
        self.assertEqual(portions_usda({"fdcId": 1, "servingSize": 30, "servingSizeUnit": "g",
                                        "householdServingFullText": "<1 cup>"}), [])
        self.assertEqual(portion_off("1 pot (125 g)", "125"), ("1 pot (125 g)", 125.0, "g"))  # garde : rien d'autre

    def test_outils(self):
        self.assertEqual(propre(" 1\tpot\x00 \u00a0(125 g) "), "1 pot (125 g)")
        self.assertEqual([montant_fr(v) for v in (1.0, 0.5, 0.333, 0.25, 1.5, 2.0, 0.66)],
                         ["1", "1/2", "1/3", "1/4", "1,5", "2", "2/3"])


class Construction(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dossier = Path(self._tmp.name)
        self.bruts = ecrire_bruts(self.dossier)
        self.sortie = self.dossier / "db" / "portions.db"
        self.sortie.parent.mkdir()

    def tearDown(self):
        self._tmp.cleanup()

    def construire(self, **kw):
        return construire(self.sortie, off=kw.get("off", self.bruts["off"]), usda=kw.get("usda", self.bruts["usda"]))

    def test_contenu_attendu(self):
        res = self.construire()
        lignes, meta = lire_tout(self.sortie)
        self.assertEqual(lignes, ATTENDU)
        self.assertEqual(res["par_source"], {"off": 10, "usda_branded": 4, "usda_foundation": 2, "usda_sr_legacy": 4})
        self.assertEqual(res["total"], 20)
        self.assertEqual(meta["off_version"], "2026-11-26")
        self.assertEqual(meta["off_fichier"], "products_2026-11-26.csv.gz")
        self.assertEqual(meta["usda_branded_version"], "2026-10-29")
        self.assertEqual(meta["usda_sr_legacy_version"], "2018-04")
        self.assertEqual(meta["usda_foundation_version"], "2026-10-29")
        self.assertEqual(meta["n_total"], "20")
        self.assertEqual(meta["schema"], portions.VERSION_SCHEMA)
        self.assertIn("ODbL", meta["off_licence"])
        self.assertIn("date_construction", meta)
        # rien d'autre dans le dossier de sortie : pas de fichier temporaire ni de journal
        self.assertEqual(sorted(p.name for p in self.sortie.parent.iterdir()), ["portions.db"])

    def test_garde_fous(self):
        self.construire()
        cx = sqlite3.connect(self.sortie)
        try:
            for lib, q, u in cx.execute("SELECT libelle, quantite, unite FROM portion"):
                self.assertTrue(1 <= q <= 2000, lib)
                self.assertIn(u, ("g", "ml"))
                self.assertLessEqual(len(lib), 60)
                self.assertEqual(lib, propre(lib))
                self.assertFalse(any(ord(c) < 32 or 127 <= ord(c) < 160 for c in lib), lib)
            self.assertLessEqual(cx.execute("SELECT MAX(n) FROM (SELECT COUNT(*) n FROM portion GROUP BY cle)")
                                 .fetchone()[0], 4)
            with self.assertRaises(sqlite3.IntegrityError):
                cx.execute("INSERT INTO portion VALUES ('off:1', 'x', 1, 'kg', 'off')")
            with self.assertRaises(sqlite3.IntegrityError):
                cx.execute("INSERT INTO portion VALUES (?, ?, 1, 'g', 'off')", (f"off:{YAOURT}", "1 pot (125 g)"))
        finally:
            cx.close()
        lignes, _ = lire_tout(self.sortie)
        for cle in (BASE100, CUP, TROP, PETIT, INVALIDE, SANS_NOM, LONG):
            self.assertNotIn(f"off:{cle}", lignes)
        for fdc in (1003, 1004, 2002):
            self.assertNotIn(f"usda:{fdc}", lignes)

    def test_idempotence(self):
        self.construire()
        premier, meta1 = lire_tout(self.sortie)
        self.construire()
        second, meta2 = lire_tout(self.sortie)
        self.assertEqual(premier, second)
        meta1.pop("date_construction")
        meta2.pop("date_construction")
        self.assertEqual(meta1, meta2)

    def test_echec_garde_l_ancien_fichier(self):
        self.construire()
        avant = self.sortie.read_bytes()
        mauvais = self.dossier / "mauvais.csv.gz"
        with gzip.open(mauvais, "wt", encoding="utf-8") as f:
            f.write("code\tproduct_name\n123\tx\n")  # pas de colonnes de portion
        with self.assertRaises(ValueError):
            self.construire(off=mauvais, usda=[])
        with self.assertRaises(FileNotFoundError):
            self.construire(usda=[self.dossier / "absent.json"])
        vide = self.dossier / "products_vide.csv.gz"
        with gzip.open(vide, "wt", encoding="utf-8") as f:
            f.write("code\tproduct_name\tserving_size\tserving_quantity\n")
        with self.assertRaises(ValueError):  # aucune portion : on ne remplace pas
            self.construire(off=vide, usda=[])
        with self.assertRaises(ValueError):
            construire(self.sortie)  # aucune source
        self.assertEqual(self.sortie.read_bytes(), avant)
        self.assertEqual(sorted(p.name for p in self.sortie.parent.iterdir()), ["portions.db"])

    def test_remplacement_atomique_lecteur_ouvert(self):
        # un lecteur ouvert garde l'ancien fichier ; une nouvelle connexion voit le nouveau
        construire(self.sortie, off=self.bruts["off"])
        lecteur = sqlite3.connect(f"file:{self.sortie}?mode=ro", uri=True)
        try:
            self.assertEqual(lecteur.execute("SELECT COUNT(*) FROM portion").fetchone()[0], 10)
            self.construire()
            self.assertEqual(lecteur.execute("SELECT COUNT(*) FROM portion").fetchone()[0], 10)
        finally:
            lecteur.close()
        self.assertEqual(lire_tout(self.sortie)[1]["n_total"], "20")

    def test_ligne_de_commande(self):
        base = self.dossier / "catalogue.db"
        argv = ["--base", str(base), "portions", "--sortie", str(self.sortie), "--off", str(self.bruts["off"])]
        for f in self.bruts["usda"]:
            argv += ["--usda", str(f)]
        sortie, erreurs = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(sortie), contextlib.redirect_stderr(erreurs):
            self.assertEqual(main(argv), 0)
        self.assertEqual(json.loads(sortie.getvalue())["total"], 20)
        self.assertIn("off : 11 portions lues", erreurs.getvalue())  # 11 lues, 10 gardées (5 carrés -> 4)
        self.assertFalse(base.exists())  # la sous-commande n'ouvre jamais catalogue.db
        self.assertEqual(lire_tout(self.sortie)[0], ATTENDU)
        with contextlib.redirect_stderr(erreurs):
            self.assertEqual(main(["--base", str(base), "portions", "--sortie", str(self.sortie),
                                   "--usda", str(self.dossier / "absent.json")]), 1)
        self.assertIn("absent.json", erreurs.getvalue())
        self.assertFalse(base.exists())

    def test_fichier_brut_inchange(self):
        empreintes = {p: (p.stat().st_size, p.stat().st_mtime_ns) for p in self.dossier.iterdir() if p.is_file()}
        self.construire()
        self.assertEqual({p: (p.stat().st_size, p.stat().st_mtime_ns) for p in empreintes}, empreintes)
        self.assertFalse(any(n.endswith((".tmp", "-journal")) for n in os.listdir(self.dossier)))


if __name__ == "__main__":
    unittest.main()
