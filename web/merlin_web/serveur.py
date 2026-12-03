"""Serveur HTTP de la web app (bibliothèque standard ; PyJWT seulement pour le compte Google).

- Écoute sur la boucle locale ; l'accès depuis l'iPhone passe par Tailscale
  (`tailscale serve` renvoie https://<nœud>.ts.net vers http://127.0.0.1:8740).
- Deux modes : sans compte (un seul utilisateur, `user_id` 1, protégé par le réseau privé),
  ou compte Google si un identifiant client est configuré : bouton officiel de Google Identity
  Services en mode redirect, ID token posté par Google sur /connexion/google, session par cookie
  `__Host-merlin` (HttpOnly, Secure, SameSite=Lax), toute l'API exige la session.
- Garde-fous contre les requêtes venues d'un autre site : hôtes autorisés (contre le rebinding
  DNS), en-tête Origin vérifié et JSON obligatoire pour toute écriture ; /connexion/google accepte
  l'origine de Google mais exige le double cookie `g_csrf_token` (doc de Google) et un nonce émis ici.
- Fichiers servis : liste fermée construite au démarrage (pas de chemin libre) ;
  le logo est lu tel quel dans `design/Merlin_Logo.svg`, jamais copié.
"""
from __future__ import annotations

import hmac
import json
import re
import sys
import threading
import traceback
from datetime import date, datetime, timedelta, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Iterable, Optional
from urllib.parse import parse_qs, urlencode, urlsplit
from zoneinfo import ZoneInfo

from . import RACINE_DEPOT, calcul, export, moments, poids, reconnaissance, sante, service
from .comptes import ConnexionRefusee, Nonces
from .donnees import (DUREE_SESSION, LOT_MAX, UTILISATEUR_DEFAUT, CleDejaPrise, Donnees, EntreeInvalide,
                      RattrapageImpossible, RecalageImpossible)
from .portions import Portions
from .rapprochement import Rapprocheur
from .recherche import Catalogue

STATIQUE = Path(__file__).resolve().parents[1] / "static"
LOGO = RACINE_DEPOT / "design" / "Merlin_Logo.svg"
CORPS_MAX = 16 * 1024
COOKIE_SESSION = "__Host-merlin"
ORIGINE_GOOGLE = "https://accounts.google.com"
GIS = "https://accounts.google.com/gsi/"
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
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
DATE_MIN, DATE_MAX = date(2000, 1, 1), date(2100, 12, 31)
_ID_CLIENT = re.compile(r"^[A-Za-z0-9-]{8,64}$")
_LIGNE = re.compile(r"^/api/journal/(\d{1,12})$")
_DUPLIQUER = re.compile(r"^/api/journal/(\d{1,12})/dupliquer$")  # menu d'un aliment (lot web v6)
PHOTO_INACTIVE = "Scan photo pas encore activé"
PHOTO_PANNE = "Merlin n'a pas pu analyser la photo. Réessaie, ou cherche l'aliment."
COPIE_JOURS_DEVANT = 13  # meal prep (lot web v4) : jusqu'au dimanche de la semaine prochaine, vu d'un lundi
JOURS_DEVANT = COPIE_JOURS_DEVANT  # planifier (lot web v5) : le même horizon pour un ajout que pour une copie


def construire_csp(google: bool, *, styles_en_ligne: bool = False) -> str:
    """CSP stricte ; avec Google, les seules sources que demande Google Identity Services (doc « Setup »,
    section Content Security Policy) : script gsi/client, feuille gsi/style, cadres et appels sous gsi/.

    `styles_en_ligne` : la page servie hors session en mode Google. Le vrai script gsi/client injecte une
    balise <style> et des attributs style (relecture v2, N3 : 3 à 4 violations style-src-elem et
    style-src-attr, bouton de repli avec un G de 334 px) ; 'unsafe-inline' dans style-src les laisse passer,
    sur cette page seulement : elle n'affiche aucune donnée de l'utilisateur ni de tiers, et l'appli
    recharge entièrement la page quand la session commence ou se termine. Les scripts restent stricts."""
    def plus(source: str) -> str:
        return f" {source}" if google else ""

    cadres = GIS if google else "'none'"
    en_ligne = " 'unsafe-inline'" if google and styles_en_ligne else ""
    return (f"default-src 'self'; script-src 'self'{plus(GIS + 'client')}; "
            f"style-src 'self'{en_ligne}{plus(GIS + 'style')}; "
            f"img-src 'self' data: blob:; font-src 'self'; connect-src 'self'{plus(GIS)}; frame-src {cadres}; "
            "media-src 'self' blob:; worker-src 'self'; manifest-src 'self'; base-uri 'none'; "
            f"form-action 'self'{plus(ORIGINE_GOOGLE)}; frame-ancestors 'none'; object-src 'none'")


# journal du serveur : caractères de contrôle échappés (séquences du terminal), comme le fait
# BaseHTTPRequestHandler.log_message de la bibliothèque standard (relecture v2, m9)
_CONTROLE = str.maketrans({c: f"\\x{c:02x}" for c in (*range(0x20), *range(0x7f, 0xa0))})
_CONTROLE[ord("\\")] = "\\\\"


def sans_controle(texte: str) -> str:
    return texte.translate(_CONTROLE)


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
        d = date.fromisoformat(valeur)
    except ValueError:
        raise ErreurHttp(400, "date : AAAA-MM-JJ") from None
    if not DATE_MIN <= d <= DATE_MAX:  # 0001-01-03 - 6 jours : hors calendrier (relecture M3)
        raise ErreurHttp(400, f"date : entre {DATE_MIN.isoformat()} et {DATE_MAX.isoformat()}")
    return d


def _jour_optionnel(valeur: Optional[str], fuseau: ZoneInfo) -> Optional[date]:
    return None if valeur in (None, "") else _jour(valeur, fuseau)


def cookie_session(jeton: str, duree: timedelta = DUREE_SESSION) -> str:
    return (f"{COOKIE_SESSION}={jeton}; Path=/; Max-Age={int(duree.total_seconds())}; HttpOnly; Secure; "
            "SameSite=Lax")


COOKIE_EFFACE = f"{COOKIE_SESSION}=; Path=/; Max-Age=0; HttpOnly; Secure; SameSite=Lax"


