#!/usr/bin/env python3
"""plain_check.py — find the worst jargon in a memory card, with no model.

The definition of plain English for cards (`plain-english.md`, read through
`plain_english.py`) asks for a title a person would say out loud and a first
sentence that says what happened or what to do. This check looks at those two
places only, and flags six kinds of words a reader new to the project cannot
follow:

  file    a file name, such as a script or a dotfile
  path    a path to a file or a folder
  code    a name from the code: a function, a variable, a setting written the
          way a program spells it, or a command-line flag
  ref     a reference code: an issue or pull request number, a task or step
          number, or an internal label such as a plan's short code
  id      a conversation id or a commit hash
  abbr    an abbreviation the card does not spell out, and that a reader who
          knows the tools would not know

A title may name one command, file or setting, because the definition allows
one where it is the thing the reader acts on; two or more are flagged. In the
first sentence a file, path or code name is fine inside backticks, which is how
the definition asks for one to be written, and flagged outside them. Reference
codes, ids and unexplained abbreviations are flagged wherever they appear.

Your own everyday words are never flagged. They are kept as a bullet list in
`plain-words.md` in your vault's voice folder (`<vault>/standards/voice/`), so
a word such as the name of your own hardware stays out of this code.

It reports and never refuses: the lesson compile counts what it flags each
night, and `scan` gives the count for a whole vault. Whether it should ever
stop a card is decided later, from what you mark plain or not.

Usage:
    python3 plain_check.py scan <memory-root> [--examples N] [--json]
"""
from __future__ import annotations

import argparse
import json
import random
import re
import sys
from dataclasses import dataclass
from pathlib import Path

KINDS = ("file", "path", "code", "ref", "id", "abbr")

# The folders that hold cards, under the memory root. Session traces,
# entity pages and maps of content are not cards.
CARD_DIRS = ("semantic", "procedural", "crystallized")

DREAMING_HEADING = "## Added by dreaming"

_EXT = ("py go md sh bash zsh json jsonl yaml yml toml ts tsx js mjs cjs rs rb java kt swift c h cpp hpp "
        "ps1 psm1 plist txt log db sqlite sql csv tsv html css xml ini cfg conf lock pid zip tar gz tgz "
        "exe dmg pkg env bak tmp sock service timer gd tscn tres srt vtt ass nfo mkv mp4 png jpg svg").split()
_FILE = re.compile(r"^[\w.@+-]*\w\.(?:" + "|".join(_EXT) + r")$", re.I)
_DOTFILE = re.compile(r"^\.[a-z][\w.-]*$")
_PRODUCT_JS = re.compile(r"^[A-Z]\w*\.js$")  # Node.js, Next.js: products, not files

_SNAKE = re.compile(r"^_*[A-Za-z0-9]+(?:_+[A-Za-z0-9]+)+_*$")
_CAMEL = re.compile(r"^[a-z]{2,}[A-Z][A-Za-z0-9]*[a-z][A-Za-z0-9]*$")  # loadSettings; iPhone and macOS pass
_CALL = re.compile(r"^[A-Za-z_][\w.]*\(\)?$")
_FLAG = re.compile(r"^--[a-z][\w-]*(?:=\S*)?$")
_DOTTED = re.compile(r"^[a-z_][a-z0-9_]+(?:\.[a-z_][a-z0-9_]+){2,}$")
_DOMAIN = re.compile(r"^[a-z0-9-]+(?:\.[a-z0-9-]+)*\.(?:com|org|net|io|dev|ai|app|me|co|uk|gov|edu)$")
# A slash command such as /work or /agentm:memory is a command, not a path;
# the top-level folders of a Mac or Linux machine are paths.
_SLASH_COMMAND = re.compile(r"^/(?!(?:tmp|home|usr|var|etc|opt|dev|mnt|srv|boot|proc|bin|sbin|lib|run|root|data|"
                            r"private|Users|Volumes|Applications|Library|System)$)[a-z][\w:-]*$")
# Stop signals such as SIGTERM read as plain to a reader who knows the tools.
_SIGNAL = re.compile(r"^SIG[A-Z]{2,}$")
_ASSIGN = re.compile(r"^[A-Za-z_]\w*=\S+$")

