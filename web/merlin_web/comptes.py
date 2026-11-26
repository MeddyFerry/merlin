"""Compte Google : vérification de l'ID token de Google Identity Services, côté serveur.

Doc officielle suivie (Google, « Verify the Google ID token on your server side », 26/11/2026) :
- signature RS256 par une clé publique de Google (JWK, https://www.googleapis.com/oauth2/v3/certs,
  mises en cache, rafraîchies quand une clé inconnue arrive) ;
- `aud` égal à l'identifiant client de Merlin ; `iss` égal à accounts.google.com ou
  https://accounts.google.com ; `exp` non dépassé ;
- seul `sub` identifie le compte ; `email_verified` doit valoir vrai (exigence de Merlin) ;
- Google conseille une bibliothèque JWT générale : PyJWT (algorithme fixé à RS256, jamais lu
  dans le jeton, RFC 8725 §2.1), cryptography pour RSA. Dépendances : web/requirements.txt.

Le flux « ID token » n'a pas de secret client : seul l'identifiant client (public) est configuré.
"""
from __future__ import annotations

import re
import secrets
import threading
import time
from typing import Iterable, Optional

GOOGLE_CERTS = "https://www.googleapis.com/oauth2/v3/certs"
EMETTEURS = ("accounts.google.com", "https://accounts.google.com")
JETON_MAX = 4096
MARGE_S = 30
_CLIENT_ID = re.compile(r"[0-9]{3,40}-[a-z0-9]{4,64}\.apps\.googleusercontent\.com")

RAISONS = {
    "jeton": "Google n'a pas pu confirmer ton identité (jeton refusé).",
    "expire": "La connexion a expiré : recommence.",
    "email": "Ton adresse e-mail n'est pas vérifiée par Google.",
    "compte": "Ce compte Google n'est pas autorisé sur ce Merlin.",
    "cles": "Les clés de Google sont injoignables pour l'instant : réessaie.",
    "nonce": "Cette connexion a déjà servi ou vient d'une autre page : recommence.",
    "csrf": "La connexion n'est pas partie de Merlin : recommence depuis le bouton.",
}


class ConnexionRefusee(Exception):
    """Jeton refusé ; `code` est une clé de RAISONS (jamais le détail technique, qui reste au serveur)."""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code if code in RAISONS else "jeton"


def identifiant_client_valide(client_id: object) -> bool:
    return isinstance(client_id, str) and _CLIENT_ID.fullmatch(client_id) is not None


class VerificateurGoogle:
    def __init__(self, client_id: str, *, certs_url: str = GOOGLE_CERTS, emails: Iterable[str] = (),
                 marge_s: float = MARGE_S, delai_s: float = 10.0):
        if not identifiant_client_valide(client_id):
            raise ValueError("identifiant client Google invalide (attendu : <nombre>-<code>.apps.googleusercontent.com)")
        import jwt  # dépendance de web/requirements.txt ; ImportError si absente

        self._jwt = jwt
        self.client_id = client_id
        self.emails = frozenset(e.strip().lower() for e in emails if e and e.strip())
        self.marge_s = marge_s
        self._cles = jwt.PyJWKClient(certs_url, cache_keys=True, cache_jwk_set=True, lifespan=3600,
                                     timeout=int(delai_s))

    def verifier(self, jeton: object) -> dict:
        """Rend {sub, email, nom, nonce} ou lève ConnexionRefusee."""
        jwt = self._jwt
        if not isinstance(jeton, str) or not 0 < len(jeton) <= JETON_MAX or jeton.count(".") != 2:
            raise ConnexionRefusee("jeton", "format")
        try:
            cle = self._cles.get_signing_key_from_jwt(jeton)
        except jwt.PyJWKClientError as e:
            raise ConnexionRefusee("cles", type(e).__name__) from None
        except jwt.InvalidTokenError as e:
            raise ConnexionRefusee("jeton", type(e).__name__) from None
        try:
            c = jwt.decode(jeton, cle.key, algorithms=["RS256"], audience=self.client_id, issuer=EMETTEURS,
                           leeway=self.marge_s,
                           options={"require": ["exp", "iat", "iss", "aud", "sub"], "strict_aud": True})
        except jwt.ExpiredSignatureError:
            raise ConnexionRefusee("expire") from None
        except jwt.InvalidTokenError as e:
            raise ConnexionRefusee("jeton", type(e).__name__) from None
        sub = c.get("sub")
        if not isinstance(sub, str) or not 0 < len(sub) <= 255:
            raise ConnexionRefusee("jeton", "sub")
        if c.get("email_verified") is not True:
            raise ConnexionRefusee("email")
        email = c.get("email")
        email = email.strip().lower() if isinstance(email, str) else None
        if self.emails and email not in self.emails:
            raise ConnexionRefusee("compte")
        nom = c.get("name") if isinstance(c.get("name"), str) else None
        nonce = c.get("nonce") if isinstance(c.get("nonce"), str) else None
        return {"sub": sub, "email": email, "nom": nom, "nonce": nonce}


class Nonces:
    """Nonces à usage unique remis à la page avant la connexion (`nonce` de Google Identity
    Services), contre le rejeu d'un ID token. En mémoire : un redémarrage les oublie (on recommence)."""

    def __init__(self, duree_s: float = 3600, maximum: int = 1000, horloge=time.monotonic):
        self.duree_s, self.maximum, self._horloge = duree_s, maximum, horloge
        self._valides: dict[str, float] = {}
        self._verrou = threading.Lock()

    def emettre(self) -> str:
        n = secrets.token_urlsafe(24)
        maintenant = self._horloge()
        with self._verrou:
            for k in [k for k, fin in self._valides.items() if fin <= maintenant]:
                del self._valides[k]
            while len(self._valides) >= self.maximum:
                del self._valides[next(iter(self._valides))]  # le plus ancien
            self._valides[n] = maintenant + self.duree_s
        return n

    def consommer(self, n: Optional[str]) -> bool:
        if not n:
            return False
        with self._verrou:
            fin = self._valides.pop(n, None)
        return fin is not None and fin > self._horloge()