class Gestionnaire(BaseHTTPRequestHandler):
    server: "ServeurMerlin"  # pyright: ignore[reportIncompatibleVariableOverride]
    server_version = "Merlin"
    sys_version = ""
    protocol_version = "HTTP/1.1"
    # ligne de requête illisible (« HTTP/9.9 ») : la réponse d'erreur garde sa ligne d'état (relecture M4) ;
    # par défaut la bibliothèque la traite en HTTP/0.9 et n'envoie que le corps
    default_request_version = "HTTP/1.1"
    timeout = 30  # une connexion muette ne garde pas un fil indéfiniment

    # --- journal du serveur : méthode, chemin sans requête (pas d'aliment ni de donnée de santé), statut
    def log_request(self, code="-", size="-"):
        if not self.server.journal:
            return
        code = code.value if isinstance(code, HTTPStatus) else code
        # ligne de requête mal formée : send_error arrive ici avant que command et path existent (relecture M4)
        commande = getattr(self, "command", None) or "-"
        try:
            chemin = urlsplit(getattr(self, "path", "") or "").path or "-"
        except ValueError:
            chemin = getattr(self, "path", "") or "-"
        sys.stderr.write(f"{self.log_date_time_string()} {sans_controle(commande[:20])} "
                         f"{sans_controle(chemin[:200])} {code}\n")

    def log_message(self, format, *args):  # noqa: A002 - signature imposée
        sys.stderr.write(f"{self.log_date_time_string()} {sans_controle(format % args)}\n")

    def _note(self, texte: str) -> None:
        if self.server.journal:
            sys.stderr.write(f"{self.log_date_time_string()} {sans_controle(texte)}\n")

    # --- réponses
    def _csp(self, api: bool) -> str:
        """La page (document HTML) servie hors session en mode Google laisse passer les styles en ligne
        de Google Identity Services (N3) ; tout le reste garde la CSP stricte."""
        srv = self.server
        if api or srv.google is None or getattr(self, "_type_servi", "") != "text/html":
            return srv.csp
        return srv.csp if self._uid() is not None else srv.csp_hors_session

    def _entetes_communs(self, api: bool):
        self.send_header("Content-Security-Policy", self._csp(api))
        self.send_header("X-Content-Type-Options", "nosniff")
        # doc Google (Setup) : strict-origin-when-cross-origin pour charger gsi/client
        self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
        self.send_header("Permissions-Policy", "camera=(self), microphone=(), geolocation=()")
        self.send_header("Cross-Origin-Opener-Policy", "same-origin")
        self.send_header("Cache-Control", "no-store" if api else "no-cache")

    def _envoyer(self, statut: int, corps: bytes, type_: str, *, api: bool, extra: Iterable[tuple] = ()):
        self._type_servi = type_.split(";")[0].strip()
        self.send_response(statut)
        self.send_header("Content-Type", type_)
        self.send_header("Content-Length", str(len(corps)))
        self._entetes_communs(api)
        for k, v in extra:
            self.send_header(k, v)
        if self._corps_annonce() and not getattr(self, "_corps_lu", False):
            # corps annoncé mais pas lu (GET avec corps…) : on ne relit pas la connexion (relecture M2)
            self.close_connection = True
        if self.close_connection:
            self.send_header("Connection", "close")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(corps)

    def _json(self, statut: int, objet, extra: Iterable[tuple] = ()):
        corps = json.dumps(objet, ensure_ascii=False).encode("utf-8")
        self._envoyer(statut, corps, "application/json; charset=utf-8", api=True, extra=extra)

    def _rediriger(self, ou: str, extra: Iterable[tuple] = ()):
        self._envoyer(303, b"", "text/plain; charset=utf-8", api=True, extra=[("Location", ou), *extra])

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

    def _longueur(self, maxi: int = CORPS_MAX) -> int:
        try:
            n = int(self.headers.get("Content-Length") or "-1")
        except ValueError:
            n = -1
        if n < 0:
            raise ErreurHttp(411, "longueur attendue")
        if n > maxi:
            raise ErreurHttp(413, "corps trop gros")
        return n

    def send_error(self, code, message=None, explain=None):
        """Erreurs levées par la bibliothèque avant l'aiguillage (requête mal formée, en-têtes trop longs,
        méthode inconnue) : réponse JSON avec les en-têtes de sécurité, connexion fermée."""
        self.close_connection = True
        try:
            phrase = HTTPStatus(code).phrase
        except ValueError:
            phrase = "erreur"
        corps = json.dumps({"erreur": message or phrase}, ensure_ascii=False).encode("utf-8")
        self._envoyer(code, corps, "application/json; charset=utf-8", api=True)

    def _corps_annonce(self) -> bool:
        entetes = getattr(self, "headers", None)
        if entetes is None:
            return False
        cl = (entetes.get("Content-Length") or "").strip()
        return bool(entetes.get("Transfer-Encoding")) or (cl not in ("", "0"))

    def _type(self) -> str:
        return (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()

    def _corps(self, maxi: int = CORPS_MAX) -> dict:
        if self._type() != "application/json":
            raise ErreurHttp(415, "JSON attendu")
        n = self._longueur(maxi)
        brut = self.rfile.read(n)
        self._corps_lu = True
        try:
            obj = json.loads(brut or b"null")
        except (ValueError, UnicodeDecodeError):
            raise ErreurHttp(400, "JSON illisible") from None
        if not isinstance(obj, dict):
            raise ErreurHttp(400, "objet JSON attendu")
        return obj

    def _formulaire(self) -> dict:
        if self._type() != "application/x-www-form-urlencoded":
            raise ErreurHttp(415, "formulaire attendu")
        n = self._longueur()
        brut = self.rfile.read(n)
        self._corps_lu = True
        try:
            champs = parse_qs(brut.decode("ascii"), max_num_fields=10)
        except (ValueError, UnicodeDecodeError):
            raise ErreurHttp(400, "formulaire illisible") from None
        return {k: v[0] for k, v in champs.items()}

    def _cookies(self) -> dict:
        out: dict[str, str] = {}
        for morceau in (self.headers.get("Cookie") or "").split(";"):
            nom, egal, valeur = morceau.strip().partition("=")
            if egal and nom and nom not in out:
                out[nom] = valeur.strip()
        return out

    def _uid(self) -> Optional[int]:
        if self.server.google is None:
            return UTILISATEUR_DEFAUT
        return self.server.donnees.utilisateur_de_session(self._cookies().get(COOKIE_SESSION))

    # --- aiguillage
    def _traiter(self):
        self._corps_lu = False
        if not self._hote_autorise():
            sys.stderr.write(f"hôte refusé : {(self.headers.get('Host') or '')[:80]!r} "
                             "(ajouter --hote-public si c'est le nom servi par Tailscale)\n")
            self.close_connection = True  # corps éventuel non lu : on ne relit pas la connexion
            self._json(421, {"erreur": "hôte non autorisé"})
            return
        url = urlsplit(self.path)
        connexion = url.path == "/connexion/google" and self.command == "POST"
        if self.command not in ("GET", "HEAD") and not connexion and not self._origine_autorisee():
            self.close_connection = True
            self._json(403, {"erreur": "origine non autorisée"})
            return
        try:
            if connexion:
                self._connexion_google()
            elif url.path.startswith("/api/"):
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

    do_GET = do_HEAD = do_POST = do_PUT = do_PATCH = do_DELETE = _traiter  # PATCH : lot web v5 (quantité)

    def _statique(self, chemin: str):
        p = self.server.fichiers.get(chemin)
        if p is None or not p.is_file():
            raise ErreurHttp(404, "introuvable")
        extra = [("Service-Worker-Allowed", "/")] if chemin == "/sw.js" else []
        self._envoyer(200, p.read_bytes(), TYPES[p.suffix], api=False, extra=extra)

    # --- compte Google : Google poste l'ID token ici (mode redirect de Google Identity Services)
    def _connexion_google(self):
        srv = self.server
        if srv.google is None:
            raise ErreurHttp(404, "route inconnue")
        origine = self.headers.get("Origin")
        if origine not in (None, "null", ORIGINE_GOOGLE) and not self._origine_autorisee():
            self.close_connection = True
            self._json(403, {"erreur": "origine non autorisée"})
            return
        champs = self._formulaire()
        # double cookie de Google : la valeur du cookie posé sur notre domaine = celle du corps
        cookie, champ = self._cookies().get("g_csrf_token", ""), champs.get("g_csrf_token", "")
        if not cookie or not champ or not hmac.compare_digest(cookie.encode(), champ.encode()):
            return self._refus("csrf")
        try:
            c = srv.google.verifier(champs.get("credential"))
        except ConnexionRefusee as e:
            self._note(f"connexion Google refusée : {e}")
            return self._refus(e.code)
        # nonce obligatoire : les jetons demandés par la page en portent toujours un ; sans lui, un jeton
        # volé se rejouerait (relecture v2, m1)
        if not srv.nonces.consommer(c["nonce"]):
            return self._refus("nonce")
        uid = srv.donnees.utilisateur_google(c["sub"], c["email"], c["nom"], proprietaire=srv.google.proprietaire)
        jeton = srv.donnees.creer_session(uid)
        self._rediriger("/", [("Set-Cookie", cookie_session(jeton))])

    def _refus(self, code: str):
        self._note(f"connexion Google : refus « {code} »")
        self._rediriger("/?" + urlencode({"connexion": "refusee", "raison": code}))

    # --- API
    def _session(self) -> dict:
        srv = self.server
        if srv.google is None:
            return {"mode": "sans_compte", "connecte": True}
        uid = self._uid()
        base = {"mode": "google", "google_client_id": srv.google.client_id}
        if uid is None:
            return {**base, "connecte": False, "nonce": srv.nonces.emettre()}
        u = srv.donnees.utilisateur(uid) or {}
        return {**base, "connecte": True, "utilisateur": {"email": u.get("email"), "nom": u.get("nom")}}

    def _api(self, chemin: str, qs: dict):
        srv, m = self.server, self.command
        q = {k: v[0] for k, v in qs.items()}
        if chemin == "/api/session" and m == "GET":
            return self._json(200, self._session())
        if chemin == "/api/deconnexion" and m == "POST":
            self._corps()
            srv.donnees.fermer_session(self._cookies().get(COOKIE_SESSION))
            return self._json(200, {"connecte": False}, extra=[("Set-Cookie", COOKIE_EFFACE)])
        if chemin == "/api/sante" and m == "POST":
            return self._recoit_sante()  # jeton du pont Santé seulement, jamais la session (lot web v4)
        uid = self._uid()
        if uid is None:
            raise ErreurHttp(401, "connexion requise")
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
                return self._json(200, {"profil": srv.donnees.ecrire_profil(uid, r, res, jour=srv.aujourdhui())})
        if chemin == "/api/macros" and m == "PUT":
            # lot web v5 (Q2) : cibles de lipides et de glucides réglées dans Moi → Objectif (g ou %)
            try:
                prefs = calcul.valider_macros(self._corps())
            except calcul.ReglageInvalide as e:
                raise ErreurHttp(400, str(e)) from None
            profil = srv.donnees.ecrire_macros(uid, prefs)
            if profil is None:
                raise ErreurHttp(409, "réglage à faire d'abord")
            return self._json(200, {"profil": profil})
        if chemin == "/api/brouillon" and m == "GET":
            return self._json(200, {"brouillon": srv.donnees.lire_brouillon(uid)})
        if chemin == "/api/brouillon" and m == "PUT":
            try:
                reglage, etape = calcul.valider_brouillon(self._corps())
            except calcul.ReglageInvalide as e:
                raise ErreurHttp(400, str(e)) from None
            return self._json(200, {"brouillon": srv.donnees.ecrire_brouillon(uid, reglage, etape)})
        if chemin == "/api/pesees" and m == "GET":
            du, au = _jour_optionnel(q.get("du"), srv.fuseau), _jour_optionnel(q.get("au"), srv.fuseau)
            return self._json(200, {"pesees": srv.donnees.pesees(uid, du, au)})
        if chemin == "/api/pesees" and m == "POST":
            return self._pesee(uid)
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
            return self._json(200, self._fiche(uid, a))
        if chemin == "/api/code" and m == "GET":
            a = srv.catalogue.par_code(q.get("code", ""))
            if a is None:
                raise ErreurHttp(404, "code inconnu du catalogue")
            return self._json(200, self._fiche(uid, a))
        if chemin == "/api/journal" and m == "POST":
            corps = self._corps()
            jour = _jour(corps.get("jour"), srv.fuseau)
            auj = srv.aujourdhui()
            if jour > auj + timedelta(days=JOURS_DEVANT):  # planifier (lot web v5) : un repas prévu
                raise ErreurHttp(400, f"date : {JOURS_DEVANT} jours devant au plus (fin de la semaine prochaine)")
            id_client = corps.get("id_client")
            if id_client is not None and not (isinstance(id_client, str) and _ID_CLIENT.match(id_client)):
                raise ErreurHttp(400, "id_client : 8 à 64 lettres, chiffres ou tirets")
            a = srv.catalogue.aliment(str(corps.get("cle") or ""))
            if a is None:
                raise ErreurHttp(404, "aliment inconnu")
            avant = srv.donnees.jour(uid, jour, auj)  # pour les moments : un seuil se fête au passage seulement
            try:
                ligne, nouvelle = srv.donnees.ajouter(uid, a, corps.get("quantite"), str(corps.get("repas") or ""),
                                                      jour, id_client=id_client, avec_statut=True, aujourdhui=auj)
            except EntreeInvalide as e:
                raise ErreurHttp(400, str(e)) from None
            except CleDejaPrise as e:
                raise ErreurHttp(409, str(e)) from None
            # réessai d'un ajout déjà reçu (réponse perdue) : la même ligne, pas de doublon (relecture M8),
            # mise à jour si la quantité, le repas ou le jour ont changé entre-temps (relecture v2, m3) ;
            # pas de moment pour un réessai (il a déjà été rendu au premier envoi)
            j = date.fromisoformat(ligne["jour"])
            apres = srv.donnees.jour(uid, j, auj)
            faits, habitude = [], None
            if nouvelle:
                serie = srv.donnees.serie(uid, j) if j == auj else 0
                # un jour à venir n'a rien à fêter : le repas est prévu, pas mangé (lot web v5)
                faits = [] if j > auj else moments.apres_ajout(avant, apres, serie_jours=serie)
                # premier aliment d'un repas qui ressemble à un habituel : « Comme d'habitude ? » (lot web v4, A3)
                habitude = srv.donnees.comme_habitude(uid, j, ligne["repas"], srv.aujourdhui())
            return self._json(201 if nouvelle else 200, {"ligne": ligne, "jour": apres, "moments": faits,
                                                         "habitude": habitude})
        if chemin == "/api/repas/suggestions" and m == "GET":
            j = _jour(q.get("jour"), srv.fuseau)
            try:
                s = srv.donnees.suggestions_repas(uid, j, q.get("repas", ""), srv.aujourdhui())
            except EntreeInvalide as e:
                raise ErreurHttp(400, str(e)) from None
            # le repas visé est-il encore vide ? (l'appli ne montre les raccourcis que sur un repas vide)
            s["vide"] = not any(x["repas"] == q.get("repas") for x in srv.donnees.journal_periode(uid, j, j))
            return self._json(200, s)
        if chemin == "/api/repas/copier" and m == "POST":
            return self._copie(uid)
        if chemin == "/api/journal/confirmer" and m == "POST":
            # « Tu as bien mangé ça ? » — oui (lot web v5) : les repas prévus du jour venu deviennent notés
            corps, auj = self._corps(), srv.aujourdhui()
            j = _jour(corps.get("jour"), srv.fuseau) if corps.get("jour") not in (None, "") else auj
            annuler = corps.get("annuler", False)
            if not isinstance(annuler, bool):
                raise ErreurHttp(400, "annuler : true ou false")
            try:
                n = srv.donnees.confirmer(uid, corps.get("ids"), auj, annuler=annuler)
            except EntreeInvalide as e:
                raise ErreurHttp(400, str(e)) from None
            # « Annuler » juste après « Oui » (annulation possible) : les lignes redeviennent prévues
            return self._json(200, {"annulees" if annuler else "confirmees": n, "jour": srv.donnees.jour(uid, j, auj)})
        if chemin == "/api/journal" and m == "GET":
            # lot web v5 : toutes les données d'une période, jour par jour (calendrier, export, MCP au lot 4)
            if q.get("du") in (None, "") or q.get("au") in (None, ""):
                raise ErreurHttp(400, "du et au : AAAA-MM-JJ, tous les deux")
            du, au = _jour(q.get("du"), srv.fuseau), _jour(q.get("au"), srv.fuseau)
            return self._json(200, self._periode(uid, du, au))
        if chemin == "/api/journal/retirer" and m == "POST":
            try:
                n = srv.donnees.retirer_lignes(uid, self._corps().get("ids"))
            except EntreeInvalide as e:
                raise ErreurHttp(400, str(e)) from None
            return self._json(200, {"retirees": n})
        if chemin == "/api/journal/restaurer" and m == "POST":
            # « Supprimé · Annuler » (lot web v6) : la ligne revient telle quelle (même identifiant, mêmes valeurs)
            try:
                lignes = srv.donnees.restaurer(uid, self._corps().get("ids"))
            except EntreeInvalide as e:
                raise ErreurHttp(400, str(e)) from None
            auj = srv.aujourdhui()
            jour = srv.donnees.jour(uid, date.fromisoformat(lignes[0]["jour"]), auj) if lignes else None
            return self._json(200, {"lignes": lignes, "jour": jour})
        if chemin == "/api/journal/lot" and m == "POST":
            return self._lot(uid)
        if chemin == "/api/photo" and m == "GET":
            f = srv.reconnaissance
            return self._json(200, {"active": bool(f is not None and f.actif())})
        if chemin == "/api/photo" and m == "POST":
            return self._photo()
        if chemin == "/api/rattrapage" and m == "GET":
            return self._json(200, self._etat_rattrapage(uid, srv.aujourdhui()))
        if chemin == "/api/rattrapage" and m == "POST":
            corps, auj = self._corps(), srv.aujourdhui()
            if corps.get("jour_exces") in (None, "") or corps.get("decision") in (None, ""):
                raise ErreurHttp(400, "jour_exces et decision attendus")
            j = _jour(corps.get("jour_exces"), srv.fuseau)
            try:
                plan = srv.donnees.decider_rattrapage(uid, j, str(corps.get("decision")), auj)
            except EntreeInvalide as e:
                raise ErreurHttp(400, str(e)) from None
            except RattrapageImpossible as e:
                raise ErreurHttp(409, str(e)) from None
            return self._json(200, {"rattrapage": plan, "jour": srv.donnees.jour(uid, auj, auj)})
        if chemin == "/api/rattrapage/annuler" and m == "POST":
            corps, auj = self._corps(), srv.aujourdhui()
            if corps.get("jour_exces") in (None, ""):
                raise ErreurHttp(400, "jour_exces attendu")
            defaire = corps.get("defaire", False)
            if not isinstance(defaire, bool):
                raise ErreurHttp(400, "defaire : true ou false")
            if not srv.donnees.annuler_rattrapage(uid, _jour(corps.get("jour_exces"), srv.fuseau), auj, defaire=defaire):
                raise ErreurHttp(404, "pas de rattrapage à annuler pour ce jour")
            return self._json(200, {"jour": srv.donnees.jour(uid, auj, auj), **self._etat_rattrapage(uid, auj)})
        if chemin == "/api/recalage" and m == "GET":
            # lot web v7 (règle de Fable, t_a6f5023b) : proposition du lundi, bilan de la semaine, retour en arrière
            auj = srv.aujourdhui()
            lundi = None
            if q.get("lundi"):
                lundi = _jour(q.get("lundi"), srv.fuseau)
                if lundi.weekday() != 0:
                    raise ErreurHttp(400, "lundi : la date doit être un lundi")
            return self._json(200, srv.donnees.etat_recalage(uid, auj, lundi))
        if chemin == "/api/recalage" and m == "POST":
            corps, auj = self._corps(), srv.aujourdhui()
            if corps.get("lundi") in (None, "") or corps.get("decision") in (None, ""):
                raise ErreurHttp(400, "lundi et decision attendus")
            lundi = _jour(corps.get("lundi"), srv.fuseau)
            if lundi.weekday() != 0:
                raise ErreurHttp(400, "lundi : la date doit être un lundi")
            try:
                r = srv.donnees.decider_recalage(uid, lundi, str(corps.get("decision")), auj)
            except EntreeInvalide as e:
                raise ErreurHttp(400, str(e)) from None
            except RecalageImpossible as e:
                raise ErreurHttp(409, str(e)) from None
            return self._json(200, {**r, "jour": srv.donnees.jour(uid, auj, auj)})
        if chemin == "/api/recalage/annuler" and m == "POST":
            # « Annuler » juste après la décision (defaire) ; sinon « Revenir à … », pendant 4 semaines
            corps, auj = self._corps(), srv.aujourdhui()
            if corps.get("lundi") in (None, ""):
                raise ErreurHttp(400, "lundi attendu")
            defaire = corps.get("defaire", False)
            if not isinstance(defaire, bool):
                raise ErreurHttp(400, "defaire : true ou false")
            r = srv.donnees.annuler_recalage(uid, _jour(corps.get("lundi"), srv.fuseau), auj, defaire=defaire)
            if r is None:
                raise ErreurHttp(404, "pas de recalage à annuler pour cette semaine")
            return self._json(200, {"annule": {k: r[k] for k in ("lundi", "de", "vers", "decision")},
                                    "texte": r["texte"], "profil": r["profil"], "jour": srv.donnees.jour(uid, auj, auj),
                                    **srv.donnees.etat_recalage(uid, auj)})
        if chemin == "/api/bonus" and m == "PUT":
            # lot web v7 : interrupteur « Bonus d'activité » (Fable : allumé par défaut), à partir d'aujourd'hui
            actif = self._corps().get("actif")
            if not isinstance(actif, bool):
                raise ErreurHttp(400, "actif : true ou false")
            auj = srv.aujourdhui()
            profil = srv.donnees.ecrire_bonus(uid, actif, auj)
            if profil is None:
                raise ErreurHttp(409, "pas encore de réglage")
            return self._json(200, {"profil": profil, "jour": srv.donnees.jour(uid, auj, auj)})
        md = _DUPLIQUER.match(chemin)
        if md and m == "POST":
            id_client = self._corps().get("id_client")
            if id_client is not None and not (isinstance(id_client, str) and _ID_CLIENT.match(id_client)):
                raise ErreurHttp(400, "id_client : 8 à 64 lettres, chiffres ou tirets")
            r = srv.donnees.dupliquer(uid, int(md.group(1)), id_client=id_client)
            if r is None:
                raise ErreurHttp(404, "ligne inconnue")
            copie, nouvelle = r
            return self._json(201 if nouvelle else 200, {
                "ligne": copie, "jour": srv.donnees.jour(uid, date.fromisoformat(copie["jour"]), srv.aujourdhui())})
        if chemin == "/api/poids" and m == "GET":
            jours = q.get("jours", "30")
            if jours not in tuple(str(p) for p in poids.PERIODES):
                raise ErreurHttp(400, "jours : " + " ou ".join(str(p) for p in poids.PERIODES))
            profil = srv.donnees.lire_profil(uid)
            reglage = profil["reglage"] if profil else {}
            return self._json(200, poids.resume(srv.donnees.pesees(uid, None, None), srv.aujourdhui(),
                                                objectif=reglage.get("objectif"),
                                                poids_vise_kg=reglage.get("poids_vise_kg"), jours=int(jours)))
        if chemin == "/api/sante" and m == "GET":
            return self._json(200, srv.donnees.etat_sante(uid))
        if chemin == "/api/sante/jeton" and m == "POST":
            self._corps()
            jeton = srv.donnees.creer_jeton_sante(uid)  # montré cette fois-ci seulement
            return self._json(201, {"jeton": jeton, "etat": srv.donnees.etat_sante(uid)})
        if chemin == "/api/sante/jeton" and m == "DELETE":
            srv.donnees.revoquer_jeton_sante(uid)
            return self._json(200, {"etat": srv.donnees.etat_sante(uid)})
        mt = _LIGNE.match(chemin)
        if mt and m == "PATCH":
            # lot web v5 : « Modifier » un repas prévu (quantité) ; corriger, c'est répondre. Lot web v6 : la fiche
            # d'un aliment change aussi son repas et son jour (jusqu'à la fin de la semaine prochaine)
            auj, corps = srv.aujourdhui(), self._corps()
            jour = None
            if corps.get("jour") not in (None, ""):
                jour = _jour(corps.get("jour"), srv.fuseau)
                if jour > auj + timedelta(days=JOURS_DEVANT):
                    raise ErreurHttp(400, f"date : {JOURS_DEVANT} jours devant au plus (fin de la semaine prochaine)")
            repas = corps.get("repas")
            if repas is not None and not isinstance(repas, str):
                raise ErreurHttp(400, "repas : texte attendu")
            try:
                # « prevu » : « Annuler » d'une modification rend aussi l'état prévu (relecture t_ca680d84, m4)
                r = srv.donnees.modifier(uid, int(mt.group(1)), auj, quantite=corps.get("quantite"), repas=repas, jour=jour,
                                         prevu=corps.get("prevu"))
            except EntreeInvalide as e:
                raise ErreurHttp(400, str(e)) from None
            if r is None:
                raise ErreurHttp(404, "ligne inconnue")
            ligne, avant = r
            return self._json(200, {"ligne": ligne, "avant": avant,
                                    "jour": srv.donnees.jour(uid, date.fromisoformat(ligne["jour"]), auj)})
        if mt and m == "DELETE":
            # lot web v6 : la ligne passe par la corbeille (« Supprimé · Annuler ») ; elle est rendue pour le bandeau
            ligne = srv.donnees.retirer(uid, int(mt.group(1)))
            if ligne is None:
                raise ErreurHttp(404, "ligne inconnue")
            return self._json(200, {"ligne": ligne,
                                    "jour": srv.donnees.jour(uid, date.fromisoformat(ligne["jour"]), srv.aujourdhui())})
        if chemin == "/api/jour" and m == "GET":
            return self._json(200, srv.donnees.jour(uid, _jour(q.get("date"), srv.fuseau), srv.aujourdhui()))
        if chemin == "/api/semaine" and m == "GET":
            if "lundi" in q:
                # lot web v5 : la semaine du lundi au dimanche (bandeau, vue Semaine), passé et futur
                lundi = _jour(q.get("lundi"), srv.fuseau)
                if lundi.weekday() != 0:
                    raise ErreurHttp(400, "lundi : la date doit être un lundi")
                return self._json(200, self._periode(uid, lundi, lundi + timedelta(days=6)))
            return self._json(200, {"jours": srv.donnees.semaine(uid, _jour(q.get("fin"), srv.fuseau),
                                                                 aujourdhui=srv.aujourdhui())})
        if chemin == "/api/bilan" and m == "GET":
            lundi = _jour(q.get("lundi"), srv.fuseau)
            if lundi.weekday() != 0:
                raise ErreurHttp(400, "lundi : la date doit être un lundi")
            return self._json(200, {"bilan": srv.donnees.bilan(uid, lundi, srv.aujourdhui())})
        if chemin == "/api/recents" and m == "GET":
            return self._json(200, {"recents": srv.donnees.recents(uid, jusqu_a=srv.aujourdhui())})
        if chemin == "/api/export" and m == "GET":
            return self._export(uid, q)
        raise ErreurHttp(404 if m in ("GET", "HEAD") else 405, "route inconnue")

    def _periode(self, uid: int, du: date, au: date) -> dict:
        try:
            return service.journal(self.server.donnees, uid, du, au, aujourdhui=self.server.aujourdhui())
        except ValueError as e:
            raise ErreurHttp(400, str(e)) from None

    def _fiche(self, uid: int, a: dict) -> dict:
        """Aliment, ses portions usuelles données par la source (pot, tranche, c. à soupe, dans son unité) et
        la dernière quantité que l'utilisateur en a notée (test d'interface du 26/11, point 9)."""
        portions = [p for p in self.server.portions.lire(a["cle"]) if p["unite"] == a.get("unite")]
        return {"aliment": dict(a, portions=portions),
                "derniere_quantite": self.server.donnees.derniere_quantite(uid, a["cle"])}

    def _pesee(self, uid: int):
        """Pesée historisée (date, heure) ; si c'est la plus récente, le profil prend ce poids et la
        cible se recalcule. Un poids qui rend l'objectif impossible est noté quand même, avec une alerte.
        Le jour est celui du téléphone, jusqu'à demain comme pour le journal (relecture v2, m6) ; le même
        poids le même jour rend la pesée déjà notée (200) ; le brouillon d'un réglage en cours reste (m7)."""
        srv, corps = self.server, self._corps()
        try:
            poids = calcul.valider_poids(corps.get("poids_kg"))
        except calcul.ReglageInvalide as e:
            raise ErreurHttp(400, str(e)) from None
        jour = _jour(corps.get("jour"), srv.fuseau)
        if jour > srv.aujourdhui() + timedelta(days=1):  # téléphone en avance d'un fuseau : permis
            raise ErreurHttp(400, "date : pas dans le futur")
        avant = [p["poids_kg"] for p in srv.donnees.pesees(uid, None, None)]
        pesee, nouvelle = srv.donnees.ajouter_pesee(uid, poids, jour, avec_statut=True)
        profil, alerte, faits = srv.donnees.lire_profil(uid), None, []
        derniere = srv.donnees.derniere_pesee(uid)
        if profil and derniere and derniere["id"] == pesee["id"]:
            try:
                r = calcul.valider_reglage({**profil["reglage"], "poids_kg": poids})
                profil = srv.donnees.ecrire_profil(uid, r, calcul.calculer(r, srv.aujourdhui()), jour=jour,
                                                   garder_brouillon=True)
                # moments (lot web v3) : pesée notée, jalon à chaque kilo perdu depuis le départ ;
                # rien pour le même poids ressaisi (pas de nouvelle pesée)
                if nouvelle:
                    faits = moments.apres_pesee(avant, poids, profil["reglage"].get("objectif"))
            except calcul.ReglageInvalide as e:
                alerte = f"Pesée notée. Ton objectif est à revoir ({e})."
        return self._json(201 if nouvelle else 200, {"pesee": pesee, "profil": profil, "alerte": alerte,
                                                     "moments": faits})

    def _copie(self, uid: int):
        """Copie d'un repas (lot web v4) : un repas récent ou habituel vers celui qu'on remplit, « Comme d'habitude ? »,
        ou « Copier ce repas vers… » (autre repas, demain, plusieurs jours : meal prep, jusqu'à 13 jours devant).
        Les valeurs enregistrées des lignes sources sont recopiées ; les moments ne se jouent que pour aujourd'hui."""
        srv, corps = self.server, self._corps()
        brut = corps.get("vers")
        if not isinstance(brut, list):
            raise ErreurHttp(400, "vers : liste de {jour, repas} attendue")
        auj = srv.aujourdhui()
        vers = []
        for d in brut[:50]:
            if not isinstance(d, dict) or d.get("jour") in (None, ""):
                raise ErreurHttp(400, "vers : {jour: AAAA-MM-JJ, repas} attendus")
            j = _jour(d.get("jour"), srv.fuseau)
            if j > auj + timedelta(days=COPIE_JOURS_DEVANT):
                raise ErreurHttp(400, f"date : {COPIE_JOURS_DEVANT} jours devant au plus (fin de la semaine prochaine)")
            vers.append((j, str(d.get("repas") or "")))
        avant = srv.donnees.jour(uid, auj, auj) if any(j == auj for j, _ in vers) else None
        try:
            lignes, nouvelles = srv.donnees.copier(uid, corps.get("lignes"), vers, lot=corps.get("lot"), aujourdhui=auj)
        except EntreeInvalide as e:
            raise ErreurHttp(400, str(e)) from None
        faits = []
        if nouvelles and avant is not None:
            faits = moments.apres_ajout(avant, srv.donnees.jour(uid, auj, auj), serie_jours=srv.donnees.serie(uid, auj))
        premier = vers[0][0]
        return self._json(201 if nouvelles else 200, {"lignes": lignes, "jour": srv.donnees.jour(uid, premier, auj),
                                                      "jours": sorted({j.isoformat() for j, _ in vers}), "moments": faits})

    def _lot(self, uid: int):
        """Un plat d'un coup (scan photo, lot web v6) : rien n'est écrit avant ce toucher ; tout ou rien ; un réessai
        du même lot rend les mêmes lignes. Les valeurs viennent du catalogue, jamais du modèle de reconnaissance."""
        srv, corps = self.server, self._corps()
        auj = srv.aujourdhui()
        jour = _jour(corps.get("jour"), srv.fuseau)
        if jour > auj + timedelta(days=JOURS_DEVANT):
            raise ErreurHttp(400, f"date : {JOURS_DEVANT} jours devant au plus (fin de la semaine prochaine)")
        brut = corps.get("lignes")
        if not isinstance(brut, list) or not 1 <= len(brut) <= LOT_MAX:
            raise ErreurHttp(400, f"lignes : de 1 à {LOT_MAX} {{cle, quantite}}")
        elements = []
        for x in brut:
            if not isinstance(x, dict):
                raise ErreurHttp(400, "lignes : {cle, quantite} attendus")
            a = srv.catalogue.aliment(str(x.get("cle") or "")[:80])
            if a is None:
                raise ErreurHttp(404, "aliment inconnu")
            elements.append((a, x.get("quantite")))
        avant = srv.donnees.jour(uid, jour, auj)
        try:
            lignes, nouvelles = srv.donnees.ajouter_lot(uid, elements, str(corps.get("repas") or ""), jour,
                                                        lot=corps.get("lot"), origine=corps.get("origine", "photo"),
                                                        aujourdhui=auj)
        except EntreeInvalide as e:
            raise ErreurHttp(400, str(e)) from None
        apres = srv.donnees.jour(uid, jour, auj)
        faits = []
        if nouvelles and jour <= auj:
            faits = moments.apres_ajout(avant, apres, serie_jours=srv.donnees.serie(uid, jour) if jour == auj else 0)
        return self._json(201 if nouvelles else 200, {"lignes": lignes, "jour": apres, "moments": faits})

    def _photo(self):
        """Scan d'un plat (lot web v6) : l'image seule (JPEG, PNG ou WEBP, ``reconnaissance.TAILLE_MAX`` au plus), lue
        en mémoire, envoyée une fois au fournisseur, jamais écrite ; chaque aliment reconnu est rapproché du catalogue,
        qui donne les calories. Sans fournisseur actif : 503 « Scan photo pas encore activé », sans lire la photo."""
        srv = self.server
        type_ = self._type()
        if type_ not in reconnaissance.SIGNATURES:
            raise ErreurHttp(415, "photo : JPEG, PNG ou WEBP")
        n = self._longueur(reconnaissance.TAILLE_MAX)
        f = srv.reconnaissance
        if f is None or not f.actif():
            self.close_connection = True  # photo non lue : on ne relit pas la connexion
            return self._json(503, {"erreur": PHOTO_INACTIVE, "active": False})
        if n == 0:
            raise ErreurHttp(400, "photo vide")
        image = self.rfile.read(n)
        self._corps_lu = True
        if len(image) != n or not reconnaissance.type_image(image, type_):
            raise ErreurHttp(400, "photo illisible : le contenu n'est pas l'image annoncée")
        try:
            sortie = reconnaissance.valider_sortie(f.reconnaitre(image, type_))
        except reconnaissance.ReconnaissanceIndisponible as e:
            self._note(f"scan photo : {e}")
            raise ErreurHttp(502, PHOTO_PANNE) from None
        finally:
            image = b""  # rien n'est gardé après l'analyse
        return self._json(200, {"active": True, "elements": [self._rapproche(x) for x in sortie]})

    def _etat_rattrapage(self, uid: int, auj: date) -> dict:
        """Rattrapage d'un excès (règle de Fable, carte t_09b2930e) : la carte à montrer (``proposition`` : « plan »,
        « pas_de_marge » ou « garde »), le plan en cours (``actif``, ``actifs`` : un seul) et ce qui lui est arrivé
        aujourd'hui (``notes`` : « mis_a_jour », « retire », « fin »)."""
        d = self.server.donnees
        actifs = d.rattrapages_actifs(uid, auj)
        base = d._base_rattrapage(d.lire_profil(uid))
        return {"proposition": d.proposition_rattrapage(uid, auj), "actif": actifs[0] if actifs else None,
                "actifs": actifs, "notes": d.notes_rattrapage(uid, auj),
                # « Pour toi : pas sous {plancher} kcal » (Comment Merlin calcule)
                "plancher": max(calcul.PLANCHER_ABS, base["depense"] - calcul.DEFICIT_JOUR_MAX) if base else None}

    def _rapproche(self, x: dict) -> dict:
        """L'IA reconnaît, le moteur calcule (décision du 26/11) : le nom reconnu est rapproché du catalogue par
        `rapprochement.py` (correctifs v6, relecture t_ca680d84, I2) : l'aliment simple (l'aliment principal de la
        fiche, jamais un ingrédient d'un plat), dans l'état dit par le modèle, Ciqual d'abord, puis USDA, puis Open Food
        Facts ; calories et macros viennent de la fiche trouvée. Rien de sûr : ``aliment`` vide, l'écran demande de
        choisir. Un liquide en ml compte 1 g par ml si la fiche est en grammes (approximation affichée en g)."""
        a = self.server.rapprocheur().rapprocher(x["nom"], x.get("etat"))
        q = float(x["quantite"])
        el = {"reconnu": x, "aliment": a, "quantite": q, "unite": (a.get("unite") or "g") if a else x["unite"]}
        for n in ("energie_kcal", "proteines_g", "lipides_g", "glucides_g"):
            el[n] = None if a is None or a.get(n) is None else a[n] * q / 100
        return el

    def _recoit_sante(self):
        """POST /api/sante (lot web v4) : données d'Apple Santé envoyées par le téléphone (Health Auto Export,
        export « REST API », ou un raccourci iOS). Seul compte le jeton du pont (en-tête Authorization: Bearer,
        comme le montre la doc de Health Auto Export) ; le cookie de session n'ouvre jamais cette route. Le corps
        peut aller jusqu'à 1 Mio (plusieurs jours de mesures)."""
        srv = self.server
        schema, _, jeton = (self.headers.get("Authorization") or "").strip().partition(" ")
        uid = srv.donnees.uid_jeton_sante(jeton.strip()) if schema.lower() == "bearer" else None
        if uid is None:
            self.close_connection = True  # corps éventuel non lu
            raise ErreurHttp(401, "jeton Santé requis : en-tête « Authorization: Bearer <jeton> » (Moi → Apple Santé)")
        try:
            recu = sante.lire(self._corps(maxi=sante.CORPS_MAX), aujourdhui=srv.aujourdhui())
        except sante.CorpsInvalide as e:
            raise ErreurHttp(400, str(e)) from None
        n = srv.donnees.ecrire_sante(uid, recu.jours, periode=self.headers.get("automation-period"),
                                     regroupement=self.headers.get("automation-aggregation"))
        if n["pesees"]:
            self._profil_suit_la_pesee(uid)
        return self._json(200, {**n, "ignores": len(recu.ignores), "detail_ignores": recu.ignores[:10]})

    def _profil_suit_la_pesee(self, uid: int) -> None:
        """La pesée reçue de Santé est la plus récente : le profil prend ce poids et la cible se recalcule (comme une
        pesée notée à la main) ; un poids qui rend l'objectif impossible laisse le profil tel quel."""
        srv = self.server
        derniere, profil = srv.donnees.derniere_pesee(uid), srv.donnees.lire_profil(uid)
        if not (profil and derniere and derniere.get("origine") == "sante"):
            return
        if abs(derniere["poids_kg"] - profil["reglage"]["poids_kg"]) < 1e-9:
            return
        try:
            r = calcul.valider_reglage({**profil["reglage"], "poids_kg": derniere["poids_kg"]})
        except calcul.ReglageInvalide:
            return
        srv.donnees.ecrire_profil(uid, r, calcul.calculer(r, srv.aujourdhui()), jour=date.fromisoformat(derniere["jour"]),
                                  garder_brouillon=True)

    def _export(self, uid: int, q: dict):
        """Export (lot web v5) : toutes les données de la période, passé et futur, lues une seule fois par
        `service.journal` (la même fonction que l'API) : lignes (colonne « Prévu »), pesées, jours (macros, cibles,
        poids, énergie, pas)."""
        srv = self.server
        fmt = q.get("format", "json")
        try:
            f = export.lire_filtres(q)
        except ValueError as e:
            raise ErreurHttp(400, str(e)) from None
        quoi = q.get("quoi", "journal")
        if quoi not in ("journal", "pesees", "jours"):
            raise ErreurHttp(400, "quoi : journal, pesees ou jours")
        if fmt not in ("json", "apercu", "csv", "xlsx"):
            raise ErreurHttp(400, "format : csv, xlsx, json ou apercu")
        auj = srv.aujourdhui()
        try:
            p = service.journal(srv.donnees, uid, f.du, f.au, aujourdhui=auj, jours_vides=False)
        except ValueError as e:
            raise ErreurHttp(400, str(e)) from None
        jours = p["jours"]
        lignes = [x for j in jours for r in j["repas"].values() for x in r["lignes"]]
        lignes.sort(key=lambda x: (x["jour"], x["cree_le"], x["id"]))
        pesees = [x for j in jours for x in j["pesees"]]
        if fmt == "json" and len(q) == 0:
            nom = f"merlin_export_{auj.isoformat()}.json"
            return self._json(200, {"exporte_le": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                    "profil": srv.donnees.lire_profil(uid), "journal": lignes, "pesees": pesees,
                                    "jours": jours},
                              extra=[("Content-Disposition", f'attachment; filename="{nom}"')])
        filtrees = export.filtrer(lignes, f)
        if fmt == "apercu":
            return self._json(200, {"lignes": len(filtrees), "pesees": len(pesees),
                                    "prevues": sum(1 for x in filtrees if x["prevu"]), "jours": len(jours)})
        if fmt == "json":
            return self._json(200, {"journal": filtrees, "pesees": pesees, "jours": jours})
        if fmt == "csv":
            if quoi == "journal":
                corps = export.vers_csv(lignes, f, srv.fuseau)
            elif quoi == "pesees":
                corps = export.pesees_csv(pesees, srv.fuseau)
            else:
                corps = export.jours_csv(jours)
            nom, type_ = f.nom_fichier(quoi, "csv"), "text/csv; charset=utf-8"
        else:
            corps, nom, type_ = export.vers_xlsx(lignes, pesees, f, srv.fuseau, jours), f.nom_fichier("journal", "xlsx"), \
                export.TYPE_XLSX
        self._envoyer(200, corps, type_, api=True, extra=[("Content-Disposition", f'attachment; filename="{nom}"')])


class ServeurMerlin(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, adresse, catalogue: Catalogue, donnees: Donnees, *, hotes=(), fuseau="Europe/Paris",
                 journal: bool = True, google=None, portions: Optional[Portions] = None, reconnaissance=None):
        super().__init__(adresse, Gestionnaire)
        # scan photo (lot web v6) : fournisseur de reconnaissance (reconnaissance.depuis_env au démarrage), ou None
        self.reconnaissance = reconnaissance
        self.portions = portions or Portions(None)  # portions usuelles (portions.db, facultatif)
        self.journal = journal
        self.catalogue, self.donnees = catalogue, donnees
        self.google = google  # VerificateurGoogle, ou None : mode sans compte
        self.nonces = Nonces()
        self.csp = construire_csp(google is not None)
        self.csp_hors_session = construire_csp(google is not None, styles_en_ligne=True)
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

    _verrou_rapprocheur = threading.Lock()

    def rapprocheur(self) -> Rapprocheur:
        """Index des génériques pour le scan photo, construit à la première photo (une fois par serveur)."""
        with self._verrou_rapprocheur:
            r = getattr(self, "_rapprocheur", None)
            if r is None or r.catalogue is not self.catalogue:
                r = self._rapprocheur = Rapprocheur(self.catalogue)
            return r


def creer_serveur(hote: str, port: int, catalogue: Catalogue, donnees: Donnees, *, hotes=(),
                  fuseau: str = "Europe/Paris", journal: bool = True, google=None,
                  portions: Optional[Portions] = None, reconnaissance=None) -> ServeurMerlin:
    return ServeurMerlin((hote, port), catalogue, donnees, hotes=hotes, fuseau=fuseau, journal=journal, google=google,
                         portions=portions, reconnaissance=reconnaissance)
