# Merlin — architecture

Un compteur de calories, seulement, simplement. Ce document fixe l'architecture
cible (version 1, 26/11/2026). Toute évolution passe par une note de décision.

## Principes

1. **Le calcul ne passe jamais par un modèle d'IA.** L'IA reconnaît (photo, voix,
   texte libre) et propose ; le moteur calcule à partir de valeurs sourcées.
2. **Chaque aliment a une source citée** (Ciqual, USDA, Open Food Facts) et une
   licence. Pas de saisie libre dans le catalogue commun.
3. **Un seul cœur métier, plusieurs portes** : l'appli iOS (API REST) et les
   assistants (serveur MCP) appellent les mêmes services.
4. **Le catalogue est reconstructible** : il se régénère des fichiers officiels
   par un pipeline déterministe, versionné, avec empreintes des fichiers.
5. **Rien ne s'écrit chez l'utilisateur sans confirmation** quand la demande
   vient d'un assistant ; aucun outil de suppression n'est exposé aux assistants.

## Vue d'ensemble

```
 iPhone (SwiftUI)          Apple Watch           Jarvis / Claude / ChatGPT
   │  HealthKit ◄──────────────┘                         │
   │ REST + JWT                                          │ MCP (HTTP streamable) + OAuth 2.1
   ▼                                                     ▼
 ┌──────────────────────────── merlin-api (Python) ─────────────────────────┐
 │  adaptateur REST (FastAPI)            adaptateur MCP (SDK MCP officiel)   │
 │  ───────────────────────── services métier ───────────────────────────── │
 │  catalogue · journal · objectifs · moteur de calcul · reconnaissance     │
 └──────────────┬──────────────────────────────┬────────────────────────────┘
                │                              │
        PostgreSQL 17                   modèle de vision (photo → liste
   schéma `catalogue` (lecture)         {aliment, grammes, confiance})
   schéma `app` (données perso, RLS)
                ▲
   pipeline `catalogue/` (Ciqual, USDA, OFF) — lot par lot, remplaçable
```

## Composants

| Composant | Techno | Pourquoi |
|---|---|---|
| Appli iPhone | Swift 6, SwiftUI, SwiftData (cache hors ligne) | HealthKit et l'Apple Watch n'existent qu'en natif |
| Appli Watch | watchOS, SwiftUI | ajout rapide, reste du jour en complication |
| API | Python 3.13, FastAPI, Pydantic 2, SQLAlchemy 2, Alembic | même langage que le pipeline ; typage fort |
| Base | PostgreSQL 17 + `pg_trgm` + `unaccent` + plein texte FR/EN | 5 M de produits tiennent sans moteur à part |
| Recherche | Postgres (plein texte + trigrammes), classement par source | passage à Typesense seulement si p95 > 100 ms mesuré |
| Serveur MCP | SDK MCP officiel, transport HTTP streamable, OAuth 2.1 + PKCE | format des connecteurs Claude et ChatGPT ; Jarvis s'y branche aussi |
| Authentification | Sign in with Apple, Google (OIDC) → jetons Merlin (accès court, rafraîchissement) | Apple impose son bouton dès qu'il y a Google |
| Reconnaissance | appel serveur à un modèle de vision, sortie JSON validée par schéma | le modèle reconnaît, le catalogue chiffre |
| Calcul | module pur, sans E/S : Mifflin-St Jeor × coefficient d'activité, consigne de Meddy du 26/11 ; dépense adaptative abandonnée sauf demande | testable à 100 % |

## Données

- **`catalogue.aliment`** : une ligne par aliment et par source (`cle = source:id`),
  valeurs pour 100 g, `rang_source` (Ciqual 0, USDA 1, OFF 2), licence, version.
  Rechargement par lot (`ciqual`, `usda_foundation`, `usda_sr_legacy`,
  `usda_branded`, `off`) sans toucher aux autres.
- **`app.*`** : utilisateurs, objectifs, journal (aliment, grammes, repas, horodatage,
  origine : appli, photo, voix, MCP), pesées, recettes. Sécurité au niveau des
  lignes (RLS) par utilisateur. Une ligne de journal **copie** les valeurs de
  l'aliment au moment de l'ajout : un rechargement du catalogue ne réécrit pas le passé.
- Valeur absente = `NULL`, jamais 0. Les conventions de lecture (`traces`, `< x`)
  sont dans `catalogue/merlin_catalogue/valeurs.py` et testées.

