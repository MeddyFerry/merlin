"""Reconnaissance d'un plat sur une photo (lot web v6, scan photo). Interface unique, fournisseur réglable.

Règle d'architecture (décision du 26/11) : l'IA reconnaît, le moteur calcule. Le fournisseur rend seulement, pour
chaque aliment vu : son nom (l'aliment principal, au singulier), son état de préparation (`cuit`, `cru`, `boisson`
prête à boire, `autre`), une quantité estimée en g ou en ml et une confiance (0 à 1). Le serveur rapproche chaque nom
du catalogue (`rapprochement.py` : l'aliment simple, dans l'état dit, Ciqual d'abord) ; les calories et les macros
viennent toujours du catalogue, jamais du modèle (`valider_sortie` ne garde aucun autre champ).

Fournisseur (décision de Meddy du 01/12/2026) : OpenAI, Responses API, image en entrée, sortie structurée (JSON
Schema, `strict`). Bibliothèque standard seulement (urllib) : aucune dépendance. Réglages (environnement, ou
/opt/data/.config/merlin/web.env lu par `--env`) :
- MERLIN_VISION_FOURNISSEUR : « openai » (par défaut) ou « aucun » ;
- MERLIN_VISION_CLE_FICHIER : chemin du fichier de la clé (prévu : /opt/data/.config/merlin/openai_api_key, droits
  600, posé par Meddy). Absent, introuvable ou vide : le scan n'est « pas encore activé ». La clé n'est lue qu'au
  moment d'un appel, jamais gardée, jamais écrite dans un journal ni dans une erreur. Le fichier est lu en retirant
  les blancs de fin (saut de ligne final, CRLF, BOM) ; une clé qui n'est pas une seule suite de caractères ASCII
  imprimables sans blanc (deux lignes, un commentaire, un blanc au milieu) est refusée, « clé du fournisseur
  illisible », sans être citée ; toute autre panne de l'appel devient `ReconnaissanceIndisponible` avec le seul nom
  de son type (correctifs v6, relecture t_ca680d84, I1). Une redirection n'est jamais suivie : l'en-tête
  Authorization ne part pas vers un autre hôte ;
- MERLIN_VISION_MODELE : le modèle (par défaut `MODELE_DEFAUT`).
Une seule requête par photo, délai borné, aucune nouvelle tentative automatique ; rien n'est gardé après l'analyse
(`store: false` côté OpenAI ; rien d'écrit côté Merlin).

Sources (consultées le 01/12/2026) :
- https://developers.openai.com/api/reference/resources/responses/methods/create (POST /v1/responses, `input`,
  `store`, `text.format`, `max_output_tokens`, `reasoning`, `status`, `output`)
- https://developers.openai.com/api/docs/guides/images-vision (image en entrée : `input_image`, `image_url` en
  data URL base64 ; types PNG, JPEG, WEBP, GIF non animé ; `detail`)
- https://developers.openai.com/api/docs/guides/structured-outputs (`json_schema`, `strict`, objets à
  `additionalProperties: false` et tous champs requis ; refus rendu en `refusal`)
- https://developers.openai.com/api/docs/models/gpt-6-luna (texte et image en entrée, sorties structurées)
"""
from __future__ import annotations

import base64
import json
import math
import os
import re
import socket
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable, Optional

TAILLE_MAX = 4 * 1024 * 1024  # 4 Mio : la photo arrive réduite par le téléphone (≈ 1 600 px de côté au plus)
ELEMENTS_MAX = 12             # aliments gardés par photo
NOM_MAX = 80
QUANTITE_MAX = 5000.0         # comme une ligne du journal
UNITES = ("g", "ml")
# signatures des seuls types acceptés : le contenu doit être l'image annoncée (pas de GIF : une photo n'en est pas)
SIGNATURES = {"image/jpeg": (b"\xff\xd8\xff",), "image/png": (b"\x89PNG\r\n\x1a\n",), "image/webp": (b"RIFF",)}

URL_OPENAI = "https://api.openai.com/v1/responses"
# Modèle par défaut : gpt-6-luna, « le plus efficace, pour des tâches ciblées en volume » d'après la page du modèle
# (texte et image en entrée, sorties structurées, 0,10 $ / 0,50 $ le million de jetons en entrée / sortie au
# 01/12/2026) ; réglable par MERLIN_VISION_MODELE.
MODELE_DEFAUT = "gpt-6-luna"
DELAI_S = 25.0                # un seul essai, puis « Réessaie, ou cherche l'aliment »
JETONS_MAX = 2000             # sortie (raisonnement compris) : une liste de 12 aliments au plus
ETATS = ("cuit", "cru", "boisson", "autre")  # état de préparation, utilisé par rapprochement.py
# Consigne (correctifs v6, I2) : un nom de table de composition (Ciqual) plutôt qu'une description d'assiette :
# l'aliment principal, au singulier, sans les ingrédients d'un plat ; l'état à part, dans son champ
CONSIGNE = ("Tu reconnais les aliments d'un repas photographié. Pour chaque aliment visible, donne : son nom courant en "
            "français, au singulier, sans marque, celui de l'aliment principal tel qu'une table de composition le "
            "nommerait (« carotte », « riz basmati », « steak haché », « café ») ; un plat composé qui ne se sépare "
            "pas garde son nom de plat (« lasagnes », « curry de poulet ») ; son état : « cuit », « cru », « boisson » "
            "(une boisson prête à boire) ou « autre » (ni cuit ni cru, comme le pain ou le fromage) ; sa quantité "
            "estimée dans l'assiette, en grammes (g) pour un solide ou en millilitres (ml) pour un liquide ; ta "
            "confiance entre 0 et 1. Ne donne ni calories ni nutriments. Si la photo ne montre pas de nourriture, "
            "rends une liste vide.")
