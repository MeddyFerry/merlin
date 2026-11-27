"""Lecteur de codes-barres (Safari iOS n'a pas BarcodeDetector) : @zxing/library servie en local depuis
static/vendor/zxing et l'adaptateur static/lecteur-code.js, dans Chromium sans fenêtre, sur la page de
l'appli servie par un vrai serveur Merlin avec sa vraie CSP (script-src 'self', sans 'unsafe-eval').

Le code EAN-13 est dessiné par le test : barres calculées ici selon la norme (GS1, ISO/IEC 15420 : jeux L,
G, R, parité donnée par le premier chiffre, gardes, marges blanches), pas par ZXing. Aucune violation de CSP
ni erreur de console tolérée.

  cd web && PLAYWRIGHT_BROWSERS_PATH=/opt/data/ms-playwright \\
    /opt/data/venvs/scrapling/bin/python -m unittest tests.test_lecteur_code -v
"""
import base64
import hashlib
import re
import unittest
from pathlib import Path

from .test_parcours_v2 import SANS_NAVIGATEUR, Navigateur, sync_playwright

STATIQUE = Path(__file__).resolve().parents[1] / "static"
ZXING = "/vendor/zxing/zxing.min.js"
ADAPTATEUR = "/lecteur-code.js"
CODE = "3017620422003"

CSP_ESPION = ("window.__csp = []; document.addEventListener('securitypolicyviolation', e => window.__csp.push("
              "e.effectiveDirective + ' | ' + (e.blockedURI || 'inline') + ' | ' + (e.sourceFile || '') + ':' "
              "+ e.lineNumber));")

# --- EAN-13 selon la norme ----------------------------------------------------------------------------------
# jeu L (parité impaire) ; R = complément de L ; G = R lu à l'envers
L = ("0001101", "0011001", "0010011", "0111101", "0100011", "0110001", "0101111", "0111011", "0110111", "0001011")
R = tuple("".join("1" if b == "0" else "0" for b in m) for m in L)
G = tuple(m[::-1] for m in R)
# jeux des six chiffres de gauche, selon le premier chiffre (qui n'est pas dessiné)
PARITE = ("LLLLLL", "LLGLGG", "LLGGLG", "LLGGGL", "LGLLGG", "LGGLLG", "LGGGLG", "LGLGLG", "LGLGGL", "LGGLGL")
MARGE = 11  # marge blanche minimale de la norme, en modules (côté gauche ; 7 à droite)


def cle_ean13(douze: str) -> int:
    """Clé de contrôle : poids 1 et 3 alternés depuis la gauche."""
    somme = sum(int(c) * (1 if i % 2 == 0 else 3) for i, c in enumerate(douze))
    return (10 - somme % 10) % 10


def modules_ean13(code: str) -> str:
    """Les 95 modules (1 = barre noire) : garde 101, 6 chiffres L/G, garde 01010, 6 chiffres R, garde 101."""
    assert re.fullmatch(r"[0-9]{13}", code) and cle_ean13(code[:12]) == int(code[12]), code
    jeux = {"L": L, "G": G}
    gauche = "".join(jeux[p][int(c)] for p, c in zip(PARITE[int(code[0])], code[1:7]))
    droite = "".join(R[int(c)] for c in code[7:])
    return "101" + gauche + "01010" + droite + "101"


DESSINE = """([modules, marge, px, haut]) => {
  const c = document.createElement("canvas");
  c.width = (modules.length + 2 * marge) * px;
  c.height = haut + 2 * marge * px;
  const g = c.getContext("2d");
  g.fillStyle = "#fff";
  g.fillRect(0, 0, c.width, c.height);
  g.fillStyle = "#000";
  [...modules].forEach((m, i) => { if (m === "1") g.fillRect((marge + i) * px, marge * px, px, haut); });
  window.__toile = c;
  return [c.width, c.height];
}"""

CHARGE = """async (sources) => {
  for (const src of sources) {
    await new Promise((ok, ko) => {
      const s = document.createElement("script");
      s.src = src;
      s.onload = ok;
      s.onerror = () => ko(new Error("chargement refusé : " + src));
      document.head.append(s);
    });
  }
  await window.MerlinCode.pret;
  return true;
}"""


