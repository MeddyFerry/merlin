"""Petit catalogue de test construit avec le pipeline du lot 1 (mêmes tables, mêmes index)."""
from pathlib import Path

from merlin_catalogue import stockage
from merlin_catalogue.modele import Aliment

CODE_NUTELLA = "3017620422003"
CODE_USDA_SEUL = "0012345678905"


def aliments():
    return {
        ("ciqual", "ciqual"): [
            Aliment("ciqual", "26037", "Saumon, cuit au four", "Salmon, baked", energie_kcal=205, proteines_g=22.5,
                    glucides_g=0.0, lipides_g=12.7, licence="Etalab 2.0", version_source="2025-11-03"),
            Aliment("ciqual", "26036", "Saumon fumé", "Salmon, smoked", energie_kcal=167, proteines_g=22.0,
                    lipides_g=8.0, licence="Etalab 2.0", version_source="2025-11-03"),
            Aliment("ciqual", "17645", "Huile de saumon", "Salmon oil", energie_kcal=900, lipides_g=100,
                    licence="Etalab 2.0", version_source="2025-11-03"),
            Aliment("ciqual", "9125", "Riz basmati, cuit, sans sel ajouté", energie_kcal=130.4, proteines_g=2.9,
                    glucides_g=28.0, lipides_g=0.4, licence="Etalab 2.0", version_source="2025-11-03"),
            Aliment("ciqual", "19024", "Skyr, nature", energie_kcal=61, proteines_g=10.5, glucides_g=4.0,
                    lipides_g=0.2, licence="Etalab 2.0", version_source="2025-11-03"),
            Aliment("ciqual", "20031", "Laitue, crue", energie_kcal=15, licence="Etalab 2.0", version_source="2025-11-03"),
            Aliment("ciqual", "19024b", "Lait demi-écrémé, UHT", energie_kcal=46, proteines_g=3.3,
                    licence="Etalab 2.0", version_source="2025-11-03"),
            Aliment("ciqual", "99001", "Saumon sans valeur énergétique", proteines_g=20.0,
                    licence="Etalab 2.0", version_source="2025-11-03"),
        ],
        ("usda", "usda_foundation"): [
            Aliment("usda", "175168", None, "Salmon, Atlantic, farmed, cooked", energie_kcal=206, proteines_g=22.1,
                    lipides_g=12.4, licence="CC0 1.0", version_source="2026-10-29"),
        ],
        ("usda", "usda_branded"): [
            Aliment("usda", "900001", None, "SMOKED SALMON", marque="Acme", code_barres=CODE_USDA_SEUL,
                    energie_kcal=117, proteines_g=18.0, licence="CC0 1.0", version_source="2026-10-29"),
            Aliment("usda", "900002", None, "NUTELLA HAZELNUT SPREAD", marque="Ferrero", code_barres=CODE_NUTELLA,
                    energie_kcal=541, proteines_g=5.4, licence="CC0 1.0", version_source="2026-10-29"),
        ],
        ("off", "off"): [
            Aliment("off", CODE_NUTELLA, "Nutella pâte à tartiner", marque="Nutella", code_barres=CODE_NUTELLA,
                    energie_kcal=539, proteines_g=6.3, glucides_g=57.5, lipides_g=30.9,
                    autres={"pays": ["en:france", "en:belgium"]}, licence="ODbL 1.0", version_source="2026-11-26"),
            Aliment("off", "3263670114416", "Saumon fumé d'Écosse", marque="Labeyrie", code_barres="3263670114416",
                    energie_kcal=180, proteines_g=21.0, autres={"pays": ["en:france"]},
                    licence="ODbL 1.0", version_source="2026-11-26"),
            Aliment("off", "4005500074113", "Saumon fumé", marque="Fischer", code_barres="4005500074113",
                    energie_kcal=190, proteines_g=20.0, autres={"pays": ["en:germany"]},
                    licence="ODbL 1.0", version_source="2026-11-26"),
        ],
    }


def construire(dossier: Path) -> Path:
    chemin = Path(dossier) / "catalogue.db"
    cx = stockage.ouvrir(chemin)
    for (source, lot), liste in aliments().items():
        stockage.charger(cx, liste, source=source, version="test", lot=lot)
    cx.close()
    return chemin
