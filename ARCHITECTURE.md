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
| Calcul | module pur, sans E/S : Mifflin-St Jeor / Katch-McArdle, dépense adaptative sur la tendance du poids | testable à 100 % |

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
| 2 | Moteur de calcul (cibles, dépense adaptative) | à faire |
| 3 | API + PostgreSQL + authentification | à faire |
| 4 | Serveur MCP + OAuth 2.1 | à faire |
| 5 | Appli iPhone (maquette v3) | à faire, sur le Mac (Xcode) |
| 6 | HealthKit, Apple Watch | à faire, sur le Mac |
| 7 | Photo et voix | à faire |
| 8 | Import de l'historique MyFitnessPal (export RGPD) | à faire |
| 9 | Déploiement, sauvegardes, supervision | à faire, après choix de l'hébergement |
