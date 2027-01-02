#!/usr/bin/env python3
"""model_release_watch.py — notice a new Claude or Gemini model, locally.

The harness's own principle (`harness/principles.md` § 6) says to re-audit it
whenever the model underneath changes, and the unhobbling audit (vault task 218,
finding U12, decision D14) found nobody was running that check. This is the
reminder: once a day it reads the two model lists, and when a new model has
appeared it records the release, stages a queued vault task that carries the
audit's method, and leaves a line for the morning note. It never runs the audit,
which is a large multi-agent review the operator starts, and it makes no model
call: commit cf2ac7e0's `model_bumped` diff, without the CI runner that had to
sign `claude` in on a schedule (reverted in 13574965).

Sources, both read-only and neither needing a key or a login:

- **Gemini:** `agy models`, which lists every id it serves with a display name.
- **Claude:** Anthropic's public Models overview page, fetched over plain HTTPS
  as markdown. Its "Claude API ID" row is the current lineup. The `claude-*`
  ids `agy models` lists are read too, and can fire first, but only the page
  seeds the list. Why the page: it is first-party, it changes the day a model
  ships, and it needs no key. The installed Claude Code has no stable read-only
  model list, and the Models API needs a key.

A model is a *key*: its id with a trailing date, `-latest` and any effort suffix
(`-low`, `-medium`, `-high`, `-xhigh`) removed. A re-dated snapshot, or another
effort level of a model already seen, is the same key and fires nothing. The
first successful read of a provider seeds its list and fires nothing. A read
that finds more than `MAX_AT_ONCE` new models, or that many gone, is treated as a
changed source (a page redesign, a renamed id scheme) and recorded as such: many
new ones fire nothing at all, many gone ones silence only the removals.

A model that gets a new id is not a release: `gemini-4-neon` becoming
`gemini-neon` is the same Neon. Reads are compared as models, a family and a
version, not as ids; `versions_in` says which version an id with no number in it
stands for. So `gemini-5-neon` is still a release, and so is any version its
family never had, even under a name already seen.

A model that leaves the list is reported too (crickets task 113): `agy` stopped
serving one and nothing said so. A removal counts only when every source for
that provider was read. And each *preference*, the Gemini and Claude families
agentm's digest and crickets' reviews ask for, is checked against what `agy`
serves now: `missing` when none of its families is served, `fallback` when only
a later choice is.

For three weeks after a Claude release it also checks what the release needs
around it (vault task 244): a row for each model in crickets' price table and
routing table, and a `claude` on the runner new enough for it. The version each
model needs comes from Claude Code's public model page.

State, in `<engine state>/model-releases/`: `seen.json` (every key seen with its
first-seen date, the lineup of models with the date each one left, and what each
id stood for in the last read), `releases.json` (one record per
release, newest last) and `status.json` (whether each source could be read last
time, the state of each preference, and what a release still lacks, for the
doctor and the morning note).

Usage:
    python3 model_release_watch.py check [--dry-run] [--state-dir DIR] [--tasks-dir DIR]
    python3 model_release_watch.py status [--state-dir DIR]

Exit 0 unless the state itself cannot be written. An unreadable source is data,
not a failure. Stdlib only.
"""
from __future__ import annotations

import argparse
import json
import os
import plistlib
import re
import shutil
import subprocess
import sys
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Optional

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

import engine_state  # noqa: E402

PROVIDERS = ("claude", "gemini")
STATE_SUBDIR = "model-releases"
SEEN, RELEASES, STATUS = "seen.json", "releases.json", "status.json"

# The audit is due this many days after a release; the morning note moves the
# line into the headline from `HEADLINE_DAY`, and says overdue after `DUE_DAYS`.
DUE_DAYS = 7
HEADLINE_DAY = 5
MAX_AT_ONCE = 8

CLAUDE_URLS = (
    "https://platform.claude.com/docs/en/models/overview.md",
    "https://platform.claude.com/docs/en/models/overview",
)
CLAUDE_CODE_URL = "https://code.claude.com/docs/en/model-config.md"
FETCH_TIMEOUT = 20
FETCH_MAX_BYTES = 2_000_000
AGY_TIMEOUT = 40
CLAUDE_TIMEOUT = 20

_EFFORT = re.compile(r"-(?:low|medium|high|xhigh)$")
_DATED = re.compile(r"-(?:\d{8}|latest)$")
_EFFORT_NAME = re.compile(r"\s*\((?:low|medium|high|xhigh)\)\s*$", re.IGNORECASE)
_CLAUDE_ID = re.compile(r"`(claude-[a-z0-9]+(?:-[a-z0-9]+)*)`")

# How long a removal is news: in the morning note, and in the doctor's row.
REMOVED_NOTE_DAYS = 2
REMOVED_DOCTOR_DAYS = 7
TIERS_TIMEOUT = 20

# How long a release is followed: its reminder when no task was staged, and what
# it lacks.
FOLLOW_DAYS = DUE_DAYS + 14

# The two ways Claude Code's model page says which version a model needs:
# "Use Claude Code v2.1.354 or later with Opus 5.6 and Sonnet 5.6" and
# "Fable 5.2 requires Claude Code v2.1.321 or later, and Fable 5.1 requires v2.1.257 or later".
_MODEL = r"[A-Z][a-z]+ \d+(?:\.\d+)*"
_VERSION_THEN_MODELS = re.compile(rf"Claude Code v(\d+(?:\.\d+)+) or later with ({_MODEL}(?:(?:, and |, | and ){_MODEL})*)")
_MODEL_THEN_VERSION = re.compile(rf"({_MODEL}) requires (?:Claude Code )?v(\d+(?:\.\d+)+) or later")

RUNNER_PLIST = Path("Library") / "LaunchAgents" / "com.agentm.runner.plist"
LAUNCHD_PATH = "/usr/bin:/bin:/usr/sbin:/sbin"      # what launchd gives a job that names no PATH

_VERSION = re.compile(r"\d+(?:\.\d+)*")

