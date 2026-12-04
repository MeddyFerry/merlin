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
                         │  service.py     journal(du, au) : chaque jour d'une période (lot web v5), pour
                         │                 l'API, l'export et le serveur MCP (lot 4)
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
  du schéma dans `PRAGMA user_version` (6 depuis le lot web v5) : une base plus récente que le code est refusée,
  jamais rétrogradée.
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
  main (ECMA-376 : feuilles Journal, Pesées et Jours (lot web v5), volet figé, filtre auto, dates et heures en
  vraies valeurs, nombres exacts au format `0.0`, jamais de formule).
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

### Lot web v4 (Meddy, 27/11) : reprendre un repas, hub du jour, poids, pont Apple Santé

- **Repas à reprendre** (`merlin_web/repas.py`, module pur) : un repas = les lignes d'un jour et d'un moment ;
  deux repas sont « les mêmes » s'ils ont le même ensemble d'aliments (clés), quelles que soient les
  quantités. `GET /api/repas/suggestions?jour=&repas=` rend `hier` (le même moment la veille), `recents`
  (5 derniers repas distincts mangés, sur 60 jours, jamais un repas à venir), `habituels` (ensemble d'au
  moins 2 aliments mangé au moins 2 fois sur 30 jours, quantités moyennes par aliment) et `vide` ; chaque
  ensemble n'apparaît qu'une fois (hier, puis récents, puis habituels). `POST /api/journal` rend en plus
  `habitude` : après le premier aliment d'un repas, le reste du meilleur habituel qui le contient.
- **Copies** : `POST /api/repas/copier {lignes: [{id, quantite}], vers: [{jour, repas}], lot}` recopie les
  valeurs enregistrées des lignes sources (nom, source, licence, version, valeurs pour 100 g ; colonne
  `copie_de`), jamais celles du catalogue du jour ; 40 lignes et 14 repas au plus, 13 jours devant au plus
  (le dimanche de la semaine prochaine, vu d'un lundi) ; jamais un repas sur lui-même ; `lot` (clé tirée
  par le téléphone, comme `id_client`) : un réessai rend les lignes déjà copiées. Les moments ne se jouent
  que pour aujourd'hui. Annulation : `POST /api/journal/retirer {ids}` (lignes de cet utilisateur seulement).
  Un identifiant hors des entiers de SQLite (±2^63) ou une quantité géante : 400, jamais 500 (relecture v4, m3).
  Côté appli (relecture v4, I1 et I2), **un geste = une copie** : pendant l'appel, le bouton touché (« Ajouter
  au midi », la carte, « Compléter », « Copier ») est coupé et tout autre geste de copie est ignoré
  (`uneCopie`) ; la clé de lot reste celle de la copie en cours (mêmes lignes, mêmes repas visés,
  `etat.lotCopie`) jusqu'à sa réussite : après une réponse perdue, le nouvel essai rend les lignes déjà
  copiées, et l'écran dit « la copie est peut-être faite », jamais « rien n'est copié ». Une copie réussie qui
  quitte son écran (« Copier » revient au repas au popstate) garde le verrou et son bouton coupé jusqu'au
  changement d'écran (`copieQuitte`, libéré par `afficher` ; relecture `t_1a4091cb`, n1) ; si « ‹ Retour » a été
  touché pendant l'appel, aucun retour de plus : le bandeau se pose sur l'écran affiché, le jour se relit (n2 ;
  sur ce chemin seulement, le bandeau arrive sur un écran déjà affiché et pousse ses lignes de sa hauteur). « Annuler » de
  « C'est noté » ne retire de sa liste que ce qui a été retiré (m9). Résumé de « Copier vers… » : les jours
  cochés, « du … au … » seulement pour trois jours ou plus qui se suivent ; « Demain », coché par défaut,
  laisse la place au premier jour coché à la main (m7).
- **Hub du jour** : `/api/jour` rend aussi `lipides_g`, `glucides_g`, leurs cibles, `macros` (état de chaque
  pastille), `sante` (jour reçu d'Apple Santé), `sante_reliee`, `poids` (pesée du jour, dernière pesée).
  Cibles : depuis le lot web v5, voir plus bas (lipides 1 g/kg de poids visé, réglables) ; en v4, lipides à 35 %
  de la cible du jour, bas de l'intervalle de 35 à 40 % de l'apport énergétique de l'Anses (« Actualisation des
  repères du PNNS : élaboration des références nutritionnelles », décembre 2016), gardé en repli sans poids
  visé ; glucides : le reste, après protéines (4 kcal/g) et lipides (9 kcal/g). États (`moments.etat_macro`) :
  protéines « atteinte » dès 100 % (règle v3) ; lipides et glucides « atteinte » de 90 à 110 %, « au_dela »
  au-dessus, sans reproche. Pastilles dessinées (pictogrammes SVG faits main, pas d'emoji) ; fond crème,
  remplissage teinté (lavande pour les macros, doré pour la dépense, orangé `--orange` pour les pas, bleu
  clair pour le poids, menthe à l'atteinte), texte nuit seulement (`tests/test_v4_couleurs.py`) ; vide :
  « — » sur la nuit, et l'invitation (« relier Apple Santé », « touche pour peser » ; sur un jour passé,
  « voir mon poids » : la pesée de l'écran Poids se note pour aujourd'hui, relecture v4, m6). Jusqu'à 400 px de
  large, pastilles resserrées (marge 6 px, valeur 13,5 px, nom 10,5 px) : « 201 / 139 g » et la coche tiennent
  à 375 px (m1). Au premier affichage
  d'un jour, chiffres qui montent et remplissage (0,6 et 0,7 s), scintillement d'une cible atteinte une
  fois par jour et par lancement ; rien avec « réduire les animations ».
- **Poids** (`merlin_web/poids.py`, module pur ; `GET /api/poids?jours=30|90`) : une valeur par jour (la
  dernière) ; moyenne des 7 derniers jours et tendance contre les 7 d'avant (rien sans pesée dans l'une des
  deux) ; progression depuis la première pesée vers le poids visé (« −3,4 kg sur −10 »), sauf pour
  « garder ». La pesée passe par `POST /api/pesees` : le jalon doré de chaque kilo est celui de la v3. Une
  pesée tapée pendant le chargement de l'écran n'est pas remplacée par les données qui arrivent ensuite ; seule la
  réponse de la dernière lecture partie s'affiche (`lecturePoids`) : une lecture plus ancienne, livrée après la
  relecture qui suit « Noter », ne remet pas l'ancien poids.