_UUID = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.I)
_HEX = re.compile(r"^[0-9a-f]{7,40}$")

_HASHNUM = re.compile(r"(?<![\w&])#\d+\b")
_NAMED_REF = re.compile(r"\b(?:PR|GH|pull request|issue|task|step|plan|phase|wave|arc|track|ticket)s?\s+#?\d+[a-z]?\b",
                        re.I)
_LABEL = re.compile(r"\b[A-Z]{1,4}\d*-\d+[a-z]?\b|\b[A-Z]-\d+[a-z]?\b|\b[A-Z]\d{1,2}\b")
_LABEL_OK = {"SHA-1", "SHA-256", "SHA-512", "UTF-8", "UTF-16", "ISO-8601", "MP3", "MP4", "H264", "H265",
             "M1", "M2", "M3", "M4", "M5", "S3", "A4", "PG-13", "x86-64"}

_ABBR = re.compile(r"^[A-Z]{2,6}s?$")
# Abbreviations a reader who knows the tools reads without help, and words
# written in capitals for emphasis or as a well-known setting.
_ABBR_OK = set("""
API APIs URL URLs CPU GPU RAM ROM ROMs SSD HDD USB PC PCs TV HD DVD DVDs BIOS VM VMs OS
CI PR PRs SSH DNS IP TCP UDP VPN LAN WAN HTTP HTTPS SMTP IMAP DHCP SMB NFS FTP SFTP
CLI GUI UI UX AI LLM LLMs MCP SDK IDE CVE CVEs
HTML CSS JS JSON YAML XML CSV SQL PDF PDFs PNG PNGs JPEG GIF SVG ZIP ISO ISOs ASCII UTF
ID IDs OK UTC GMT PST PDT EST ET PT AM PM FAQ ASAP MB GB TB KB EU UK US USA
NES SNES GBA PSP PS PS1 PS2 PS3 PS4 PS5 README READMEs TODO
DB SHA JPG PHP POSIX WSL FUSE UHD MAC CMOS SCSI NVIDIA NYSE PG HEAD
PATH HOME USER SHELL TMPDIR VAR
AND OR NOT ALL ANY ONE ON OFF ONLY NEVER MUST DOES DO GO NO YES YET INTO OUR THE YOU NOTE NEW HOLD
ERROR SELF UNIT PAIN
""".split())


@dataclass(frozen=True)
class Finding:
    kind: str    # one of KINDS
    where: str   # "title" or "opening"
    word: str


# ── the parts of a card ─────────────────────────────────────────────────────

def first_sentence(text: str) -> str:
    """The first sentence of the first paragraph that is prose: headings,
    entry headers in bold and blank lines are skipped."""
    for para in re.split(r"\n\s*\n", text or ""):
        p = para.strip()
        if not p or p.startswith("#") or (p.startswith("**") and p.endswith("**")) or p.startswith("---"):
            continue
        p = " ".join(p.split())
        # "e.g." and "i.e." end no sentence.
        p = re.sub(r"\b(e\.g|i\.e|etc|vs)\.", lambda m: m.group(0).replace(".", "\x00"), p)
        return re.split(r"(?<=[.!?])\s+(?=[A-Z`\"'(\[])", p, maxsplit=1)[0].replace("\x00", ".")
    return ""


def card_parts(md: str) -> "tuple[str, str, list]":
    """A card's title, its main text (without evidence or additions) and the
    text of each addition under `## Added by dreaming`."""
    title, body = "", md
    m = re.match(r"---\r?\n(.*?)\r?\n---\r?\n?(.*)", md, re.S)
    if m:
        fm, body = m.groups()
        t = re.search(r"^title:[ \t]*(.*)$", fm, re.M)
        if t:
            title = t.group(1).strip()
            if len(title) >= 2 and title[0] == title[-1] and title[0] in "\"'":
                title = title[1:-1]
    main, additions = body, []
    at = body.find("\n" + DREAMING_HEADING)
    if body.startswith(DREAMING_HEADING):
        at = 0
    if at >= 0:
        main, rest = body[:at], body[at:].lstrip("\n")
        rest = rest.split("\n", 1)[1] if "\n" in rest else ""
        rest = re.split(r"\n## ", rest, maxsplit=1)[0]
        chunks = re.split(r"(?m)^\*\*[^\n]*\*\*\s*$", rest)
        additions = [c.strip() for c in chunks if c.strip()]
    main = re.split(r"(?m)^## ", main, maxsplit=1)[0]
    return title, main.strip(), additions


