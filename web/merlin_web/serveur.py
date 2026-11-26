"""Serveur HTTP de la web app (bibliothèque standard seulement).

- Écoute sur la boucle locale ; l'accès depuis l'iPhone passe par Tailscale
  (`tailscale serve` renvoie https://<nœud>.ts.net vers http://127.0.0.1:8740).
- Pas de compte : un seul utilisateur (`user_id` 1). Garde-fous contre les
  requêtes venues d'un autre site : hôtes autorisés (contre le rebinding DNS),
  en-tête Origin vérifié et JSON obligatoire pour toute écriture.
- Fichiers servis : liste fermée construite au démarrage (pas de chemin libre) ;
  le logo est lu tel quel dans `design/Merlin_Logo.svg`, jamais copié.
"""
from __future__ import annotations

import json
import re
import sys
import traceback
from datetime import date, datetime
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Iterable, Optional
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo

from . import RACINE_DEPOT, calcul
from .donnees import UTILISATEUR_DEFAUT, Donnees, EntreeInvalide
from .recherche import Catalogue

STATIQUE = Path(__file__).resolve().parents[1] / "static"
LOGO = RACINE_DEPOT / "design" / "Merlin_Logo.svg"
CORPS_MAX = 16 * 1024
TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".webmanifest": "application/manifest+json",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".woff2": "font/woff2",
    ".json": "application/json",
}
CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data: blob:; font-src 'self'; "
       "connect-src 'self'; media-src 'self' blob:; worker-src 'self'; manifest-src 'self'; base-uri 'none'; "
       "form-action 'self'; frame-ancestors 'none'; object-src 'none'")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_LIGNE = re.compile(r"^/api/journal/(\d{1,12})$")


class ErreurHttp(Exception):
    def __init__(self, statut: int, message: str):
        super().__init__(message)
        self.statut, self.message = statut, message


def fichiers_statiques() -> dict[str, Path]:
    table = {}
    for p in sorted(STATIQUE.rglob("*")):
        if p.is_file() and p.suffix in TYPES:
            table["/" + p.relative_to(STATIQUE).as_posix()] = p
    table["/"] = STATIQUE / "index.html"
    table["/logo.svg"] = LOGO
    return table


def _jour(valeur: Optional[str], fuseau: ZoneInfo) -> date:
    if valeur in (None, ""):
        return datetime.now(fuseau).date()
    if not isinstance(valeur, str) or not _DATE.match(valeur):
        raise ErreurHttp(400, "date : AAAA-MM-JJ")
    try:
        return date.fromisoformat(valeur)
    except ValueError:
        raise ErreurHttp(400, "date : AAAA-MM-JJ") from None


