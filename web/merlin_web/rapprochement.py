"""Rapprochement d'un aliment reconnu sur une photo avec le catalogue (lot web v6, correctifs de la relecture
t_ca680d84, I2). Règle d'architecture (décision du 26/11) : l'IA reconnaît, le moteur calcule ; ce module choisit la
fiche du catalogue qui donne les calories, ou aucune (« À choisir ») quand rien n'est sûr.

Ce que la relecture a montré sur le vrai catalogue : prendre le premier résultat de la recherche donnait un plat
dont l'aliment n'est qu'un ingrédient (« carottes » → « Boeuf aux carottes »), une autre forme du produit (« café »
→ « Café, moulu », « lentilles » → « Lentille, sèche ») ou une autre source que Ciqual (« carottes cuites » → Open
Food Facts). Règles appliquées ici, dans cet ordre :

1. Aliment simple : le nom reconnu doit être l'aliment principal de la fiche. Une fiche compte si sa tête (les mots
   avant la première virgule ou parenthèse, sans les mots d'état) commence par le premier mot cherché (« Carotte,
   crue », « Riz blanc, cuit », « Poulet, filet… ») ; sinon, convention de Ciqual « Catégorie, aliment », s'il
   ouvre le deuxième segment derrière une tête d'un mot (« Boeuf, steak haché, cuit ») ; sinon, s'il est l'exemple
   entre parenthèses d'une tête (« Pain blanc (par ex. : baguette, boule…) ») ; plusieurs mots cherchés, tous dans
   la tête et l'un d'eux en tête : le plat lui-même (« curry de poulet » → « Poulet au curry… »). Une fiche où
   l'aliment n'est qu'un ingrédient (« Boeuf aux carottes », « Jus de carotte », « Profiterole avec glace… ») n'est
   jamais retenue. Aucune fiche avec tous les mots : on retire les derniers mots, le premier reste (« glace
   vanille » → une glace) ; les noms anglais des fiches ne servent que si aucun nom français ne convient.
2. Préférence Ciqual générique : Ciqual, puis USDA (génériques), puis Open Food Facts (seulement si aucun générique
   ne convient, avec la même règle d'aliment simple sur le nom du produit, et jamais pour un aliment dit cru).
3. État de préparation, demandé au modèle (`cuit`, `cru`, `boisson` : prête à boire, `autre` : ni cuit ni cru,
   comme le pain ou le fromage) ou lu dans le nom (« grillé », « vapeur », « cru ») : la fiche du même état
   d'abord ; sans état dit, la règle du catalogue (`recherche.py`) : cuit d'abord, sauf fruits et légumes (cru
   d'abord). Une forme qui n'est pas celle d'une assiette passe derrière (poudre, moulu, soluble, feuille,
   déshydraté, concentré, sec, à cuire…).
4. Tous les mots cherchés dans la tête avant une tête qui n'en a que le premier (« Huile d'olive vierge » avant
   « Huile combinée, mélange d'huile d'olive… »), puis le moins de mots en trop dans la tête (un ingrédient ajouté, « aux fruits », compte double ; une alternative
   après « ou », un nombre, « nature », « sans précision » ne comptent pas), puis les mots d'état dits (« au plat »,
   « brouillés »), les conserves et surgelés derrière, une fiche « (aliment moyen) » de Ciqual devant ses voisines,
   le nom le plus court.

Les mots se comparent au singulier et au masculin (« carottes » = « Carotte », « grec » = « grecque ») ; les exemples
entre parenthèses ne comptent que dans la tête (« Biscuit…, fourré aux fruits (ex : orange, cerise…) » n'est pas une
cerise) ; une forme entre parenthèses (« (à la farine T150) ») n'est pas la forme de l'aliment.

Rien de sûr (aucune fiche ne passe la règle 1) : None ; l'écran de vérification demande de choisir l'aliment, en un
toucher. Mesure sur le vrai catalogue : tests/noms_photo.py, tests/test_v6_correctifs.py (preuves :
/opt/data/merlin_data/preuves/lot-web-v6/correctifs_t_80e4c39d/) : 100 % sur les noms de réglage, 84 à 87 % sur des
noms neufs mesurés une fois. Limite connue : un ingrédient écrit après la première virgule (« …, nappée de chocolat »,
« …, au caramel ») ne pèse pas dans l'ordre des fiches.
"""
from __future__ import annotations

import re
from typing import Optional

from merlin_catalogue import stockage

from .recherche import _CRU, _CUIT, _VIDES, LOTS_GENERIQUES, douteuse

