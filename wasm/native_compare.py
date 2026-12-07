"""Native render with the same code, fonts and settings as the Pyodide run
(glyph cache in memory, Ink/Stitch's own cache off); compare with its PES."""
import io, os, sys, types, hashlib, fastapi
os.environ["INKSTITCH_GLYPH_CACHE_DIR"] = ""
sys.path.insert(0, os.getcwd())
m = types.ModuleType("svg_digitize_api"); m.router = fastapi.APIRouter(); sys.modules["svg_digitize_api"] = m
import numpy as np, shapely, pystitch, batch_text_to_pes
from lib.utils.settings import global_settings
global_settings._settings["cache_size"] = 0
out = sys.argv[1]; text = sys.argv[2]
def needle(data):
    p = pystitch.read_pes(io.BytesIO(data))
    return np.array([(x, y) for x, y, c in p.stitches if (c & 0xFF) == pystitch.STITCH], float)
for font in sys.argv[3:]:
    for p in ("cold", "warm"):
        pats = batch_text_to_pes.text_to_embroidery(text, "/tmp/u.pes", font=font)
        buf = io.BytesIO()
        for pat, s in pats: pystitch.write_pes(pat, buf, s)
        native = buf.getvalue()
        wasm = open(os.path.join(out, f"{font.replace(' ', '_')}_{p}.pes"), "rb").read()
        if native == wasm:
            print(f"{font:22} {p}: identical bytes"); continue
        a, b = needle(native), needle(wasm)
        d = shapely.distance(shapely.points(b), shapely.LineString(a)) / 10
        print(f"{font:22} {p}: points {len(a)} vs {len(b)}, max {d.max():.2f} mm, 99th {np.percentile(d, 99):.2f} mm")