## Sources et licences

| Source | Volume | Licence | Obligation |
|---|---|---|---|
| Ciqual 2025 (Anses) | 3 484 aliments | Licence Ouverte Etalab 2.0 | citer l'Anses |
| USDA FoodData Central | ~8 200 génériques + ~450 000 produits de marque | CC0 1.0 | aucune (citation conseillée) |
| Open Food Facts | plusieurs millions de produits | ODbL 1.0 / DbCL 1.0 | citer OFF ; une base dérivée **diffusée** reste sous ODbL |

## Web app (lot web, 26/11/2026)

Livrable iPhone immédiat, avant l'appli native. Écart assumé à la cible ci-dessus, à
résorber au lot 3 : Python standard (pas de FastAPI), SQLite (pas de PostgreSQL), compte Google
facultatif (lot web v2 : seule dépendance, PyJWT + cryptography, pour vérifier les jetons).

```
 iPhone (Safari, écran d'accueil)
   │ https://merlin-vps.tailcb3ca1.ts.net  (Tailscale, réseau privé seulement)
   ▼
 tailscale serve ──► http://127.0.0.1:8740  merlin_web (ThreadingHTTPServer)
                         │  calcul.py      cible du jour (module pur)
                         │  recherche.py   catalogue.db en lecture seule (WAL, query_only)
                         │  portions.py    portions.db (portions usuelles OFF et USDA), lecture seule, facultatif
                         │  moments.py     moments à fêter ou signaler, au passage d'un seuil (module pur)
                         │  donnees.py     merlin.db : profil, brouillon, pesées, journal, comptes,
                         │                 sessions (WAL, user_id)
                         │  comptes.py     vérification des jetons Google (PyJWT + cryptography)
                         │  export.py      CSV (Excel français) et .xlsx (zip + SpreadsheetML)
                         └  static/        écrans, police, jetons de couleur, traits, papier, manifest,
                                           service worker, lecteur-code.js + vendor/zxing (scan sans BarcodeDetector)
 lancement en service : web/scripts/lancer.sh → --env /opt/data/.config/merlin/web.env (lu, jamais exécuté)
```

- **Calcul** : MB Mifflin-St Jeor × coefficient d'activité (1,2 à 1,9, convention d'usage
  courant) ; déficit borné à 1 % du poids par semaine (7 700 kcal/kg) ; arrondi à l'affichage seulement.
- **Recherche** : génériques (Ciqual, USDA Foundation, SR Legacy) en mémoire ; produits de marque par
  FTS5 (budget 3 s) : d'abord les OFF vendus en France avec marque et calories, lus dans l'ordre de
  pertinence et regroupés par produit (nom + marque) jusqu'à 60 produits distincts, 6 fiches chacun ;
  si cette requête dépasse sa part du budget, une requête de secours sans classement ; puis, s'ils ne
  suffisent pas, les 400 plus pertinents de toutes sources. Classement OFF vendus en France, USDA
  Branded, autres OFF ; un produit n'apparaît qu'une fois, avec sa fiche la plus juste ; derrière : les
  fiches sans marque, et celles dont les macros manquent ou contredisent les calories (un vrai 0 kcal à
  0 g de macros, comme l'eau, reste devant) ; mot de 2 lettres en mot entier. Pour un seul mot, les
  génériques cuits d'un même aliment passent devant le cru et le fumé (test d'interface du 26/11), sauf
  les fruits et légumes (groupe Ciqual « fruits, légumes, légumineuses et oléagineux », groupes USDA des
  légumes et des fruits) : le cru passe devant (décision de Meddy du 26/11). La règle se lit fiche par
  fiche : sous une même tête, les fruits et légumes se classent entre eux, les autres fiches entre elles
  (« lentils » : la lentille germée, légume USDA, ne fait pas remonter « Lentils, raw », légumineuse
  sèche ; les lentilles cuites restent en tête). Classement des marques
  coupé par le budget avant la lecture des fréquences : ordre par longueur seule, dit partiel. Mesure
  du 26/11 au soir sur 4,8 M d'aliments, 14 requêtes : à froid strict 58 à 235 ms (contre 0,5 à 2,2 s
  avant : longueurs bm25 lues une fois au démarrage, jointure par clé évitée), à chaud 8 à 56 ms ;
  `tests/test_recherche_vitesse.py` sur le vrai catalogue (sauté sans lui). Pendant la frappe, l'écran
  montre des lignes fantômes.