ETATS = ("cuit", "cru", "boisson", "autre")  # état de préparation demandé au modèle (reconnaissance.SCHEMA)
CUIT, CRU, SEC, BOISSON, AUTRE = "cuit", "cru", "sec", "boisson", "autre"

# mots d'état lus dans le nom reconnu (en plus de ceux de recherche.py) : ils disent l'état, pas l'aliment
_INDICES_CUIT = frozenset("vapeur four poche pochee poches pochees".split()) | _CUIT
_INDICES_CRU = _CRU
_SANS_ETAT = frozenset("rape rapee rapes rapees emince emincee eminces tranche tranches".split())
# fiche prête à boire (une boisson servie : café, thé, chocolat chaud reconstitué)
_BOISSON = re.compile(r"\b(prete? a boire|prets? a boire|infuse|infusee|reconstitue|reconstituee)\b")
# produit sec ou à cuire : pas l'état d'une assiette, sauf s'il est dit cuit (« Pâtes sèches, standard, cuites »)
_SEC = frozenset("sec seche secs seches precuit precuite precuits precuites".split())
_A_CUIRE = re.compile(r"\b(a cuire|pour cuisson)\b")
# formes qui ne sont pas un aliment d'assiette (poudre, grain moulu, feuille de thé…) : fortement derrière
_FORME_FORTE = frozenset(("poudre deshydrate deshydratee deshydrates deshydratees lyophilise lyophilisee concentre "
                          "concentree concentres concentrees moulu moulue soluble feuille feuilles sirop diluer "
                          "infantile bebe nourrisson nourrissons croissance flocon flocons fecule farine").split())
# conserves, surgelés, préemballés : un peu derrière
_FORME_DOUCE = frozenset(("appertise appertisee appertises appertisees surgele surgelee surgeles surgelees preemballe "
                          "preemballee preemballes preemballees egoutte egouttee egouttes egouttees semi conserve "
                          "allege allegee enrichi enrichie edulcorant edulcorants").split())
# mots de la tête qui ne changent pas l'aliment (pas comptés « en trop »), au singulier
_NEUTRES = frozenset(("nature standard san sel ajoute precision sur type aliment moyen fait maison environ minimum "
                      "mg tout").split())
# mots qui ouvrent un ingrédient ajouté dans une tête (« aux fruits », « avec glace », « fourré praliné »)
_INGREDIENT = frozenset("a au aux avec fourre fourree fourres fourrees fourrage pour".split())
# noms courants que Ciqual écrit autrement (texte normalisé, au singulier, sans mots vides) → (mots, état)
_SYNONYMES = (
    (re.compile(r"^pomme terre frite$"), "frite", None),
    (re.compile(r"^blanc poulet$"), "poulet filet", None),
    (re.compile(r"^escalope poulet$"), "poulet filet", None),
    (re.compile(r"^jambon blanc$"), "jambon", CUIT),
    (re.compile(r"^jambon paris$"), "jambon", CUIT),
    (re.compile(r"^coca(?: cola)?$"), "cola", None),
    (re.compile(r"^burger$"), "hamburger", None),
    (re.compile(r"^salade$"), "salade verte", None),
    (re.compile(r"^chip$"), "chip pomme terre", None),  # des chips : de pommes de terre, sauf si le nom dit autre
)
# morceaux (« filet de cabillaud », « pavé de saumon ») : l'aliment est le mot d'après
_MORCEAUX = frozenset("filet escalope cote pave tranche morceau do cuisse aile pilon dos".split())


def _norm(texte: Optional[str]) -> str:
    """Minuscules sans accents ; « pâté » reste distinct de « pâte » (sans accents, les deux s'écrivent « pate »)."""
    t = (texte or "").lower().replace("œ", "oe").replace("æ", "ae")
    t = re.sub(r"\bpâté(s?)\b", r"patee\1", t)
    return stockage.normaliser(t)


# féminins irréguliers ramenés au masculin, des deux côtés (« yaourt grec » = « Yaourt à la grecque »)
_FEMININS = {"grecque": "grec", "grecques": "grec", "blanche": "blanc", "blanches": "blanc", "fraiche": "frais",
             "fraiches": "frais", "douce": "doux", "douces": "doux", "longue": "long", "longues": "long"}


def singulier(m: str) -> str:
    """Forme comparée d'un mot (appliquée des deux côtés) : « carottes » = « carotte », « poireaux » = « poireau ».
    Un mot de 3 lettres ou moins ne bouge pas (« jus », « riz », « thé »)."""
    if m in _FEMININS:
        return _FEMININS[m]
    if len(m) > 4 and m.endswith(("eaux", "oux", "eux")):
        return m[:-1]
    if len(m) > 3 and m.endswith("s") and not m.endswith("ss"):
        return m[:-1]
    return m


