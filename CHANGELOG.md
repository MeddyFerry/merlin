# Changelog

## [Non publié]

### Ajouté
- 2026-11-26 — Lot 1, catalogue : modèle canonique d'aliment (valeurs pour 100 g, absence = `None`),
  lecture des valeurs de table (`traces`, `< x`, virgule décimale), validation des codes-barres
  (clé de contrôle EAN/UPC), connecteurs Ciqual 2025 (XML), USDA FoodData Central (JSON lu en flux)
  et Open Food Facts (CSV), contrôles de cohérence, base locale SQLite FTS5 rechargeable lot par lot,
  recherche sans accents avec Ciqual en tête, ligne de commande, script de chargement complet.
- Architecture cible (ARCHITECTURE.md), maquette v3 et logo (`design/`).

### Corrigé
- Contrôle d'énergie : seuil porté à 910 kcal / 100 g (graisses pures à 902 kcal selon l'USDA).
- USDA : glucides « par différence » légèrement négatifs (≥ −1 g) ramenés à 0.
