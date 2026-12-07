# Authors: see git history
#
# Copyright (c) 2026 Authors
# Licensed under the GNU GPL version 3.0 or later.  See the file LICENSE for details.

"""Point-along-a-polyline without shapely, bit for bit what shapely returns.

Satin columns sample their rails with LineString.interpolate(d, normalized=True)
hundreds of thousands of times per design. GEOS does a few multiplications for
each; the time goes on shapely's Python wrappers and array conversions around
them, and on turning the shapely Point back into an Ink/Stitch Point.

Polyline.interpolate repeats GEOS's own float operations in the same order
(GEOSInterpolateNormalized -> GEOSLength + LengthIndexedLine.extractPoint), so
the coordinates are identical, not merely close:

- length: Length::ofLine, a running sum of sqrt(dx*dx + dy*dy) per segment;
- location: LengthLocationMap::getLocation; a negative target counts back
  from the end (length + target), then getLocationForward: the first segment
  where (length so far + segment length) > target, with
  frac = (target - length so far) / segment length;
  target <= 0 is the first point, past the end the last;
- point: LinearLocation::pointAlongSegmentByFraction,
  frac <= 0 -> p0, frac >= 1 -> p1, else (p1 - p0) * frac + p0.

tests/test_polyline.py checks this against shapely.
"""

from bisect import bisect_right
from math import sqrt

from .geometry import Point


class Polyline:
    __slots__ = ("xs", "ys", "ends", "length")

    def __init__(self, points):
        xs = [float(p[0]) for p in points]
        ys = [float(p[1]) for p in points]
        # ends[i]: length up to the end of segment i, summed exactly as
        # Length::ofLine does, so ends[-1] is shapely's .length.
        ends = []
        total = 0.0
        for i in range(1, len(xs)):
            dx = xs[i] - xs[i - 1]
            dy = ys[i] - ys[i - 1]
            total += sqrt(dx * dx + dy * dy)
            ends.append(total)
        self.xs = xs
        self.ys = ys
        self.ends = ends
        self.length = total

    def interpolate(self, fraction):
        """The Point `fraction` of the way along, as
        LineString.interpolate(fraction, normalized=True)."""
        xs, ys = self.xs, self.ys
        target = fraction * self.length
        if target < 0.0:
            # LengthLocationMap::getLocation: a negative distance counts back
            # from the end.
            target = self.length + target
        if target <= 0.0:
            return Point(xs[0], ys[0])
        # GEOS walks the segments accumulating `total`; total + segLen for
        # segment i is ends[i], computed by the same additions in the same
        # order. The first segment with ends[i] > target is bisect_right.
        i = bisect_right(self.ends, target)
        if i >= len(self.ends):
            return Point(xs[-1], ys[-1])
        before = self.ends[i - 1] if i else 0.0
        x0, y0, x1, y1 = xs[i], ys[i], xs[i + 1], ys[i + 1]
        dx = x1 - x0
        dy = y1 - y0
        # The segment length again, as GEOS computes it (p1.distance(p0)),
        # not ends[i] - before, which can differ in the last bit.
        frac = (target - before) / sqrt(dx * dx + dy * dy)
        if frac <= 0.0:
            return Point(x0, y0)
        if frac >= 1.0:
            return Point(x1, y1)
        return Point(dx * frac + x0, dy * frac + y0)
