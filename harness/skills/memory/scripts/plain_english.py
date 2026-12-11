"""plain_english.py — the one definition of plain English for memory cards.

Every writer that has a model put words on a card asks for them in plain
English, from one text: `harness/skills/memory/plain-english.md`, beside this
folder. The Python writers read it here. The memory service builds in a copy
of the same file, and `scripts/check-vendored-parity.sh plain-english` fails
when the copies differ.

A missing file raises rather than returning nothing: a prompt that silently
dropped the definition would write cards in the old voice, and nothing would
say so.
"""
from __future__ import annotations

from pathlib import Path

PATH = Path(__file__).resolve().parent.parent / "plain-english.md"


def text() -> str:
    """The definition, without its trailing newline."""
    return PATH.read_text(encoding="utf-8").strip()


def section(what: str) -> str:
    """A prompt section asking for `what` in plain English, then the text."""
    return f"Write {what} in plain English, as this says:\n\n{text()}\n"