# ── the check ───────────────────────────────────────────────────────────────

def _spans(text: str) -> "tuple[str, list]":
    """The text with backticked spans blanked out, and those spans."""
    ticked = re.findall(r"`([^`]+)`", text)
    return re.sub(r"`[^`]+`", " ", text), ticked


def _tokens(text: str) -> list:
    out = []
    for raw in text.split():
        w = raw
        for _ in range(2):  # "build.py)." loses the full stop, then the bracket
            w = w.strip("()[]{}<>,;:!?\"'“”‘’*")
            w = re.sub(r"(?:'s|’s)$", "", w)
            if w.endswith(".") and not _FILE.match(w):
                w = w.rstrip(".")
        if w:
            out.append(w)
    return out


def _is_path(w: str) -> bool:
    if "://" in w:
        return True
    if "/" not in w:
        return False
    if _SLASH_COMMAND.match(w):
        return False
    if not re.search(r"[A-Za-z]", w) or re.fullmatch(r"[\d/.-]+", w):
        return False
    # "w/" and "a/b" shorthand are not folders: a trailing slash needs a name.
    if w.startswith(("/", "~/", "./", "../")) or (w.endswith("/") and len(w) >= 4):
        return True
    if w.count("/") >= 2:
        # A list of names, such as Read/Glob/Grep, is not a path.
        return not all(re.fullmatch(r"[A-Z][A-Za-z0-9]*", seg) for seg in w.split("/"))
    return any(_FILE.match(seg) or _DOTFILE.match(seg) for seg in w.split("/"))


def _technical(w: str) -> "str | None":
    """'file', 'path' or 'code' when `w` is a name from a file system or from
    code; None for a word."""
    if _is_path(w):
        return "path"
    if _PRODUCT_JS.match(w):
        return None
    if _FILE.match(w) or (_DOTFILE.match(w) and len(w) > 2):
        return "file"
    if _DOMAIN.match(w) or w == "x86_64":
        return None
    if _FLAG.match(w) or _ASSIGN.match(w) or _DOTTED.match(w) or _CAMEL.match(w):
        return "code"
    if _SNAKE.match(w) and re.search(r"[A-Za-z]", w):
        return "code"
    if _CALL.match(w) and w.endswith(("()", "(")) and len(w) > 3:
        return "code"
    if _SLASH_COMMAND.match(w):
        return "code"
    return None


def _code_name(w: str) -> bool:
    """A name only a program uses: a function or variable in snake_case or
    camelCase, a dotted name or a call. A title never needs one, unlike a
    command, a file or a setting such as an environment variable."""
    if _DOMAIN.match(w) or w == "x86_64":
        return False
    snake = bool(_SNAKE.match(w) and re.search(r"[a-z]", w))
    return snake or bool(_CAMEL.match(w) or _DOTTED.match(w)
                         or (_CALL.match(w) and w.endswith(("()", "(")) and len(w) > 3))


def _ids(text: str) -> list:
    found = _UUID.findall(text)
    rest = _UUID.sub(" ", text)
    for w in _tokens(rest):
        if _HEX.match(w) and re.search(r"\d", w) and re.search(r"[a-f]", w):
            found.append(w)
    return found


def _refs(text: str) -> list:
    found = _HASHNUM.findall(text) + [m.group(0) for m in _NAMED_REF.finditer(text)]
    # A label stands as a word of its own: the same letters inside a path, a
    # pattern or a button pair such as L1/Shift are not one.
    found += [w for w in _tokens(text) if _LABEL.fullmatch(w) and w not in _LABEL_OK]
    return found


