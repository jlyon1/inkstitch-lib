#!/usr/bin/env python3
"""
Simple CLI tool to convert text to embroidery files using Ink/Stitch fonts.
Usage: python batch_text_to_pes.py "Text" output.pes --font FontName --scale 100

Can also be imported as a library:
    from batch_text_to_pes import text_to_embroidery

    text_to_embroidery(
        text="Hello World",
        output_path="output.pes",
        font="CooperMarif",
        scale=100
    )
"""
import io
import pystitch
import sys
import os
import asyncio
import tempfile
import hashlib
import time
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from functools import lru_cache
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi import BackgroundTasks, FastAPI, Query
from fastapi.middleware.gzip import GZipMiddleware
from svgpathtools import parse_path
from lxml import etree as ET


def normalize_to_height(svg_root, target_height_mm):
    ns = {"svg": "http://www.w3.org/2000/svg"}

    min_x = float("inf")
    min_y = float("inf")
    max_x = float("-inf")
    max_y = float("-inf")

    for path_el in svg_root.findall(".//svg:path", ns):
        d = path_el.get("d")
        if not d:
            continue

        path = parse_path(d)
        xmin, xmax, ymin, ymax = path.bbox()

        min_x = min(min_x, xmin)
        min_y = min(min_y, ymin)
        max_x = max(max_x, xmax)
        max_y = max(max_y, ymax)

    if min_x == float("inf"):
        return

    height = max_y - min_y

    if height == 0:
        return

    scale_factor = target_height_mm / height

    cx = (min_x + max_x) / 2
    cy = (min_y + max_y) / 2

    existing = svg_root.get("transform", "")

    svg_root.set(
        "transform",
        f"{existing} translate({-cx}, {-cy}) scale({scale_factor})"
    )

app = FastAPI(dependencies=[])

# Add GZip compression for responses over 1KB
app.add_middleware(GZipMiddleware, minimum_size=1000)

# Add project root to path
# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# Font preview directory (adjust if needed)
FONT_PREVIEW_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'fonts', 'src')
from lib.lettering.utils import get_font_list

# The API parses the same few style strings tens of thousands of times per
# render; see the module's docstring. Only here, not for the Inkscape extension.
from lib.utils import style_cache
style_cache.install()

# Reuse each glyph's stitches across designs; see the module's docstring for
# what that trades. INKSTITCH_GLYPH_CACHE=0 stitches every element, as before.
if os.environ.get("INKSTITCH_GLYPH_CACHE", "1") != "0":
    from lib.extensions.batch_lettering import BatchLettering
    from lib.lettering import glyph_stitch_cache
    BatchLettering.glyph_cache = glyph_stitch_cache.from_environment()

# The SVG-digitizing pipeline (normalize -> digitize+check) -- see its own
# module docstring. A separate router rather than routes defined here, since
# it's a genuinely separate pipeline from this file's text-to-embroidery one.
from svg_digitize_api import router as svg_digitize_router
app.include_router(svg_digitize_router)

# Cache directory for rendered embroidery files
CACHE_DIR = os.path.join(tempfile.gettempdir(), 'inkstitch_cache')
os.makedirs(CACHE_DIR, exist_ok=True)

TARGET_MM = 0.45 * 25.4

# Cached font list - load once and reuse
@lru_cache(maxsize=1)
def get_cached_font_list():
    """Cache font list in memory to avoid repeated disk I/O"""
    fonts = get_font_list(show_font_path_warning=False)
    font_list = []
    for font in sorted(fonts, key=lambda f: f.name):
        preview_path = None
        if hasattr(font, 'preview_image') and font.preview_image:
            preview_path = font.preview_image
        elif hasattr(font, 'preview') and font.preview:
            preview_path = font.preview
        preview_url = None
        if preview_path:
            preview_url = f"/fonts/preview/{font.name}"
        font_list.append({
            "name": font.name,
            "preview": preview_url
        })
    return font_list

