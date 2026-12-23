# ZXing barcode decoder (vendored)

- What: `@zxing/library` 0.21.3, file `umd/index.min.js` copied unchanged from the npm package (registry.npmjs.org, 19 Dec 2026).
- sha256: d7cc8f69dd70bdcf3ac00c9ae572bf2acb9f4132ba379c72df842e4db918652d
- Licence: the package's LICENSE file (Apache License 2.0, copied here); its package.json says MIT. Both allow copying it into this repository.
- Why: the phone stocktake page (/stocktake) decodes barcodes from the camera with the browser's own BarcodeDetector when it has one
  (Chrome on Android) and with this file otherwise (Safari on iPhone). It is served from this app (/assets/paris_erp/vendor/zxing/), never from
  an outside address, so the program keeps working on any server with no outside service (owner's ownership rule, 19 Dec 2026).
