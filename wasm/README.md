# Batch lettering in WebAssembly (proof of concept)

The batch API's own `text_to_embroidery`, glyph stitch cache included, running
on [Pyodide](https://pyodide.org) (CPython compiled to WebAssembly). Nothing
is ported: only the server parts are stubbed (see `wasm_render.py`).

## Run it

```sh
cd wasm && bun install
./build_fs.sh                 # or ./build_fs.sh /path/to/fonts/src apex_lake ...
bun poc.mjs "Hello World" "Auberge Marif" "Apex Lake" "EMILIO 20 TRICOLORE"
bun serve.mjs                 # browser page on http://localhost:8790
```

`poc.mjs` times each phase and writes each render's PES to `out/`.
`native_compare.py` renders the same text natively with the same code and
compares: run it from a checkout with the same fonts,
`.venv/bin/python wasm/native_compare.py wasm/out "Hello World" <fonts...>`.
The page (`site/`) loads Pyodide in a Web Worker, draws the stitches and
offers the PES for download. Pyodide's packages come from the jsDelivr CDN.

## Results (2026-12-07, Pyodide 314.0.8 / Python 3.14, Bun on an M-series Mac)

Output: Auberge Marif byte-identical to native; Apex Lake and EMILIO 20
TRICOLORE every needle point identical (50,774 and 133,454), with bytes
differing only outside the needle points.

| | WebAssembly | native |
| --- | --- | --- |
| start Pyodide / load packages / import Ink/Stitch | 1.1 s / 1.4 s / 3.0 s | — |
| Auberge Marif, cold / cached | 3.7 s / 0.64 s | ~0.7 s / 0.06 s |
| Apex Lake, cold / cached | 22.4 s / 4.7 s | ~6.5 s / 1.1 s |
| EMILIO 20 TRICOLORE, cold / cached | 74 s / 5.6 s | ~16.5 s / — |

About 4x native for the heavy fonts, 10x for the light ones.

Download: 37.6 MB of Pyodide and packages from the CDN, plus 3.8 MB for this
code, its data and three fonts. Most of it can go: scipy (13.9 MB) is only
there for `trimesh.path.traversal.resample_path` in
`lib/stitches/contour_fill.py`, and matplotlib (6.9 MB), fonttools and their
dependencies come with Pyodide's networkx package, which lists them, though
Ink/Stitch doesn't use them. Without both, roughly 12-14 MB before fonts
(250 MB in all; load one font at a time).

## What had to change

- `sqlite3` isn't in Pyodide. Ink/Stitch's own element cache imports it at
  load and is on by default (`cache_size` 100 MB, `lib/utils/settings.py`):
  stubbed, and turned off. The glyph cache's disk tier (diskcache) can't run
  either; in a browser it would be IndexedDB.
- `lib/exceptions.get_os_version` has no Emscripten branch, so any stitching
  error turned into an UnboundLocalError: patched in `wasm_render.py`.
- Bun only: Pyodide wants an ArrayBuffer, not a Node Buffer (`check_page.mjs`).