# API route to list available fonts with preview info
@app.get("/fonts")
async def list_fonts():
    """List all available fonts (cached for performance)"""
    return JSONResponse(content=get_cached_font_list())

from lxml import etree
from inkex.elements._parser import SVG_PARSER
from lib.extensions.batch_lettering import BatchLettering


def create_minimal_svg():
    """Create a minimal SVG document for the extension using inkex parser."""
    svg_string = '''<svg xmlns="http://www.w3.org/2000/svg"
     xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape"
     xmlns:inkstitch="http://inkstitch.org/namespace"
     width="200mm" height="200mm" viewBox="-100 -100 400 400">
  <defs/>
  <metadata>
    <inkstitch:inkstitch-metadata>
      <inkstitch:inkstitch-version>3.0</inkstitch:inkstitch-version>
      <inkstitch:collapse_len_mm>3.0</inkstitch:collapse_len_mm>
      <inkstitch:min_stitch_len_mm>0.2</inkstitch:min_stitch_len_mm>
      <inkstitch:thread-palette></inkstitch:thread-palette>
    </inkstitch:inkstitch-metadata>
  </metadata>
</svg>'''

    # Parse using inkex's SVG_PARSER which provides proper inkex element classes
    return etree.fromstring(svg_string.encode('utf-8'), parser=SVG_PARSER)


def text_to_embroidery(
    text,
    output_path,
    font='CooperMarif',
    scale=100,
    trim='off',
    color_sort='off',
    text_align='left',
    letter_spacing=0.0,
    word_spacing=0.0,
    line_height=0.0,
    use_command_symbols=False,
    write_svg=False,
):
    """
    Convert text to an embroidery file using Ink/Stitch fonts.

    This function can be imported and called from other Python scripts.

    Args:
        text (str): Text to embroider
        output_path (str): Output file path (.pes, .dst, .jef, etc.)
        font (str): Font name (default: 'CooperMarif')
        scale (int): Scale percentage (default: 100)
        trim (str): Trim option - 'off', 'line', 'word', 'glyph' (default: 'off')
        color_sort (str): Color sorting - 'off', 'all', 'line', 'word' (default: 'off')
        text_align (str): Text alignment - 'left', 'center', 'right', 'block', 'letterspacing' (default: 'left')
        letter_spacing (float): Letter spacing in mm (default: 0.0)
        word_spacing (float): Word spacing in mm (default: 0.0)
        line_height (float): Line height in mm (default: 0.0)
        use_command_symbols (bool): Use command symbols (default: False)

    Returns:
        str: Path to the created embroidery file

    Raises:
        ValueError: If output format is not supported or file cannot be created
        Exception: If embroidery generation fails

    Example:
        >>> from batch_text_to_pes import text_to_embroidery
        >>> output = text_to_embroidery(
        ...     text="Hello World",
        ...     output_path="output.pes",
        ...     font="Apex Lake",
        ...     scale=150
        ... )
        >>> print(f"Created: {output}")
    """
    import threading

    # Fix for FastAPI thread pool compatibility with InkStitch's threading checks
    # InkStitch expects threads to have a 'stop' Event attribute (see lib/utils/threading.py:21)
    current_thread = threading.current_thread()
    if not hasattr(current_thread, 'stop') or not isinstance(getattr(current_thread, 'stop', None), threading.Event):
        current_thread.stop = threading.Event()

    # Determine output format from file extension
    output_format = os.path.splitext(output_path)[1][1:].lower()
    if not output_format:
        output_format = 'pes'
        output_path += '.pes'

    # Create minimal SVG element
    svg = create_minimal_svg()

    # Create BatchLettering instance with the SVG element
    ext = BatchLettering(svg)

    # Set up arguments
    cmd_args = [
        f'--text={text}',
        f'--font={font}',
        f'--scale={scale}',
        f'--file-formats={output_format}',
        f'--trim={trim}',
        f'--color-sort={color_sort}',
        f'--text-align={text_align}',
        f'--letter_spacing={letter_spacing}',
        f'--word_spacing={word_spacing}',
        f'--line_height={line_height}',
    ]
    if use_command_symbols:
        cmd_args.append('--use-command-symbols=true')

    try:
        ret = ext.effect_new(cmd_args)

        # The lettered SVG, for the command line only. The API returns the
        # patterns and never reads this file, and writing it to the old cache
        # path made every repeated request fail.
        if write_svg:
            normalize_to_height(svg, target_height_mm=10)
            tree = etree.ElementTree(svg)
            tree.write(output_path, encoding='utf-8', xml_declaration=True, pretty_print=True)
        return ret
    except SystemExit:
        return None


