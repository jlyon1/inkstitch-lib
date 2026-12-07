// Pyodide proof of concept: Ink/Stitch's batch lettering in WebAssembly.
//   bun poc.mjs "Hello World" "Apex Lake" "Auberge Marif" ...
import { loadPyodide, version } from "pyodide";
import { readdirSync, readFileSync, statSync, writeFileSync, mkdirSync } from "node:fs";
import { join, relative } from "node:path";

const here = import.meta.dir;
const [text = "Hello World", ...fonts] = process.argv.slice(2);
const timings = {};
const clock = async (name, fn) => {
  const start = performance.now();
  const result = await fn();
  timings[name] = +((performance.now() - start) / 1000).toFixed(2);
  return result;
};

const pyodide = await clock("start Pyodide", () =>
  loadPyodide({ packageBaseUrl: `https://cdn.jsdelivr.net/pyodide/v${version}/full/` }),
);

await clock("load packages", () =>
  pyodide.loadPackage(
    ["numpy", "shapely", "lxml", "pillow", "networkx", "scipy", "webencodings", "cssselect", "platformdirs", "svgwrite"],
    { messageCallback: () => {} },
  ),
);

// Copy the staged tree into Pyodide's in-memory filesystem, file by file,
// as a browser would have to (no host filesystem to mount there).
let bytes = 0;
await clock("write files", () => {
  const root = join(here, "fs");
  const walk = (dir) => {
    for (const name of readdirSync(dir)) {
      const path = join(dir, name);
      const target = "/" + relative(root, path);
      if (statSync(path).isDirectory()) {
        pyodide.FS.mkdirTree(target);
        walk(path);
      } else {
        const data = readFileSync(path);
        bytes += data.length;
        pyodide.FS.writeFile(target, data);
      }
    }
  };
  walk(root);
});

await clock("import Ink/Stitch", () => pyodide.runPythonAsync("import sys; sys.path.insert(0, '/app'); import wasm_render"));

const render = pyodide.globals.get("__import__")("wasm_render").render;
const out = join(here, "out");
mkdirSync(out, { recursive: true });
const renders = [];
for (const font of fonts) {
  for (const pass of ["cold", "warm"]) {
    const [pes, seconds] = render(text, font).toJs();
    const file = join(out, `${font.replaceAll(" ", "_")}_${pass}.pes`);
    writeFileSync(file, pes);
    renders.push({ font, pass, seconds: +seconds.toFixed(2), bytes: pes.length });
  }
}

console.log(JSON.stringify({ pyodide: version, python: pyodide.runPython("import sys; sys.version.split()[0]"), filesystemMB: +(bytes / 1e6).toFixed(1), timings, renders }, null, 2));
