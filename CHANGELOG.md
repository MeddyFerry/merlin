# Changelog

## [Non publié]

### Ajouté
- 2026-11-26 — Lot web v2 (retours de Meddy après son premier essai sur iPhone) :
  - **Retour arrière partout** : une entrée d'historique par écran (`pushState`/`popstate`), bouton
    « ‹ Retour » sur chaque écran hors onglets, balayage depuis le bord gauche (départ ≤ 24 px,
    déplacement > 70 px). Le réglage garde ses valeurs quand on revient à une question.
  - **Données sauvegardées côté serveur** : brouillon du réglage (`/api/brouillon`) écrit à chaque
    changement et relu au lancement (l'appli reprend à la question où elle s'était arrêtée) ; écran
    « Mes infos » (poids, taille, âge, sexe, activité, objectif, poids visé modifiables à tout moment,
    cible recalculée) ; pesées datées (table `pesee`, `/api/pesees`).
  - **Compte Google** (Google Identity Services, bouton officiel, mode redirect) : jeton RS256 vérifié
    côté serveur avec PyJWT + cryptography (`aud`, `iss`, `exp`, `email_verified`, nonce, double cookie
    `g_csrf_token`) ; session par cookie `__Host-merlin` (HttpOnly, Secure, SameSite=Lax) ; le premier
    compte reprend les données de l'utilisateur 1 ; comptes isolés. Actif seulement si
    `MERLIN_GOOGLE_CLIENT_ID` est posé ; liste d'adresses permises `MERLIN_GOOGLE_EMAILS`. Aucun secret
    client. Dépendances épinglées avec empreintes (`web/requirements.txt`), OSV-Scanner et
    `failles porte` à 0, actif `merlin-web` inscrit à l'inventaire des failles.
  - **Export filtré** (Moi → Exporter) : période (du / au, 7 j, 30 j, tout), repas, texte, source ;
    CSV pour Excel français (UTF-8 avec BOM, `;`, virgule décimale, JJ/MM/AAAA) ou classeur `.xlsx`
    écrit avec la bibliothèque standard (feuilles Journal et Pesées, en-têtes figés, filtre auto) ;
    totaux par jour en option ; feuille de partage de l'iPhone (Fichiers, Mail…).
  - **Effets** (demande de Meddy du 26/11) : poussière qui s'échappe du « + », traînée d'étoiles sur le
    curseur des grammes, anneau qui scintille quand la cible est atteinte (± 5 %), pluie d'étoiles à la
    pesée et à la fin du réglage, lueur sous le doigt sur les boutons principaux. Moins d'une seconde,
    transform et opacity seulement, coupés si « réduire les animations », jamais sur le logo ; l'ajout
    n'attend plus que 200 ms (380 avant).
- 2026-11-26 — Lot web : web app Merlin installable sur l'iPhone (PWA), dossier `web/`, Python standard
  sans dépendance. Écrans de la maquette v3 (palette, police Kosko embarquée, logo servi tel quel depuis
  `design/Merlin_Logo.svg`) : réglage en 5 questions (poids ; taille, âge, sexe ; activité ; objectif ;
  poids visé), calcul magique et « Voir le calcul », aujourd'hui (reste, protéines, matin, midi, soir,
  collation), ajout par recherche ou code-barres (caméra si `BarcodeDetector`, sinon saisie), quantité,
  « C'est noté » avec annulation, détail d'un repas (retirer une ligne), 7 derniers jours, Moi (export
  JSON). Étincelles à l'ajout et chiffre qui redescend, coupés si « réduire les animations ».
  Infobulle « Comment Merlin calcule » (fermée par défaut) avec ses sources, liens vérifiés le 26/11.
- Cible du jour (`web/merlin_web/calcul.py`, consigne de Meddy du 26/11) : métabolisme de base
  Mifflin-St Jeor × coefficient d'activité (1,2 ; 1,375 ; 1,55 ; 1,725 ; 1,9), déficit borné à 1 % du
  poids par semaine (7 700 kcal/kg), arrondi seulement à l'affichage. Réglages à confirmer : rythme par
  défaut 0,75 %/sem., plancher 1 500 kcal (homme) / 1 200 kcal (femme), surplus 0,25 %/sem.,
  protéines 1,8 g/kg, poids visé refusé sous un IMC de 18,5.
