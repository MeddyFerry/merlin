/* Merlin — lecteur de codes-barres alimentaires (EAN-13, EAN-8, UPC-A, UPC-E) pour les navigateurs sans
   BarcodeDetector (Safari iOS). S'appuie sur @zxing/library 0.23.0 (UMD, Apache-2.0), servie en local :
   /vendor/zxing/zxing.min.js (provenance et empreintes : vendor/zxing/PROVENANCE.md). Ni eval ni new Function :
   compatible avec la CSP de Merlin (script-src 'self'). Aucune autre dépendance.

   window.MerlinCode = {
     pret  : Promise résolue (avec MerlinCode) quand ZXing est chargé et le lecteur construit ; rejetée si le
             chargement de ZXing échoue (fichier absent, empreinte différente, réseau).
     lire(source) : source = HTMLCanvasElement ou HTMLVideoElement (image courante). Rend la chaîne de chiffres
             lue (EAN-13 : 13 chiffres, EAN-8 : 8, UPC-A : 12, UPC-E : 8, tels que ZXing les rend), ou null :
             pas de code, code illisible ou somme de contrôle fausse, vidéo pas encore prête, ZXing pas encore
             prêt. Synchrone. Ne lève une erreur que si source n'est ni un canvas ni une vidéo (TypeError) ou
             si le navigateur refuse la lecture des pixels (canvas d'une autre origine).
   }

   Chargement : si window.ZXing est absent, ce script insère lui-même <script src="/vendor/zxing/zxing.min.js">
   avec son empreinte SRI (le navigateur refuse un fichier modifié). Depuis app.js, chargement paresseux :
     let lecteurCode = null;
     function chargeLecteurCode() {
       if (window.MerlinCode) return window.MerlinCode.pret;
       if (!lecteurCode) {
         lecteurCode = new Promise((ok, ko) => {
           const s = document.createElement("script");
           s.src = "/lecteur-code.js";
           s.onload = () => window.MerlinCode.pret.then(ok, ko);
           s.onerror = () => ko(new Error("Le lecteur de codes-barres ne se charge pas."));
           document.head.append(s);
         }).catch((e) => { lecteurCode = null; throw e; });
       }
       return lecteurCode;
     }
     // puis : await chargeLecteurCode(); toutes les 150 à 250 ms : const code = MerlinCode.lire(video);
   Mise à jour de ZXing : nouveau fichier, puis INTEGRITE_ZXING ci-dessous (sha384 en base64 du fichier). */
"use strict";
(() => {
  if (window.MerlinCode) return; // script chargé deux fois : la première instance reste

  const CHEMIN_ZXING = "/vendor/zxing/zxing.min.js";
  const INTEGRITE_ZXING = "sha384-0ASr5PEWAMtTnWsn0PzKmioHVDA4+QqFiJr94io/0DCrGP6E1gRAmbO6O8y5WZW9";
  // une image plus grande est réduite (vidéo 4K) : assez de pixels par barre, décodage plus court
  const COTE_MAX = 1920;

  let Z = null; // espace de noms ZXing
  let lecteur = null; // MultiFormatReader, indices fixés une fois (lecture continue)
  let toile = null;
  let ctx = null;

  function chargeZXing() {
    if (window.ZXing) return Promise.resolve(window.ZXing);
    return new Promise((ok, ko) => {
      const s = document.createElement("script");
      s.src = CHEMIN_ZXING;
      s.integrity = INTEGRITE_ZXING;
      s.async = true;
      s.onload = () => (window.ZXing ? ok(window.ZXing) : ko(new Error("ZXing absent après chargement")));
      s.onerror = () => ko(new Error(`chargement de ${CHEMIN_ZXING} impossible`));
      document.head.append(s);
    });
  }

  function construit(zx) {
    const f = zx.BarcodeFormat;
    const indices = new Map([
      [zx.DecodeHintType.POSSIBLE_FORMATS, [f.EAN_13, f.EAN_8, f.UPC_A, f.UPC_E]],
      [zx.DecodeHintType.TRY_HARDER, true],
    ]);
    const l = new zx.MultiFormatReader();
    l.setHints(indices);
    return l;
  }

  // dimensions de l'image source ; null si elle n'a encore rien à montrer
  function dimensions(source) {
    if (source instanceof HTMLVideoElement) {
      if (source.readyState < 2) return null; // HAVE_CURRENT_DATA : pas encore d'image
      return [source.videoWidth, source.videoHeight];
    }
    if (source instanceof HTMLCanvasElement) return [source.width, source.height];
    throw new TypeError("MerlinCode.lire : HTMLCanvasElement ou HTMLVideoElement attendu");
  }

  // niveaux de gris de l'image, sur fond blanc (une zone transparente compte comme blanche)
  function luminances(source, largeur, hauteur) {
    const echelle = Math.min(1, COTE_MAX / Math.max(largeur, hauteur));
    const l = Math.max(1, Math.round(largeur * echelle));
    const h = Math.max(1, Math.round(hauteur * echelle));
    if (!toile) {
      toile = document.createElement("canvas");
      ctx = toile.getContext("2d", { willReadFrequently: true });
    }
    if (toile.width !== l || toile.height !== h) {
      toile.width = l;
      toile.height = h;
    }
    ctx.fillStyle = "#fff";
    ctx.fillRect(0, 0, l, h);
    ctx.drawImage(source, 0, 0, l, h);
    const px = ctx.getImageData(0, 0, l, h).data;
    const lum = new Uint8ClampedArray(l * h);
    for (let i = 0, j = 0; j < lum.length; i += 4, j += 1) {
      lum[j] = (px[i] * 77 + px[i + 1] * 150 + px[i + 2] * 29) >> 8; // 0,30 R + 0,59 V + 0,11 B
    }
    return [lum, l, h];
  }

  function lire(source) {
    const dim = dimensions(source);
    if (!lecteur || !dim || !dim[0] || !dim[1]) return null;
    const [lum, l, h] = luminances(source, dim[0], dim[1]);
    let resultat;
    try {
      const image = new Z.BinaryBitmap(new Z.HybridBinarizer(new Z.RGBLuminanceSource(lum, l, h)));
      resultat = lecteur.decodeWithState(image);
    } catch (e) {
      // NotFoundException (pas de code), ChecksumException, FormatException… : rien de lisible sur cette image
      if (e instanceof Z.Exception) return null;
      throw e;
    }
    const texte = resultat && resultat.getText();
    return typeof texte === "string" && /^[0-9]+$/.test(texte) ? texte : null;
  }

  const MerlinCode = { lire, pret: null };
  MerlinCode.pret = chargeZXing().then((zx) => {
    Z = zx;
    lecteur = construit(zx);
    return MerlinCode;
  });
  MerlinCode.pret.catch(() => {}); // l'échec reste visible par qui attend pret, sans « rejet non traité »
  window.MerlinCode = Object.freeze(MerlinCode);
})();