TASK_PREFIX = "re-audit-the-harness-for-"


# ── the pure core ────────────────────────────────────────────────────────────

def model_key(raw: str) -> str:
    """The id with its date, `-latest` and effort suffix removed, lowercased."""
    key = raw.strip().lower()
    while True:
        stripped = _DATED.sub("", _EFFORT.sub("", key))
        if stripped == key:
            return key
        key = stripped


def model_bumped(previous: Optional[set], current: set) -> list:
    """The keys in `current` that `previous` has not seen, sorted.

    `previous` of None is a first run: nothing to compare against, so nothing is
    new and the caller seeds the list instead (cf2ac7e0's contract, kept)."""
    if previous is None:
        return []
    return sorted(set(current) - set(previous))


def pretty(key: str) -> str:
    """`claude-opus-5-5` as `Claude Opus 5.5`; numbers join with a dot."""
    words, nums = [], []
    for part in key.split("-"):
        if part.isdigit():
            nums.append(part)
            continue
        if nums:
            words.append(".".join(nums))
            nums = []
        words.append(part.capitalize())
    if nums:
        words.append(".".join(nums))
    return " ".join(words)


def version_of(key: str, name: str) -> str:
    """The version in a model's id, else in its name, else "".

    `gemini-4-5-neon` and `Gemini 4.5 Neon` are both 4.5. The id goes first: a
    name can drop its number while the id keeps it."""
    nums: list = []
    for part in key.split("-"):
        if _VERSION.fullmatch(part):
            nums.append(part)
        elif nums:
            break
    return ".".join(nums) or next((w for w in name.split() if _VERSION.fullmatch(w)), "")


def _newer(version: str) -> tuple:
    """Sorts versions oldest first; a model with no version is its family's newest."""
    return version == "", tuple(int(n) for n in version.split(".") if n)


def family_of(name: str) -> str:
    """The name with its version number dropped, for comparing models."""
    return " ".join(w for w in name.split() if not _VERSION.fullmatch(w)).lower()


def versions_in(live: dict, last: dict, lineup: dict, ids: dict, page: frozenset = frozenset()) -> dict:
    """`{id: version}` for one read, "" for a model that has none.

    Most ids or names carry a number. One that carries none and was in the last
    read stands for what it stood for then, or for a higher version now listed
    under the same name. One that is new, or back, stands for its family's newest
    model still about, since `agy` drops the number from that one, or for what it
    stood for before if that is newer. When that model is listed beside it under
    another name, a new id is a model of its own.

    `page` holds the ids named by the Claude page. Each source writes names its
    own way, so a name on one never sets a model apart from an id on the other."""
    def same(a: str, b: str) -> bool:
        return live[a] == live[b] or ((a in page) != (b in page) and family_of(live[a]) == family_of(live[b]))

    own = {k: version_of(k, n) for k, n in live.items()}
    out = dict(own)
    for key, name in live.items():
        family = family_of(name)
        if own[key]:
            continue
        if key in last:
            twins = [own[k] for k in live if own[k] and same(k, key)]
            out[key] = max([last[key][1], *twins], key=lambda v: _newer(v)[1])
            continue
        listed = {}
        for k, n in live.items():
            if own[k] and family_of(n) == family:
                listed[own[k]] = listed.get(own[k], False) or same(k, key)
        about = [v for v, e in lineup.get(family, {}).items() if not e.get("removed")]
        kept = str(ids.get(key, {}).get("version") or "")
        kept = [kept] if _VERSION.fullmatch(kept) else []
        newest = max([*about, *listed, *kept], key=_newer, default="")
        out[key] = newest if listed.get(newest, True) else kept[0] if kept else ""
    return out


def parse_agy_models(text: str) -> dict:
    """`{provider: {key: display name}}` from `agy models` output.

    Lines are `id<TAB>Display name`; anything else (the "Fetching" banner) is
    skipped. Only `claude-*` and `gemini-*` ids count."""
    out: dict = {p: {} for p in PROVIDERS}
    for line in text.splitlines():
        if "\t" not in line:
            continue
        raw_id, _, display = line.partition("\t")
        raw_id = raw_id.strip()
        provider = "claude" if raw_id.startswith("claude-") else "gemini" if raw_id.startswith("gemini-") else None
        if provider is None or not raw_id.replace("-", "").replace(".", "").isalnum():
            continue
        key = model_key(raw_id)
        name = _EFFORT_NAME.sub("", display.strip()) or pretty(key)
        out[provider].setdefault(key, name)
    return out


def served_names(text: str) -> list:
    """Every id and display name `agy models` lists, effort included."""
    return [cell.strip() for line in text.splitlines() if "\t" in line for cell in line.split("\t", 1)]


def parse_tiers(text: str) -> list:
    """The preferences `cross-review.sh --tiers` prints: a use, its families in
    order of preference (comma-separated) and one effort, tab-separated."""
    out = []
    for line in text.splitlines():
        cells = [c.strip() for c in line.split("\t")]
        families = [f.strip() for f in cells[1].split(",") if f.strip()] if len(cells) == 3 else []
        if not families or not cells[0] or not cells[2]:
            continue
        host, _, tier = cells[0].rpartition(" ")
        use = "wording reviews and prose passes" if cells[0] == "wording" else f"{tier} reviews"
        out.append({"use": use + (" from Antigravity" if host == "antigravity" else ""),
                    "families": families, "effort": cells[2]})
    return out


def _wanted(family: str, effort: str) -> str:
    """The name asked for; a preference with no effort is one exact name."""
    return f"{family} ({effort})" if effort else family


def check_pin(pin: dict, served: list) -> dict:
    """`pin` with its `state`: `ok` when its first family is served at its effort,
    `fallback` when only a later one is (named in `using`), `missing` when none is.
    `unserved` lists its families with nothing served, a second choice included.
    With no effort it is one exact name or id, served as written or not."""
    have = {family_of(n) for n in served} if pin["effort"] else set(served)
    fits = [f for f in pin["families"] if (family_of(_wanted(f, pin["effort"])) if pin["effort"] else f) in have]
    using = _wanted(fits[0], pin["effort"]) if fits else ""
    state = "missing" if not fits else "ok" if fits[0] == pin["families"][0] else "fallback"
    return {**pin, "state": state, "using": using, "unserved": [f for f in pin["families"] if f not in fits]}


