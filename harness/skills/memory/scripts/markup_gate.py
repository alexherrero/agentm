#!/usr/bin/env python3
"""markup_gate.py — refuses tool-call markup that leaked into a note.

A malformed tool call writes its own markup into a field: on 2026-11-27 a card's
`summary` held `</summary> <parameter name="why">` and swallowed the `why` after
it. The daemon's door (`capture.Do`) refuses it; this is the same check for the
doors that never reach the daemon: the filing engine, the capture script and the
lesson compile's additions.

Refused, not cleaned: the writer can send it again with the lost field intact.
The patterns are `capture.go`'s, and `test_markup_gate.py` holds the two
together. They match the leak and nothing wider; code is stripped before a body
is read, so a note about the markup still lands.
"""
from __future__ import annotations

import re

SHORT = r"(?i)<\s*(?:parameter\s+name=|/?invoke\b|/?antml:)|</(?:summary|why|title|text|tags|aliases)\s*>\s*<"
BODY = r"(?i)</(?:summary|why|title|text|tags|aliases)\s*>\s*<parameter\b|<\s*parameter\s+name="
FENCED = r"(?ms)^[ \t]*`{3,}.*?^[ \t]*`{3,}[^\n]*$|^[ \t]*~{3,}.*?^[ \t]*~{3,}[^\n]*$"
INLINE = r"`[^`\n]+`"

_SHORT, _BODY, _FENCED, _INLINE = (re.compile(p) for p in (SHORT, BODY, FENCED, INLINE))


class RefusedMarkup(ValueError):
    """A write carrying leaked tool-call markup."""


def check(body: str = "", **fields) -> None:
    """Raise `RefusedMarkup`, naming the field, when a short field or the body
    carries leaked tool-call markup. A field is a string or a list of them."""
    for name, value in fields.items():
        for v in value if isinstance(value, (list, tuple)) else [value]:
            if v and _SHORT.search(str(v)):
                raise RefusedMarkup(f"{name} contains leaked tool-call XML markup — resend clean text "
                                    "without <parameter>/<invoke> tags")
    if body and _BODY.search(_INLINE.sub(" ", _FENCED.sub(" ", body))):
        raise RefusedMarkup("the text contains leaked tool-call XML markup outside code — resend clean text")