- **Pont Apple Santé** (`merlin_web/sante.py`, module pur ; `POST /api/sante`) : une web app ne lit pas
  HealthKit, l'iPhone envoie (Health Auto Export, export « REST API », JSON v2, ou un raccourci iOS ;
  formats et sources dans le README). Authentification par `Authorization: Bearer <jeton>` seulement :
  jeton de 32 octets (`secrets.token_urlsafe`), montré une fois, gardé haché (SHA-256, `sante_jeton`),
  un par utilisateur, remplaçable et révocable (`POST`/`DELETE /api/sante/jeton`, avec la session) ; le
  cookie de session n'ouvre jamais `POST /api/sante`. Corps de 1 Mio au plus, refusé sur `Content-Length`
  avant lecture (413) ; 50 000 points et 400 jours au plus par envoi. Fusion : un champ reçu remplace le
  même champ du même jour reçu avant (`sante_jour`) ; le poids devient la pesée du jour (`pesee.origine =
  'sante'`), une seule par jour, sauf si une pesée manuelle existe ce jour-là (elle prime, et une pesée
  manuelle notée après efface celle de Santé, comme un réglage refait qui change le poids, relecture v4, m5) ;
  dernière réception gardée (`sante_reception`, avec les en-têtes `automation-period` et
  `automation-aggregation` de Health Auto Export). Format simple : l'unité écrite est lue et convertie (kcal,
  kJ ; kg, lb, g ; pas), une autre est écartée et comptée ; un entier géant est écarté, jamais une erreur
  interne (relecture v4, m3 et m4).
- Schéma : version 5 (`pesee.origine`, `journal.copie_de`, `sante_jour`, `sante_jeton`, `sante_reception`).
- Écrans ajoutés : `copie` (copier vers…), `balance` (Poids ; `poids` reste la question du réglage),
  `sante` (Apple Santé) ; bandeau `#toast` d'annulation d'une copie, posé dans l'écran sous le titre quand il
  s'affiche (`montreToast`) : il ne couvre ni « ‹ Retour », ni le titre, ni une action du bas (relecture v4,
  I3). À la fin de son délai (`cacheToast`), il s'efface en gardant sa place (classe `parti`, `visibility:hidden`)
  tant que l'écran reste affiché, et « Copie annulée » garde la hauteur du bandeau qu'il remplace : les lignes ne
  bougent pas sous le doigt ; bandeau et place partent au changement d'écran (`retireToast` ; relecture
  `t_1a4091cb`, n3). Coquille hors ligne `merlin-coquille-v7` (lot web v4 réuni à la borne de l'historique de `retour-v3`).
  Jusqu'à 960 px de haut, les repas du jour passent à 44 px ; jusqu'à 860 px (375 × 812), l'anneau à
  180 px : le hub, les repas et la flèche vers le « + » tiennent sans défiler (test du lot `retour-v3`).

### Lot web v5 (Meddy, 27/11) : naviguer dans les jours passés et à venir, planifier la semaine

- **Repas prévus** (`journal.prevu`, schéma 6) : une ligne pour un jour à venir est toujours prévue (ajout,
  réessai d'un ajout déplacé, copie) ; une base d'avant (schéma 5) voit ses lignes déjà notées pour un jour à venir
  devenir prévues à l'ouverture. Le passé ne les voit pas : série, récents (`recents(jusqu_a=)`), habituels et
  repas à reprendre s'arrêtent à aujourd'hui, et un ajout pour un jour à venir ne rend aucun moment. Un repas prévu
  compte dans son jour (anneau, hub : c'est ce qui est prévu ce jour-là ; le jour venu, c'est le journal du jour).
  `GET /api/jour` rend `futur`, `point` et `a_confirmer` ([{repas, ids, resume, energie_kcal}], vide pour un jour à
  venir) ; chaque ligne et chaque repas portent `prevu`. Confirmer : `POST /api/journal/confirmer {ids, jour}`
  (seules les lignes prévues d'aujourd'hui ou d'avant, de cet utilisateur ; 600 au plus) ; corriger la quantité :
  `PATCH /api/journal/<id> {quantite}` (corriger, c'est répondre : la ligne d'un jour venu est confirmée, celle d'un
  jour à venir reste prévue). « Oui » s'annule juste après : `POST /api/journal/confirmer {ids, jour, annuler:
  true}` remet ces lignes (d'aujourd'hui ou d'avant, de cet utilisateur) en prévues (`annulees`) ; côté appli, le
  bandeau `#toast` porte l'« Annuler » d'une copie ou d'un « Oui » (`montreToast(…, defaire)`, une seule fois). `POST /api/journal` accepte un jour jusqu'à 13 jours devant (`JOURS_DEVANT`, le même
  horizon que les copies) ; au-delà : 400.
- **Point d'un jour** (`moments.point_jour`) : `vide`, `prevu` (jour à venir, ou seulement des lignes pas encore
  confirmées), `atteinte` (cible à ± 5 %, règle de l'anneau), `rempli`. L'appli le dessine par la forme autant
  que par la couleur (point plein, coche menthe, anneau creux) et le dit aux lecteurs d'écran (`aria-label`).
- **Fonction de service unique** (`merlin_web/service.py`, lecture seule) : `journal(donnees, uid, du, au, *,
  aujourdhui, jours_vides=True)` rend `{du, au, aujourdhui, jours}` ; chaque jour : `date`, `futur`, `prevu`,
  `point`, `etat`, `nb_lignes`, kcal et macros mangés, cibles (profil et préférences du jour de la lecture),
  `repas` (lignes, résumé, totaux, `prevu`), `poids_kg` (dernière pesée du jour) et `pesees` (avec leur origine),
  `sante` (énergie active et au repos, pas). Trois lectures par période (journal, pesées, Santé), pas une par jour.
  `jours_vides` : chaque jour (bandeau, Semaine, calendrier ; 366 jours au plus, `JOURS_MAX`) ; sinon les jours où
  quelque chose est noté, bornes tirées des données si `du` ou `au` manque (export). Appelée par `GET
  /api/journal?du=&au=` (les deux bornes obligatoires), `GET /api/semaine?lundi=` (un lundi ; `?fin=` garde les 7
  derniers jours d'avant) et l'export (une lecture par export : CSV des lignes, des pesées ou des jours
  (`quoi=jours`), classeur à trois feuilles, aperçu `{lignes, pesees, prevues, jours}`, JSON complet avec `jours`).
  Le serveur MCP du lot 4 l'appellera telle quelle. Les filtres de repas, de source et d'aliment ne s'appliquent
  qu'au journal ; la feuille « Jours » donne la journée entière.
- **Cibles de lipides et de glucides** (Q2 de la relecture v4, décision Jarvis : Meddy laisse « la meilleure
  expérience utilisateur ») : protéines d'abord (1,8 g/kg) ; lipides 1 g par kg de poids visé (le poids pour
  « garder ») ; glucides le reste ; chacun réglable en `auto`, `g` (1 à 1 000) ou `pct` (1 à 100 % de la cible),
  plafonné au reste après les protéines (`*_plafonne`), jamais négatif (`calcul.macros_cibles`,
  `calcul.valider_macros`, `calcul.macros_du_profil`). Préférences dans `profil.macros` (JSON ; illisibles : le
  calcul de Merlin), gardées quand le réglage est refait ; `PUT /api/macros` ; `GET /api/profil` rend `macros` et
  `cibles`. 1 g/kg est un repère d'usage courant, pas une norme : l'infobulle le dit. Dans l'appli, le mode touché
  s'affiche avant le retour de son écriture et la saisie lit ce mode affiché (`macrosAffichees`) ; les écritures
  partent l'une après l'autre (`fileMacros`) et seule la réponse de la dernière demandée s'affiche (relecture
  `t_465fa83e`, I4) ; `#macros-etat` dit « Enregistrement… » tant qu'une écriture est en route, « Enregistré » au
  retour de la dernière.
