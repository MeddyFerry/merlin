"""Lot web v4 (Meddy, 27/11) : « couleurs crème/bleu/violet, voire jaune orange ». Les règles de contraste de la v3
ne changent pas (tests/test_couleurs.py, inchangé) ; les deux jetons ajoutés pour le hub y obéissent :

- `--orange` : l'orangé doux choisi pour les pas, à côté du doré #f2c14e (dépense) ;
- `--lavande` : le fond des pastilles de macros (famille du violet), sous le texte nuit.
Texte posé sur ces aplats : nuit seulement (≥ 4,5:1) ; jamais de blanc ; un aplat de signal porte toujours un mot.
"""
import re
import unittest

from .test_couleurs import ATTENDUS, CSS, LITTERAL, STATIQUE, contraste, jetons, racine, sans_commentaires

NOUVEAUX = {"--orange": "#f4a259", "--lavande": "#ddd7fb"}


class Jetons(unittest.TestCase):
    def setUp(self):
        self.j = jetons(CSS)

    def test_1_tableau_v3_intact_et_deux_jetons(self):
        for nom, valeur in {**ATTENDUS, **NOUVEAUX}.items():
            self.assertEqual(self.j.get(nom), valeur, nom)

    def test_2_contrastes_des_nouveaux_fonds(self):
        for fond in ("--orange", "--lavande", "--dore", "--info", "--menthe"):
            with self.subTest(fond=fond):
                self.assertGreaterEqual(contraste(self.j["--nuit"], self.j[fond]), 4.5)  # texte des pastilles
                self.assertLess(contraste(self.j["--blanc"], self.j[fond]), 4.5)  # d'où : jamais de blanc dessus
        self.assertGreaterEqual(contraste(self.j["--encre-douce"], self.j["--lavande"]), 4.5)
        self.assertGreaterEqual(contraste(self.j["--orange"], self.j["--nuit"]), 3.0)  # graphique sur la nuit

    def test_3_pastilles_du_hub_texte_nuit_seulement(self):
        """Sur un fond teinté (doré, orangé, lavande, bleu clair, menthe), le texte de la pastille est nuit."""
        corps = sans_commentaires(CSS.replace(racine(CSS), ""))
        regles = re.findall(r"([^{}]*\.pastille-hub[^{}]*)\{([^}]*)\}", corps)
        self.assertTrue(regles, "pastilles du hub absentes d'app.css")
        couleurs = {v for _, d in regles for v in re.findall(r"(?<![-\w])color\s*:\s*var\((--[\w-]+)\)", d)}
        self.assertTrue(couleurs <= {"--nuit", "--brume", "--violet-nuit"}, couleurs)
        fonds = {v for _, d in regles for v in re.findall(r"background(?:-color)?\s*:\s*var\((--[\w-]+)\)", d)}
        self.assertTrue({"--orange", "--dore", "--lavande", "--menthe", "--info"} <= fonds, fonds)

    def test_4_aucune_couleur_ecrite_hors_des_jetons(self):
        hors = sans_commentaires(CSS.replace(racine(CSS), ""))
        self.assertEqual(LITTERAL.findall(hors), [])
        for svg in sorted(STATIQUE.rglob("*.svg")):
            self.assertEqual(re.findall(r"#[0-9a-fA-F]{3,6}\b", svg.read_text(encoding="utf-8")), [], svg.name)


if __name__ == "__main__":
    unittest.main()