def _mots(texte: str) -> list[str]:
    return [singulier(m) for m in re.findall(r"\w+", texte)]


def _neutre(m: str) -> bool:
    return m in _NEUTRES or m.isdigit()


class Fiche:
    """Ce qu'il faut savoir d'un nom de générique pour le rapprochement."""
    __slots__ = ("d", "tete", "tete_coeur", "poids_trop", "alts", "seg1", "paren", "tous", "etat", "forme", "forme_hors",
                 "moyen", "fl", "langue", "texte")

    def __init__(self, d: dict, nom: str, fl: bool, langue: int):
        texte = _norm(nom)
        self.d, self.fl, self.langue, self.texte = d, fl, langue, texte
        # exemples entre parenthèses : seulement ceux de la tête (« Pain blanc (par ex. : baguette…) ») ; ceux d'un
        # segment suivant disent un ingrédient (« Biscuit…, fourré aux fruits (ex : orange, cerise…) »)
        self.paren = set(_mots(" ".join(re.findall(r"\(([^)]*)\)", _premier_segment(texte)))))
        hors = re.sub(r"\([^)]*\)", " ", texte)
        bruts = [re.findall(r"\w+", s) for s in hors.split(",")]
        segments = [[singulier(m) for m in s if m not in _VIDES] for s in bruts]
        self.tete = segments[0] if segments else []
        self.tete_coeur = [m for m in self.tete if m not in _INDICES_CUIT and m not in _INDICES_CRU]
        # mots de la tête qui changent l'aliment, avec leur poids : 1, ou 2 après un ingrédient ajouté ; rien après
        # « ou » (une alternative : « Yaourt ou lait fermenté ») ; ni état, ni mot neutre
        self.poids_trop: dict[str, int] = {}
        poids, saute = 1, False
        for m in (bruts[0] if bruts else []):
            if m == "ou":  # « Yaourt ou lait fermenté » : le mot d'après est une autre façon de dire l'aliment
                saute = True
                continue
            if saute and m not in _VIDES:
                saute = False
                continue
            if m in _INGREDIENT:
                poids = 2
                continue
            s = singulier(m)
            if m in _VIDES or m in _INDICES_CUIT or m in _INDICES_CRU or _neutre(s):
                continue
            self.poids_trop[s] = max(poids, self.poids_trop.get(s, 0))
        # « Châtaigne ou marron », « Sandwich grec ou kebab » : chaque nom de la tête autour de « ou » est l'aliment
        self.alts: list[list[str]] = []
        if "ou" in (bruts[0] if bruts else []):
            part: list[str] = []
            for m in bruts[0] + ["ou"]:
                if m == "ou":
                    if part:
                        self.alts.append(part)
                    part = []
                elif m not in _VIDES:
                    part.append(singulier(m))
            if any(len(a) > 2 for a in self.alts):  # « Sauce au fromage pour risotto ou pâtes » : pas deux noms
                self.alts = []
        self.seg1 = segments[1] if len(segments) > 1 else []
        self.tous = set(_mots(texte))
        brut = set(re.findall(r"\w+", texte))
        if brut & _CRU:
            self.etat = CRU
        elif _BOISSON.search(texte):
            self.etat = BOISSON
        elif brut & _CUIT:
            self.etat = CUIT
        elif brut & _SEC or _A_CUIRE.search(texte):
            self.etat = SEC
        else:
            self.etat = AUTRE
        self.forme = brut
        # formes (poudre, farine…) hors parenthèses : « (à la farine T150) » précise le pain, ce n'en est pas la forme
        self.forme_hors = set(re.findall(r"\w+", hors))
        self.moyen = "aliment moyen" in texte or "sans precision" in texte or "tout type" in texte


def _premier_segment(texte: str) -> str:
    """Le texte jusqu'à la première virgule hors parenthèses (la tête, avec ses parenthèses)."""
    prof = 0
    for i, c in enumerate(texte):
        if c == "(":
            prof += 1
        elif c == ")":
            prof = max(0, prof - 1)
        elif c == "," and prof == 0:
            return texte[:i]
    return texte