- **Jeton Apple Santé** (Q3) : « Remplacer » et « Révoquer » montrent d'abord la conséquence (« l'iPhone
  n'enverra plus rien tant que… ») dans le bas de l'écran, avec « Garder le jeton » (action principale) ; l'ancien
  jeton affiché disparaît pendant la décision. Créer un jeton (rien n'est coupé) ne demande rien. Un geste = une
  action (relecture `t_465fa83e`, I2) : après « Créer », « Remplacer » ou « Révoquer », le bas de l'écran est
  `inert` pendant `GARDE_TOUCHER` (0,6 s), le temps d'un double toucher, et une création en route n'en lance pas
  une seconde (`jetonEnRoute`).
- **Navigation dans le temps** (appli) : changer de jour remplace l'entrée d'historique (`remplace`), jamais
  n'empile ; la date, le bandeau et les flèches sont posés avant l'arrivée des données (< 100 ms) ; seule la
  réponse de la dernière lecture partie s'affiche (`lectureJour`, `lectureSemainier`, `lectureSemaine`,
  `lectureCalendrier`) ; pendant la lecture, le contenu pâlit (`charge`). Le balayage (`balayable`) part loin du
  bord gauche (le bord reste au retour), suit le doigt (freiné, coupé si « réduire les animations ») et change de
  jour au-delà de 50 px plus larges que hauts ; le contenu glisse en 0,26 s ; au bout de ce qu'on peut prévoir, il
  bute. Aucune `touch-action` sur les zones balayées : avec `pan-y` ou `none`, Chromium perd le toucher qui suit un
  balayage de moins de 0,4 s (essais `preuves/lot-web-v5/essais/sonde_artefact.py`). La suite et la fin d'un
  balayage s'écoutent sur l'élément touché, pas sur la zone (relecture `t_465fa83e`, I1) : quand les données
  arrivent pendant le geste, le rendu remplace cet élément, qui reçoit encore le toucher hors de la page mais ne
  le fait plus remonter (MDN, `Touch.target`) ; le geste va au bout, le contenu revient à sa place. Lecture d'un
  jour en panne : rien d'un autre jour ne reste sous la date (`jourEnPanne`, classe `panne`), le message est en
  haut sous le bandeau, toucher le jour dans le bandeau le relit. Calendrier : un jour touché
  remplace le jour d'en dessous et le calendrier quitte l'historique (`choisitJour`). Semaine : l'onglet rouvre la
  semaine en cours ; un retour garde la semaine montrée ; après « Copier… », elle montre la semaine de la copie.
- **Place** (règle de Meddy du 27/11 : rien qui s'éloigne de la maquette v3) : la tête du jour prend 92 px (date
  et « ‹ » sur une ligne, bandeau) ; la date tient sur une ligne (relecture `t_465fa83e`, I3) : son titre est une
  grille de trois colonnes dont celles de côté gardent la place mesurée de « ‹ Retour » et d'« Aujourd'hui »
  (`poseTete`, `--tete-g`, `--tete-d`) ; centrée tant qu'elle tient, décalée sinon, puis forme courte du jour et du
  mois (« Mer. 30 sept. », 375 et 390 px avec les deux boutons), la date entière en nom du bouton ; les flèches ‹ ›
  sont de part et d'autre de l'anneau (aucune hauteur) ;
  l'anneau passe à 224 px jusqu'à 960 px de haut et à 156 px jusqu'à 860 px, son nombre au même rapport ; les
  puces d'état vides ne gardent plus de marge (`:has`). Mesures : `preuves/lot-web-v5/essais/mesure_jour.py`.
- **Cibles et principes** (même règle) : 44 px au moins, mesurés par la zone réellement touchée
  (`elementFromPoint` à 21 px du centre, `preuves/lot-web-v5/essais/audit_ux.py`) ; un dessin qui doit rester petit
  (onglets, pastilles, « i », « Retirer ») reçoit un pseudo-élément transparent qui agrandit sa zone de toucher sans
  bouger la mise en page (posé sur la boîte de remplissage : le trait de bordure est compté) ; pastilles à 10 px
  d'une rangée à l'autre pour que deux zones ne se chevauchent pas. Une seule action principale visible par écran
  (dans le repas, « + Ajouter à ce repas » passe en second tant que « C'est bien ça » est posé). États de chaque vue (vide, chargement,
  erreur) : `preuves/lot-web-v5/essais/etats_vues.py`.
- Écran ajouté : `calendrier`. Coquille hors ligne `merlin-coquille-v8`.

### Lot web v6 (Meddy, 01/12) : gestes sur un aliment, anneau progressif, photo d'un plat, rattrapage