def pin_problems(checks: list) -> list:
    """One `{"state", "line"}` per preference that is not served as asked. Uses
    that ask for the same models share a line."""
    grouped: dict = {}
    for c in checks:
        if c.get("state") in ("missing", "fallback"):
            grouped.setdefault((c["state"], tuple(c["families"]), c["effort"], c.get("using", "")), []).append(c["use"])
    out = []
    for (state, families, effort, using), uses in grouped.items():
        who = " and ".join(uses)
        if state == "missing":
            wanted = " or ".join(_wanted(f, effort) for f in families)
            line = f"agy serves no {wanted}, which {who} ask for"
        else:
            line = f"agy serves no {_wanted(families[0], effort)}; {who} use {using} instead"
        out.append({"state": state, "line": line})
    return out


def removal_line(removal: dict, checks: list) -> str:
    """What to say about one model that left the list, and which preferences it
    leaves without one of their families."""
    name, version = removal["name"], removal.get("version") or ""
    label = name if not version or version in name.split() else f"{name} (version {version})"
    uses = [c["use"] for c in checks
            if family_of(name) in (family_of(_EFFORT_NAME.sub("", f)) for f in c.get("unserved") or [])]
    return (f"{label} is no longer listed (gone {removal['removed']})"
            + (f"; asked for by {' and '.join(uses)}" if uses else ""))


def parse_claude_overview(text: str) -> dict:
    """`{key: display name}` from the Models overview page (markdown).

    The latest-models table has a `| Claude API ID |` row whose cells are the
    current ids, under a header row naming each model. Raises ValueError when
    the row is not there, which is how a redesigned page announces itself."""
    header, ids = None, None
    for line in text.splitlines():
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if cells and cells[0].lower() == "feature" and header is None:
            header = cells
        elif cells and cells[0].lower().startswith("claude api id") and ids is None:
            ids = cells
    if not ids:
        raise ValueError("no 'Claude API ID' row in the models overview page")
    out: dict = {}
    for i, cell in enumerate(ids[1:], start=1):
        m = _CLAUDE_ID.search(cell)
        if not m:
            continue
        key = model_key(m.group(1))
        name = header[i] if header and i < len(header) and header[i] else pretty(key)
        out.setdefault(key, name)
    if not out:
        raise ValueError("the 'Claude API ID' row names no claude-* id")
    return out


def parse_needed_claude(text: str) -> dict:
    """`{model key: the oldest Claude Code version it runs on}` from Claude Code's
    model page. Raises ValueError when no sentence says so any more."""
    found = [(m, version) for version, models in _VERSION_THEN_MODELS.findall(text)
             for m in re.findall(_MODEL, models)] + _MODEL_THEN_VERSION.findall(text)
    if not found:
        raise ValueError("the Claude Code model page no longer says which version a model needs")
    return {model_key("claude-" + re.sub(r"[ .]", "-", model)): version for model, version in found}


def older(version: str, than: str) -> bool:
    return _newer(version) < _newer(than)


def behind(models: dict, tables: dict, needed: dict, installed: str) -> list:
    """`{"what", "line"}` for each thing a model in `models` (`{key: name}`) still lacks.

    `tables` holds the keys each table has a row for, and only the tables that
    were read; an unread one says nothing about any model."""
    out = []
    for key, name in models.items():
        if key not in tables.get("price", models):
            out.append({"what": "price", "line": f"{name} has no price in crickets' pricing.py, so its spend is recorded as $0"})
        if key not in tables.get("routing", models):
            out.append({"what": "routing", "line": f"{name} has no row in crickets' routing_table.py"})
        if installed and key in needed and older(installed, needed[key]):
            out.append({"what": "claude", "line": f"{name} needs claude {needed[key]} or later; the runner has {installed}"})
    return out


def slug_for(keys: list) -> str:
    return TASK_PREFIX + re.sub(r"[^a-z0-9]+", "-", keys[0]).strip("-")


def release_day(release: dict) -> date:
    return date.fromisoformat(release["first_seen"])


def reminder(release: dict, today: date) -> dict:
    """What the morning note says about one open release.

    `{"line", "headline", "overdue", "days"}`: the line from day 0, `headline`
    true from day 5, `overdue` once past day 7."""
    days = (today - release_day(release)).days
    due = date.fromisoformat(release["due"])
    name = release.get("name") or release.get("models", [{}])[0].get("name", "A new model")
    line = f"{name} shipped on {release['first_seen']}: re-run the hobbling audit by {due.isoformat()}"
    overdue = days > DUE_DAYS
    if overdue:
        line += f" (overdue by {days - DUE_DAYS} day{'s' if days - DUE_DAYS != 1 else ''})"
    return {"line": line, "headline": days >= HEADLINE_DAY, "overdue": overdue, "days": days}


# ── state ────────────────────────────────────────────────────────────────────

def default_state_dir() -> Path:
    return engine_state.engine_state_dir() / STATE_SUBDIR


def _read_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _write_json(path: Path, data) -> None:
    from vault_lock import atomic_write  # noqa: PLC0415
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(path, json.dumps(data, indent=2, sort_keys=True) + "\n")


def read_seen(state_dir: Path) -> dict:
    data = _read_json(Path(state_dir) / SEEN, {})
    providers = data.get("providers") if isinstance(data, dict) else None
    out = {}
    for provider, have in (providers.items() if isinstance(providers, dict) else ()):
        if isinstance(have, dict) and isinstance(have.get("models"), dict):
            # A damaged entry still says its id was seen.
            models = {k: e if isinstance(e, dict) else {} for k, e in have["models"].items()}
            out[provider] = {"seeded": have.get("seeded"), "models": models, **_history(have, models)}
    return out


