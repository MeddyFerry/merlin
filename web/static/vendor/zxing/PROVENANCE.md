# Provenance de `zxing.min.js`

Décodeur de codes-barres pour Safari iOS (pas de `BarcodeDetector`), utilisé par `web/static/lecteur-code.js`.
Récupéré le 26/11/2026 depuis le registre npm, sans `npm install` ni aucun script du paquet (archive téléchargée
puis dépaquetée dans un dossier neuf, rien de son contenu exécuté hors du navigateur de test).

| | |
|---|---|
| Paquet | `@zxing/library` (https://github.com/zxing-js/library) |
| Version | 0.23.0 (`latest` du registre au 26/11/2026, publiée le 29/04/2026) |
| Licence | Apache-2.0 (`LICENSE`, copie de celle de l'archive) |
| Archive | https://registry.npmjs.org/@zxing/library/-/library-0.23.0.tgz |
| `dist.integrity` du registre | `sha512-6fkkoFwP8CHxl6ugnPsj74PLJgX2iRv5zczGAyt5OBzQgxFhuhF0NCEc4t4OvSr8xAv2MRLlI0Iu9ZGDZQ2urA==` |
| Empreinte recalculée de l'archive | identique (sha512 en base64) ; `shasum` sha1 `cc1a341f064b36fc24631cc13797bcd329e36ca7` identique |
| Signature du registre | ECDSA de `@zxing/library@0.23.0:<integrity>` vérifiée avec la clé `SHA256:DhQ8wR5APBvFHLF/+Tc+AYvPOdTpcIDqOhxsBHRwC7U` de https://registry.npmjs.org/-/npm/v1/keys : valide |
| Fichier repris | `package/umd/index.min.js` de l'archive, octet pour octet, renommé `zxing.min.js` (362 150 octets) |
| sha256 du fichier | `3ede94153fb0c5b67a12d7adff6decd827c2b22714fdc6faecf27a8f20937ea6` |
| SRI (sha384) | `sha384-0ASr5PEWAMtTnWsn0PzKmioHVDA4+QqFiJr94io/0DCrGP6E1gRAmbO6O8y5WZW9` (constante `INTEGRITE_ZXING` de `lecteur-code.js`) |

## Contenu du fichier

- Module UMD : définit `window.ZXing`. Aucun `eval`, `new Function`, `Function(`, `WebAssembly`, `importScripts`,
  `fetch`, `XMLHttpRequest`, `innerHTML` ni `document.write` (recherche dans le fichier) : compatible avec la CSP
  de Merlin (`script-src 'self'`, sans `'unsafe-eval'` ni `'wasm-unsafe-eval'`). Pas de commentaire
  `sourceMappingURL`.
- Inclut le code de `ts-custom-error` 3.3.1 (dépendance de `@zxing/library`, licence MIT, archive
  `sha512-5OX1tzOjxWEgsr/YEUWSuPrQ00deKLh6D7OTWcvNHm12/7QPyRh8SYpyWvA4IZv8H/+GQWQEh/kwo95Q9OVW1A==` vérifiée) :
  sa licence est recopiée dans `LICENSE-ts-custom-error`.
- N'inclut pas `@zxing/text-encoding` (dépendance facultative, absente du module UMD : le navigateur fournit
  `TextDecoder`).
- Archive sans fichier `NOTICE`.

## Suivi des failles

- Manifeste : `web/dependances-js/package.json` et `package-lock.json` (verrou npm v3 produit par
  `npm install --package-lock-only --ignore-scripts`, sans `node_modules`). Hors de `web/static/` : le serveur
  sert tout fichier `.json` de `static/`, et un `npm install` lancé à côté du manifeste y créerait un
  `node_modules` qui serait servi.
- 26/11/2026 : `osv-scanner scan source --lockfile web/dependances-js/package-lock.json` : 3 paquets, aucune
  faille (code 0) ; `failles porte --actif merlin-web` : porte franchie (code 0), 0 constat.
- Inventaire : actif `merlin-web` de `_meta/outils/failles/inventaire/actifs.yml` (vault Floween).

## Mise à jour

1. Version et `dist.integrity` lues sur https://registry.npmjs.org/@zxing%2Flibrary ; archive téléchargée et
   comparée (sha512) dans un dossier neuf ; aucun script du paquet lancé.
2. Recopier `package/umd/index.min.js` ici sous le nom `zxing.min.js` ; vérifier de nouveau l'absence
   d'`eval` et de `new Function`.
3. Mettre à jour `INTEGRITE_ZXING` dans `lecteur-code.js`, le manifeste de `web/dependances-js/`
   (`npm install --package-lock-only --ignore-scripts`), ce fichier, puis OSV-Scanner et `failles porte`.
4. `tests.test_lecteur_code` (navigateur).
