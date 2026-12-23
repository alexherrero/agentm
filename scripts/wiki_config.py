#!/usr/bin/env python3
"""wiki_config.py — read `wiki/wiki.json`, where a repo says how its wiki is laid out.

    {
      "folders": {
        "how-to": "user",
        "contributing": {"audience": "contributor", "mode": "how-to"},
        "internals": "unpublished"
      },
      "insider_words": {
        "arcs": ["Phase R"],
        "work_item_ids": ["LC-\\d+"],
        "internal_names": ["Project Kestrel"]
      },
      "terms": ["vault", "MCP"],
      "home_from_readme": "https://github.com/you/your-repo"
    }

`folders` names every top-level folder the wiki has and who reads it:

  user         published, for someone who uses the project
  contributor  published, for someone who changes it
  unpublished  kept in the repo, never on the published wiki

A folder may also state the `mode` its pages have by default (tutorial, how-to,
getting-started, reference, explanation or index). Without one, a folder this file knows keeps
its usual mode and any other folder is `explanation`, the least strict.

`insider_words` holds what only the project's own people would recognise, as
regular expressions, and `terms` the plain words a page must explain the first
time it uses them. check-insider-words.py reads both. `home_from_readme` names the repo whose README
the wiki Home is built from; home-from-readme.py keeps the two in step.

No file, or no `folders` key, means the six sections plus `internals/`, all
published: a repo that never wrote a wiki.json sees no change.

The file sits inside the wiki so that every script reads it from the tree it was
given: the linter from the repo, the publish step from its copy. Anything wrong
with it is a ConfigError, never a guess, because guessing "everything is
published" would put a maintainer's pages on a public wiki.

agentm and crickets keep byte-identical copies, and wiki-init puts one beside
the two scripts it copies into a repo's `.github/scripts/`. Stdlib only.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

CONFIG_NAME = "wiki.json"
AUDIENCES = ("user", "contributor", "unpublished")
MODES = ("tutorial", "how-to", "getting-started", "reference", "explanation", "index")
KEYS = ("folders", "insider_words", "terms", "home_from_readme")
REPO_RE = re.compile(r"https://github\.com/[\w.-]+/[\w.-]+")
WORD_LISTS = ("arcs", "work_item_ids", "internal_names")

# The layout of a wiki with no wiki.json, and the usual mode of each folder.
DEFAULT_MODES = {
    "how-to": "how-to",
    "reference": "reference",
    "architecture": "index",
    "designs": "explanation",
    "explanation": "explanation",
    "operational": "how-to",
    # Maintainer pages. They are mixed (a gate list, a migration runbook,
    # governance prose), so the folder default is the least prescriptive mode
    # and a page states its own with a `<!-- mode: X -->` hint.
    "internals": "explanation",
}

# One plain folder name. The publish step deletes the folders named here, so
# nothing that could climb out of the wiki (`..`, a slash) may pass.
_NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")


class ConfigError(ValueError):
    """wiki.json, or a folder list given on the command line, cannot be used."""


@dataclass(frozen=True)
class Folder:
    name: str
    audience: str
    mode: str


def check_name(name: object) -> str:
    if not isinstance(name, str) or not _NAME_RE.fullmatch(name):
        raise ConfigError(f"{name!r} is not a plain folder name "
                          "(letters, digits, dashes and underscores)")
    return name


def load(wiki_root: Path) -> dict:
    """The whole config, checked, or {} when the wiki has no wiki.json."""
    path = Path(wiki_root) / CONFIG_NAME
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}
    except (OSError, UnicodeDecodeError) as exc:
        raise ConfigError(f"{path} cannot be read: {exc}") from exc
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise ConfigError(f"{path} is not valid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise ConfigError(f"{path} must hold one JSON object")
    unknown = sorted(set(data) - set(KEYS))
    if unknown:
        raise ConfigError(
            f"{path} has a key this version does not know: {', '.join(unknown)} "
            f"(known: {', '.join(KEYS)}). A copy in .github/scripts/ is updated "
            "with /wiki-init --resync-gate")
    if "folders" in data:
        _parse_folders(data["folders"], path)
    _check_words(data, path)
    if "home_from_readme" in data and not (isinstance(data["home_from_readme"], str)
                                           and REPO_RE.fullmatch(data["home_from_readme"])):
        raise ConfigError(f"{path}: `home_from_readme` must be the repo's address, "
                          "like https://github.com/you/your-repo")
    return data


def _check_words(data: dict, path: Path) -> None:
    words = data.get("insider_words", {})
    if not isinstance(words, dict) or set(words) - set(WORD_LISTS):
        raise ConfigError(f"{path}: `insider_words` must be an object holding any of "
                          f"{', '.join(WORD_LISTS)}")
    for key, values in [*words.items(), ("terms", data.get("terms", []))]:
        if not isinstance(values, list) or not all(isinstance(v, str) and v.strip() for v in values):
            raise ConfigError(f"{path}: `{key}` must be a list of words, none empty")
    for key, values in words.items():
        for value in values:
            try:
                re.compile(value)
            except re.error as exc:
                raise ConfigError(f"{path}: `{key}` holds {value!r}, which is not a "
                                  f"valid pattern: {exc}") from exc


def _parse_folders(raw: object, path: Path) -> "tuple[Folder, ...]":
    if not isinstance(raw, dict) or not raw:
        raise ConfigError(f"{path}: `folders` must map at least one folder name to its audience")
    out = []
    for name, value in raw.items():
        try:
            check_name(name)
        except ConfigError as exc:
            raise ConfigError(f"{path}: {exc}") from None
        entry = {"audience": value} if isinstance(value, str) else value
        if not isinstance(entry, dict) or set(entry) - {"audience", "mode"}:
            raise ConfigError(f"{path}: folder `{name}` must be an audience, or an "
                              "object with `audience` and an optional `mode`")
        audience = entry.get("audience")
        if audience not in AUDIENCES:
            raise ConfigError(f"{path}: folder `{name}` has audience {audience!r}; "
                              f"use one of {', '.join(AUDIENCES)}")
        mode = entry.get("mode", DEFAULT_MODES.get(name, "explanation"))
        if mode not in MODES:
            raise ConfigError(f"{path}: folder `{name}` has mode {mode!r}; "
                              f"use one of {', '.join(MODES)}")
        out.append(Folder(name, audience, mode))
    return tuple(out)


def folders(wiki_root: Path) -> "tuple[Folder, ...] | None":
    """The folders the wiki declares, in the order it lists them, or None when
    it declares none and the usual layout applies."""
    data = load(wiki_root)
    if "folders" not in data:
        return None
    return _parse_folders(data["folders"], Path(wiki_root) / CONFIG_NAME)


def folder_modes(wiki_root: Path) -> "dict[str, str]":
    """Each folder the wiki may have, with the default mode of its pages."""
    declared = folders(wiki_root)
    return dict(DEFAULT_MODES) if declared is None else {f.name: f.mode for f in declared}


def unpublished(wiki_root: Path, override: "str | None" = None) -> "tuple[str, ...]":
    """The folders kept off the published wiki. `override` is a comma-separated
    list from the command line; when given, even empty, it wins over the file."""
    declared = folders(wiki_root)
    if override is not None:
        return tuple(check_name(part.strip().strip("/"))
                     for part in override.split(",") if part.strip())
    return tuple(f.name for f in declared or () if f.audience == "unpublished")


def insider_words(wiki_root: Path) -> "dict[str, list[str]]":
    """The repo's own insider words: a list of patterns under each of WORD_LISTS."""
    words = load(wiki_root).get("insider_words", {})
    return {key: list(words.get(key, [])) for key in WORD_LISTS}


def terms(wiki_root: Path) -> "tuple[str, ...]":
    """The words a page must explain on first use."""
    return tuple(load(wiki_root).get("terms", []))


def home_from_readme(wiki_root: Path) -> "str | None":
    """The address of the repo whose README is the source of Home, or None."""
    return load(wiki_root).get("home_from_readme")