def _history(have: dict, models: dict) -> dict:
    """The provider's `lineup`, `{family: {version: {"name", "key", "first_seen",
    "removed"?, "quiet"?}}}`, and its `last` read, `{id: [family, version]}`.

    Built from the ids when the file is from before it kept them, or is damaged."""
    lineup, last = have.get("lineup"), have.get("last")
    try:
        if (all(isinstance(e["name"], str) and isinstance(e["key"], str) and (not v or _VERSION.fullmatch(v))
                for versions in lineup.values() for v, e in versions.items())
                and all(lineup[f][v] for f, v in last.values())):
            return {"lineup": lineup, "last": last}
    except (AttributeError, KeyError, TypeError, ValueError):
        pass
    lineup, last = {}, {}
    for key, entry in models.items():
        name = str(entry.get("name") or pretty(key))
        last[key] = [family_of(name), version_of(key, name)]
        lineup.setdefault(last[key][0], {}).setdefault(last[key][1], {
            "name": name, "key": key, "first_seen": entry.get("first_seen")})
    return {"lineup": lineup, "last": last}


def listed_count(have: dict) -> int:
    """How many models the provider lists now, those that left not counted."""
    return sum(not e.get("removed") for versions in have["lineup"].values() for e in versions.values())


def read_releases(state_dir: Path) -> list:
    data = _read_json(Path(state_dir) / RELEASES, [])
    return [r for r in data if isinstance(r, dict) and r.get("first_seen")] if isinstance(data, list) else []


def read_status(state_dir: Path) -> dict:
    data = _read_json(Path(state_dir) / STATUS, {})
    return data if isinstance(data, dict) else {}


def read_pins(state_dir: Path) -> list:
    """The preferences as last checked."""
    pins = read_status(state_dir).get("pins")
    checks = pins.get("checks") if isinstance(pins, dict) else None
    return [c for c in (checks if isinstance(checks, list) else []) if isinstance(c, dict)
            and all(isinstance(c.get(k), str) for k in ("use", "effort", "state", "using"))
            and all(isinstance(c.get(k), list) and all(isinstance(f, str) for f in c[k]) for k in ("families", "unserved"))
            and c["families"]]


def read_claude_code(state_dir: Path) -> dict:
    """`{"needs": {key: version}, "behind": [{"what", "line"}], "error"}` as last checked."""
    have = read_status(state_dir).get("claude_code")
    have = have if isinstance(have, dict) else {}
    needs, lacks = have.get("needs"), have.get("behind")
    return {"needs": {k: v for k, v in (needs.items() if isinstance(needs, dict) else ())
                      if isinstance(v, str) and _VERSION.fullmatch(v)},
            "behind": [b for b in (lacks if isinstance(lacks, list) else []) if isinstance(b, dict)
                       and isinstance(b.get("what"), str) and isinstance(b.get("line"), str)],
            "error": str(have.get("error") or "")}


def recent_removals(state_dir: Path, today: date, days: int) -> list:
    """`{"provider", "key", "name", "version", "removed"}` for each model that left
    the list in the last `days` days, today included."""
    out = []
    for provider, have in read_seen(state_dir).items():
        for versions in have["lineup"].values():
            for version, entry in versions.items():
                try:
                    age = (today - date.fromisoformat(entry.get("removed") or "")).days
                except (ValueError, TypeError):
                    continue
                if 0 <= age < days and not entry.get("quiet"):
                    out.append({"provider": provider, "key": entry["key"], "name": entry["name"],
                                "version": version, "removed": entry["removed"]})
    return sorted(out, key=lambda r: (r["removed"], r["key"]))


# ── reading the two sources (injectable) ─────────────────────────────────────

def fetch_text(url: str, *, accept: str = "text/markdown") -> str:
    req = urllib.request.Request(url, headers={
        "Accept": accept, "User-Agent": "agentm-model-release-watch"})
    with urllib.request.urlopen(req, timeout=FETCH_TIMEOUT) as resp:  # noqa: S310 — a fixed https URL
        return resp.read(FETCH_MAX_BYTES).decode("utf-8", errors="replace")


def run_agy_models() -> str:
    res = subprocess.run(["agy", "models"], capture_output=True, text=True, timeout=AGY_TIMEOUT, check=False)
    if res.returncode != 0:
        raise RuntimeError(f"agy models exited {res.returncode}: {(res.stderr or res.stdout).strip()[:200]}")
    return res.stdout


def read_sources(fetch: Callable = fetch_text, agy: Callable = run_agy_models) -> dict:
    """`{provider: {"models": {key: name}, "ok", "error", "complete"}, "served": [name]|None}`.

    `complete` is whether every source for that provider was read, so a model
    absent from `models` has really left. `served` is every name `agy` lists,
    None when it could not be read. Never raises: a source that cannot be read
    leaves `error` set."""
    result: dict = {p: {"models": {}, "error": "", "ok": False, "complete": False} for p in PROVIDERS}
    result["served"] = None
    agy_models: dict = {p: {} for p in PROVIDERS}
    agy_error = ""
    try:
        listing = agy()
        agy_models = parse_agy_models(listing)
        if not agy_models["gemini"]:
            agy_error = "agy models listed no gemini model"
    except FileNotFoundError:
        agy_error = "agy is not installed"
    except Exception as exc:  # noqa: BLE001 — a source that will not read is data
        agy_error = f"agy models failed: {exc}"
    result["gemini"]["models"] = dict(agy_models["gemini"])
    result["gemini"]["ok"] = result["gemini"]["complete"] = not agy_error
    result["gemini"]["error"] = agy_error
    if not agy_error:
        result["served"] = served_names(listing)

    page: dict = {}
    page_error = ""
    for url in CLAUDE_URLS:
        try:
            page = parse_claude_overview(fetch(url))
            page_error = ""
            break
        except Exception as exc:  # noqa: BLE001
            page_error = f"{url}: {exc}"
    claude = dict(agy_models["claude"])
    claude.update(page)
    result["claude"]["models"] = claude
    result["claude"]["page"] = frozenset(page)
    result["claude"]["ok"] = bool(page)
    result["claude"]["complete"] = bool(page) and not agy_error
    result["claude"]["error"] = page_error
    return result


