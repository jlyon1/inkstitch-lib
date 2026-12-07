"""Render text through the batch API's own text_to_embroidery inside Pyodide.

Only the server parts are stubbed: FastAPI (the module defines routes at
import), the SVG-digitizing router, and sqlite3, which Pyodide doesn't ship
and which Ink/Stitch's own disk cache imports at load (that cache is off:
cache_size is 0). The glyph stitch cache runs in memory only.
"""

import io
import os
import sys
import time
import types

sys.path[:0] = ["/app", "/vendor"]
os.environ.setdefault("INKSTITCH_GLYPH_CACHE_DIR", "")


def _stub(name, **attrs):
    module = types.ModuleType(name)
    module.__dict__.update(attrs)
    sys.modules[name] = module
    return module


class _App:
    def __init__(self, *args, **kwargs):
        pass

    def get(self, *args, **kwargs):
        return lambda function: function

    post = get

    def add_middleware(self, *args, **kwargs):
        pass

    def include_router(self, *args, **kwargs):
        pass


_stub("fastapi", FastAPI=_App, APIRouter=_App, BackgroundTasks=object,
      Query=lambda *args, **kwargs: None, HTTPException=Exception)
_stub("fastapi.responses", FileResponse=object, JSONResponse=object, StreamingResponse=object)
_stub("fastapi.middleware")
_stub("fastapi.middleware.gzip", GZipMiddleware=object)
_stub("svg_digitize_api", router=None)


class _DatabaseError(Exception):
    pass


_stub("sqlite3", DatabaseError=_DatabaseError, OperationalError=_DatabaseError)
_stub("diskcache", Cache=None)

_t = time.perf_counter()
import pystitch  # noqa: E402
import batch_text_to_pes  # noqa: E402
IMPORT_SECONDS = time.perf_counter() - _t

# Ink/Stitch's error report asks for the OS version and has no branch for
# Emscripten, which turns any stitching error into an UnboundLocalError.
import lib.exceptions  # noqa: E402
lib.exceptions.get_os_version = lambda: "Pyodide (Emscripten)"

# Ink/Stitch's own element cache (a diskcache; cache_size defaults to 100 MB
# in a fresh environment) needs sqlite3, which Pyodide doesn't ship.
from lib.utils.settings import global_settings  # noqa: E402
global_settings._settings["cache_size"] = 0


def render(text, font, scale=100):
    """PES bytes for `text`, and the seconds it took."""
    start = time.perf_counter()
    patterns = batch_text_to_pes.text_to_embroidery(text, "/tmp/unused.pes", font=font, scale=scale)
    buffer = io.BytesIO()
    for pattern, settings in patterns:
        pystitch.write_pes(pattern, buffer, settings)
    return buffer.getvalue(), time.perf_counter() - start


def render_for_page(text, font, scale=100):
    """(PES bytes, JSON for drawing, seconds): the drawing data is the file read
    back, so the page shows exactly what would be sewn."""
    import json
    pes, seconds = render(text, font, scale)
    pattern = pystitch.read_pes(io.BytesIO(pes))
    colors = ["#%06x" % (thread.color & 0xFFFFFF) for thread in pattern.threadlist] or ["#000000"]
    stitches = [(x, y, command & 0xFF) for x, y, command in pattern.stitches]
    drawing = json.dumps({"colors": colors, "stitches": stitches, "STITCH": pystitch.STITCH,
                          "COLOR_CHANGE": pystitch.COLOR_CHANGE, "JUMP": pystitch.JUMP, "TRIM": pystitch.TRIM})
    return pes, drawing, seconds
