"""Polyline.interpolate must equal shapely's LineString.interpolate exactly.

Not approximately: satin stitches are plotted from these points, and a
last-bit difference can move a stitch once the design is rounded to the
file's 0.1 mm grid. Run it on the platform that renders for real (the
linux/amd64 image), since GEOS's own float code is compiled per platform.

    python tests/test_polyline.py [cases]
"""

import os
import random
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import shapely.geometry as shgeo  # noqa: E402

from lib.utils.polyline import Polyline  # noqa: E402


def polylines(rng, cases):
    for _ in range(cases):
        n = rng.randint(2, 12)
        scale = 10 ** rng.uniform(-2, 3)
        points = [(rng.uniform(-1, 1) * scale, rng.uniform(-1, 1) * scale) for _ in range(n)]
        if rng.random() < 0.2:
            # Repeated points: zero-length segments.
            i = rng.randrange(n)
            points.insert(i, points[i])
        if rng.random() < 0.2:
            # Collinear runs and integer coordinates, common in font outlines.
            points = [(round(x), round(y)) for x, y in points]
        yield points


def fractions(rng, line, ours):
    yield from (0.0, 1.0, -0.1, 1.1, 0.5, 1e-12, 1 - 1e-12)
    # Exactly at, and just either side of, every segment boundary.
    if ours.length:
        for end in ours.ends:
            f = end / ours.length
            yield f
            yield f * (1 + 1e-15)
            yield f * (1 - 1e-15)
    for _ in range(30):
        yield rng.random()


def main():
    cases = int(sys.argv[1]) if len(sys.argv) > 1 else 20000
    rng = random.Random(1)
    checked = mismatched = 0
    for points in polylines(rng, cases):
        line = shgeo.LineString(points)
        ours = Polyline(points)
        if ours.length != line.length:
            mismatched += 1
            print(f"length {ours.length!r} != {line.length!r} for {points}")
            continue
        for f in fractions(rng, line, ours):
            theirs = line.interpolate(f, normalized=True)
            got = ours.interpolate(f)
            checked += 1
            if (got.x, got.y) != (theirs.x, theirs.y):
                mismatched += 1
                if mismatched <= 10:
                    print(f"f={f!r}: ours {(got.x, got.y)!r} shapely {(theirs.x, theirs.y)!r} for {points}")
    print(f"{checked} points checked, {mismatched} mismatches")
    sys.exit(1 if mismatched else 0)


if __name__ == "__main__":
    main()