def lire_requete(nom: str, etat: Optional[str]) -> tuple[list[str], Optional[str], set]:
    """(mots de l'aliment, état voulu, mots d'état dits) d'un nom reconnu. L'état dit dans le nom (« grillé ») passe
    devant celui du modèle quand celui-ci n'en dit pas (``autre`` ou rien)."""
    brut = re.findall(r"\w+", _norm(nom))
    dits = {m for m in brut if m in _INDICES_CUIT or m in _INDICES_CRU}
    mots = [singulier(m) for m in brut if m not in _VIDES and m not in _INDICES_CUIT and m not in _INDICES_CRU
            and m not in _SANS_ETAT]
    if not mots:  # le nom n'est qu'un mot d'état (« frites ») : c'est l'aliment
        mots = [singulier(m) for m in brut if m not in _VIDES]
        dits = set()
    voulu = etat if etat in ETATS else None
    texte = " ".join(mots)
    for motif, remplace, etat_syn in _SYNONYMES:
        if motif.match(texte):
            mots = remplace.split()
            voulu = etat_syn or voulu
            break
    if voulu in (None, AUTRE) and dits:
        voulu = CRU if dits & _INDICES_CRU else CUIT
    return mots, voulu, {singulier(m) for m in dits}


def _classe(f: Fiche, q: list[str]) -> Optional[int]:
    """0 : la tête contient tous les mots cherchés et commence par le premier ; 1 : la tête commence par l'aliment,
    les autres mots sont plus loin (« Poulet, filet… ») ; 2 : « Catégorie, aliment » ; 3 : exemple entre
    parenthèses ; 4 : plusieurs mots, tous dans la tête, l'un d'eux en tête (le plat lui-même) ; 5 : le second nom
    d'une tête « X ou Y » (« Châtaigne ou marron » pour « marron »), après les têtes qui commencent par l'aliment ;
    None : un ingrédient d'autre chose, ou absent. Les mots neutres cherchés (« nature ») ne décident pas de la classe."""
    coeur = [m for m in q if not _neutre(m)] or q
    qs = set(coeur)
    if not qs <= f.tous:
        return None
    debut = (f.tete_coeur[:1] or f.tete[:1])
    if debut == coeur[:1] or f.tete[:1] == coeur[:1]:
        if qs <= set(f.tete):
            return 0
        if qs <= set(f.tete) | set(f.seg1):  # « Poulet, filet… » ; pas « Escalope panée, …, dinde »
            return 1
    if _alt(f, coeur) is not None:  # le second nom d'une tête « X ou Y » (relecture t_c8ab9189, n1), après la tête
        return 5
    if len(f.tete) == 1 and f.seg1[:1] == coeur[:1] and qs <= set(f.seg1) | set(f.tete):
        return 2
    if coeur[0] in f.paren and qs <= f.paren | set(f.tete):
        return 3
    if len(coeur) > 1 and qs <= set(f.tete) and f.tete[:1] and f.tete[0] in qs:
        return 4
    return None


def _alt(f: Fiche, coeur: list[str]) -> Optional[list[str]]:
    """Le nom d'après « ou » de la tête qui commence par l'aliment cherché et contient tous ses mots, ou None."""
    for a in f.alts[1:]:
        if a[:1] == coeur[:1] and set(coeur) <= set(a):
            return a
    return None


def _penalite_etat(f: Fiche, voulu: Optional[str]) -> int:
    e = f.etat
    if voulu == CUIT:
        return {CUIT: 0, AUTRE: 1, BOISSON: 1}.get(e, 2)
    if voulu == CRU:
        return {CRU: 0, AUTRE: 1}.get(e, 2)
    if voulu == BOISSON:
        return {BOISSON: 0, AUTRE: 1}.get(e, 2)
    if voulu == AUTRE:  # ni cuit ni cru (pain, fromage, beurre)
        return {AUTRE: 0, CUIT: 1, BOISSON: 1, CRU: 1 if f.fl else 2}.get(e, 2)
    if f.fl:  # règle du catalogue : fruits et légumes, cru d'abord
        return {CRU: 0, AUTRE: 1, CUIT: 1, BOISSON: 1}.get(e, 2)
    return {CUIT: 0, AUTRE: 1, BOISSON: 1}.get(e, 2)  # le reste : cuit d'abord


def _lemme(m: str) -> str:
    """« rôties », « rôtis » et « rôti » se comparent ensemble (mots d'état)."""
    m = m.rstrip("s")
    return m[:-1] if len(m) > 4 and m.endswith("e") else m


