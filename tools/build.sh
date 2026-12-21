#!/usr/bin/env bash
# Build the suite into dist/ (static site) and dist/artifact/ (claude.ai page).
# Needs: rust target wasm32-unknown-unknown, wasm-bindgen-cli 0.2.129.
# Optional: wasm-opt on PATH (or WASM_OPT=path) shrinks the wasm further.
set -euo pipefail
cd "$(dirname "$0")/.."
cargo build --release --target wasm32-unknown-unknown -p listen-web
rm -rf dist && mkdir -p dist/artifact
wasm-bindgen --target web --no-typescript --out-dir dist \
  target/wasm32-unknown-unknown/release/listen_web.wasm
OPT="${WASM_OPT:-$(command -v wasm-opt || true)}"
if [ -n "$OPT" ]; then
  "$OPT" -Oz --enable-bulk-memory --enable-nontrapping-float-to-int --enable-sign-ext \
    --enable-mutable-globals -o dist/listen_web_bg.wasm dist/listen_web_bg.wasm
fi
cp web/manifest.webmanifest dist/
cp -r web/icons dist/
# claude.ai artifact: the host supplies the document skeleton and publishes
# all three files together, so their names stay plain.
cp web/app.html dist/artifact/index.html
cp dist/listen_web.js dist/listen_web_bg.wasm dist/artifact/
# Static site: the page names this exact build of its code. A browser holding
# an older page can never pair it with newer code, or the other way round.
VERSION="$(cat dist/listen_web.js dist/listen_web_bg.wasm | shasum -a 256 | cut -c1-12)"
versioned() {
  sed -e "s|listen_web\.js|listen_web.$VERSION.js|g" \
      -e "s|listen_web_bg\.wasm|listen_web_bg.$VERSION.wasm|g" "$@"
}
versioned dist/listen_web.js > "dist/listen_web.$VERSION.js"
rm dist/listen_web.js
mv dist/listen_web_bg.wasm "dist/listen_web_bg.$VERSION.wasm"
versioned web/sw.js > dist/sw.js
# A real document head around the shared page body.
{
  cat <<'HEAD'
<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="theme-color" content="#D6E7E2">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-status-bar-style" content="default">
<meta name="description" content="Ear-training games for children aged 2 to 5: high and low, same and different, up and down, timbre, beat, Do Re Mi.">
<link rel="manifest" href="manifest.webmanifest">
<link rel="icon" href="icons/icon-192.png">
<link rel="apple-touch-icon" href="icons/icon-180.png">
<script>
  // Start the WASM request while the browser fetches the JS loader. Pass the
  // same response to that loader; a preload hint can double-fetch in WebKit.
  const appWasmResponse = fetch("./listen_web_bg.wasm");
  // The loader below reports errors, even if this response comes back first.
  appWasmResponse.catch(() => {});
</script>
HEAD
  sed -e 's|^init().catch|init({module_or_path: appWasmResponse}).catch|' \
      -e 's|</script>|if ("serviceWorker" in navigator) navigator.serviceWorker.register("./sw.js").catch(() => {});\n</script>|' web/app.html
  printf '</html>\n'
} | versioned > dist/index.html
ls -l dist/listen_web*