- **Gestes sur une ligne d'aliment** (appli, `ligneAliment`, `gesteLigne`) : conventions établies, rien d'inventé.
  Sources : Apple Human Interface Guidelines (Gestures ; Lists and tables ; Swipe actions ; Context menus) ; WWDC 2018
  « Designing Fluid Interfaces » (le contenu suit le doigt, on change d'avis en cours de geste) ; Material Design 3
  (Gestures ; Swipe to dismiss). Un geste se décide après 10 px : plus large que haut, la ligne glisse (le reste
  défile) ; immobile 500 ms, appui long. La ligne garde son geste : les lignes sont dans l'écran du repas, où aucun
  balayage de jour (`balayable`, v5 : jour, bandeau, Semaine, calendrier) n'écoute, et le tirer pour actualiser
  ignore un toucher parti d'une ligne (`[data-ligne]`) ; le bord gauche (`BORD`) reste au retour. Le contenu de
  la ligne suit le doigt ; « Supprimer » est révélé à 92 px (freiné au-delà) ; au-delà de 55 % de la largeur,
  supprimé. Le toucher qui suit un appui long n'ouvre pas la fiche (`sansClic`). Chaque geste a son alternative
  visible : toucher la ligne ouvre la fiche (Modifier, Dupliquer, Supprimer, repas et jour pour déplacer),
  « Supprimer » est sur chaque ligne (nom VoiceOver « Supprimer <aliment> ») ; le bouton révélé est caché à VoiceOver
  (doublon). Glisser-déposer vers un autre repas : écarté (un repas par écran sur un téléphone, aucune cible où
  déposer de façon fiable) ; « Déplacer vers… » dans le menu. Double toucher : aucun (zoom de Safari, pas d'usage
  établi sur une ligne). Tirer pour actualiser : en haut du jour, 80 px, indicateur qui suit le doigt (immobile
  avec « réduire les animations ») ; relit le jour et sa semaine.
- **Corbeille** (schéma 7, `journal_corbeille`) : `DELETE /api/journal/<id>` déplace la ligne (JSON de la ligne
  entière) dans la corbeille et la rend ; `POST /api/journal/restaurer {ids}` la remet telle quelle (même `id`,
  mêmes valeurs enregistrées) tant qu'elle y est ; la corbeille se vide de ce qui a plus de 10 minutes
  (`CORBEILLE_DELAI`) à chaque suppression, à chaque lecture d'un jour et à l'ouverture de la base (correctifs v6,
  m3). L'appli propose « Annuler » 5 s (`montreToast(…, 5000)`). Une suppression à la fois (correctifs v6, I3) : un
  toucher pendant qu'une suppression est en route est ignoré ; après elle, la liste a bougé (la ligne du dessus arrive
  sous le doigt, le bandeau pousse la liste) : la liste est inerte et ni « Supprimer » ni « Annuler » ne répondent
  pendant `GARDE_TOUCHER` (600 ms, la garde de l'écran Santé) ; « Annuler » rend tout ce qui a été supprimé pendant
  que le bandeau est là (« 2 aliments supprimés »). Menu de l'appui long (second tour, relecture t_c8ab9189, n3) :
  il se ferme au premier toucher ; le second toucher d'un double toucher, s'il arrive dans la seconde à moins de 30 px
  du premier, ne fait rien (« + Ajouter à ce repas » ne s'ouvre plus et le bandeau « Annuler » reste) ; un toucher
  ailleurs répond tout de suite, le clavier n'est pas concerné.
- **Modifier, déplacer, dupliquer** : `PATCH /api/journal/<id> {quantite?, repas?, jour?, prevu?}` (jour : jusqu'à
  13 jours devant ; un jour à venir rend la ligne prévue, un jour passé la confirme ; `prevu: true` rend prévue une
  ligne d'aujourd'hui, jamais d'un jour passé : c'est l'« Annuler » d'une modification, correctifs v6, m4) rend
  `avant` (pour « Annuler ») ;
  `POST /api/journal/<id>/dupliquer {id_client}` recopie les valeurs enregistrées (un réessai du même `id_client`
  ne la double pas).
- **Anneau en trois niveaux** (appli, `#anneau` est un `<button>`, `data-niveau` 0, 1, 2) : l'écart (« à manger »,
  « au-dessus »), le mangé, l'objectif ; chaque toucher passe au suivant ; trois points ; nom accessible et
  `#annonce` le disent ; fondu de 0,22 s coupé par « réduire les animations » ; retour au niveau 0 à chaque
  changement de jour. Le compte animé garde un jeton (`compteEnCours`) : le dernier parti gagne.
- **Photo d'un plat** (module `merlin_web/reconnaissance.py`, interface unique `actif()` et `reconnaitre(image,
  type_mime) → [{nom, quantite, unite, confiance, etat}]`). Règle du 26/11 : l'IA reconnaît, le moteur calcule. Le serveur
  (`POST /api/photo`, corps = l'image, `Content-Type` JPEG, PNG ou WEBP vérifié sur les premiers octets, 4 Mio au
  plus) ne lit pas la photo si le fournisseur n'est pas actif (503 « Scan photo pas encore activé ») ; sinon il la
  garde en mémoire le temps d'une requête au fournisseur, puis l'oublie (ni fichier, ni base). `valider_sortie` ne
  garde que {nom, quantite, unite g|ml, confiance, etat ∈ {cuit, cru, boisson, autre}} valides (tout autre champ,
  des calories par exemple, est jeté) ; chaque nom est rapproché du catalogue par `merlin_web/rapprochement.py`
  (correctifs v6, relecture t_ca680d84, I2 ; `Rapprocheur`, index des génériques construit à la première photo) et
  les kcal et macros sont ceux de la fiche. Règles, dans l'ordre : **aliment simple** (le nom reconnu est l'aliment
  principal de la fiche : la tête du nom, avant la première virgule, commence par lui, ou la convention de Ciqual
  « Catégorie, aliment », ou l'exemple entre parenthèses ; jamais un plat qui le contient, « Boeuf aux carottes »
  pour « carottes ») ; **Ciqual d'abord**, puis USDA (génériques), puis Open Food Facts (même règle sur le nom du
  produit) ; **état** demandé au modèle (`etat`) ou lu dans le nom (« grillé ») : la fiche du même état d'abord, une
  forme qui n'est pas d'assiette derrière (poudre, moulu, sec, à cuire…) ; sans état dit, la règle du catalogue :
  cuit d'abord, sauf fruits et légumes ; puis le moins de mots en trop. Singulier et pluriel se comparent
  (« carottes » = « Carotte », féminins irréguliers ramenés au masculin) ; les exemples entre parenthèses ne comptent
  que dans la tête, les formes (farine, poudre) hors parenthèses ; jamais Open Food Facts pour un aliment dit cru.
  Rien de sûr : `aliment` vide, l'écran demande de choisir. Mesure sur le vrai catalogue (lecture seule) :
  `tests/noms_photo.py`, 83 noms de réglage (100 % avec l'état) et trois jeux de contrôle mesurés une fois chacun
  avant usage : 87,5 %, 86,7 % puis 84,4 % (jamais réglé) ; l'ancien `_rapproche` : 50,6 % sur les noms de réglage,
  56 à 68 % sur les contrôles. Second tour (relecture t_c8ab9189, n1) : le second nom d'une tête « X ou Y » de deux
  noms courts (« Châtaigne ou marron », « Sandwich grec ou kebab ») est reconnu comme l'aliment, après les têtes qui
  commencent par lui (classe 5 de `_classe`) ; seuls ses mots comptent en trop. Sonde de la relecture : 21 → 63
  sur 76 ; jeu neuf de la relecture : 41 → 43 sur 45 ; les autres jeux ne bougent pas. Limites connues : un
  ingrédient écrit après la première virgule (« …, nappée de chocolat », « …, au caramel ») ne pèse pas dans le
  choix ; sans fiche qui ait tous les mots, le repli sur le premier mot peut rendre un autre aliment au lieu de « À
  choisir » (« lait d'amande » → lait de vache, n2) ; un état mal dit par le modèle n'est pas rattrapé ; une tête
  directe passe devant le second nom (« marron » → « Marron glacé »). Preuves `preuves/lot-web-v6/correctifs_t_80e4c39d/`. `GET /api/photo` dit si le scan est actif (l'appli le sait avant le toucher : Safari n'ouvre l'appareil
  photo que dans le geste). `POST /api/journal/lot {lignes: [{cle, quantite}], repas, jour, lot, origine}` écrit le
  plat d'un coup, tout ou rien (20 lignes au plus ; un réessai du même `lot` rend les mêmes lignes). Côté appli, la
  photo est réduite à 1 600 px (JPEG 0,82, orientation appliquée par `createImageBitmap`) avant l'envoi, affichée
  par une URL locale (gardée à part : révoquée en quittant l'écran, même après « Enregistrer », correctifs v6, m5).
  Après « Enregistrer au … », l'écran d'arrivée est inerte pendant `GARDE_TOUCHER` : un double toucher n'y ouvre
  rien (m6).
- **Fournisseur OpenAI** (décision de Meddy du 01/12) : `OpenAI(cle_fichier, modele, ouvrir=<ouvreur urllib sans
  redirection>, delai_s=25)`, bibliothèque standard seulement. Une requête `POST https://api.openai.com/v1/responses` par photo,
  aucune nouvelle tentative ; corps : `model`, `store: false`, `reasoning.effort: low`, `max_output_tokens`,
  `input` = un message `user` avec la consigne (`input_text` : l'aliment principal, au singulier, comme une table de
  composition le nommerait ; l'état à part) et l'image (`input_image`, data URL base64, `detail: auto`),
  `text.format` = `json_schema` strict (`aliments` : tableau d'objets {nom, quantite, unite ∈ {g, ml}, confiance,
  etat ∈ {cuit, cru, boisson, autre}}, `additionalProperties: false`, tous les champs requis). Réponse lue : `status == "completed"`, puis le
  premier `output_text` du message (un `refusal` ou une sortie illisible : « Merlin n'a pas pu analyser la photo »,
  502). Sources (consultées le 01/12/2026) : Responses API, créer une réponse
  (https://developers.openai.com/api/reference/resources/responses/methods/create) ; Images and vision
  (https://developers.openai.com/api/docs/guides/images-vision : `input_image`, data URL, `detail`, types PNG,
  JPEG, WEBP, GIF non animé) ; Structured outputs
  (https://developers.openai.com/api/docs/guides/structured-outputs : `text.format`, `json_schema`, `strict`,
  `additionalProperties: false`, champs tous requis, `refusal`) ; modèle `gpt-6-luna`
  (https://developers.openai.com/api/docs/models/gpt-6-luna : texte et image en entrée, sorties structurées,
  `reasoning.effort` de `none` à `max`). Réglages (`web.env` ou environnement) : `MERLIN_VISION_FOURNISSEUR`
  (`openai` par défaut, `aucun`), `MERLIN_VISION_CLE_FICHIER` (chemin du fichier de la clé ; prévu
  `/opt/data/.config/merlin/openai_api_key`, droits 600, posé par Meddy), `MERLIN_VISION_MODELE` (défaut
  `gpt-6-luna`). La clé : `actif()` ne regarde que la taille du fichier ; le contenu n'est lu qu'au moment d'un
  appel, jamais gardé, jamais écrit dans un message ni un journal (les erreurs ne disent que le code HTTP ou le type
  d'erreur). Correctifs v6 (relecture t_ca680d84, I1) : le fichier est lu en retirant BOM et blancs de fin ; une clé
  qui n'est pas une seule suite de caractères ASCII imprimables sans blanc (deux lignes, commentaire, blanc au
  milieu, accent) est refusée (« clé du fournisseur illisible ») sans être citée ni envoyée ; toute autre panne de
  l'appel (réponse coupée, en-tête refusé…) devient `ReconnaissanceIndisponible` avec le seul nom de son type, levée
  hors du `except` (ni cause ni contexte vers une trace) : 502, jamais 500 ; une redirection n'est pas suivie
  (urllib garderait l'en-tête `Authorization` vers l'autre hôte). Tests : faux fournisseur (`Faux`), fausse ouverture
  d'URL, serveurs locaux (redirection, port fermé), aucun appel réel.
- **Rattrapage d'un excès** : règle tranchée par Fable (carte `t_09b2930e`, 01/12/2026, décision finale ; ordre de
  Meddy du 01/12 soir, correctifs v6, carte `t_80e4c39d`), qui remplace la règle provisoire du lot (plancher au
  métabolisme de base, semaine civile, plans cumulés). `calcul.plan_rattrapage(consomme_j, objectif_j,
  objectifs_suivants, depense, poids, deja_rattrape=0, jours_max=4)` est sa fonction de référence
  (`rattrapage_ref.py`, sha256 `6da23f8a…29f7`) reprise mot pour mot, avec ses paramètres : `SEUIL_EXCES` 300 kcal
  sur l'objectif de base ; `REDUC_MAX_JOUR` 300 ; `JOURS_MIN`, `JOURS_MAX` 2 et 4 (le moins de jours possible) ;
  plancher max(`PLANCHER_ABS` 1 500, dépense − `DEFICIT_JOUR_MAX` 1 000) ; plafond `PLAFOND_PCT` 1 % du poids ×
  7 700 kcal sur les 7 jours qui commencent au premier jour du plan ; `PLAN_MIN` 200 kcal (en dessous : pas de plan,
  `pas_de_marge`) ; parts égales plafonnées jour par jour, le reste aux premiers jours. Ses 14 cas et ses quatre
  invariants sont dans `tests/test_v6_correctifs.py` (`RegleDeFable`) et, sur 5 000 cas tirés au hasard, dans
  `tests/test_v6_calcul.py`. L'état de l'appli (`donnees.py`, « Règles autour de la fonction » de Fable) :
  proposé de J+1 à J+3 (`VALIDITE_JOURS`), une fois, pour le jour passé le plus récent au moins 300 kcal au-dessus de
  son objectif **de base** (jamais de l'objectif réduit par un plan : manger son objectif normal un jour de plan ne
  déclenche rien, T10) ; garde (`GARDE_CYCLE`) : 3 jours en excès sur 14 jours glissants, J compris, pas de plan et
  la carte « Revoir mon objectif » (T8) ; premier jour du plan : aujourd'hui si le consommé du jour ≤ objectif de
  base − 300, sinon demain (T11) ; un seul plan : un nouveau remplace l'ancien, dont le solde est abandonné (ses jours
  passés gardent leur objectif) ; second tour (relecture t_c8ab9189, I4) : à l'acceptation, tout plan accepté plus
  ancien dont la fenêtre de recalcul est encore ouverte est clos (`coupe_au` = ce jour, même s'il est fini ; colonne
  `remplace` du nouveau pour que l'« Annuler » du bandeau le rende) et un plan ne se recalcule jamais quand un autre a
  un jour aujourd'hui ou après : par jour, au plus un plan, au plus 300 kcal retirées, jamais sous le plancher
  (invariants vérifiés sur l'état de l'appli, `tests/test_v6_correctifs2.py`, 400 scénarios tirés compris) ; la fin
  d'un plan clos après son dernier jour reste dite ; refus, expiration, annulation : jamais reproposé pour ce jour (T7a) ; annulation :
  aujourd'hui et les jours à venir reviennent à l'objectif de base, les jours passés gardent le leur (T7b, colonne
  `coupe_au`) ; jour J modifié : recalcul avec `deja_rattrape` = réductions des jours de plan passés et `jours_max` =
  jours restants de la fenêtre de 4 jours, sous le seuil le plan est retiré (T7c, T7d) ; même recalcul si le poids,
  le coefficient ou l'objectif de base change ; jour de plan non tenu : rien. Le plan est gardé jour par jour
  (`rattrapage.plan`) avec ce qui l'a calculé (`entrees` : consommé de J, objectif de base, dépense, poids) : il ne
  bouge que si ces entrées changent, ses jours passés jamais. Protéines : l'objectif en grammes ne baisse pas, la
  réduction passe par la règle des macros (`macros_du_profil` sur l'objectif ajusté : lipides au poids visé, les
  glucides prennent le reste). API : `GET /api/rattrapage` → `{proposition (type plan, pas_de_marge ou garde ;
  exces_kcal, kg, jours_parcours, jours, rattrape, abandonne, remplace…), actif, actifs, notes (mis_a_jour, retire,
  fin), plancher}` ; `POST /api/rattrapage {jour_exces, decision: accepte|refuse|vu}` (409 pour « accepte » sans
  plan) ; `POST /api/rattrapage/annuler {jour_exces, defaire?}` (`defaire` : l'« Annuler » du bandeau ; la
  proposition revient, un plan remplacé ou clos aussi). Après « Annuler le rattrapage » dans « Comment Merlin
  calcule », « Rattrapage annulé. Objectifs revenus à la normale. » s'écrit à la place du plan et reste dit au lecteur
  d'écran (n4). Objectif ajusté (`donnees.ajustements_jours`) : `GET /api/jour` rend
  `cible_kcal` ajustée, `cible_base_kcal`, `ajustement_kcal` et `rattrapages` [{jour_exces, kcal, jour_n,
  jours_total}] ; Semaine, journal et export aussi. Libellés et texte de « Comment Merlin calcule » : ceux de Fable,
  mot pour mot (commentaire 2/3), sauf la phrase du plan quand les réductions diffèrent d'un jour à l'autre
  (« 272 à 273 kcal de moins par jour… ») : sa phrase suppose une réduction égale. Sources de Fable : Westenhoefer et
  al. 1999, Polivy et Herman 2020, AHA/ACC/TOS 2013, NHLBI 1998, NICE NG246 2025, HAS 2011, Urban et al. 2010 (liens
  dans « Comment Merlin calcule »). Aucune dépense adaptative (consigne du 26/11 ; levée par Meddy le 03/12 pour le
  lot web v7, ci-dessous).
- Schéma 7 (`journal_corbeille`, `rattrapage`) ; écrans ajoutés : `aliment` (fiche), `photo` (vérification) ;
  feuilles : `#menu-aliment`, `#photo-cherche`. Coquille hors ligne `merlin-coquille-v10`.

### Lot web v7 (Meddy, 03/12) : la dépense réelle dans l'objectif

Demande de Meddy (Telegram, 03/12/2026) : « Est-ce que sur Merlin le calcul des objectifs de kcal prend en compte la
dépense journalière (pas, effort sportif) ? », puis « on ne peut pas imaginer un double mécanisme journalier et
hebdo ? », puis « oui lance-le ». Règle tranchée par Fable (carte `t_a6f5023b`, 03/12/2026) : sa fonction de
référence `depense_ref.py` (sha256 `b7d124d957c590866ed46232d8ed6eeacd7bd51693d5eca5b26b8848688328bd`) est reprise mot
pour mot dans `calcul.py`, avec ses paramètres en constantes nommées (bloc « dépense réelle ») ; ses cas J1 à J14b,
R1 à R5, P1, H1 à H10b sont dans `tests/test_v7_calcul.py`, ses cas d'état de l'appli dans `tests/test_v7_serveur.py`.
Meddy (03/12, 22 h) : ces paramètres s'arbitrent selon la réalisation de l'objectif (87 → 77 kg), pas la santé. Fable a
révisé sa décision sous ce critère le 04/12 (carte `t_e3d4d2c9`, référence `depense_ref_v2.py`, sha256
`8ce864fcc42cb9b996aee1fc42fc40057751d5bc6e0b06472f53a74cbea49b5d`) : le bonus du jour est confirmé tel quel ; le
recalage du lundi change sur deux points (fenêtre de 28 à 56 jours, seuil de baisse à 0,55 du pas), une vingtaine de
lignes dans `bilan_observe` et `proposition_hebdo`, plus cinq libellés. Ses cas F0 à F8 et B1 à B5 sont dans
`tests/test_v7_calcul.py` ; `preuves/lot-web-v7/fable_v2/equivalence_v2.py` vérifie que `calcul.py` rend exactement
sa référence sur 20 000 cas tirés au hasard.

- **Bonus du jour** (`bonus_du_jour(actif_jour, actifs_28j, mb, coef, heures_depuis_reception, actif)`) : référence =
  moyenne des 28 jours d'avant (`FENETRE_REF`), rognée de 10 % en haut et en bas (`ROGNAGE`), jamais sous
  l'activité implicite du coefficient (`(1 − PART_TEF) × MB × coef − MB`) ; moins de 14 jours valides : rien ; bonus =
  50 % (`TAUX_CREDIT`) de l'écart, rien sous 50 (`BONUS_MIN`), 300 au plus (`BONUS_MAX`), dizaine inférieure ;
  causes : `desactive`, `donnees_perimees` (> 48 h sans réception, `PERIME_H`), `pas_de_donnee_du_jour`,
  `valeur_aberrante` (> 6 000), `historique_court`, `jour_ordinaire`, `bonus`, `bonus_plafonne` ; s'y ajoutent dans
  l'état de l'appli `futur` (un jour à venir) et `sans_sante` (rien jamais reçu). Un jour passé se calcule avec 0 h
  depuis la réception (sa donnée arrive après coup). L'énergie active vient de `sante_jour` (`POST /api/sante`, déjà
  en place depuis le lot v4) ; la réception, de `sante_reception`.