@unittest.skipIf(sync_playwright is None, SANS_NAVIGATEUR)
class LecteurCode(Navigateur):
    def test_0_norme_ean13(self):
        """Contrôle du dessin lui-même : clé, longueur, gardes, et un caractère connu de la norme."""
        self.assertEqual(cle_ean13(CODE[:12]), 3)
        m = modules_ean13(CODE)
        self.assertEqual(len(m), 95)
        self.assertEqual((m[:3], m[45:50], m[-3:]), ("101", "01010", "101"))
        self.assertEqual(L[3], "0111101")
        self.assertEqual((R[3], G[3]), ("1000010", "0100001"))
        # 1er chiffre 3 : LLGGGL ; 2e chiffre (0) en L
        self.assertEqual(m[3:10], L[0])
        self.assertEqual(m[17:24], G[7])

    def ouvrir_page(self):
        ctx, page, erreurs = self.ouvrir()
        page.add_init_script(CSP_ESPION)
        reponses = {}
        page.on("response", lambda r: reponses.setdefault(r.url.replace(self.base, ""), r.status))
        page.goto(self.base + "/")
        self.ecran(page, "ouverture")
        csp = page.evaluate("() => fetch('/').then(r => r.headers.get('content-security-policy'))")
        self.assertIn("script-src 'self'", csp)
        self.assertNotIn("unsafe-eval", csp)
        return ctx, page, erreurs, reponses

    def fin(self, ctx, page, erreurs):
        page.wait_for_timeout(200)
        self.assertEqual(page.evaluate("window.__csp"), [])
        self.assertEqual(erreurs, [])
        ctx.close()

    def test_1_ean13_dessine_puis_canvas_vide(self):
        ctx, page, erreurs, reponses = self.ouvrir_page()
        self.assertTrue(page.evaluate(CHARGE, [ZXING, ADAPTATEUR]))
        self.assertEqual((reponses.get(ZXING), reponses.get(ADAPTATEUR)), (200, 200))
        self.assertTrue(page.evaluate("typeof window.ZXing.MultiFormatReader === 'function'"))
        taille = page.evaluate(DESSINE, [modules_ean13(CODE), MARGE, 3, 120])
        self.assertEqual(taille, [(95 + 2 * MARGE) * 3, 120 + 2 * MARGE * 3])
        self.assertEqual(page.evaluate("MerlinCode.lire(window.__toile)"), CODE)
        # même code plus petit (2 px par module) et à l'envers (lecture de droite à gauche)
        page.evaluate(DESSINE, [modules_ean13(CODE), MARGE, 2, 80])
        self.assertEqual(page.evaluate("MerlinCode.lire(window.__toile)"), CODE)
        page.evaluate(DESSINE, [modules_ean13(CODE)[::-1], MARGE, 3, 120])
        self.assertEqual(page.evaluate("MerlinCode.lire(window.__toile)"), CODE)
        # canvas vide (transparent) et canvas blanc : null, sans erreur
        self.assertIsNone(page.evaluate("""() => { const c = document.createElement('canvas');
            c.width = 400; c.height = 200; return MerlinCode.lire(c); }"""))
        self.assertIsNone(page.evaluate("""() => { const c = document.createElement('canvas');
            c.width = 400; c.height = 200; const g = c.getContext('2d'); g.fillStyle = '#fff';
            g.fillRect(0, 0, 400, 200); return MerlinCode.lire(c); }"""))
        # canvas de taille nulle : null ; mauvaise source : TypeError (erreur du programme, pas « pas de code »)
        self.assertIsNone(page.evaluate("""() => { const c = document.createElement('canvas');
            c.width = 0; c.height = 0; return MerlinCode.lire(c); }"""))
        self.assertEqual(page.evaluate("""() => { try { MerlinCode.lire(document.body); return 'rien'; }
            catch (e) { return e.name; } }"""), "TypeError")
        # code faux (clé de contrôle modifiée, barres valides par ailleurs) : null
        faux = CODE[:12] + str((int(CODE[12]) + 1) % 10)
        jeux = {"L": L, "G": G}
        gauche = "".join(jeux[p][int(c)] for p, c in zip(PARITE[int(faux[0])], faux[1:7]))
        modules_faux = "101" + gauche + "01010" + "".join(R[int(c)] for c in faux[7:]) + "101"
        page.evaluate(DESSINE, [modules_faux, MARGE, 3, 120])
        self.assertIsNone(page.evaluate("MerlinCode.lire(window.__toile)"))
        self.fin(ctx, page, erreurs)

    def test_2_chargement_paresseux_et_video(self):
        """Seul /lecteur-code.js est inséré : il charge ZXing lui-même (avec son empreinte SRI) ; lecture
        depuis une balise <video> alimentée par le canvas (captureStream), comme depuis la caméra."""
        ctx, page, erreurs, reponses = self.ouvrir_page()
        self.assertFalse(page.evaluate("'ZXing' in window || 'MerlinCode' in window"))
        self.assertTrue(page.evaluate(CHARGE, [ADAPTATEUR]))
        self.assertEqual((reponses.get(ADAPTATEUR), reponses.get(ZXING)), (200, 200))
        integrite = page.evaluate(f"document.querySelector('script[src=\"{ZXING}\"]').integrity")
        attendu = "sha384-" + base64.b64encode(
            hashlib.sha384((STATIQUE / "vendor/zxing/zxing.min.js").read_bytes()).digest()).decode()
        self.assertEqual(integrite, attendu)
        self.assertTrue(page.evaluate("Object.isFrozen(MerlinCode) && MerlinCode.pret instanceof Promise"))
        # vidéo pas encore prête : null
        self.assertIsNone(page.evaluate("MerlinCode.lire(document.createElement('video'))"))
        page.evaluate(DESSINE, [modules_ean13(CODE), MARGE, 3, 120])
        lu = page.evaluate("""async () => {
          const c = window.__toile, g = c.getContext('2d');
          const v = document.createElement('video');
          v.muted = true; v.playsInline = true;
          v.srcObject = c.captureStream(10);
          document.body.append(v);
          // pas d'await : dans Chromium sans fenêtre, sur la page de l'appli, la promesse de play() reste
          // en attente alors que les images arrivent (readyState 4) ; la boucle ci-dessous est bornée (5 s)
          v.play().catch(() => {});
          for (let i = 0; i < 100; i += 1) {
            g.fillStyle = 'rgba(255,255,255,0.01)'; g.fillRect(0, 0, 1, 1);  // une image nouvelle par tour
            if (v.readyState >= 2 && v.videoWidth) { const code = MerlinCode.lire(v); if (code) return code; }
            await new Promise((ok) => setTimeout(ok, 50));
          }
          return null;
        }""")
        self.assertEqual(lu, CODE)
        self.fin(ctx, page, erreurs)


if __name__ == "__main__":
    unittest.main()