def _explained(abbr: str, card_text: str) -> bool:
    """True when the card spells the abbreviation out: `(WAL)` after the
    words, or `WAL (the words)`."""
    a = re.escape(abbr.rstrip("s") if abbr.endswith("s") and abbr[:-1].isupper() else abbr)
    return bool(re.search(r"\(\s*" + a + r"s?\s*\)", card_text)
                or re.search(r"\b" + a + r"s?\s*\(\s*[a-z]", card_text, re.I))


def _abbrs(text: str, card_text: str) -> list:
    """Abbreviations standing as words: one inside a file name, a path or a
    name from the code is that name's to answer for."""
    out = []
    for w in _tokens(text):
        if not _ABBR.match(w):
            continue
        if w in _ABBR_OK or w.rstrip("s") in _ABBR_OK or _SIGNAL.match(w) or _explained(w, card_text):
            continue
        out.append(w)
    return out


def check(title: str, opening: str, *, card_text: str = "", words: frozenset = frozenset()) -> list:
    """Findings for a card's title and the first sentence of its text (or of
    an addition). `card_text` is the whole card, where an abbreviation may be
    spelled out; it defaults to the two parts given. `words` are your own
    everyday words, from the vault (see `vault_words`): none of them is
    flagged."""
    card_text = card_text or f"{title}\n{opening}"
    out: list = []
    # Title: every technical name counts, backticked or not. One command,
    # file or setting is allowed; a second flags them all, and a name from
    # the code flags on its own.
    plain_title = title.replace("`", " ")
    tech = [(k, w) for w in _tokens(plain_title) for k in [_technical(w)] if k]
    if len(tech) >= 2:
        out += [Finding(k, "title", w) for k, w in tech]
    else:
        out += [Finding(k, "title", w) for k, w in tech if _code_name(w)]
    out += [Finding("id", "title", w) for w in _ids(plain_title)]
    out += [Finding("ref", "title", w) for w in _refs(plain_title)]
    out += [Finding("abbr", "title", w) for w in _abbrs(plain_title, card_text)]
    # Opening sentence: a technical name is fine in backticks.
    bare, ticked = _spans(opening)
    for w in _tokens(bare):
        k = _technical(w)
        if k:
            out.append(Finding(k, "opening", w))
    out += [Finding("id", "opening", w) for w in _ids(bare) + [i for t in ticked for i in _ids(t)]]
    out += [Finding("ref", "opening", w) for w in _refs(bare)]
    out += [Finding("abbr", "opening", w) for w in _abbrs(bare, card_text)]
    seen, uniq = set(), []
    for f in out:
        if f.word in words or (f.word.endswith("s") and f.word[:-1] in words):
            continue
        if f not in seen:
            seen.add(f)
            uniq.append(f)
    return uniq


def check_card(md: str, *, words: frozenset = frozenset()) -> "tuple[list, list]":
    """Findings for a card's title and opening, and one list per addition."""
    title, main, additions = card_parts(md)
    card = check(title, first_sentence(main), card_text=md, words=words)
    adds = [check("", first_sentence(a), card_text=md, words=words) for a in additions]
    return card, adds


def check_text(title: str, text: str, *, words: frozenset = frozenset()) -> list:
    """Findings for a card about to be written: its title and the first
    sentence of `text`. An addition passes an empty title."""
    return check(title, first_sentence(text), card_text=f"{title}\n{text}", words=words)


# ── your own everyday words ─────────────────────────────────────────────────

WORDS_NOTE = "plain-words.md"


def words_note(memory_root) -> Path:
    """Where your list of everyday words lives: `plain-words.md` in the
    vault's voice folder (`<vault>/standards/voice/`). It sits there, not in
    `standards/` itself, because every note there loads into every session.
    The list is kept in your vault so that a word like the name of your own
    hardware never has to be written into code anyone can read."""
    import vault_layout
    return vault_layout.voice_dir(memory_root) / WORDS_NOTE


def parse_words(text: str) -> frozenset:
    """The words a list note holds: the first word of each bullet line, so a
    bullet may carry a note after it ("- QMR — the quick message ring")."""
    body = re.sub(r"\A---\r?\n.*?\r?\n---\r?\n", "", text, flags=re.S)
    found = re.findall(r"(?m)^\s*[-*]\s+`?([A-Za-z0-9][\w.+-]*)`?", body)
    return frozenset(found)


