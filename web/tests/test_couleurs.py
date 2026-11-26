"""Couleurs sémantiques (lot web v3, système de Meddy du 26/11) : jetons uniques et contrastes WCAG.

- chaque couleur est un jeton CSS défini une seule fois dans `:root` de app.css : aucune couleur écrite
  en dur ailleurs (CSS, JS, HTML), sauf les deux champs que le navigateur lit avant le CSS
  (`<meta name="theme-color">`, manifest), qui doivent valoir le jeton du fond ;
- les contrastes du tableau de Meddy sont recalculés ici (formule WCAG 2.2, luminance relative) ;
- la texture de papier posée sur la crème est bornée : le pire grain garde chaque texte au-dessus de 4,5:1.
Les paires réellement affichées sont mesurées dans le navigateur (test_parcours_v3).
"""
import json
import re
import struct
import unittest
import zlib
from pathlib import Path

STATIQUE = Path(__file__).resolve().parents[1] / "static"
CSS = (STATIQUE / "app.css").read_text(encoding="utf-8")

# Tableau de Meddy (26/11) : jeton → valeur
ATTENDUS = {
    "--nuit": "#03045e", "--creme": "#f5ebe0",
    "--violet": "#7161ef", "--violet-txt": "#5a4bd6", "--violet-nuit": "#957fef", "--blanc": "#ffffff",
    "--menthe": "#7ee8c4", "--menthe-txt": "#0f6b4b",
    "--dore": "#f2c14e", "--dore-txt": "#8a6100",
    "--corail": "#ff7a6b", "--corail-txt": "#b23a2c",
    "--info": "#90e0ef", "--info-txt": "#025a8a",
}
LITTERAL = re.compile(r"#[0-9a-fA-F]{3,8}\b|\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color)\(|"
                      r"(?<![-\w])(?:white|black|red|green|blue|yellow|orange|purple|gray|grey|pink|navy|"
                      r"gold|silver|teal|cyan|magenta|lime|maroon|olive|aqua|fuchsia)(?![-\w])")


def racine(css: str) -> str:
    m = re.search(r":root\s*\{(.*?)\n\}", css, re.S)
    assert m, ":root absent"
    return m.group(1)


def jetons(css: str) -> dict[str, str]:
    return {k: v.strip().lower() for k, v in re.findall(r"(--[\w-]+)\s*:\s*([^;]+);", racine(css))}


def rvb(h: str) -> tuple[float, float, float]:
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))  # type: ignore[return-value]


def luminance(c) -> float:
    r, v, b = (x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in (rvb(c) if isinstance(c, str) else c))
    return 0.2126 * r + 0.7152 * v + 0.0722 * b


