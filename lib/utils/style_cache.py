# Authors: see git history
#
# Copyright (c) 2026 Authors
# Licensed under the GNU GPL version 3.0 or later.  See the file LICENSE for details.

"""Memoize inkex's parsing of CSS style strings, and serialising them back.

inkex re-parses an element's `style` attribute with tinycss2 every time it is
read, and Ink/Stitch reads styles constantly: each param lookup, color, marker
and visibility check builds a new Style from the same string. A font's glyphs
share a handful of long style strings (Inkscape leaves its text settings in
them, up to ~60 declarations), so one render of "Hello World" in Apex Lake
parses the same 17 strings tens of thousands of times. Reading a style back as
a string (node.get('style'), str(style), style[key]) serialises every value
with tinycss2 again: 850,000 serialisations for that same render.

Both are pure functions of the string, so caching them cannot change any
stitches. Each caller still gets its own StyleValues and token lists. The one
place anything edits a parsed token in place is Style.update_urls(), which
rewrites URLTokens, so those are copied, every other token is shared, and
values with a URL in them are never given a stored serialisation.
"""

import copy
from functools import lru_cache

import tinycss2
from inkex.styles import Style, StyleValue
from tinycss2.ast import URLToken

_original_parse_str = Style._parse_str
_original_serialize = tinycss2.serialize


class _Tokens(list):
    """A value's token list that already knows its serialisation.

    A list, so everything that reads tokens works unchanged. inkex never
    appends to or edits these lists (only URL tokens are edited, in place,
    and those never get a _Tokens)."""

    __slots__ = ("css",)


@lru_cache(maxsize=4096)
def _parse(style):
    # (name, tokens, important, has_url, css) per declaration.
    out = []
    for name, value in _original_parse_str(None, style):
        tokens = tuple(value.value)
        has_url = any(isinstance(token, URLToken) for token in tokens)
        out.append((name, tokens, value.important, has_url, None if has_url else _original_serialize(list(tokens))))
    return tuple(out)


def _cached_parse_str(self, style):
    # Token lists (already-parsed values) are not hashable, and are rare.
    if not isinstance(style, str):
        return _original_parse_str(self, style)
    values = []
    for name, tokens, important, has_url, css in _parse(style):
        if has_url:
            token_list = [copy.copy(token) if isinstance(token, URLToken) else token for token in tokens]
        else:
            token_list = _Tokens(tokens)
            token_list.css = css
        values.append((name, StyleValue(token_list, important)))
    return values


def _serialize(nodes):
    css = getattr(nodes, "css", None)
    if css is not None:
        return css
    return _original_serialize(nodes)


def install():
    """Route Style parsing and value serialisation through the cache. Safe to
    call more than once."""
    Style._parse_str = _cached_parse_str
    # inkex.styles calls tinycss2.serialize through the module attribute.
    tinycss2.serialize = _serialize