def _cle(f: Fiche, classe: int, q: list[str], voulu: Optional[str], dits: set) -> tuple:
    """Ordre des fiches (plus petit d'abord). L'état contraire (cru pour un plat cuit, sec ou en poudre pour une
    boisson) écarte tôt ; un état seulement neutre (« Crêpe, nature » pour une crêpe dite cuite) ne départage qu'après
    les mots en trop : la crêpe nature passe devant la crêpe béchamel-champignon « cuite »."""
    qs = set(q)
    forte = len((f.forme_hors - qs) & _FORME_FORTE)
    douce = len((f.forme_hors - qs) & _FORME_DOUCE)
    en_trop = sum(p for m, p in f.poids_trop.items() if m not in qs)
    if classe == 5:  # « X ou Y » cherché par Y : seuls les mots de Y comptent
        en_trop = sum(1 for m in _alt(f, [m for m in q if not _neutre(m)] or q) if m not in qs and not _neutre(m))
    neutres_dits = len({m for m in q if _neutre(m)} & f.tous)
    etats_dits = len({_lemme(m) for m in dits} & {_lemme(m) for m in f.forme})
    pen = _penalite_etat(f, voulu)
    return (0 if classe in (0, 1, 2, 4, 5) else 1, pen == 2, f.d.get("rang", 9), forte, classe, en_trop, pen,
            -etats_dits - neutres_dits, douce, 0 if f.moyen else 1, len(f.tous), len(f.texte))


class Rapprocheur:
    """Index des génériques du catalogue (Ciqual, USDA), construit une fois : mot (au singulier) → fiches."""

    def __init__(self, catalogue):
        self.catalogue = catalogue
        self.fiches: list[Fiche] = []
        self.index: dict[str, set[int]] = {}
        noms = getattr(catalogue, "noms_generiques", None) or [(g[0].get("nom"), None) for g in catalogue.generiques]
        for (d, _fr, _en, _efr, _een, fl), (nom_fr, nom_en) in zip(catalogue.generiques, noms):
            for langue, nom in ((0, nom_fr), (1, nom_en)):
                if not nom:
                    continue
                f = Fiche(d, nom, fl, langue)
                i = len(self.fiches)
                self.fiches.append(f)
                for m in f.tous:
                    self.index.setdefault(m, set()).add(i)

    def _notes(self, q: list[str], voulu: Optional[str], dits: set) -> list[tuple]:
        ids = None
        for m in set(q):
            s = self.index.get(m, set())
            ids = s if ids is None else ids & s
        notes = []
        for i in ids or ():
            f = self.fiches[i]
            c = _classe(f, q)
            if c is not None and f.d.get("energie_kcal") is not None:
                notes.append((f.langue, _cle(f, c, q, voulu, dits), f.d["cle"], f.d))
        if any(n[0] == 0 for n in notes):  # un nom français convient : les noms anglais ne servent pas
            notes = [n for n in notes if n[0] == 0]
        notes.sort(key=lambda x: (x[1], x[2]))
        return notes

    def candidats(self, nom: str, etat: Optional[str] = None, n: int = 5) -> list[dict]:
        """Les ``n`` meilleures fiches génériques pour un nom reconnu, dans l'ordre (vide : rien de sûr)."""
        q, voulu, dits = lire_requete(nom, etat)
        notes = []
        while q and not notes:
            notes = self._notes(q, voulu, dits)
            if len(q) == 1 or q[0] in _MORCEAUX:
                break
            q = q[:-1]  # rien avec tous les mots : le premier (l'aliment) reste
        if not notes and len(lire_requete(nom, etat)[0]) > 1:
            # « filet de cabillaud » : aucune fiche n'a les deux mots ; le morceau s'en va, l'aliment reste
            q0 = [m for m in lire_requete(nom, etat)[0] if m not in _MORCEAUX]
            if q0:
                notes = self._notes(q0, voulu, dits)
        out, vus = [], set()
        for _, _, cle, d in notes:
            if cle not in vus:
                vus.add(cle)
                out.append(d)
            if len(out) == n:
                break
        return out

    def rapprocher(self, nom: str, etat: Optional[str] = None) -> Optional[dict]:
        """La fiche qui compte pour un aliment reconnu : un générique (Ciqual, puis USDA) qui a cet aliment pour
        aliment principal, dans l'état dit ; sinon un produit d'Open Food Facts dont le nom commence par l'aliment ;
        sinon None (« À choisir »)."""
        meilleurs = self.candidats(nom, etat, 1)
        if meilleurs:
            return meilleurs[0]
        q, voulu, _ = lire_requete(nom, etat)
        if not q or voulu == CRU:  # un aliment cru (fruit, légume) n'est pas un produit emballé : « À choisir »
            return None
        for d in self.catalogue.chercher(" ".join(q), 30):
            if d.get("lot") in LOTS_GENERIQUES or d.get("energie_kcal") is None or douteuse(d):
                continue
            tete = [singulier(m) for m in re.findall(r"\w+", re.split(r"[,(]", _norm(d.get("nom")), maxsplit=1)[0])
                    if m not in _VIDES]
            if tete[:1] == q[:1] and set(q) <= set(tete) and len(tete) - len(set(q)) <= 2:
                return d
        return None
