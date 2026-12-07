import { loadPyodide, version } from "pyodide";
import { readFileSync } from "node:fs";
const py = await loadPyodide({ packageBaseUrl: `https://cdn.jsdelivr.net/pyodide/v${version}/full/` });
await py.loadPackage(["numpy", "shapely", "lxml", "pillow", "networkx", "scipy", "webencodings", "cssselect", "platformdirs", "svgwrite"], { messageCallback: () => {} });
py.unpackArchive(new Uint8Array(readFileSync(import.meta.dir + "/site/inkstitch-fs.zip")).buffer, "zip", { extractDir: "/" });
await py.runPythonAsync("import sys; sys.path.insert(0, '/app'); import wasm_render");
const [pes, drawing, seconds] = py.pyimport("wasm_render").render_for_page("Hi", "Auberge Marif").toJs();
const d = JSON.parse(drawing);
console.log({ pesIsBytes: pes instanceof Uint8Array, pesBytes: pes.length, stitches: d.stitches.length, colors: d.colors, seconds: +seconds.toFixed(2) });
