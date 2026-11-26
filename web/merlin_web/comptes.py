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

Comptes permis (relecture v2, N2) : l'adresse du propriétaire est obligatoire ; c'est la seule qui
reprend l'utilisateur 1 (données saisies sans compte). D'autres adresses peuvent être permises, chacune
sur un compte neuf ; toute autre adresse est refusée, même vérifiée par Google.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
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
_ADRESSE = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")


def adresse(valeur: object) -> Optional[str]:
    """Adresse e-mail normalisée (casse, espaces), ou None si ce n'en est pas une."""
    if not isinstance(valeur, str):
        return None
    v = valeur.strip().lower()
    return v if _ADRESSE.fullmatch(v) else None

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
    def __init__(self, client_id: str, *, proprietaire: str, certs_url: str = GOOGLE_CERTS,
                 emails: Iterable[str] = (), marge_s: float = MARGE_S, delai_s: float = 10.0):
        if not identifiant_client_valide(client_id):
            raise ValueError("identifiant client Google invalide (attendu : <nombre>-<code>.apps.googleusercontent.com)")
        moi = adresse(proprietaire)
        if moi is None:
            raise ValueError("adresse du propriétaire obligatoire en mode Google (MERLIN_GOOGLE_PROPRIETAIRE)")
        autres = []
        for e in emails:
            if e and e.strip():
                a = adresse(e)
                if a is None:
                    raise ValueError(f"adresse permise invalide : {e.strip()[:80]!r}")
                autres.append(a)
        import jwt  # dépendance de web/requirements.txt ; ImportError si absente

        self._jwt = jwt
        self.client_id = client_id
        self.proprietaire = moi
        self.emails = frozenset([moi, *autres])  # jamais vide : le propriétaire y est toujours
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
        email = adresse(c.get("email"))
        if email is None or email not in self.emails:
            raise ConnexionRefusee("compte")
        nom = c.get("name") if isinstance(c.get("name"), str) else None
        nonce = c.get("nonce") if isinstance(c.get("nonce"), str) else None
        return {"sub": sub, "email": email, "nom": nom, "nonce": nonce}


class Nonces:
    """Nonces à usage unique remis à la page avant la connexion (`nonce` de Google Identity
    Services), contre le rejeu d'un ID token.

    Émission sans mémoire (relecture v2, m2) : un nonce porte son heure d'émission et une signature
    HMAC-SHA256 par une clé tirée au démarrage ; mille GET /api/session n'évincent plus rien. Seuls les
    nonces déjà consommés sont gardés, jusqu'à leur expiration : on n'en consomme qu'après un jeton
    Google valide d'une adresse permise. Un redémarrage change la clé (on recommence la connexion)."""

    def __init__(self, duree_s: float = 3600, horloge=time.time, cle: Optional[bytes] = None):
        self.duree_s, self._horloge = duree_s, horloge
        self._cle = cle or secrets.token_bytes(32)
        self._consommes: dict[str, float] = {}
        self._verrou = threading.Lock()

    def _signature(self, corps: str) -> str:
        brut = hmac.new(self._cle, corps.encode("ascii"), hashlib.sha256).digest()[:18]
        return base64.urlsafe_b64encode(brut).decode("ascii")

    def emettre(self) -> str:
        corps = f"{int(self._horloge())}.{secrets.token_urlsafe(12)}"
        return f"{corps}.{self._signature(corps)}"

    def consommer(self, n: Optional[str]) -> bool:
        if not isinstance(n, str) or not n.isascii() or len(n) > 128 or n.count(".") != 2:
            return False
        emis, alea, signature = n.split(".")
        if not emis.isdigit() or not hmac.compare_digest(signature, self._signature(f"{emis}.{alea}")):
            return False
        maintenant = self._horloge()
        fin = int(emis) + self.duree_s
        if not int(emis) <= maintenant + 5 < fin + 5:  # 5 s de tolérance pour une horloge qui recule
            return False
        with self._verrou:
            for k in [k for k, f in self._consommes.items() if f <= maintenant]:
                del self._consommes[k]
            if n in self._consommes:
                return False
            self._consommes[n] = fin
        return True