- **Budget du jour** (`budget_jour`) : objectif du jour (de base, ou réduit par un plan de rattrapage, plancher déjà
  appliqué) + bonus. Le plafond de 1 % et le plancher ne rognent jamais le bonus : ils bornent le déficit, et le
  bonus ne fait que le réduire (cas P1). Le bonus va aux glucides (`macros_du_profil` sur le budget), les protéines
  ne bougent pas.
- **Rattrapage v6** : `exces_du_jour(consomme, objectif_base, b)` remplace `consomme − objectif_base` ; `plan_rattrapage`
  est appelé avec `objectif_j` = objectif de base + bonus de J ; la garde des 3 excès en 14 jours compte les mêmes
  excès ; un bonus qui change pour J (donnée arrivée après coup) se traite comme un « jour J modifié » (entrées du
  plan : `bonus`, `objectif_j`) ; le plan et la marge de 1 % sur 7 jours restent sur les objectifs de base.
  Correctifs de la relecture `t_8494e6fb` : une journée J devenue « très active » (bonus plafonné avant comme après,
  l'activité couvre l'écart) est aussi un jour J modifié (entrée `exceptionnelle`) : le plan est retiré, la note
  « retiré » le dit (m4) ; un plan écrit par la v6 (entrées sans `bonus`) garde ses chiffres à la première lecture en
  v7 et ne se recalcule que si ses propres entrées (mangé, objectif de base, dépense, poids) changent (m5).