- **Portions usuelles** : `portions.db`, construite à part depuis les fichiers bruts (`python -m
  merlin_catalogue portions`, OFF `serving_size`, USDA `servingSize` et `foodPortions` ; Ciqual n'en
  donne pas) ; `/api/aliment` et `/api/code` rendent les portions dans l'unité de l'aliment et la
  dernière quantité notée par l'utilisateur. Le catalogue étant tout en base `100g`, les portions en ml
  (boissons) ne s'affichent pas ; un libellé avec un chevron (`<`, `>`) est écarté à la construction.
- **Journal** : une ligne copie nom, source, licence, version et valeurs pour 100 g au moment de l'ajout.
- **Navigation** (lot web v2, étendue le 27/11, carte `t_2bfb73d1`) : une entrée d'historique par écran,
  onglets compris, qui garde le jour et le repas affichés ; le bouton « ‹ Retour » (sur chaque écran, caché
  seulement quand rien n'est derrière), le balayage depuis le bord gauche et le retour du système passent
  tous par `history.back()` ; un écran qui ne peut pas être rouvert après un rechargement (quantité sans
  aliment…) retombe sur son parent. Une entrée « garde » sous le premier écran (`{garde: 1}`) : le retour
  du système y arrive et revient aussitôt (`history.forward()`), l'appli ne se quitte pas par le retour.
  La feuille « Comment Merlin calcule » a son entrée (`couche`) : le retour la ferme sans quitter l'écran ;
  « Fermer », le voile ou Échap retirent cette entrée. Après un ajout, « C'est noté » prend la place de la
  recherche et de la quantité dans l'historique, juste au-dessus de l'écran d'où l'ajout est parti
  (`history.go` puis `pushState`). Ce qui est en cours de saisie vit dans la page et revient au retour :
  texte tapé dans le réglage, quantité et repas d'un aliment (même clé d'ajout), filtres de l'export ;
  Mes infos enregistre la valeur tapée à la sortie du champ, faite avant que l'écran ne se cache.
- **Borne de l'historique** (relecture `t_b8039a3d`, I1) : un onglet garde au plus 50 entrées dans Chromium
  (`kMaxSessionHistoryEntries`, `third_party/blink/public/common/history/session_history_constants.h`) et
  Firefox (`browser.sessionhistory.max_entries`, MozillaWiki « Firefox/session restore »), 100 dans WebKit
  (`DefaultCapacity`, `Source/WebKit/UIProcess/WebBackForwardList.cpp`) ; au-delà, le navigateur élague les
  plus vieilles (Chromium : la plus vieille entrée « sautable » d'abord, `PruneOldestSkippableEntryIfFull`
  dans `navigation_controller_impl.cc`, donc la garde), et un `history.go` hors de l'historique ne fait rien
  (MDN, `History.go()`). Sans borne, la position notée dépassait l'historique réel : rechargement sur une page
  vide, passage de minuit sans effet, « ‹ » sans effet au fond de la pile. Borne retenue : **40 écrans
  empilés au plus au-dessus du premier** (`PROFONDEUR`), soit 43 entrées vivantes au plus (la garde, 41
  écrans, la feuille). À la borne, `refaitPile` refait la pile sur-le-champ, sans traversée : l'entrée
  courante devient une nouvelle garde, puis viennent le premier écran et les **20 derniers** (`DERNIERS`, le
  nouveau compris), renumérotés ; l'écran d'où part un ajout en cours suit. Chaque entrée porte l'`ancre` de
  sa pile : une entrée d'une pile laissée derrière (sous une garde refaite, ou écrite par une version
  d'avant sans ancre), atteinte par la liste de l'historique du navigateur, devient la garde d'une pile
  neuve (`reancre`) ; au lancement, une entrée sans ancre ou hors de la borne vaut une page neuve. Ces
  entrées laissées derrière sont hors de portée du retour (la garde renvoie en avant) et les premières
  élaguées. Non mesuré sur WebKit (pas de Safari ici) : la borne tient sous son plafond de 100.
