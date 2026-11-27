"""Lancement en service (test d'interface du 26/11, point 2) : en service, Merlin tournait « sans compte » parce
que l'identifiant client Google n'était pas dans l'environnement du processus. Le script versionné
web/scripts/lancer.sh lance le serveur avec le fichier de réglages /opt/data/.config/merlin/web.env (ou
MERLIN_ENV), lu par le serveur lui-même : lignes CLE=valeur, seules les clés MERLIN_* comptent, rien n'est
exécuté, une variable déjà posée dans l'environnement garde sa valeur.
"""
import contextlib
import io
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from merlin_web.__main__ import charger_env, lire_env

from .fabrique import construire

WEB = Path(__file__).resolve().parents[1]
LANCER = WEB / "scripts" / "lancer.sh"


class FichierDeReglages(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def ecrit(self, texte: str) -> Path:
        f = self.d / "web.env"
        f.write_text(texte, encoding="utf-8")
        return f

    def test_lecture(self):
        temoin = self.d / "temoin"
        f = self.ecrit("# réglages de Merlin\n\nMERLIN_GOOGLE_CLIENT_ID=123-abc.apps.googleusercontent.com\n"
                       "export MERLIN_HOTES=merlin-vps.tailcb3ca1.ts.net\n"
                       "MERLIN_GOOGLE_PROPRIETAIRE=\"moi@example.org\"\nPATH=/nulle/part\nAUTRE=1\n"
                       f"MERLIN_X=$(touch {temoin})\nligne sans egal\n")
        env = lire_env(f)
        self.assertEqual(env, {"MERLIN_GOOGLE_CLIENT_ID": "123-abc.apps.googleusercontent.com",
                               "MERLIN_HOTES": "merlin-vps.tailcb3ca1.ts.net",
                               "MERLIN_GOOGLE_PROPRIETAIRE": "moi@example.org",
                               "MERLIN_X": f"$(touch {temoin})"})
        self.assertFalse(temoin.exists())  # lu comme du texte, jamais exécuté

    def test_fichier_absent(self):
        self.assertEqual(lire_env(self.d / "absent.env"), {})

    def test_m8_fichier_nomme_mais_absent_le_dit(self):
        """Relecture t_7c6e5b36, m8 : --env nommé mais absent ne démarre plus en silence « sans compte » : une ligne
        sur stderr nomme le fichier. Fichier présent, ou pas de --env : rien n'est écrit."""
        absent = self.d / "absent.env"
        for argv in (["--env", str(absent)], [f"--env={absent}"]):
            with self.subTest(argv=argv):
                err = io.StringIO()
                with contextlib.redirect_stderr(err):
                    charger_env(argv)
                lignes = err.getvalue().splitlines()
                self.assertEqual(len(lignes), 1, lignes)
                self.assertIn(str(absent), lignes[0])
                self.assertIn("introuvable", lignes[0])
        present = self.ecrit("# rien\n")
        for argv in (["--env", str(present)], ["--port", "0"]):
            with self.subTest(argv=argv):
                err = io.StringIO()
                with contextlib.redirect_stderr(err):
                    charger_env(argv)
                self.assertEqual(err.getvalue(), "")


class ScriptDeLancement(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.d = Path(cls.tmp.name)
        cls.catalogue = construire(cls.d)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def lance(self, env_fichier: str, attendre_ligne: bool = False):
        env = {k: v for k, v in os.environ.items() if not k.startswith("MERLIN_")}
        env.update(MERLIN_ENV=env_fichier, MERLIN_PYTHON=sys.executable)
        p = subprocess.Popen([str(LANCER), "--port", "0", "--catalogue", str(self.catalogue),
                              "--donnees", str(self.d / "merlin.db")], env=env,
                             stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
        if not attendre_ligne:
            _, err = p.communicate(timeout=30)
            return p.returncode, err
        lignes = []  # jusqu'à la ligne de démarrage (« Merlin sur … ») : un avertissement peut la précéder (m8)
        assert p.stderr is not None
        for ligne in p.stderr:
            lignes.append(ligne)
            if ligne.startswith("Merlin sur"):
                break
        p.terminate()
        p.wait(timeout=10)
        p.stderr.close()
        return None, "".join(lignes)

    def test_script_versionne_et_executable(self):
        self.assertTrue(LANCER.is_file())
        self.assertTrue(LANCER.stat().st_mode & stat.S_IXUSR)
        texte = LANCER.read_text(encoding="utf-8")
        self.assertIn("/opt/data/.config/merlin/web.env", texte)  # réglages de service par défaut
        self.assertIn("--env", texte)

    def test_le_fichier_est_lu_au_demarrage(self):
        f = self.d / "google_sans_proprietaire.env"
        f.write_text("MERLIN_GOOGLE_CLIENT_ID=123-abc.apps.googleusercontent.com\n", encoding="utf-8")
        code, err = self.lance(str(f))
        # l'identifiant vient du fichier : le serveur passe en mode Google et refuse sans adresse du propriétaire
        self.assertEqual(code, 2, err)
        self.assertIn("propriétaire", err)

    def test_sans_fichier_sans_compte(self):
        code, sortie = self.lance(str(self.d / "absent.env"), attendre_ligne=True)
        self.assertIn("sans compte", sortie.splitlines()[-1])
        self.assertIn(f"{self.d / 'absent.env'} introuvable", sortie)  # m8 : dit, plus en silence


if __name__ == "__main__":
    unittest.main()