- **Lundi** (`fenetre_max`, `bilan_observe`, `pente_poids`, `proposition_hebdo`, révision du 04/12) : jours de suivi
  = du premier jour suivi, **le premier repas saisi** (relecture `t_8494e6fb`, I2 : une pesée plus ancienne, qu'Apple
  Santé envoie d'avant Merlin, ne raccourcit pas l'amorce de 14 jours), au dimanche de la veille, compris ; fenêtre
  permise = 7 × ⌊(suivi − 14) ÷ 7⌋, bornée à 56 (`FENETRE_BILAN_MAX`), rien sous 28 (`FENETRE_BILAN`, amorce :
  `JOURS_AMORCE`) ;
  le serveur lit les 56 jours d'avant le lundi et `bilan_observe` prend la plus longue fenêtre complète (56, 49, 42,
  35 puis 28 jours), sinon rend le motif des 28 jours. Une fenêtre de f jours est complète avec round(6/7 × f) jours
  complets (≥ 0,5 × MB saisis, `PART_JOURS_REPAS`), 2 × f ÷ 7 pesées (`PESEES_PAR_SEMAINE_MIN`, une par jour : la
  première) étalées sur f − 7 jours au moins (`MARGE_ETENDUE_PESEES`). La fenêtre n'est jamais remise à zéro par un
  changement de niveau : la dépense observée ne dépend pas du niveau. Dépense observée = mangé moyen − 7 700 × pente ;
  dépense comptée = MB × coef en vigueur + bonus moyen sur les jours mêmes du bilan ; seuil = max(part × 0,175 × MB,
  2 erreurs types), part = 2/3 vers le haut (`PART_SEUIL_HAUSSE`, 215 kcal pour Meddy) et 0,55 vers le bas
  (`PART_SEUIL_BAISSE`, 177 kcal) ; « écart incertain » au seuil du sens ; gels : 28 jours après un changement de
  niveau (`activite_jour`), 28 jours après un refus ou un « Revenir à … » dans ce sens. Table `recalage` (une ligne
  par lundi décidé : de, vers, sens, décision `accepte`, `refuse` ou `annule`, jour, `annule_le`, `entrees`) ; sans
  réponse, rien n'est écrit et rien ne change. `entrees` garde le bilan et, depuis les correctifs `t_8494e6fb`, les
  plans de rattrapage acceptés tels qu'ils étaient avant le changement de niveau (`rattrapage_avant` à l'acceptation,
  `rattrapage_avant_retour` au « Revenir à … ») : « Annuler » juste après les rend tels quels, sans recalcul (m1) ;
  « Revenir à … » a son « Annuler » le jour même (`POST /api/recalage/annuler {defaire: true}` sur une ligne
  `annule` du jour) : niveau accepté, décision, gel et plan reviennent (m3). Une ligne écrite avant ces correctifs
  ne garde que le bilan (lue comme `{bilan}`). Un plan en cours vidé par le nouveau niveau (objectif au plancher, plus
  de marge) le dit dans le bandeau : « Ton rattrapage du {jour} s'arrête : tes objectifs sont déjà au plus bas
  raisonnable. » (m6, texte du codeur avec la raison de Fable). `GET /api/recalage` rend `seuil_hausse_kcal` et
  `seuil_baisse_kcal` (infobulle) ; la ligne de l'écran Semaine vient de `calcul.texte_bilan` (gels et dernier niveau compris).