- **Brouillon du réglage** (relecture `t_b8039a3d`, m1) : une question atteinte s'écrit au brouillon
  pendant un réglage en cours (premier réglage, « Refaire le réglage », réglage repris au lancement) ; un
  réglage fini qu'on ne fait que retraverser par le retour n'en écrit pas. Une valeur changée en chemin
  (champ, curseur, autre choix) s'écrit et rouvre le réglage ; un choix refait à l'identique ne compte pas.
- **Sauvegarde** : rien ne vit seulement dans la page. Le brouillon du réglage, le profil, les pesées
  et le journal sont écrits à chaque changement ; un ajout porte une clé tirée par le téléphone
  (`journal.id_client`, unique par utilisateur) : un réessai après une réponse perdue rend la même ligne,
  mise aux valeurs du dernier envoi (409 si la clé sert déjà à un autre aliment). Une pesée est datée du
  jour du téléphone ; le même poids le même jour ne fait pas de doublon. Dans « Mes infos », chaque champ
  s'enregistre à sa sortie, jugée contre la valeur enregistrée (pas par l'événement `change`, qu'une
  valeur posée par script ne déclenche pas) : changé, un envoi ; vidé (« × » ou retour arrière) puis
  quitté, la valeur enregistrée revient et rien n'est envoyé ; le même poids ressaisi (une frappe depuis
  le focus : le pavé décimal de l'iPhone n'a pas de touche Entrée) ou validé par Entrée note la pesée du
  jour ; un focus sans frappe n'écrit rien. Pendant un appui sur « × », la sortie attend le clic ; un
  appui sans clic (doigt qui glisse, défilement) lève l'attente. Version
  du schéma dans `PRAGMA user_version` (4) : une base plus récente que le code est refusée, jamais rétrogradée.
- **Accès** : écoute sur la boucle locale ; hôtes autorisés (contre le rebinding DNS), Origin vérifié
  et JSON obligatoire en écriture ; CSP sans script ni style en ligne. Deux modes : sans compte
  (utilisateur 1, protégé par le réseau privé Tailscale) ou compte Google si `MERLIN_GOOGLE_CLIENT_ID`
  **et** `MERLIN_GOOGLE_PROPRIETAIRE` sont posés (le serveur refuse de démarrer avec le premier seul) :
  Google poste l'ID token sur `/connexion/google` (mode redirect, qui marche dans une PWA plein écran) ;
  le serveur vérifie la signature RS256 (clés `oauth2/v3/certs` en cache), `aud`, `iss`, `exp`,
  `email_verified`, une adresse permise (propriétaire ou `MERLIN_GOOGLE_EMAILS`), le nonce, obligatoire,
  qu'il a émis (signé HMAC avec son heure, à usage unique) et le double cookie CSRF de Google ; seul
  `sub` identifie le compte, et seule l'adresse du propriétaire reprend l'utilisateur 1 ; session par
  cookie `__Host-merlin` (empreinte SHA-256 en base, 90 jours) ; toute l'API exige la session ; la CSP
  ne s'ouvre aux domaines de Google que dans ce mode. La page servie hors session y ajoute
  `style-src 'unsafe-inline'`, que le vrai script `gsi/client` exige pour son bouton (elle n'affiche
  aucune donnée) ; la page servie en session reste stricte, d'où un rechargement complet de la page
  quand la session commence ou finit. L'écran de connexion le vérifie lui-même à son entrée, quel que
  soit le chemin qui y mène (retour du système, copie hors ligne du service worker) : il pose un
  attribut `style` par `setAttribute` (bloqué par la CSP stricte, contrairement à `element.style`) ;
  bloqué, la page est rechargée hors session une seule fois (`/?recharge=1`), puis un message et un
  bouton « Recharger » remplacent le bouton de Google, sans boucle quand le réseau manque.
- **Export** : CSV pour Excel français (BOM, `;`, virgule décimale, CRLF ; un texte tiers commençant par
  `= + - @`, une tabulation, un retour ou un saut de ligne, ou leur forme pleine chasse, est neutralisé,
  OWASP « CSV Injection » ; identifiant de source en `="…"`, lu en texte par Excel) et `.xlsx` écrit à la
  main (ECMA-376 : feuilles Journal et Pesées, volet figé, filtre auto, dates et heures en vraies valeurs,
  nombres exacts au format `0.0`, jamais de formule).
- **Logo** : servi tel quel depuis `design/Merlin_Logo.svg` (aucune copie) ; icônes PNG rendues du
  fichier par Chromium (`web/outils/icones.py`).