def contraste(a, b) -> float:
    la, lb = sorted((luminance(a), luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def sans_commentaires(texte: str) -> str:
    return re.sub(r"/\*.*?\*/", "", texte, flags=re.S)


def lire_png(chemin: Path):
    """PNG 8 bits RGBA non entrelacé (celui de web/outils/papier.py) : rend largeur, hauteur, pixels."""
    d = chemin.read_bytes()
    assert d[:8] == b"\x89PNG\r\n\x1a\n"
    i, idat, larg, haut = 8, b"", 0, 0
    while i < len(d):
        n, typ = struct.unpack(">I4s", d[i:i + 8])
        corps = d[i + 8:i + 8 + n]
        if typ == b"IHDR":
            larg, haut, prof, coul, _, _, entrelace = struct.unpack(">IIBBBBB", corps)
            assert (prof, coul, entrelace) == (8, 6, 0), "PNG attendu : 8 bits RGBA non entrelacé"
        elif typ == b"IDAT":
            idat += corps
        i += 12 + n
    brut, pas, lignes, prec = zlib.decompress(idat), larg * 4, [], bytearray(larg * 4)
    for y in range(haut):
        filtre, ligne = brut[y * (pas + 1)], bytearray(brut[y * (pas + 1) + 1:(y + 1) * (pas + 1)])
        for x in range(pas):
            a = ligne[x - 4] if x >= 4 else 0
            b, c = prec[x], prec[x - 4] if x >= 4 else 0
            if filtre == 1:
                ligne[x] = (ligne[x] + a) & 255
            elif filtre == 2:
                ligne[x] = (ligne[x] + b) & 255
            elif filtre == 3:
                ligne[x] = (ligne[x] + (a + b) // 2) & 255
            elif filtre == 4:
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                ligne[x] = (ligne[x] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
        lignes.append(bytes(ligne))
        prec = ligne
    return larg, haut, lignes


class Jetons(unittest.TestCase):
    def test_valeurs_du_tableau_de_meddy(self):
        j = jetons(CSS)
        for nom, valeur in ATTENDUS.items():
            self.assertEqual(j.get(nom), valeur, nom)

    def test_chaque_couleur_definie_une_fois(self):
        valeurs = [v for v in jetons(CSS).values() if LITTERAL.search(v)]
        doublons = {v for v in valeurs if valeurs.count(v) > 1}
        self.assertEqual(doublons, set(), "une même couleur sous deux noms : garder un jeton, faire un alias var()")

    def test_aucune_couleur_en_dur_hors_des_jetons(self):
        hors_racine = sans_commentaires(CSS.replace(racine(CSS), ""))
        self.assertEqual(LITTERAL.findall(hors_racine), [], "app.css : passer par var(--jeton)")
        js = sans_commentaires((STATIQUE / "app.js").read_text(encoding="utf-8"))
        self.assertEqual(re.findall(r"#[0-9a-fA-F]{6}\b|rgba?\(", js), [], "app.js : lire les jetons CSS")
        html = (STATIQUE / "index.html").read_text(encoding="utf-8")
        theme = re.findall(r'<meta name="theme-color" content="(#[0-9a-fA-F]{6})">', html)
        self.assertEqual(theme, [ATTENDUS["--nuit"]])
        reste = re.sub(r'<meta name="theme-color" content="#[0-9a-fA-F]{6}">', "", html)
        self.assertEqual(re.findall(r"#[0-9a-fA-F]{6}\b|rgba?\(", reste), [], "index.html : couleur en dur")
        for svg in sorted(STATIQUE.rglob("*.svg")):
            self.assertEqual(re.findall(r"#[0-9a-fA-F]{3,6}\b", svg.read_text(encoding="utf-8")), [], svg.name)
        m = json.loads((STATIQUE / "manifest.webmanifest").read_text(encoding="utf-8"))
        self.assertEqual((m["background_color"], m["theme_color"]), (ATTENDUS["--nuit"], ATTENDUS["--nuit"]))

    def test_jetons_utilises(self):
        js = (STATIQUE / "app.js").read_text(encoding="utf-8")
        for nom in jetons(CSS):
            self.assertTrue(f"var({nom})" in CSS or f"var({nom}," in CSS or f'"{nom}"' in js,
                            f"jeton {nom} jamais utilisé")


class Contrastes(unittest.TestCase):
    """Tableau de Meddy (26/11), recalculé : texte ≥ 4,5:1 ; blanc jamais sur menthe, doré, corail, info."""

    def setUp(self):
        self.j = jetons(CSS)

    def c(self, a, b):
        return contraste(self.j[a], self.j[b])

    def test_tableau(self):
        paires = [("--creme", "--nuit", 15.0), ("--blanc", "--violet", 4.5), ("--violet-txt", "--creme", 5.2),
                  ("--violet-nuit", "--nuit", 5.5), ("--nuit", "--menthe", 12.0), ("--menthe-txt", "--creme", 5.5),
                  ("--nuit", "--dore", 10.5), ("--dore-txt", "--creme", 4.7), ("--nuit", "--corail", 6.9),
                  ("--corail-txt", "--creme", 5.0), ("--nuit", "--info", 11.9), ("--info-txt", "--creme", 6.3),
                  ("--brume", "--nuit", 4.5), ("--encre-douce", "--creme", 4.5)]
        for a, b, mini in paires:
            with self.subTest(texte=a, fond=b):
                self.assertGreaterEqual(round(self.c(a, b), 2), mini)
                self.assertGreaterEqual(self.c(a, b), 4.5)

    def test_blanc_interdit_sur_les_signaux(self):
        for fond in ("--menthe", "--dore", "--corail", "--info"):
            self.assertLess(self.c("--blanc", fond), 3.0, fond)  # d'où la règle
        regles = re.findall(r"\{([^}]*)\}", sans_commentaires(CSS.replace(racine(CSS), "")))
        for corps in regles:
            if re.search(r"color\s*:\s*var\(--blanc\)", corps):
                fonds = re.findall(r"background(?:-color)?\s*:\s*var\((--[\w-]+)\)", corps)
                self.assertTrue(set(fonds) <= {"--violet"}, f"texte blanc sur {fonds} : {corps.strip()[:80]}")

    def test_signaux_lisibles_sur_le_fond_comme_graphiques(self):
        """WCAG 1.4.11 : anneau, bordures et pictogrammes de signal posés sur la nuit, ≥ 3:1."""
        for signal in ("--violet-nuit", "--menthe", "--dore", "--corail", "--info", "--violet"):
            self.assertGreaterEqual(self.c(signal, "--nuit"), 3.0, signal)

    def test_texture_de_papier_bornee(self):
        larg, haut, lignes = lire_png(STATIQUE / "papier.png")
        self.assertLessEqual(max(larg, haut), 256)
        grains = {tuple(ligne[x:x + 4]) for ligne in lignes for x in range(0, len(ligne), 4)}
        self.assertLessEqual(max(g[3] for g in grains) / 255, 0.08, "grain trop marqué")
        creme = rvb(self.j["--creme"])
        for texte in ("--nuit", "--encre-douce", "--violet-txt", "--menthe-txt", "--dore-txt", "--corail-txt",
                      "--info-txt"):
            pire = 99.0
            for r, v, b, a in grains:  # chaque grain de la texture, posé sur la crème
                alpha = a / 255
                fond = tuple((1 - alpha) * c + alpha * g / 255 for c, g in zip(creme, (r, v, b)))
                pire = min(pire, contraste(self.j[texte], fond))
            with self.subTest(texte=texte):
                self.assertGreaterEqual(pire, 4.5)


if __name__ == "__main__":
    unittest.main()