def _crickets_plugins():
    """agentm's scripts/crickets_plugins.py, the one lookup of an installed
    crickets plugin, loaded by path once (as the doctor and the console do)."""
    import importlib.util  # noqa: PLC0415
    module = sys.modules.get("agentm_crickets_plugins")
    if module is None:
        path = _HERE.parents[3] / "scripts" / "crickets_plugins.py"
        spec = importlib.util.spec_from_file_location("agentm_crickets_plugins", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        sys.modules["agentm_crickets_plugins"] = module
    return module


def _bash() -> str:
    """The bash to run a plugin's script with. On Windows a plain `bash` finds
    System32's, which starts WSL and cannot read the path; Git's own is used."""
    git = shutil.which("git") if os.name == "nt" else None
    if git:
        for root in Path(git).parents:
            if (root / "bin" / "bash.exe").is_file():
                return str(root / "bin" / "bash.exe")
    return "bash"


def read_preferences() -> tuple:
    """`(pins, note)`: the model families agentm and crickets ask for.

    agentm's come from the digest's own list, or the one model its config names;
    crickets' from the installed code-review plugin's `cross-review.sh --tiers`.
    A plugin that is absent, or too old to print them, is a note: its
    preferences go unchecked."""
    pins, notes = [], []
    try:
        import lesson_compile  # noqa: PLC0415
        named = lesson_compile.Settings.from_config(lesson_compile.load_config()).flash_model
        if named:
            # Asked for exactly as written, so a rename is enough to stop the digests.
            pins.append({"use": "the nightly Antigravity digests (`lesson_compile.flash_model`)", "effort": "",
                         "families": [named]})
        else:
            pins.append({"use": "the nightly Antigravity digests", "effort": "Medium",
                         "families": [f"Gemini {f}" for f in lesson_compile.AGY_DIGEST_FAMILIES]})
    except Exception as exc:  # noqa: BLE001 — an unread preference is data
        notes.append(f"the digest's families did not read: {exc}")
    try:
        script = _crickets_plugins().find("code-review", "scripts/cross-review.sh")
        if script is None:
            notes.append("the code-review plugin is not installed, so its tiers are not checked")
        else:
            res = subprocess.run([_bash(), str(script), "--tiers"], stdin=subprocess.DEVNULL, capture_output=True,
                                 text=True, timeout=TIERS_TIMEOUT, check=False)
            tiers = parse_tiers(res.stdout) if res.returncode == 0 else []
            if not tiers:
                notes.append("the installed code-review plugin does not print its tiers, so they are not checked "
                             "(code-review 2.6.0 does)")
            pins.extend(tiers)
    except Exception as exc:  # noqa: BLE001
        notes.append(f"the code-review plugin's tiers did not read: {exc}")
    return pins, "; ".join(notes)


def read_tables(keys: list) -> tuple:
    """`({"price": keys with a row, "routing": keys with a row}, error)` from the
    installed crickets tokens plugin. A table that did not load is left out."""
    import importlib.util  # noqa: PLC0415
    tables, errors = {}, []
    for table, rel, has_row in (
            ("price", "scripts/pricing.py", lambda m, k: m.lookup_pricing(k) is not None),
            ("routing", "scripts/routing_table.py", lambda m, k: k in m.all_recognized_model_ids())):
        try:
            path = _crickets_plugins().find("tokens", rel)
            if path is None:
                errors.append(_crickets_plugins().missing("tokens", rel))
                continue
            spec = importlib.util.spec_from_file_location(f"agentm_tokens_{path.stem}", path)
            module = sys.modules[spec.name] = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            tables[table] = [k for k in keys if has_row(module, k)]
        except Exception as exc:  # noqa: BLE001 — an unread table is data
            errors.append(f"crickets' {rel} did not load: {exc}")
    return tables, "; ".join(errors)


def runner_claude(plist: Optional[Path] = None) -> tuple:
    """`(version, "")` of the `claude` the nightly runner runs, or `("", why not)`.

    Read from the PATH in the runner's launchd file, so the answer is the same
    from any shell. With no such file (another system, or no runner) it is the
    `claude` on this process's PATH."""
    plist = plist or Path.home() / RUNNER_PLIST
    try:
        path = os.environ.get("PATH", "")
        if plist.exists():
            path = plistlib.loads(plist.read_bytes()).get("EnvironmentVariables", {}).get("PATH") or LAUNCHD_PATH
        exe = shutil.which("claude", path=path)
        if exe is None:
            return "", "no `claude` on the runner's PATH"
        res = subprocess.run([exe, "--version"], stdin=subprocess.DEVNULL, capture_output=True, text=True,
                             timeout=CLAUDE_TIMEOUT, check=False, env={**os.environ, "PATH": path})
    except Exception as exc:  # noqa: BLE001 — an unread version is data
        return "", f"the runner's `claude` version did not read: {exc}"
    found = re.search(r"\d+(?:\.\d+)+", res.stdout) if res.returncode == 0 else None
    return (found.group(0), "") if found else ("", f"{exe} --version gave no version")


def check_claude_code(models: dict, known: set, fetch: Callable, tables: Callable, claude: Callable) -> dict:
    """What the Claude models in `models` still lack, and which version each one in
    `known` needs, as `status.json` keeps it. Never raises."""
    errors, needed = [], {}
    try:
        # Only a model's own name counts, so another "X 3 requires v..." on the page can't.
        needed = {k: v for k, v in parse_needed_claude(fetch(CLAUDE_CODE_URL)).items() if k in known}
        errors += [f"the Claude Code model page names no version for {n}" for k, n in models.items() if k not in needed]
    except Exception as exc:  # noqa: BLE001 — a source that will not read is data
        errors.append(f"{CLAUDE_CODE_URL}: {exc}")
    lacks = []
    if models:
        (installed, why), (rows, unread) = claude(), tables(list(models))
        errors += [e for e in (why, unread) if e]
        lacks = behind(models, rows, needed, installed)
    return {"ok": not errors, "error": "; ".join(errors), "needs": needed, "behind": lacks}


# ── the staged task ──────────────────────────────────────────────────────────

_TASK_DIR = re.compile(r"^(\d+)-(.+)$")


def _task_names(tasks_dir: Path) -> list:
    names = []
    for base in (tasks_dir, tasks_dir.parent / "completed" / "tasks"):
        if base.is_dir():
            names.extend(p.name for p in base.iterdir() if p.is_dir())
    return names


def next_task_number(tasks_dir: Path) -> str:
    """One past the highest number in `tasks/` or `completed/tasks/`."""
    used = [int(m.group(1)) for n in _task_names(tasks_dir) if (m := _TASK_DIR.match(n))]
    return f"{(max(used) + 1) if used else 1:03d}"


def existing_task(tasks_dir: Path, slug: str) -> Optional[str]:
    for n in _task_names(tasks_dir):
        m = _TASK_DIR.match(n)
        if m and m.group(2) == slug:
            return n
    return None


OPENING_PROMPT = """\
Re-run the unhobbling audit for {name}, which shipped on {first_seen}. This is the re-audit decision D14 asked for after every Claude or Gemini model release.

Method: vault task 218, in ~/Vault/projects/agentm/tasks/218-audit-the-harness-for-hobbling/. Read recommendations.md (Plan 5, item 5), final-review-prompt.md and antigravity-cross-check-brief.md first, then:
1. Release bookkeeping, before anything else: check that each new Claude model has a row in crickets' `pricing.py` and `routing_table.py` and an entry in the alias map in `classify_work_type.py`, and that the `claude` the nightly runner uses is new enough for it (the health row `runner-claude-version`). Tell the operator at once what is missing: until the price row exists, the model's spend is recorded as $0.
2. Prompt audit: run `/claude-api prompt-audit` over each surface that carries instructions (the repos, the personal skills, the user-level config), split into read-only subagents, plus adversarial subagents that try to refute each finding.
3. Harness-code pass: hooks, scripts, nightly jobs and telemetry, as in harness-code-audit.md. Start from the two health rows `memory-reached-model` and `cross-review-fallback-rate` in `python3 scripts/machinery_doctor.py`.
4. For every rule, gate, hook and prompt ask one question: is it still load-bearing on {name}, or does it now hobble it? Say what you checked and how; a finding with no file:line is not a finding.
5. Have Antigravity write its own record from the brief, then reconcile both (final-review-prompt.md).
6. Write findings, reconciled findings and a plan into this task's folder. Change nothing in any repo until the operator answers the decisions, and record each answer with their words.
Read-only in every repo until then.\
"""


def _spec(release: dict) -> str:
    models = ", ".join(f"{m['name']} (`{m['key']}`)" for m in release["models"])
    prompt = OPENING_PROMPT.format(name=release["name"], first_seen=release["first_seen"])
    return f"""# Spec: Re-audit the harness for {release['name']}

**Profile:** build

## Goal
Find what the harness still does for {release['name']} and what it now holds back, using the same method as the unhobbling audit (vault task 218), and leave a plan the operator can decide on.

## Approval
Audit decision D14, accepted 2026-12-11 ("Accept all (Recommended)"): "Re-audit at each model release — A ROADMAP rule plus a scheduled task: re-run this audit within a week of any Claude or Gemini model release". The model-release watch staged this task on {release['first_seen']}; the operator starts it by opening a session with the prompt below.

## Done when
- Findings and reconciled findings are written into this task's folder, each with a file:line or a command that reproduces it.
- A plan lists the changes, each with the decision it needs, in the shape of task 218's `final-plan.md`.
- The operator has answered the decisions and their words are recorded.
- Due {release['due']} (seven days after the release was first seen).

## Rules
- Read-only in every repo until the operator decides — source: task 218's brief.
- The release: {models}; first seen {release['first_seen']} ({release['provider']}) — source: `model_release_watch.py`.

## Not doing
- Changing any repo before the decisions are answered.

## Open questions
none

## Opening prompt

Paste this into a fresh Claude Code session in the agentm repo:

```text
{prompt}
```
"""


def _plan(release: dict, task_dir: str) -> str:
    return f"""---
parent_design_doc: wiki/designs/agentm-memory-system.md
---

# Plan: Re-audit the harness for {release['name']}

**Created:** {release['first_seen']}
**Brief:** See [[projects/agentm/tasks/{task_dir}/spec|spec]]. Staged by the model-release watch; run `/plan` on it to turn the audit into steps.

## Goal
Find what the harness still does for {release['name']} and what it now holds back.

## Constraints
- Read-only in every repo until the operator decides.

## Steps

### 1. Run the audit
- **Anchor:** projects/agentm/tasks/{task_dir}/spec.md
- **Profile:** build
- **Size:** large
- **Verification:** findings, reconciled findings and a plan are in this folder.
- **Status:** [ ]

## Locked design calls
D14 as accepted 2026-12-11.
"""


def _tracker(release: dict, task_dir: str) -> str:
    return f"""---
kind: tracker
title: Re-audit the harness for {release['name']}
project: agentm
task: {task_dir}
status: queued
opened: {release['first_seen']}
updated: {release['first_seen']}
closed:
design: wiki/designs/agentm-memory-system.md
---

[[projects/agentm/tasks/{task_dir}/plan|Plan]] · [[projects/agentm/tasks/{task_dir}/progress|Progress log]]

Artifacts: [[projects/agentm/tasks/{task_dir}/spec|spec]]

## Objective

Find what the harness still does for {release['name']} and what it now holds back. Due {release['due']}.

## State

Staged by the model-release watch on {release['first_seen']}. Not started.

## Next

Open a session with the prompt at the end of the spec.

## Outcome
"""


def stage_task(tasks_dir: Path, release: dict) -> str:
    """Write the queued task for `release`; return its directory name.

    Idempotent: a task with the slug already in `tasks/` or `completed/tasks/` is
    reused, never written twice."""
    from vault_lock import atomic_write  # noqa: PLC0415
    tasks_dir = Path(tasks_dir)
    slug = release["task"]
    have = existing_task(tasks_dir, slug)
    if have:
        return have
    name = f"{next_task_number(tasks_dir)}-{slug}"
    folder = tasks_dir / name
    folder.mkdir(parents=True, exist_ok=False)
    atomic_write(folder / "spec.md", _spec(release))
    atomic_write(folder / "plan.md", _plan(release, name))
    atomic_write(folder / "progress.md", f"\n{release['first_seen']} Staged by the model-release watch: "
                                         f"{release['name']} first seen. Not started.\n")
    atomic_write(folder / "tracker.md", _tracker(release, name))
    return name


def tracker_status(tasks_dir: Path, task_dir: str) -> Optional[str]:
    """The `status:` of a staged task's tracker, or None when it is not found."""
    for base in (Path(tasks_dir), Path(tasks_dir).parent / "completed" / "tasks"):
        tracker = base / task_dir / "tracker.md"
        try:
            text = tracker.read_text(encoding="utf-8")
        except OSError:
            continue
        m = re.search(r"^status:[ \t]*(\S+)", text, re.MULTILINE)
        return m.group(1) if m else ""
    return None


def open_reminders(state_dir: Path, tasks_dir: Optional[Path], today: date) -> list:
    """Every release whose task has not left `queued`, as `reminder()` dicts.

    A release with no staged task (staging failed, or no vault) stays open for
    `FOLLOW_DAYS` days and then drops, so a missing task cannot nag forever."""
    out = []
    for rel in read_releases(state_dir):
        try:
            r = reminder(rel, today)
        except (ValueError, KeyError):
            continue
        task = rel.get("task_dir")
        if task and tasks_dir is not None:
            status = tracker_status(tasks_dir, task)
            if status is not None and status != "queued":
                continue
        elif r["days"] > FOLLOW_DAYS:
            continue
        out.append({**r, "release": rel})
    return out


# ── the check ────────────────────────────────────────────────────────────────

def note_read(have: dict, live: dict, today: date, *, complete: bool, page: frozenset = frozenset()) -> tuple:
    """Record one read in `have`; return `(new ids, gone)`, one per model, where
    `gone` pairs the lineup's own entry for each model that left with its version.

    A model is new when its family never had that version, and gone when a
    `complete` read lists no id for it."""
    lineup, last = have.setdefault("lineup", {}), dict(have.get("last") or {})
    versions = versions_in(live, last, lineup, have["models"], page)
    now = {key: [family_of(name), versions[key]] for key, name in live.items()}

    # An id already listed whose name changed around the same version is the
    # same model under a new label.
    for key, (family, version) in now.items():
        was = last.get(key)
        if was and was[1] == version and was not in now.values() and version not in lineup.get(family, {}):
            lineup.setdefault(family, {})[version] = lineup[was[0]].pop(version)
            last = {k: now[key] if v == was else v for k, v in last.items()}

    fresh = {}
    for key in sorted(live, key=lambda k: (bool(version_of(k, live[k])), k)):      # an id with a number names the model
        family, version = now[key]
        if version not in lineup.setdefault(family, {}) or (family, version) in fresh:
            fresh[family, version] = key
        entry = lineup[family].setdefault(version, {"first_seen": today.isoformat()})
        entry.update(name=live[key], key=key)
        entry.pop("removed", None)
        entry.pop("quiet", None)
    for key in model_bumped(set(have["models"]), set(live)):
        have["models"][key] = {"name": live[key], "first_seen": today.isoformat()}
    for key in live:
        have["models"][key]["version"] = versions[key]
    have["last"] = now if complete else {**last, **now}      # an id not read still stands for what it did

    gone = []
    for family, version, entry in [(f, v, e) for f, vs in lineup.items() for v, e in vs.items()] if complete else ():
        if [family, version] in now.values() or entry.get("removed"):
            continue
        entry["removed"] = today.isoformat()
        if not version and (entry["name"] in live.values() or now.get(entry["key"], [""])[0] == family):
            entry["quiet"] = True       # its name, or its id in the same family, is still listed with a number
        else:
            gone.append((entry, version))
    return sorted(fresh.values()), gone


def run_check(*, now: Optional[datetime] = None, state_dir: Optional[Path] = None,
              tasks_dir: Optional[Path] = None, dry_run: bool = False,
              fetch: Callable = fetch_text, agy: Callable = run_agy_models,
              preferences: Callable = read_preferences, tables: Callable = read_tables,
              claude: Callable = runner_claude) -> dict:
    """One daily pass. Returns a report; writes state unless `dry_run`.

    `{"seeded": [provider], "new": [release], "removed": [removal],
      "source_change": [provider], "status": {provider: {"ok", "error"},
      "pins": {"ok", "error", "checks"},
      "claude_code": {"ok", "error", "needs", "behind"}}}`."""
    now = now or datetime.now(timezone.utc)
    today = now.astimezone().date() if now.tzinfo else now.date()
    state_dir = Path(state_dir) if state_dir else default_state_dir()
    sources = read_sources(fetch, agy)
    seen = read_seen(state_dir)
    releases = read_releases(state_dir)
    report: dict = {"seeded": [], "new": [], "removed": [], "source_change": [], "status": {}}

    for provider in PROVIDERS:
        src = sources[provider]
        report["status"][provider] = {"ok": src["ok"], "error": src["error"], "at": now.isoformat(timespec="seconds")}
        have = seen.get(provider)
        models = src["models"]
        if have is None:
            # Only a full read seeds: a Claude read with the page down would
            # seed a partial list, and the page's models would fire as new later.
            if src["ok"] and models:
                seen[provider] = have = {"seeded": today.isoformat(), "models": {}}
                note_read(have, models, today, complete=False, page=src.get("page", frozenset()))
                report["seeded"].append(provider)
            continue
        new, gone = note_read(have, models, today, complete=src["complete"], page=src.get("page", frozenset()))
        if max(len(new), len(gone)) > MAX_AT_ONCE:
            # A changed source. What it added and dropped stays recorded, so none
            # of it is announced tomorrow either. Few new models among many gone
            # still fire: those are named.
            for entry, _ in gone:
                entry["quiet"] = True
            what = f"{len(new)} new models" if len(new) > MAX_AT_ONCE else f"{len(gone)} models gone"
            report["source_change"].append(provider)
            report["status"][provider]["error"] = f"{what} at once; treated as a changed source, nothing fired for them"
            gone, new = [], [] if len(new) > MAX_AT_ONCE else new
        report["removed"].extend({"provider": provider, "key": e["key"], "name": e["name"], "removed": e["removed"],
                                  "version": version} for e, version in gone)
        if not new:
            continue
        rel = {
            "id": f"{today.isoformat()}-{provider}-{new[0]}",
            "provider": provider,
            "models": [{"key": k, "name": models[k]} for k in new],
            "name": " and ".join(models[k] for k in new),
            "first_seen": today.isoformat(),
            "due": (today + timedelta(days=DUE_DAYS)).isoformat(),
            "task": slug_for(new),
            "task_dir": None,
        }
        releases.append(rel)
        report["new"].append(rel)

    if sources["served"] is None:
        # Nothing to check against: keep what the last good read found.
        checks, note = read_pins(state_dir), "not checked: " + sources["gemini"]["error"]
    else:
        pins, note = preferences()
        checks = [check_pin(p, sources["served"]) for p in pins]
    report["status"]["pins"] = {"ok": not any(c.get("state") == "missing" for c in checks), "error": note,
                                "checks": checks}

    followed: dict = {}
    for rel in releases:
        try:
            if rel["provider"] == "claude" and (today - release_day(rel)).days <= FOLLOW_DAYS:
                followed.update({m["key"]: m["name"] for m in rel["models"]})
        except (KeyError, TypeError, ValueError):
            continue        # a damaged record is not followed
    known = set(seen["claude"]["models"]) if "claude" in seen else set()
    report["status"]["claude_code"] = check_claude_code(followed, known, fetch, tables, claude)

    if dry_run:
        return report
    tasks_error = ""
    for rel in report["new"]:
        if tasks_dir is None:
            continue
        try:
            rel["task_dir"] = stage_task(Path(tasks_dir), rel)
        except Exception as exc:  # noqa: BLE001 — the release stays recorded without its task
            tasks_error = f"could not stage {rel['task']}: {exc}"
    if tasks_error:
        report["status"]["tasks"] = {"ok": False, "error": tasks_error}
    _write_json(state_dir / SEEN, {"version": 1, "providers": seen})
    _write_json(state_dir / RELEASES, releases)
    _write_json(state_dir / STATUS, report["status"])
    return report


def default_tasks_dir(memory_root: Optional[Path] = None) -> Optional[Path]:
    """The agentm project's `tasks/` in the vault, or None when no memory root is known.

    The memory root is `$MEMORY_ROOT` (the runner exports it) unless given."""
    import vault_layout  # noqa: PLC0415
    root = Path(memory_root) if memory_root else vault_layout.env_memory_root()
    if root is None:
        return None
    projects = next((p for p in vault_layout.projects_dir_candidates(root) if p.is_dir()), None)
    return projects / "agentm" / "tasks" if projects else None


def _main(argv: Optional[list] = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check", help="one daily pass")
    c.add_argument("--dry-run", action="store_true", help="read the sources, write nothing")
    c.add_argument("--state-dir", type=Path)
    c.add_argument("--tasks-dir", type=Path, help="where to stage the task (default: the vault's agentm tasks/)")
    c.add_argument("--memory-root", type=Path, help="the memory root (default: $MEMORY_ROOT)")
    s = sub.add_parser("status", help="print the seen counts and open releases")
    s.add_argument("--state-dir", type=Path)
    ns = p.parse_args(argv)
    state_dir = ns.state_dir or default_state_dir()
    if ns.cmd == "status":
        seen = read_seen(state_dir)
        print(json.dumps({
            "seen": {k: sorted(v.get("models", {})) for k, v in seen.items()},
            "releases": read_releases(state_dir), "status": read_status(state_dir)}, indent=2))
        return 0
    tasks_dir = ns.tasks_dir or default_tasks_dir(ns.memory_root)
    try:
        report = run_check(state_dir=state_dir, tasks_dir=tasks_dir, dry_run=ns.dry_run)
    except OSError as exc:
        print(f"model-release-watch: the state could not be written: {exc}", file=sys.stderr)
        return 1
    for provider, st in report["status"].items():
        if provider != "pins" and not st.get("ok", True):
            print(f"model-release-watch: {provider}: {st.get('error')}", file=sys.stderr)
    for provider in report["seeded"]:
        print(f"model-release-watch: seeded {provider}; nothing fires on a first run")
    for rel in report["new"]:
        print(f"model-release-watch: {rel['name']} first seen {rel['first_seen']}; "
              f"audit due {rel['due']}; task {rel.get('task_dir') or '(not staged)'}")
    pins = report["status"]["pins"]
    for removal in report["removed"]:
        print(f"model-release-watch: {removal_line(removal, pins['checks'])}")
    for problem in pin_problems(pins["checks"]):
        print(f"model-release-watch: {problem['state']}: {problem['line']}")
    for lack in report["status"]["claude_code"]["behind"]:
        print(f"model-release-watch: {lack['line']}")
    if pins["error"]:
        print(f"model-release-watch: preferences: {pins['error']}")
    print(json.dumps({"total_cost_usd": 0.0, "new": len(report["new"]), "removed": len(report["removed"]),
                      "seeded": report["seeded"]}))
    return 0


if __name__ == "__main__":
    sys.exit(_main())
