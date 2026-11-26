# Changelog

## [Non publié]

### Ajouté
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
- Catalogue : « database is locked » pendant un chargement (constat du 26/11 sur la carte du lot 1).
  `stockage.ouvrir` passe la base en WAL avec un délai d'attente de 30 s ; nouvelle connexion de
  lecture seule `stockage.ouvrir_lecture` (`query_only`) ; test qui lit pendant un chargement.
- Contrôle d'énergie : seuil porté à 910 kcal / 100 g (graisses pures à 902 kcal selon l'USDA).
- USDA : glucides « par différence » légèrement négatifs (≥ −1 g) ramenés à 0.