- **Coefficient par jour** (table `activite_jour`, schéma 8) : « à partir de tel jour, tel niveau » ; au premier
  changement, le niveau d'avant est noté depuis le début des temps ; un nouveau profil vide la table. Accepter un
  lundi réécrit le profil au niveau proposé (`ecrire_profil(..., origine="recalage")`) : objectif de base, plancher et
  plan de rattrapage en cours suivent (recalcul v6).
- **Interrupteur** (table `bonus_jour`, « à partir de tel jour, coupé ou allumé ») ; `lire_profil` rend
  `bonus_actif` ; `PUT /api/bonus {actif}`.
- **Un seul calcul** : `Donnees.objectifs_jours(user_id, du, au, aujourdhui, profil)` sert `jour()`, `semaine()`,
  `service.journal()` (API `/api/journal`, export, futur MCP) ; champs `OBJECTIF_JOUR` (`cible_kcal` = budget,
  `cible_base_kcal`, `ajustement_kcal`, `objectif_kcal`, `bonus_kcal`, `bonus`, `budget_kcal`, `coefficient`,
  `activite`, `depense_kcal`, `journee_exceptionnelle`, `activite_textes`). Invariants vérifiés jour par jour sur six
  semaines (`InvariantsParJour`).
- **Libellés** : ceux de Fable (commentaire 2/4), regroupés dans `calcul.LIBELLES_V7`, faits par le serveur
  (`textes_activite`, `_textes_recalage`) ; les niveaux s'écrivent par leur nom dans Merlin (« Modérément actif »)
  au lieu de « × 1,55 », comme Fable le demandait. Mots écartés : mériter, gagner, débloquer, récompense, brûler,
  compenser, il te manque, paresseux, seulement ; ni vert de victoire ni rouge d'alerte sur la puce (lavande).
  Trois textes du codeur, après la relecture `t_8494e6fb` (pas de Fable) : `pesees_groupees` (« Bilan des 4
  semaines : tes pesées doivent s'étaler sur au moins 3 semaines. », quand les pesées sont assez nombreuses mais
  groupées ; le texte de Fable disait « il manque des pesées (10 sur 8 …) », m7), `rattrapage_arrete` (m6) et
  `revenir_annule` (« Niveau « {libelle_vers} » gardé. Objectif : {objectif_vers} kcal. », m3).
- **Écrans** : puce `#puce-activite` et ligne `#etat-activite` (jour) ; carte `#recalage` (jour, aujourd'hui, jamais
  avec `#rattrapage`) ; `#semaine-activite` (Semaine) ; `#bonus-reglage` avec l'interrupteur `role="switch"` (Moi →
  Objectif) ; section « Activité du jour et niveau d'activité » de « Comment Merlin calcule » (texte de Fable,
  référence et seuil calculés). Coquille hors ligne `merlin-coquille-v11`.
