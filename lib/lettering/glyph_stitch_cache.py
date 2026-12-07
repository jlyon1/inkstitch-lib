# Authors: see git history
#
# Copyright (c) 2026 Authors
# Licensed under the GNU GPL version 3.0 or later.  See the file LICENSE for details.

"""Reuse a glyph's stitches across designs, keyed relative to the glyph.

Lettering is a row of glyphs, and every glyph is a copy of the same few
dozen elements moved into place. Ink/Stitch's own element cache
(Element._load_cached_stitch_groups) keys on the element's page position
and the page position of the previous stitch, so the same letter never hits
twice. This cache keys every input relative to the element's glyph instead:

- the element itself: its path, its transform relative to the glyph, its
  style and every Ink/Stitch param, plus the glyph's scale/rotation;
- the previous stitch, relative to the glyph, only if the element uses it
  (as Ink/Stitch's own cache does);
- the next element: its own key and its glyph's offset from this glyph.

So an element inside a glyph, whose neighbours are in the same glyph, hits
whenever that glyph has been stitched before in any design; the first and
last elements, which see the neighbouring letters, hit whenever that pair of
letters has. Stitches are stored relative to the glyph's origin and moved
back on use.

Not byte-for-byte Ink/Stitch: moving a glyph changes its coordinates in the
last few bits, and Ink/Stitch's own output differs that way between two
copies of one glyph. Once rounded to a file's 0.1 mm grid that almost never
moves a stitch; when it does, by about 0.3 mm. Elements that aren't inside a
glyph (auto-satin rewrites the whole text) are always stitched live.
"""

import copy
import hashlib
import os
from collections import OrderedDict

from ..svg.path import get_node_transform
from ..svg.tags import INKSCAPE_LABEL

LETTER_GROUP = "{http://inkstitch.org/namespace}letter-group"


def _code_fingerprint():
    """A hash of every Python file under lib/. In every key, so entries on
    disk from older stitching code are never served after an upgrade; fonts
    need nothing similar, since keys hash the elements' own content."""
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    digest = hashlib.sha1()
    for directory, _, files in sorted(os.walk(root)):
        for name in sorted(files):
            if name.endswith(".py"):
                path = os.path.join(directory, name)
                digest.update(os.path.relpath(path, root).encode())
                with open(path, "rb") as f:
                    digest.update(f.read())
    return digest.hexdigest()[:16]


CODE_FINGERPRINT = _code_fingerprint()

# Coordinates in keys are rounded so float noise from moving a glyph doesn't
# turn a repeat into a miss. 1e-6 px is about a nanometre.
KEY_DIGITS = 6


def _glyph_of(node):
    """The glyph group a node belongs to: the child of a word group."""
    while node is not None:
        parent = node.getparent()
        if parent is not None and parent.get(LETTER_GROUP) == "word":
            return node
        node = parent
    return None


def _shift_groups(groups, dx, dy):
    shifted = []
    for group in groups:
        new_group = copy.copy(group)
        stitches = []
        for stitch in group.stitches:
            new_stitch = copy.copy(stitch)
            new_stitch.x = stitch.x + dx
            new_stitch.y = stitch.y + dy
            new_stitch.tags = set(stitch.tags)
            stitches.append(new_stitch)
        new_group.stitches = stitches
        shifted.append(new_group)
    return shifted