def vault_words(memory_root) -> frozenset:
    """Your everyday words, or none when there is no list or it will not
    read. A missing list is not an error: the check then uses its own list."""
    try:
        return parse_words(words_note(memory_root).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ImportError):
        return frozenset()


def kinds(findings: list) -> list:
    """The kinds a list of findings holds, in the order of KINDS."""
    have = {f.kind for f in findings}
    return [k for k in KINDS if k in have]


# ── a whole vault ───────────────────────────────────────────────────────────

def cards(memory_root: Path) -> list:
    root = Path(memory_root)
    if (root / "memory").is_dir():
        root = root / "memory"
    out = []
    for d in CARD_DIRS:
        out += sorted((root / d).rglob("*.md")) if (root / d).is_dir() else []
    return out


def scan(memory_root: Path, *, examples: int = 0, seed: int = 216, words: "frozenset | None" = None) -> dict:
    """Counts over every card under the memory root: cards and additions
    flagged, and how often each kind appears. With `examples`, that many
    flagged and that many unflagged cards, picked at random with a fixed
    seed, so the same vault gives the same picks. Your everyday words come
    from the vault's list unless `words` is given."""
    words = vault_words(memory_root) if words is None else words
    by_kind = {k: 0 for k in KINDS}
    add_kind = {k: 0 for k in KINDS}
    n = flagged = n_add = add_flagged = 0
    titles_flagged = openings_flagged = 0
    hits, clean = [], []
    for p in cards(memory_root):
        try:
            md = p.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        card, adds = check_card(md, words=words)
        n += 1
        title, main, _ = card_parts(md)
        rec = {"card": p.name, "title": title, "opening": first_sentence(main),
               "findings": [f"{f.where} {f.kind}: {f.word}" for f in card]}
        if card:
            flagged += 1
            titles_flagged += any(f.where == "title" for f in card)
            openings_flagged += any(f.where == "opening" for f in card)
            for k in kinds(card):
                by_kind[k] += 1
            hits.append(rec)
        else:
            clean.append(rec)
        for a in adds:
            n_add += 1
            if a:
                add_flagged += 1
                for k in kinds(a):
                    add_kind[k] += 1
    out = {"words": sorted(words), "cards": n, "cards_flagged": flagged, "titles_flagged": titles_flagged,
           "openings_flagged": openings_flagged, "cards_by_kind": by_kind,
           "additions": n_add, "additions_flagged": add_flagged, "additions_by_kind": add_kind}
    if examples:
        rng = random.Random(seed)
        out["flagged_examples"] = rng.sample(hits, min(examples, len(hits)))
        out["clean_examples"] = rng.sample(clean, min(examples, len(clean)))
    return out


def main(argv: "list | None" = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("scan", help="count the cards under a memory root that the check flags")
    s.add_argument("memory_root", type=Path)
    s.add_argument("--examples", type=int, default=0)
    s.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    if not a.memory_root.is_dir():
        print(f"plain_check: no folder at {a.memory_root}", file=sys.stderr)
        return 2
    out = scan(a.memory_root, examples=a.examples)
    if a.json:
        print(json.dumps(out, indent=2, ensure_ascii=False))
        return 0
    def pct(x, n):
        return f"{x} of {n}" + (f" ({100 * x / n:.0f}%)" if n else "")
    print(f"your everyday words: {', '.join(out['words']) or 'none'}")
    print(f"cards flagged: {pct(out['cards_flagged'], out['cards'])}")
    print(f"  in the title: {out['titles_flagged']} · in the first sentence: {out['openings_flagged']}")
    print("  by kind: " + ", ".join(f"{k} {v}" for k, v in out["cards_by_kind"].items()))
    print(f"additions flagged: {pct(out['additions_flagged'], out['additions'])}")
    print("  by kind: " + ", ".join(f"{k} {v}" for k, v in out["additions_by_kind"].items()))
    for label in ("flagged_examples", "clean_examples"):
        for e in out.get(label, []):
            print(f"\n[{label.split('_')[0]}] {e['title']}\n  {e['opening'][:240]}")
            for f in e["findings"]:
                print(f"    - {f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