- **Illustrations** : dessins originaux au trait, jamais tirés du logo. Ceux du réglage sont dans
  `index.html` ; « Merlin a faim » (repas vide, 27/11) est un fichier à part,
  `web/static/illustrations/merlin_faim.svg`, sans couleur écrite (`currentColor` et classes peintes par
  les jetons d'`app.css`), lu par `fetch` et posé dans la page après retrait de tout script, style, lien ou
  gestionnaire d'événement (CSP stricte inchangée).
- **Hors ligne** : le service worker garde la coquille ; les données ne sont jamais en cache.
- **Direction artistique v3** (Meddy, 26/11) : 80 % nuit, crème et violet, 20 % de signal (menthe pour un
  résultat, doré pour un événement, corail pour un dépassement, bleu clair pour l'information). Chaque
  couleur est un jeton de `:root` (`app.css`), jamais écrite ailleurs ; le texte blanc ne se pose que sur
  le violet ; un mot ou un pictogramme accompagne toujours la couleur (WCAG 1.4.1). Les tests recalculent
  le tableau de contrastes et mesurent chaque texte affiché contre son fond réel.
- **Moments** : le serveur décide (`moments.py`, au passage d'un seuil, une fois ; un réessai d'ajout n'en
  rend aucun), l'appli montre : carte qui se pose < 2 s, toucher pour passer, même phrase dans une zone
  lue par VoiceOver ; « réduire les animations » coupe cartes et particules, l'information reste (anneau,
  badge, bandeau). Bilan du lundi : `/api/bilan?lundi=`, vu une fois par lundi.
- **Guidage** (test d'interface du 26/11) : aucune valeur inventée au réglage (exemples en gris aux
  couleurs des jetons, lisibles ; le curseur d'un champ vide n'annonce pas de valeur), aide sous les
  champs, bouton « Effacer » dans chaque champ, dates de l'export comprises, qui garde le focus et
  n'enregistre rien, invitation quand la journée est vide, trois bulles à la première ouverture (elles
  ne bloquent aucun toucher, passent aussi par Entrée, Échap ou Espace, et sont lues dans la zone
  vivante polie), une seule action principale par écran.
- **Scan** : caméra arrière (`facingMode: ideal environment`) ; `BarcodeDetector` s'il existe, sinon
  `lecteur-code.js` + `@zxing/library` 0.23.0 servie en local (CSP `'self'`, empreinte SRI), chargés à
  l'ouverture du scan ; repli sur la saisie si la caméra est refusée.

## Sécurité

- Données de santé : chiffrement au repos et en transit, journal d'accès,
  export et suppression du compte par l'utilisateur (RGPD).
- Jetons MCP à portée limitée (`lire`, `ajouter`) ; ajout soumis à confirmation.
- Secrets hors dépôt (variables d'environnement, coffre) ; aucune clé dans le code.
- Toute dépendance passe par OSV-Scanner et `failles porte` avant d'entrer.

## Lots

| Lot | Contenu | État |
|---|---|---|
| 1 | Catalogue : connecteurs Ciqual, USDA, OFF, contrôles, base locale, recherche | en cours |
| 2 | Moteur de calcul : Mifflin-St Jeor × coefficient d'activité, consigne de Meddy du 26/11 ; dépense adaptative abandonnée sauf demande | première version dans le lot web (`web/merlin_web/calcul.py`) |
| 3 | API + PostgreSQL + authentification | à faire |
| 4 | Serveur MCP + OAuth 2.1 | à faire |
| web | Web app installable (PWA) sur l'iPhone, en attendant le lot 5 : voir « Web app » ci-dessous | fait le 26/11 ; v2 (retour, sauvegarde, compte Google, export, effets) fusionnée ; correctifs de sa relecture (N1 à N3, m1 à m12, Q4) approuvés ; v3 en service (b0c2286) ; correctifs de sa relecture (branche `correctifs-v3`) puis retour partout, « C'est noté » qui invite et « Merlin a faim » (branche `retour-v3`, 27/11) en relecture |
| 5 | Appli iPhone (maquette v3) | à faire, sur le Mac (Xcode) |
| 6 | HealthKit, Apple Watch | à faire, sur le Mac |
| 7 | Photo et voix | à faire |
| 8 | Import de l'historique MyFitnessPal (export RGPD) | à faire |
| 9 | Déploiement, sauvegardes, supervision | à faire, après choix de l'hébergement |
