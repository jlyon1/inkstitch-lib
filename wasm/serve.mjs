// Serves site/ on http://localhost:8790 for the WebAssembly proof of concept.
//   bun serve.mjs
const root = import.meta.dir + "/site";
Bun.serve({
  port: 8790,
  async fetch(request) {
    const path = new URL(request.url).pathname;
    const file = Bun.file(root + (path === "/" ? "/index.html" : path));
    return (await file.exists()) ? new Response(file) : new Response("Not found", { status: 404 });
  },
});
console.log("http://localhost:8790");