class Gestionnaire(BaseHTTPRequestHandler):
    server: "ServeurMerlin"  # pyright: ignore[reportIncompatibleVariableOverride]
    server_version = "Merlin"
    sys_version = ""
    protocol_version = "HTTP/1.1"
    timeout = 30  # une connexion muette ne garde pas un fil indéfiniment

    # --- journal du serveur : méthode, chemin sans requête (pas d'aliment ni de donnée de santé), statut
    def log_request(self, code="-", size="-"):
        if not self.server.journal:
            return
        code = code.value if isinstance(code, HTTPStatus) else code
        sys.stderr.write(f"{self.log_date_time_string()} {self.command} {urlsplit(self.path).path} {code}\n")

    def log_message(self, format, *args):  # noqa: A002 - signature imposée
        sys.stderr.write(f"{self.log_date_time_string()} {format % args}\n")

    # --- réponses
    def _entetes_communs(self, api: bool):
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Permissions-Policy", "camera=(self), microphone=(), geolocation=()")
        self.send_header("Cross-Origin-Opener-Policy", "same-origin")
        self.send_header("Cache-Control", "no-store" if api else "no-cache")

    def _envoyer(self, statut: int, corps: bytes, type_: str, *, api: bool, extra: Iterable[tuple] = ()):
        self.send_response(statut)
        self.send_header("Content-Type", type_)
        self.send_header("Content-Length", str(len(corps)))
        self._entetes_communs(api)
        for k, v in extra:
            self.send_header(k, v)
        if self.close_connection:
            self.send_header("Connection", "close")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(corps)

    def _json(self, statut: int, objet, extra: Iterable[tuple] = ()):
        corps = json.dumps(objet, ensure_ascii=False).encode("utf-8")
        self._envoyer(statut, corps, "application/json; charset=utf-8", api=True, extra=extra)

    # --- garde-fous
    def _hote_autorise(self) -> bool:
        hote = (self.headers.get("Host") or "").strip().lower()
        return bool(hote) and hote in self.server.hotes

    def _origine_autorisee(self) -> bool:
        origine = self.headers.get("Origin")
        if origine is None:
            return True
        try:
            netloc = urlsplit(origine).netloc.lower()
        except ValueError:
            return False
        return netloc in self.server.hotes

    def _corps(self) -> dict:
        type_ = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if type_ != "application/json":
            raise ErreurHttp(415, "JSON attendu")
        try:
            n = int(self.headers.get("Content-Length") or "-1")
        except ValueError:
            n = -1
        if n < 0:
            raise ErreurHttp(411, "longueur attendue")
        if n > CORPS_MAX:
            raise ErreurHttp(413, "corps trop gros")
        try:
            obj = json.loads(self.rfile.read(n) or b"null")
        except (ValueError, UnicodeDecodeError):
            raise ErreurHttp(400, "JSON illisible") from None
        if not isinstance(obj, dict):
            raise ErreurHttp(400, "objet JSON attendu")
        return obj

    # --- aiguillage
    def _traiter(self):
        if not self._hote_autorise():
            sys.stderr.write(f"hôte refusé : {(self.headers.get('Host') or '')[:80]!r} "
                             "(ajouter --hote-public si c'est le nom servi par Tailscale)\n")
            self.close_connection = True  # corps éventuel non lu : on ne relit pas la connexion
            self._json(421, {"erreur": "hôte non autorisé"})
            return
        if self.command not in ("GET", "HEAD") and not self._origine_autorisee():
            self.close_connection = True
            self._json(403, {"erreur": "origine non autorisée"})
            return
        url = urlsplit(self.path)
        try:
            if url.path.startswith("/api/"):
                try:
                    qs = parse_qs(url.query, max_num_fields=10)
                except ValueError:
                    raise ErreurHttp(400, "paramètres trop nombreux") from None
                self._api(url.path, qs)
            elif self.command in ("GET", "HEAD"):
                self._statique(url.path)
            else:
                raise ErreurHttp(405, "méthode non permise")
        except ErreurHttp as e:
            self.close_connection = True  # un corps non lu ne doit pas polluer la requête suivante
            self._json(e.statut, {"erreur": e.message})
        except Exception:  # pragma: no cover - filet de sécurité
            traceback.print_exc(file=sys.stderr)
            self.close_connection = True
            self._json(500, {"erreur": "erreur interne"})

    do_GET = do_HEAD = do_POST = do_PUT = do_DELETE = _traiter

    def _statique(self, chemin: str):
        p = self.server.fichiers.get(chemin)
        if p is None or not p.is_file():
            raise ErreurHttp(404, "introuvable")
        extra = [("Service-Worker-Allowed", "/")] if chemin == "/sw.js" else []
        self._envoyer(200, p.read_bytes(), TYPES[p.suffix], api=False, extra=extra)

    def _api(self, chemin: str, qs: dict):
        srv, m, uid = self.server, self.command, UTILISATEUR_DEFAUT
        q = {k: v[0] for k, v in qs.items()}
        if chemin == "/api/profil" and m == "GET":
            return self._json(200, {"profil": srv.donnees.lire_profil(uid)})
        if chemin in ("/api/calcul", "/api/profil") and m in ("POST", "PUT"):
            try:
                r = calcul.valider_reglage(self._corps())
            except calcul.ReglageInvalide as e:
                raise ErreurHttp(400, str(e)) from None
            res = calcul.calculer(r, srv.aujourdhui())
            if chemin == "/api/calcul" and m == "POST":
                return self._json(200, {"calcul": res})
            if chemin == "/api/profil" and m == "PUT":
                return self._json(200, {"profil": srv.donnees.ecrire_profil(uid, r, res)})
        if chemin == "/api/chercher" and m == "GET":
            try:
                limite = int(q.get("limite", "30"))
            except ValueError:
                raise ErreurHttp(400, "limite : entier") from None
            return self._json(200, srv.catalogue.chercher_detail(q.get("q", "")[:120], limite))
        if chemin == "/api/aliment" and m == "GET":
            a = srv.catalogue.aliment(q.get("cle", ""))
            if a is None:
                raise ErreurHttp(404, "aliment inconnu")
            return self._json(200, {"aliment": a})
        if chemin == "/api/code" and m == "GET":
            a = srv.catalogue.par_code(q.get("code", ""))
            if a is None:
                raise ErreurHttp(404, "code inconnu du catalogue")
            return self._json(200, {"aliment": a})
        if chemin == "/api/journal" and m == "POST":
            corps = self._corps()
            jour = _jour(corps.get("jour"), srv.fuseau)
            a = srv.catalogue.aliment(str(corps.get("cle") or ""))
            if a is None:
                raise ErreurHttp(404, "aliment inconnu")
            try:
                ligne = srv.donnees.ajouter(uid, a, corps.get("quantite"), str(corps.get("repas") or ""), jour)
            except EntreeInvalide as e:
                raise ErreurHttp(400, str(e)) from None
            return self._json(201, {"ligne": ligne, "jour": srv.donnees.jour(uid, jour)})
        mt = _LIGNE.match(chemin)
        if mt and m == "DELETE":
            lid = int(mt.group(1))
            j = srv.donnees.jour_de_ligne(uid, lid)
            if j is None or not srv.donnees.retirer(uid, lid):
                raise ErreurHttp(404, "ligne inconnue")
            return self._json(200, {"jour": srv.donnees.jour(uid, date.fromisoformat(j))})
        if chemin == "/api/jour" and m == "GET":
            return self._json(200, srv.donnees.jour(uid, _jour(q.get("date"), srv.fuseau)))
        if chemin == "/api/semaine" and m == "GET":
            return self._json(200, {"jours": srv.donnees.semaine(uid, _jour(q.get("fin"), srv.fuseau))})
        if chemin == "/api/recents" and m == "GET":
            return self._json(200, {"recents": srv.donnees.recents(uid)})
        if chemin == "/api/export" and m == "GET":
            nom = f"merlin_export_{srv.aujourdhui().isoformat()}.json"
            return self._json(200, srv.donnees.exporter(uid),
                              extra=[("Content-Disposition", f'attachment; filename="{nom}"')])
        raise ErreurHttp(404 if m in ("GET", "HEAD") else 405, "route inconnue")


class ServeurMerlin(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, adresse, catalogue: Catalogue, donnees: Donnees, *, hotes=(), fuseau="Europe/Paris",
                 journal: bool = True):
        super().__init__(adresse, Gestionnaire)
        self.journal = journal
        self.catalogue, self.donnees = catalogue, donnees
        self.fuseau = ZoneInfo(fuseau)
        self.fichiers = fichiers_statiques()
        port = self.server_address[1]
        base = {"127.0.0.1", "localhost", "[::1]"}
        self.hotes = {h for b in base for h in (b, f"{b}:{port}")}
        for h in hotes:
            h = h.strip().lower()
            if h:
                self.hotes.update({h, f"{h}:443", f"{h}:{port}"})

    def aujourdhui(self) -> date:
        return datetime.now(self.fuseau).date()


def creer_serveur(hote: str, port: int, catalogue: Catalogue, donnees: Donnees, *, hotes=(),
                  fuseau: str = "Europe/Paris", journal: bool = True) -> ServeurMerlin:
    return ServeurMerlin((hote, port), catalogue, donnees, hotes=hotes, fuseau=fuseau, journal=journal)
