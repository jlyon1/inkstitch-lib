"""Render text through the batch API and look at what came out.

A dev loop for working on batch_text_to_pes.py and lib/: run it, edit, run it
again. Each run asks for a render, saves the PES and a PNG preview to
batch_out/, opens the PNG, and prints the time, stitch count and a hash of the
PES bytes. Pass --baseline once to record the hashes; later runs then say
whether an optimisation changed the output.

By default the request goes through the real endpoint in-process (FastAPI's
TestClient), so no server is needed and a debugger stops at breakpoints in
lib/. --url sends the same request to a running server instead.

    .venv/bin/python batch_loop.py "Hello World" -f "Apex Lake" -f "Auberge Marif"
    .venv/bin/python batch_loop.py "Hello World" -f "Apex Lake" --baseline
    .venv/bin/python batch_loop.py "Hello World" --repeat 3 --no-open
    .venv/bin/python batch_loop.py "Hello World" --url http://127.0.0.1:8000
"""

import argparse
import cProfile
import hashlib
import json
import os
import pstats
import re
import subprocess
import sys
import time

import pystitch

HERE = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(HERE, "batch_out")
BASELINES = os.path.join(OUT_DIR, "baselines.json")


def make_requester(url):
    if url:
        import requests

        def get(params, profiler=None):
            if profiler:
                raise SystemExit("--profile needs the in-process mode; drop --url")
            response = requests.get(f"{url}/batch_text_to_pes", params=params, timeout=600)
            return response.status_code, response.content

        return get

    sys.path.insert(0, HERE)
    import batch_text_to_pes
    from fastapi.testclient import TestClient

    # raise_server_exceptions: an error inside the render surfaces here with
    # its real traceback (and stops the debugger there) instead of as a 500.
    client = TestClient(batch_text_to_pes.app, raise_server_exceptions=True)

    # TestClient runs the endpoint on another thread, and cProfile only sees
    # the thread that enables it, so the profiler is switched on inside the
    # render itself.
    active = {"profiler": None}
    render = batch_text_to_pes.text_to_embroidery

    def profiled_render(*args, **kwargs):
        profiler = active["profiler"]
        if profiler is None:
            return render(*args, **kwargs)
        profiler.enable()
        try:
            return render(*args, **kwargs)
        finally:
            profiler.disable()

    batch_text_to_pes.text_to_embroidery = profiled_render

    def get(params, profiler=None):
        active["profiler"] = profiler
        try:
            response = client.get("/batch_text_to_pes", params=params)
        finally:
            active["profiler"] = None
        return response.status_code, response.content

    return get


def slug(value):
    return re.sub(r"[^A-Za-z0-9]+", "_", value).strip("_")[:40]


def load_baselines():
    try:
        with open(BASELINES) as f:
            return json.load(f)
    except FileNotFoundError:
        return {}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("text", nargs="?", default="Hello World")
    parser.add_argument("-f", "--font", action="append", help="repeatable (default: Apex Lake)")
    parser.add_argument("-s", "--scale", type=int, default=100, help="percent (default 100)")
    parser.add_argument("--repeat", type=int, default=1, help="renders per font; the first includes loading the font")
    parser.add_argument("--url", help="a running server, e.g. http://127.0.0.1:8000 (default: in-process)")
    parser.add_argument("--baseline", action="store_true", help="record these outputs as the reference")
    parser.add_argument("--no-open", action="store_true", help="don't open the PNG previews")
    parser.add_argument(
        "--profile",
        nargs="?",
        const="cumulative",
        metavar="SORT",
        help="profile each font's last render (in-process only); prints the top calls, "
        "sorted by SORT (cumulative, tottime), and saves batch_out/<name>.prof",
    )
    args = parser.parse_args()

    fonts = args.font or ["Apex Lake"]
    os.makedirs(OUT_DIR, exist_ok=True)
    get = make_requester(args.url)
    baselines = load_baselines()
    previews = []

    for font in fonts:
        params = {"text": args.text, "font": font, "scale": args.scale}
        key = f"{font}|{args.scale}|{args.text}"
        times = []
        profiler = None
        for attempt in range(args.repeat):
            if args.profile and attempt == args.repeat - 1:
                profiler = cProfile.Profile()
            start = time.perf_counter()
            try:
                status, body = get(params, profiler)
            except Exception as exc:
                # One broken font shouldn't lose the rest of the run. Under a
                # debugger it still stops here, with the real traceback.
                print(f"{font:24} ERROR {type(exc).__name__}: {exc}")
                break
            times.append(time.perf_counter() - start)
            if status != 200:
                print(f"{font:24} HTTP {status}: {body[:500].decode(errors='replace')}")
                break
        else:
            name = slug(f"{font}_{args.scale}_{args.text}")
            pes_path = os.path.join(OUT_DIR, name + ".pes")
            png_path = os.path.join(OUT_DIR, name + ".png")
            with open(pes_path, "wb") as f:
                f.write(body)
            pattern = pystitch.read(pes_path)
            with open(png_path, "wb") as f:
                pystitch.write_png(pattern, f)
            previews.append(png_path)

            digest = hashlib.sha256(body).hexdigest()[:12]
            if args.baseline:
                baselines[key] = digest
                verdict = "baseline saved"
            elif key not in baselines:
                verdict = "no baseline"
            elif baselines[key] == digest:
                verdict = "same as baseline"
            else:
                verdict = f"DIFFERENT from baseline {baselines[key]}"

            left, top, right, bottom = pattern.bounds()
            timing = "  ".join(f"{t:.2f}s" for t in times)
            print(
                f"{font:24} {timing:24} {len(pattern.stitches):7} stitches  "
                f"{(right - left) / 10:6.1f}x{(bottom - top) / 10:.1f} mm  "
                f"{len(pattern.threadlist)} colors  {digest}  {verdict}"
            )
            if profiler:
                # The profiled render runs slower than the timings above; read
                # the shares, not the seconds. Open the .prof in snakeviz for more.
                profiler.dump_stats(os.path.join(OUT_DIR, name + ".prof"))
                stats = pstats.Stats(profiler)
                stats.sort_stats(args.profile).print_stats(30)

    if args.baseline:
        with open(BASELINES, "w") as f:
            json.dump(baselines, f, indent=2, sort_keys=True)

    if previews and not args.no_open:
        subprocess.run(["open", *previews], check=False)


if __name__ == "__main__":
    main()
