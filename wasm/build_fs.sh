#!/usr/bin/env bash
# Stage what Pyodide needs into wasm/fs (for poc.mjs) and wasm/site/inkstitch-fs.zip
# (for the browser page): this checkout's batch API code and lib/, the data
# lib/ reads at runtime, the chosen fonts, and the pure-Python packages
# Pyodide doesn't ship, copied from a native virtualenv.
#
#   wasm/build_fs.sh [FONT_DIR] [font directory names...]
#
# FONT_DIR defaults to fonts/src. Production's fonts are image 6's, not the
# submodule's pin: copy them out of the image (docker create + docker cp
# /app/fonts) and pass that path. SITE_PACKAGES overrides the virtualenv.
set -euo pipefail

wasm="$(cd "$(dirname "$0")" && pwd)"
repo="$(dirname "$wasm")"
font_dir="${1:-$repo/fonts/src}"
shift || true
fonts=("$@")
[ ${#fonts[@]} -eq 0 ] && fonts=(auberge_marif apex_lake emilio_20_tricolore)
site_packages="${SITE_PACKAGES:-$repo/.venv/lib/python3.12/site-packages}"

rm -rf "$wasm/fs"
mkdir -p "$wasm/fs/app/fonts/src" "$wasm/fs/vendor"

cp "$repo/batch_text_to_pes.py" "$wasm/wasm_render.py" "$wasm/fs/app/"
cp -R "$repo/lib" "$repo/symbols" "$repo/tiles" "$repo/palettes" "$wasm/fs/app/"
for font in "${fonts[@]}"; do
  cp -R "$font_dir/$font" "$wasm/fs/app/fonts/src/"
done
for package in inkex tinycss2 trimesh pystitch svgpathtools colormath2; do
  cp -R "$site_packages/$package" "$wasm/fs/vendor/"
done
find "$wasm/fs" -name "__pycache__" -type d -prune -exec rm -rf {} +

mkdir -p "$wasm/site"
rm -f "$wasm/site/inkstitch-fs.zip"
(cd "$wasm/fs" && zip -qr -9 ../site/inkstitch-fs.zip . -x "*.DS_Store")
du -sh "$wasm/fs" "$wasm/site/inkstitch-fs.zip"