- **Double toucher** (relecture `t_8494e6fb`, I1 et m2) : deux cartes de décision ne se remplacent jamais sous le
  doigt. Après un geste sur la carte de rattrapage, la carte du lundi attend le prochain affichage du jour
  (`etat.recalageApres`, remis à faux par `ENTREES.jour`) ; quand elle arrive, ses boutons sont inertes
  `GARDE_TOUCHER` ms (600) ; une carte de décision qui part rend `#jour-contenu` inerte autant (ce qui remonte sous le
  doigt ne répond pas ; le bandeau, posé sous la date, reste touchable). Dans Moi → Objectif, le bandeau de « Revenir
  à … » se pose à la place du bouton (`montreToast(…, place)`), sous l'interrupteur « Bonus d'activité », qui ne
  bouge donc pas. Un seul envoi à la fois pour « Passer à … », « Garder … » et « Revenir à … ». Coquille hors ligne
  `merlin-coquille-v12`.
- **Sources** (Fable, commentaire 3/4) : Choe et Kang 2025, *Physiol Meas*, méta-analyse de 56 études
  (https://pubmed.ncbi.nlm.nih.gov/40199339) ; Shcherbina et al. 2017, *J Pers Med* (https://www.mdpi.com/2075-4426/7/2/3) ;
  O'Driscoll et al. 2020, *Br J Sports Med* (https://bjsm.bmj.com/content/54/6/332) ; Fuller et al. 2020, *JMIR
  mHealth* (https://pubmed.ncbi.nlm.nih.gov/32897239/) ; Careau et al. 2021, *Curr Biol*
  (https://pubmed.ncbi.nlm.nih.gov/34453886/) ; Westerterp 2004, *Nutr Metab* (https://pmc.ncbi.nlm.nih.gov/articles/PMC524030) ;
  FAO/OMS/UNU 2001 (https://fao.org/4/y5686e/y5686e07.htm) ; Frankenfield et al. 2005 (https://pubmed.ncbi.nlm.nih.gov/15883556) ;
  Hall et Chow 2011, *Am J Clin Nutr* (https://pmc.ncbi.nlm.nih.gov/articles/PMC3127505) ; Hall 2008, *Int J Obes*
  (https://pmc.ncbi.nlm.nih.gov/articles/PMC2376744/) ; Heymsfield et al. 2011, *Obes Rev*
  (https://pubmed.ncbi.nlm.nih.gov/20524998/) ; Turicchi et al. 2020, *PLOS One*
  (https://pmc.ncbi.nlm.nih.gov/articles/PMC7192384/) ; documentation HealthKit d'Apple, énergie active
  (https://developer.apple.com/documentation/healthkit/hkquantitytypeidentifier/activeenergyburned). Confiance de
  Fable : haute sur « la montre seule ne suffit pas » et « la balance juge le palier » ; moyenne sur le taux de 50 %,
  la référence de 28 jours et le seuil ; basse à moyenne sur le plafond de 300 et le minimum de 50.
- **Sources de la révision du 04/12** (`t_e3d4d2c9`) : Hall et Chow 2011 (28 jours de pesées donnent la dépense à 75
  à 150 kcal près, lu dans un extrait) ; Burrows et al. 2019, *Nutrients* (journaux alimentaires sous-estimés de 11 à
  41 %, https://pmc.ncbi.nlm.nih.gov/articles/PMC6928130) ; Johns et al. 2014, 8 essais (l'activité ajoutée au régime
  n'apporte pas de perte en plus à 3 à 6 mois, https://pubmed.ncbi.nlm.nih.gov/25257365/) ; simulation de Fable sur
  26 semaines, 400 tirages par case, pesées bruitées : changement de niveau proposé à tort 61 à 69 % → 12 à 18 %,
  allers-retours 53 à 58 % → 17 à 20 %, kilos perdus en 15 semaines 9,27 → 9,39 (plan : 9,95), une vraie baisse de
  dépense de 300 kcal vue en 35 jours au lieu de 21. Confiance de Fable : haute sur le sens des deux changements,
  moyenne sur leurs valeurs (maximum de 56 jours, 0,55).
- **Limites** (Fable, commentaire 4/4, et révision du 04/12) : aucun essai ne teste une règle « 50 % au-dessus de
  l'habitude » ; 7 700 kcal/kg surestime un peu la dépense observée pendant la perte ; le bilan est en calories
  saisies ; le bonus coûte 25 à 55 kcal/j au déficit s'il est mangé à chaque fois (4 à 9 jours de plus pour 10 kg,
  affiché dans l'infobulle, coupable par l'interrupteur). Le bruit de balance et l'a priori de la simulation sont des
  hypothèses de Fable, pas les données de Meddy ; avec une balance très bruitée, encore 49 % de faux changements en 26
  semaines. Non vérifié ici : un vrai export Health Auto Export (unité, cumul du jour, heure de réception).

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
| 2 | Moteur de calcul : Mifflin-St Jeor × coefficient d'activité, consigne de Meddy du 26/11 ; dépense réelle (bonus d'activité du jour, niveau d'activité recalé le lundi sur le bilan observé) demandée par Meddy le 03/12, règle de Fable | première version dans le lot web (`web/merlin_web/calcul.py`) ; dépense réelle : lot web v7 (branche `lot-web-v7`, 03/12) |
| 3 | API + PostgreSQL + authentification | à faire |
| 4 | Serveur MCP + OAuth 2.1 | à faire |
| web | Web app installable (PWA) sur l'iPhone, en attendant le lot 5 : voir « Web app » ci-dessous | fait le 26/11 ; v2 (retour, sauvegarde, compte Google, export, effets) fusionnée ; correctifs de sa relecture (N1 à N3, m1 à m12, Q4) approuvés ; v3 en service (b0c2286) ; correctifs de sa relecture (branche `correctifs-v3`) puis retour partout, « C'est noté » qui invite et « Merlin a faim » (branche `retour-v3`, 27/11) approuvés et fusionnés dans `main` (52ca668) ; v4 (reprendre un repas, hub du jour, Poids, pont Apple Santé ; branche `lot-web-v4`, 27/11) relu (`t_578495a7`, changements demandés), correctifs approuvés (`t_1a4091cb`, f85ad6a) ; report de `retour-v3` et mineurs n1 à n3 (branche `lot-web-v4-report`) en relecture |
| 5 | Appli iPhone (maquette v3) | à faire, sur le Mac (Xcode) |
| 6 | HealthKit, Apple Watch | à faire, sur le Mac |
| 7 | Photo et voix | photo : lot web v6 (OpenAI, actif quand la clé est posée) ; voix : à faire |
| 8 | Import de l'historique MyFitnessPal (export RGPD) | à faire |
| 9 | Déploiement, sauvegardes, supervision | à faire, après choix de l'hébergement |
