// Ink/Stitch lettering in a Web Worker, on Pyodide.
const PYODIDE = "https://cdn.jsdelivr.net/pyodide/v314.0.8/full/";
importScripts(PYODIDE + "pyodide.js");

const ready = (async () => {
  const timings = {};
  let t = performance.now();
  const lap = (name) => {
    const now = performance.now();
    timings[name] = +((now - t) / 1000).toFixed(2);
    t = now;
  };
  const pyodide = await loadPyodide({ indexURL: PYODIDE });
  lap("start Pyodide");
  await pyodide.loadPackage(
    ["numpy", "shapely", "lxml", "pillow", "networkx", "scipy", "webencodings", "cssselect", "platformdirs", "svgwrite"],
    { messageCallback: () => {} },
  );
  lap("load packages");
  const zip = await (await fetch("inkstitch-fs.zip")).arrayBuffer();
  lap("download code + fonts");
  pyodide.unpackArchive(zip, "zip", { extractDir: "/" });
  lap("unpack");
  await pyodide.runPythonAsync("import sys; sys.path.insert(0, '/app'); import wasm_render");
  lap("import Ink/Stitch");
  postMessage({ type: "ready", timings });
  return pyodide.pyimport("wasm_render");
})();

onmessage = async ({ data: { text, font } }) => {
  const wasmRender = await ready;
  try {
    const [pes, drawing, seconds] = wasmRender.render_for_page(text, font).toJs();
    postMessage({ type: "done", pes, drawing: JSON.parse(drawing), seconds }, [pes.buffer]);
  } catch (error) {
    postMessage({ type: "error", message: String(error) });
  }
};