def main():
    import argparse

    # print([f.name for f in get_font_list(show_font_path_warning=False)])

    parser = argparse.ArgumentParser(
        description='Convert text to embroidery files using Ink/Stitch fonts',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog='''
Examples:
  %(prog)s "Hello World" output.pes
  %(prog)s "Text" out.dst --font "Apex Lake" --scale 150
  %(prog)s "Custom" out.pes --font "Abécédaire AGS" --letter-spacing 2.0 --trim line
  %(prog)s "Centered" out.pes --text-align center --line-height 5.0
        ''')

    parser.add_argument('text', help='Text to embroider')
    parser.add_argument('output', help='Output file path (.pes, .dst, .jef, etc.)')
    parser.add_argument('--font', default='CooperMarif', help='Font name (default: CooperMarif)')
    parser.add_argument('--scale', type=int, default=100, help='Scale percentage (default: 100)')
    parser.add_argument('--trim', choices=['off', 'line', 'word', 'glyph'], default='off',
                        help='Trim/cut thread option (default: off)')
    parser.add_argument('--color-sort', choices=['off', 'all', 'line', 'word'], default='off',
                        help='Sort stitches by color (default: off)')
    parser.add_argument('--text-align', choices=['left', 'center', 'right', 'block', 'letterspacing'],
                        default='left', help='Text alignment (default: left)')
    parser.add_argument('--letter-spacing', type=float, default=0.0,
                        help='Letter spacing in mm (default: 0.0)')
    parser.add_argument('--word-spacing', type=float, default=0.0,
                        help='Word spacing in mm (default: 0.0)')
    parser.add_argument('--line-height', type=float, default=0.0,
                        help='Line height in mm (default: 0.0)')
    parser.add_argument('--use-command-symbols', action='store_true',
                        help='Use command symbols for trims/stops')

    args = parser.parse_args()

    try:
        output = text_to_embroidery(
            text=args.text,
            output_path=args.output,
            font=args.font,
            scale=args.scale,
            trim=args.trim,
            color_sort=args.color_sort,
            text_align=args.text_align,
            letter_spacing=args.letter_spacing,
            word_spacing=args.word_spacing,
            line_height=args.line_height,
            use_command_symbols=args.use_command_symbols,
            write_svg=True,
        )
        print(f"✓ Created {output}")
        return True
    except Exception as e:
        print(f"Error: {e}")
        return False

if __name__ == "__main__":
    main()

def cleanup_file(filepath: str):
    """Background task to cleanup temporary files"""
    try:
        if os.path.exists(filepath):
            os.remove(filepath)
    except Exception:
        pass  # Ignore cleanup errors

# Renders run on this one thread, so a render no longer blocks the event loop
# (and /fonts and the previews behind it), and one worker process renders one
# design at a time. Ink/Stitch was written for one extension run per process
# and keeps module-level state, and gains nothing from threads under the GIL
# anyway: concurrent renders come from gunicorn's worker processes.
#
# A thread of our own, not FastAPI's threadpool: text_to_embroidery sets a
# `stop` Event on the current thread for Ink/Stitch's check_stop_flag, and on
# anyio's worker threads that attribute is the method anyio calls to retire an
# idle worker ("'Event' object is not callable").
_render_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="render")


