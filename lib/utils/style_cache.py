# Authors: see git history
#
# Copyright (c) 2026 Authors
# Licensed under the GNU GPL version 3.0 or later.  See the file LICENSE for details.

"""Memoize inkex's parsing of CSS style strings.

inkex re-parses an element's `style` attribute with tinycss2 every time it is
read, and Ink/Stitch reads styles constantly: each param lookup, color, marker
and visibility check builds a new Style from the same string. A font's glyphs
share a handful of long style strings (Inkscape leaves its text settings in
them, up to ~60 declarations), so one render of "Hello World" in Apex Lake
parses the same 17 strings tens of thousands of times.

Parsing is a pure function of the string, so caching it cannot change any
stitches. Each caller still gets its own StyleValues and token lists. The one
place anything edits a parsed token in place is Style.update_urls(), which
rewrites URLTokens, so those are copied and every other token is shared.
Copying them all cost more than half of what the cache saved.
"""

import copy
from functools import lru_cache

from inkex.styles import Style, StyleValue
from tinycss2.ast import URLToken

_original_parse_str = Style._parse_str


@lru_cache(maxsize=4096)
def _parse(style):
    # (name, tokens, important, has_url) per declaration.
    return tuple(
        (
            name,
            tuple(value.value),
            value.important,
            any(isinstance(token, URLToken) for token in value.value),
        )
        for name, value in _original_parse_str(None, style)
    )


def _cached_parse_str(self, style):
    # Token lists (already-parsed values) are not hashable, and are rare.
    if not isinstance(style, str):
        return _original_parse_str(self, style)
    return [
        (
            name,
            StyleValue(
                [copy.copy(token) if isinstance(token, URLToken) else token for token in tokens]
                if has_url
                else list(tokens),
                important,
            ),
        )
        for name, tokens, important, has_url in _parse(style)
    ]


def install():
    """Route Style parsing through the cache. Safe to call more than once."""
    Style._parse_str = _cached_parse_str
