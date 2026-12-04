# Authors: see git history
#
# Copyright (c) 2026 Authors
# Licensed under the GNU GPL version 3.0 or later.  See the file LICENSE for details.

"""Parse each distinct inline CSS style string once.

inkex's Style runs every ``style="..."`` attribute through tinycss2's full CSS
tokenizer, every time an element's style is read. Lettering reads the same
handful of strings over and over: one 14-letter design parses 38,494 of them,
of which 70 are distinct, and that parsing was over half the time spent
making it. This keeps the parsed declarations per string and hands each
Style its own StyleValue objects built from them.

Two things in inkex change a parsed value in place, so nothing mutable is
shared: Style.set_importance flips StyleValue.important (each Style gets new
StyleValues), and update_urls rewrites the token inside ``url(#id)`` when an
id is renamed (strings containing ``url(`` aren't cached at all). The token
lists are copied; the tokens in them, never mutated outside update_urls, are
shared.

install() is idempotent. The cache is bounded: past MAX_ENTRIES distinct
strings it's cleared and starts again, which only costs re-parsing.
"""

import threading

from inkex import styles
from inkex.styles import StyleValue

MAX_ENTRIES = 20000

_lock = threading.Lock()
_parsed = {}
_installed = False


def install():
    global _installed
    if _installed:
        return
    _installed = True
    original = styles.Style._parse_str

    def _parse_str(self, style):
        if not isinstance(style, str) or "url(" in style:
            yield from original(self, style)
            return
        declarations = _parsed.get(style)
        if declarations is None:
            declarations = [(name, value.value, value.important) for name, value in original(self, style)]
            with _lock:
                if len(_parsed) >= MAX_ENTRIES:
                    _parsed.clear()
                _parsed[style] = declarations
        for name, tokens, important in declarations:
            yield name, StyleValue(list(tokens), important)

    styles.Style._parse_str = _parse_str