def render_embroidery(**params):
    """Render without caching. The web app stores every design it makes by
    content key, so a repeat never reaches here; the cache that used to sit
    here never hit, and since 889494f8e a hit returned a path and failed."""
    return text_to_embroidery(output_path=os.path.join(CACHE_DIR, "unused.pes"), **params)


@app.get("/batch_text_to_pes")
async def batch_text_to_pes_endpoint(
    background_tasks: BackgroundTasks,
    text: str = Query(..., description="Text to embroider"),
    font: str = Query('CooperMarif', description="Font name"),
    scale: int = Query(100, description="Scale percentage"),
    trim: str = Query('off', description="Trim option: off, line, word, glyph"),
    color_sort: str = Query('off', description="Color sorting: off, all, line, word"),
    text_align: str = Query('left', description="Text alignment: left, center, right, block, letterspacing"),
    letter_spacing: float = Query(0.0, description="Letter spacing in mm"),
    word_spacing: float = Query(0.0, description="Word spacing in mm"),
    line_height: float = Query(0.0, description="Line height in mm"),
    use_command_symbols: bool = Query(False, description="Use command symbols")
):
    """
    Convert text to an embroidery file.

    The render runs on _render_executor's thread, so this doesn't hold up
    the event loop while it waits.
    """
    output_files = await asyncio.get_running_loop().run_in_executor(
        _render_executor,
        partial(
            render_embroidery,
            text=text,
            font=font,
            scale=scale,
            trim=trim,
            color_sort=color_sort,
            text_align=text_align,
            letter_spacing=letter_spacing,
            word_spacing=word_spacing,
            line_height=line_height,
            use_command_symbols=use_command_symbols,
        ),
    )

    # Generate filename for download (ASCII only for HTTP header compatibility)
    def safe_ascii(s):
        """Keep only ASCII alphanumeric, space, dash, underscore"""
        return "".join(c if c.isascii() and (c.isalnum() or c in (' ', '-', '_')) else '_' for c in s)

    safe_text = safe_ascii(text[:20])
    safe_font = safe_ascii(font)
    filename = f"{safe_text.replace(' ', '_')}_{safe_font.replace(' ', '_')}_{scale}.pes"
    headers = {"Content-Disposition": f"attachment; filename={filename}"}

    # Write embroidery pattern to bytes buffer
    fbytes = io.BytesIO()
    for pattern, settings in output_files:
        pystitch.write_pes(pattern, fbytes, settings)
    fbytes.seek(0)

    return StreamingResponse(
        iter([fbytes.read()]),
        media_type="application/octet-stream",
        headers=headers
    )

# API route to serve font preview images by font name
@app.get("/fonts/preview/{font_name}")
async def get_font_preview(font_name: str):
    """Serve font preview image (uses cached font list)"""
    # Use cached font list to avoid repeated disk I/O
    font_list = get_cached_font_list()
    font = next((f for f in font_list if f["name"] == font_name), None)

    if not font:
        return JSONResponse(status_code=404, content={"detail": "Font not found"})

    # Get actual font object for preview path
    fonts = get_font_list(show_font_path_warning=False)
    font_obj = next((f for f in fonts if f.name == font_name), None)

    if not font_obj:
        return JSONResponse(status_code=404, content={"detail": "Font not found"})

    preview_path = None
    if hasattr(font_obj, 'preview_image') and font_obj.preview_image:
        preview_path = font_obj.preview_image
    elif hasattr(font_obj, 'preview') and font_obj.preview:
        preview_path = font_obj.preview

    if not preview_path or not os.path.exists(preview_path):
        return JSONResponse(status_code=404, content={"detail": "Preview not found"})

    return FileResponse(preview_path)