- Données de l'utilisateur dans une base séparée (`merlin.db`, WAL), colonne `user_id` partout ; une
  ligne de journal copie nom, source, licence, version et valeurs pour 100 g au moment de l'ajout.
- Recherche de la web app : génériques (Ciqual, USDA Foundation et SR Legacy) en mémoire, produits de
  marque par l'index plein texte ; ordre Ciqual, USDA génériques, OFF vendus en France, USDA Branded,
  autres OFF ; mot entier avant préfixe ; budget de 3 s par requête. Sur la base réelle : 0,2 à 0,4 s
  (la requête du lot 1 prenait 4 à 7 s pour « poulet » ou « lait »).
- Serveur : écoute sur la boucle locale seulement (Tailscale sert le port 8740), hôtes autorisés,
  Origin vérifié et JSON obligatoire en écriture, CSP stricte, journal sans requête ni aliment.
- PWA : manifest, icônes rendues du logo (`web/outils/icones.py`), service worker (coquille hors ligne,
  données jamais en cache).
- Connexions SQLite prêtées par une réserve bornée (un fil par requête ne laisse pas de connexion
  ouverte), délai de 30 s sur les sockets ; après un refus 403 ou 421 la connexion est fermée
  (« Connection: close ») pour qu'un corps non lu ne soit pas relu comme une nouvelle requête.
- Tests : 55 tests unitaires (calcul, données, recherche, API) et 2 parcours Playwright (ajout complet,
  code-barres, hors ligne, animations réduites, zéro erreur de console).
- 2026-11-26 — Lot 1, catalogue : modèle canonique d'aliment (valeurs pour 100 g, absence = `None`),
  lecture des valeurs de table (`traces`, `< x`, virgule décimale), validation des codes-barres
  (clé de contrôle EAN/UPC), connecteurs Ciqual 2025 (XML), USDA FoodData Central (JSON lu en flux)
  et Open Food Facts (CSV), contrôles de cohérence, base locale SQLite FTS5 rechargeable lot par lot,
  recherche sans accents avec Ciqual en tête, ligne de commande, script de chargement complet.
- Architecture cible (ARCHITECTURE.md), maquette v3 et logo (`design/`).

### Corrigé
- 2026-11-26 — Relecture en aveugle du lot web (carte t_0ec388e2), chaque point reproduit par un test :
  - I1 : un ajout fait le lendemain matin partait sur la veille si l'appli dormait sur un autre écran
    que le jour ; le jour « aujourd'hui » suit maintenant minuit sur tous les écrans.
  - I2 : la recherche des marques écartait des produits OFF vendus en France (coupe à 400 par bm25
    avant le classement) et montrait des doublons et des fiches à 0 kcal ; deux requêtes (vendus en
    France avec marque et calories, puis toutes sources), regroupement nom + marque, fiches sans marque
    ou à 0 kcal derrière, mot de 2 lettres cherché en mot entier (« lu »).
  - M1 message sous un poids refusé ; M2 connexion fermée si un corps annoncé n'est pas lu ; M3 400 au
    lieu de 500 (dates hors 2000-2100, date visée au-delà de 10 ans), ajout au plus demain ; M4 réponse
    JSON avec ligne d'état sur une requête mal formée ; M5 « ta journée est déjà sous le plancher » au
    lieu de « plancher appliqué » ; M6 « recherche trop longue » ; M7 `-wal` du catalogue tronqué après
    un chargement, `ouvrir_lecture` n'écrit plus rien ; M8 clé d'idempotence par ajout (réessai sans
    doublon), saisie gardée quand le réseau coupe ; M9 test des animations réduites indépendant.
- Catalogue : « database is locked » pendant un chargement (constat du 26/11 sur la carte du lot 1).
  `stockage.ouvrir` passe la base en WAL avec un délai d'attente de 30 s ; nouvelle connexion de
  lecture seule `stockage.ouvrir_lecture` (`query_only`) ; test qui lit pendant un chargement.
- Contrôle d'énergie : seuil porté à 910 kcal / 100 g (graisses pures à 902 kcal selon l'USDA).
- USDA : glucides « par différence » légèrement négatifs (≥ −1 g) ramenés à 0.
