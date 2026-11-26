#!/usr/bin/env bash
# Télécharge les sources officielles du catalogue et les charge dans la base.
# Usage : MERLIN_DATA=/chemin bash scripts/charger_tout.sh [ciqual|usda|usda_branded|off]...
# Chaque fichier téléchargé est horodaté et son empreinte SHA-256 notée (SHA256SUMS).
set -euo pipefail

DATA="${MERLIN_DATA:?MERLIN_DATA doit pointer vers le dossier de données}"
DB="$DATA/db/catalogue.db"
ICI="$(cd "$(dirname "$0")/.." && pwd)"
UA="Mozilla/5.0 (Merlin catalogue)"
FDC="https://fdc.nal.usda.gov/fdc-datasets"
USDA_FOUNDATION="FoodData_Central_foundation_food_json_2026-10-29"
USDA_SR="FoodData_Central_sr_legacy_food_json_2018-04"
USDA_BRANDED="FoodData_Central_branded_food_json_2026-10-29"
OFF_URL="https://static.openfoodfacts.org/data/en.openfoodfacts.org.products.csv.gz"
CIQUAL_IDS="666252:alim.xml 666250:alim_grp.xml 666249:compo.xml 666246:const.xml 666248:sources.xml"

mkdir -p "$DATA/raw/ciqual" "$DATA/raw/usda" "$DATA/raw/off" "$DATA/db"
cat_py() { (cd "$ICI" && python3 -m merlin_catalogue --base "$DB" "$@"); }

usda_zip() {  # $1 = nom sans extension
  local z="$DATA/raw/usda/$1.zip"
  [ -s "$z" ] || curl -sfL -A "$UA" -o "$z" "$FDC/$1.zip"
  (cd "$DATA/raw/usda" && sha256sum "$1.zip" >> SHA256SUMS && python3 -I -m zipfile -e "$1.zip" .)
}

for etape in "${@:-ciqual usda usda_branded off}"; do
  for e in $etape; do
    case "$e" in
      ciqual)
        for p in $CIQUAL_IDS; do
          id="${p%%:*}"; nom="${p#*:}"
          [ -s "$DATA/raw/ciqual/$nom" ] || curl -sfL -o "$DATA/raw/ciqual/$nom" \
            "https://entrepot.recherche.data.gouv.fr/api/access/datafile/$id"
        done
        (cd "$DATA/raw/ciqual" && sha256sum ./*.xml > SHA256SUMS)
        cat_py charger ciqual "$DATA/raw/ciqual" --version 2025-11-03 ;;
      usda)
        usda_zip "$USDA_FOUNDATION"; usda_zip "$USDA_SR"
        cat_py charger usda "$DATA/raw/usda/$USDA_FOUNDATION.json" --version 2026-10-29 --nom-lot usda_foundation
        cat_py charger usda "$DATA/raw/usda/$USDA_SR.json" --version 2018-04 --nom-lot usda_sr_legacy ;;
      usda_branded)
        usda_zip "$USDA_BRANDED"
        cat_py charger usda "$DATA/raw/usda/$USDA_BRANDED.json" --version 2026-10-29 --nom-lot usda_branded ;;
      off)
        f="$DATA/raw/off/products_$(date +%Y-%m-%d).csv.gz"
        [ -s "$f" ] || curl -sfL -A "$UA" -o "$f" "$OFF_URL"
        (cd "$DATA/raw/off" && sha256sum "$(basename "$f")" >> SHA256SUMS)
        cat_py charger off "$f" --version "$(date +%Y-%m-%d)" ;;
      *) echo "étape inconnue : $e" >&2; exit 2 ;;
    esac
  done
done
cat_py stats