SCHEMA = {
    "type": "object",
    "properties": {
        "aliments": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "nom": {"type": "string"},
                    "quantite": {"type": "number"},
                    "unite": {"type": "string", "enum": list(UNITES)},
                    "confiance": {"type": "number"},
                    "etat": {"type": "string", "enum": list(ETATS)},
                },
                "required": ["nom", "quantite", "unite", "confiance", "etat"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["aliments"],
    "additionalProperties": False,
}


class ReconnaissanceIndisponible(RuntimeError):
    """Le fournisseur n'a pas rendu de réponse utilisable (réseau, délai, refus, réponse illisible, clé absente).
    Le message ne contient jamais la clé ; l'écran dit seulement « Réessaie, ou cherche l'aliment »."""


def type_image(octets: bytes, annonce: str) -> bool:
    """Le contenu commence par la signature du type annoncé (et, pour WEBP, « WEBP » en octets 8 à 11)."""
    sigs = SIGNATURES.get(annonce)
    if not sigs or not any(octets.startswith(s) for s in sigs):
        return False
    return annonce != "image/webp" or octets[8:12] == b"WEBP"


def _nombre(v) -> Optional[float]:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    return float(v) if math.isfinite(v) else None


def valider_sortie(sortie) -> list[dict]:
    """Garde seulement {nom, quantite, unite, confiance, etat} valides, ``ELEMENTS_MAX`` au plus ; tout autre champ
    (des calories, par exemple) est ignoré : le catalogue compte, pas le modèle. Un état inconnu n'est pas dit."""
    if isinstance(sortie, dict):
        sortie = sortie.get("aliments")
    if not isinstance(sortie, list):
        return []
    out = []
    for x in sortie:
        if not isinstance(x, dict):
            continue
        nom = x.get("nom")
        q, c = _nombre(x.get("quantite")), _nombre(x.get("confiance"))
        if not isinstance(nom, str) or not 1 <= len(nom.strip()) <= NOM_MAX:
            continue
        if q is None or not 0 < q <= QUANTITE_MAX or c is None or not 0 <= c <= 1 or x.get("unite") not in UNITES:
            continue
        e = {"nom": nom.strip(), "quantite": x["quantite"], "unite": x["unite"], "confiance": x["confiance"]}
        if x.get("etat") in ETATS:
            e["etat"] = x["etat"]
        out.append(e)
        if len(out) == ELEMENTS_MAX:
            break
    return out


class _SansRedirection(urllib.request.HTTPRedirectHandler):
    """Une redirection n'est pas suivie : urllib la suivrait en gardant l'en-tête Authorization (relecture
    t_ca680d84, observation) ; elle devient l'erreur HTTP du 3xx."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D102 - signature de urllib
        return None


_OUVREUR = urllib.request.build_opener(_SansRedirection)
# la clé : une seule suite de caractères ASCII imprimables, sans blanc (les clés d'OpenAI : lettres, chiffres, - et _)
_CLE_LISIBLE = re.compile(r"[\x21-\x7e]{8,400}")


class OpenAI:
    """Fournisseur OpenAI (Responses API). ``ouvrir`` : un ouvreur urllib qui ne suit pas les redirections (remplacé
    dans les tests : aucun appel réel). Ne garde jamais la clé : elle est relue dans son fichier à chaque appel."""
    nom = "openai"

    def __init__(self, cle_fichier: Optional[Path | str], modele: str = MODELE_DEFAUT, *,
                 ouvrir: Optional[Callable] = None, delai_s: float = DELAI_S):
        self.cle_fichier = Path(cle_fichier) if cle_fichier else None
        self.modele = modele or MODELE_DEFAUT
        self._ouvrir = ouvrir or _OUVREUR.open
        self.delai_s = delai_s

    def __repr__(self) -> str:
        return f"OpenAI(modele={self.modele!r}, cle_fichier={str(self.cle_fichier) if self.cle_fichier else None!r})"

    def actif(self) -> bool:
        """Clé posée : le fichier existe et n'est pas vide (sa taille seulement ; son contenu n'est pas lu ici)."""
        if self.cle_fichier is None:
            return False
        try:
            return self.cle_fichier.is_file() and self.cle_fichier.stat().st_size > 0
        except OSError:
            return False

    def _cle(self) -> str:
        """La clé, lue à chaque appel : blancs de fin retirés (et BOM) ; refusée, sans être citée, si ce n'est pas une
        seule suite de caractères ASCII imprimables (deux lignes, un commentaire, un blanc au milieu, un accent)."""
        try:
            brut = self.cle_fichier.read_bytes() if self.cle_fichier else b""
        except OSError:
            brut = b""
        brut = brut.removeprefix(b"\xef\xbb\xbf").strip()
        if not brut:
            raise ReconnaissanceIndisponible("clé du fournisseur absente")
        try:
            cle = brut.decode("ascii")
        except UnicodeDecodeError:
            cle = None
        if cle is None or not _CLE_LISIBLE.fullmatch(cle):
            del brut, cle
            raise ReconnaissanceIndisponible("clé du fournisseur illisible (une seule ligne, sans blanc ni accent)")
        return cle

    def requete(self, image: bytes, type_mime: str) -> dict:
        """Corps de la requête (doc OpenAI : Responses API, input_image, text.format json_schema strict)."""
        return {
            "model": self.modele,
            "store": False,
            "reasoning": {"effort": "low"},
            "max_output_tokens": JETONS_MAX,
            "input": [{"role": "user", "content": [
                {"type": "input_text", "text": CONSIGNE},
                {"type": "input_image", "image_url": f"data:{type_mime};base64,{base64.b64encode(image).decode('ascii')}",
                 "detail": "auto"},
            ]}],
            "text": {"format": {"type": "json_schema", "name": "aliments_reconnus", "strict": True, "schema": SCHEMA}},
        }

    def reconnaitre(self, image: bytes, type_mime: str) -> list[dict]:
        corps = json.dumps(self.requete(image, type_mime)).encode("utf-8")
        req = urllib.request.Request(URL_OPENAI, data=corps, method="POST", headers={
            "Authorization": f"Bearer {self._cle()}", "Content-Type": "application/json"})
        panne = None
        try:
            with self._ouvrir(req, timeout=self.delai_s) as r:
                brut = r.read(1024 * 1024)
        except urllib.error.HTTPError as e:
            panne = f"fournisseur : HTTP {e.code}"
        except (urllib.error.URLError, TimeoutError, socket.timeout, OSError) as e:
            panne = f"fournisseur injoignable ({type(e).__name__})"
        except Exception as e:  # noqa: BLE001 - réponse coupée, en-tête refusé… : le nom du type, jamais le message
            panne = f"fournisseur : appel interrompu ({type(e).__name__})"
        finally:
            req = None  # l'en-tête Authorization ne survit pas à l'appel
        if panne is not None:  # hors du except : ni cause ni contexte qui porteraient la clé jusqu'à une trace
            raise ReconnaissanceIndisponible(panne) from None
        try:
            rep = json.loads(brut)
        except (ValueError, UnicodeDecodeError):
            raise ReconnaissanceIndisponible("réponse illisible") from None
        if not isinstance(rep, dict) or rep.get("status") != "completed":
            statut = rep.get("status") if isinstance(rep, dict) else None
            raise ReconnaissanceIndisponible(f"réponse {statut[:20] if isinstance(statut, str) else '?'}")  # borné : journalisé
        for sortie in rep.get("output") or ():
            if not isinstance(sortie, dict) or sortie.get("type") != "message":
                continue
            for c in sortie.get("content") or ():
                if isinstance(c, dict) and c.get("type") == "refusal":
                    raise ReconnaissanceIndisponible("refus du modèle")
                if isinstance(c, dict) and c.get("type") == "output_text":
                    try:
                        return valider_sortie(json.loads(c.get("text") or ""))
                    except (ValueError, TypeError):
                        raise ReconnaissanceIndisponible("sortie illisible") from None
        raise ReconnaissanceIndisponible("aucune sortie")


def depuis_env(env=None):
    """Fournisseur réglé par l'environnement ; None si MERLIN_VISION_FOURNISSEUR=aucun. Sans MERLIN_VISION_CLE_FICHIER,
    le fournisseur existe mais n'est pas actif (« Scan photo pas encore activé »)."""
    env = os.environ if env is None else env
    nom = (env.get("MERLIN_VISION_FOURNISSEUR") or "openai").strip().lower()
    if nom == "aucun":
        return None
    if nom != "openai":
        raise ValueError(f"MERLIN_VISION_FOURNISSEUR : « openai » ou « aucun », pas « {nom} »")
    chemin = (env.get("MERLIN_VISION_CLE_FICHIER") or "").strip()
    return OpenAI(chemin or None, (env.get("MERLIN_VISION_MODELE") or "").strip() or MODELE_DEFAUT)