class GlyphStitchCache:
    """Two tiers: a per-process LRU in memory, and optionally a diskcache
    directory, which every gunicorn worker shares and which outlives worker
    restarts (gunicorn recycles workers every max_requests)."""

    def __init__(self, max_stitches=2_000_000, disk_dir=None, disk_bytes=2 * 1024 ** 3):
        self.max_stitches = max_stitches
        self._entries = OrderedDict()
        self._stitches = 0
        # Element content hash -> whether it uses the previous stitch. Pure
        # in the content, and costly to ask (it parses params and commands).
        self._uses_previous = {}
        self._disk = None
        if disk_dir:
            import diskcache
            self._disk = diskcache.Cache(disk_dir, size_limit=disk_bytes)
        self.hits = 0
        self.disk_hits = 0
        self.misses = 0

    @staticmethod
    def _disk_key(key):
        return hashlib.sha1(repr((CODE_FINGERPRINT, key)).encode()).hexdigest()

    def _get(self, key):
        entry = self._entries.get(key)
        if entry is not None:
            self._entries.move_to_end(key)
            return entry
        if self._disk is not None:
            try:
                entry = self._disk.get(self._disk_key(key))
            except Exception:
                entry = None
            if entry is not None:
                self.disk_hits += 1
                self._remember(key, entry)
        return entry

    def _put(self, key, groups):
        if key in self._entries:
            return
        self._remember(key, groups)
        if self._disk is not None:
            try:
                self._disk.set(self._disk_key(key), groups)
            except Exception:
                # Something in the groups won't pickle: memory only.
                pass

    def _remember(self, key, groups):
        count = sum(len(group.stitches) for group in groups)
        self._entries[key] = groups
        self._stitches += count
        while self._stitches > self.max_stitches and self._entries:
            _, old = self._entries.popitem(last=False)
            self._stitches -= sum(len(group.stitches) for group in old)

    def embroider(self, elements, context):
        """elements_to_stitch_groups, reusing stitches where every input matches.

        `context` is anything else that changes the stitches for the whole
        design (font, trim and colour-sort options): it goes in every key.
        """
        glyph_transforms = {}
        infos = [self._element_info(element, glyph_transforms) for element in elements]
        if not self._glyphs_contiguous(infos):
            return None

        stitch_groups = []
        for i, element in enumerate(elements):
            info = infos[i]
            next_element = elements[i + 1] if i + 1 < len(elements) else None
            last_stitch_group = stitch_groups[-1] if stitch_groups else None

            key = self._key(element, info, infos[i + 1] if next_element is not None else None,
                            last_stitch_group, context)
            if key is None:
                stitch_groups.extend(element.embroider(last_stitch_group, next_element))
                continue

            ox, oy = info["origin"]
            stored = self._get(key)
            if stored is not None:
                self.hits += 1
                stitch_groups.extend(_shift_groups(stored, ox, oy))
                continue

            self.misses += 1
            groups = element.embroider(last_stitch_group, next_element)
            self._put(key, _shift_groups(groups, -ox, -oy))
            stitch_groups.extend(groups)

        return stitch_groups

    def _element_info(self, element, glyph_transforms):
        glyph = _glyph_of(element.node)
        if glyph is None:
            return None
        # get_node_transform, not composed_transform: it's what Ink/Stitch
        # applies to an element's path (parse_path), viewBox included, so the
        # origin is in the same space as the stitches.
        glyph_transform = glyph_transforms.get(id(glyph))
        if glyph_transform is None:
            glyph_transform = glyph_transforms[id(glyph)] = get_node_transform(glyph)
        a, b, c, d, ox, oy = glyph_transform.to_hexad()

        # Everything an element's stitches come from, read raw: its path,
        # style, transform and every inkstitch:* param are attributes of the
        # node or of the groups between it and the glyph, so hashing those
        # covers them without asking inkex to parse a single style. Ids are
        # left out: they differ in every copy of a glyph. (An id also seeds
        # randomisation when a font turns that on; a reused element keeps the
        # seed of the copy it came from.) So is the glyph's own transform,
        # its position, which `origin` and `linear` cover.
        parts = [element.__class__.__name__]
        node = element.node
        while node is not None:
            skip = ("id", "transform") if node is glyph else ("id",)
            parts.append((node.tag, sorted((k, v) for k, v in node.attrib.items() if k not in skip)))
            if node is glyph:
                break
            node = node.getparent()
        # Commands (trims, stops, start/end points) are separate symbols
        # connected to the element, so not in its attributes. Their target
        # points relative to the glyph.
        parts.append(sorted(
            (command.command, round(command.target_point.x - ox, KEY_DIGITS), round(command.target_point.y - oy, KEY_DIGITS))
            for command in element.commands
        ))
        own = hashlib.sha1(repr(parts).encode()).hexdigest()

        uses_previous = self._uses_previous.get(own)
        if uses_previous is None:
            uses_previous = self._uses_previous[own] = bool(element.uses_previous_stitch())
        return {
            "glyph": glyph,
            "label": glyph.get(INKSCAPE_LABEL),
            "own": own,
            "linear": tuple(round(v, 12) for v in (a, b, c, d)),
            "origin": (ox, oy),
            "uses_previous": uses_previous,
        }

    @staticmethod
    def _glyphs_contiguous(infos):
        # The keys assume each glyph's elements are stitched together, in
        # document order. Anything else (colour sorting across letters,
        # auto-satin) is stitched live.
        seen = set()
        previous = None
        for info in infos:
            if info is None:
                return False
            glyph = id(info["glyph"])
            if glyph != previous:
                if glyph in seen:
                    return False
                seen.add(glyph)
                previous = glyph
        return True

    def _key(self, element, info, next_info, last_stitch_group, context):
        ox, oy = info["origin"]

        previous = None
        if last_stitch_group is not None and last_stitch_group.stitches and info["uses_previous"]:
            stitch = last_stitch_group.stitches[-1]
            previous = (round(stitch.x - ox, KEY_DIGITS), round(stitch.y - oy, KEY_DIGITS))

        following = None
        if next_info is not None:
            nx, ny = next_info["origin"]
            following = (
                next_info["own"],
                next_info["linear"],
                next_info["glyph"] is info["glyph"],
                round(nx - ox, KEY_DIGITS),
                round(ny - oy, KEY_DIGITS),
            )

        return (CODE_FINGERPRINT, context, info["label"], info["own"], info["linear"], previous, following)


def from_environment():
    """The batch API's cache, configured by environment:
    INKSTITCH_GLYPH_CACHE_STITCHES (in memory, per worker, default 2,000,000),
    INKSTITCH_GLYPH_CACHE_DIR (shared on disk; empty for memory only, default
    <tmp>/inkstitch_glyph_cache) and INKSTITCH_GLYPH_CACHE_DISK_MB (default
    2048)."""
    import tempfile
    disk_dir = os.environ.get("INKSTITCH_GLYPH_CACHE_DIR", os.path.join(tempfile.gettempdir(), "inkstitch_glyph_cache"))
    return GlyphStitchCache(
        max_stitches=int(os.environ.get("INKSTITCH_GLYPH_CACHE_STITCHES", "2000000")),
        disk_dir=disk_dir or None,
        disk_bytes=int(os.environ.get("INKSTITCH_GLYPH_CACHE_DISK_MB", "2048")) * 1024 * 1024,
    )
