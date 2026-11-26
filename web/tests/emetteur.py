"""Faux émetteur de jetons Google pour les tests (aucun appel à Google).

Une clé RSA de test signe des ID tokens au format de Google (RS256, `kid`), et un petit
serveur HTTP local publie la clé publique au format JWK, comme
https://www.googleapis.com/oauth2/v3/certs. Le vérificateur de Merlin est pointé sur ce
serveur : le chemin réel (téléchargement des clés, choix par `kid`, signature) est exercé.
"""
from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from jwt.algorithms import RSAAlgorithm

CLIENT_ID = "1234567890-merlintest.apps.googleusercontent.com"
EMETTEUR = "https://accounts.google.com"


class EmetteurFactice:
    def __init__(self, kid: str = "cle-test-1"):
        self.kid = kid
        self.cle = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.autre_cle = rsa.generate_private_key(public_exponent=65537, key_size=2048)  # jamais publiée
        jwk = json.loads(RSAAlgorithm.to_jwk(self.cle.public_key()))
        jwk.update({"kid": kid, "alg": "RS256", "use": "sig"})
        self.jwks = {"keys": [jwk]}
        self.appels = 0
        emetteur = self

        class Certs(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802 - nom imposé
                emetteur.appels += 1
                corps = json.dumps(emetteur.jwks).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Cache-Control", "public, max-age=21600")
                self.send_header("Content-Length", str(len(corps)))
                self.end_headers()
                self.wfile.write(corps)

            def log_message(self, format, *args):  # noqa: A002 - signature imposée
                pass

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), Certs)
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}/oauth2/v3/certs"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def fermer(self):
        self.srv.shutdown()
        self.srv.server_close()

    def revendications(self, **k) -> dict:
        maintenant = int(time.time())
        c = {"iss": EMETTEUR, "aud": CLIENT_ID, "azp": CLIENT_ID, "sub": "110169484474386276334",
             "email": "meddy@example.com", "email_verified": True, "name": "Meddy", "iat": maintenant,
             "nbf": maintenant - 5, "exp": maintenant + 3600}
        for cle, v in k.items():
            if v is None:
                c.pop(cle, None)
            else:
                c[cle] = v
        return c

    def jeton(self, *, cle=None, kid=None, alg="RS256", **revendications) -> str:
        entetes = {"kid": kid or self.kid, "typ": "JWT"}
        return jwt.encode(self.revendications(**revendications), cle or self.cle, algorithm=alg, headers=entetes)
