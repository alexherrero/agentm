#!/usr/bin/env python3
"""emit_agy_hooks.py — build agentm's Antigravity (`agy`) hook plugin from the installed hooks.

Claude Code runs agentm's recall hooks because `install.sh` merges each hook's
`settings-fragment-bash.json` into `<prefix>/settings.json`. `agy` 1.4 has a
file-based hook surface too — a `hooks.json` at a plugin's root — but a different
contract (its own stdin shape, an answer that is one JSON object on stdout). This
script is the second half of that install: it reads the same installed fragments
and writes a small `agy` plugin whose handlers run the *same* hook scripts through
the vendored crickets adapter (`adapters/antigravity/hooks/_agy_hook_adapter.py`),
which rebuilds Claude's payload from agy's and turns the script's output into
agy's answer. Nothing about a hook is written twice.

A hook is registered on agy when its `hook.md` frontmatter lists `antigravity`
under `supported_hosts`. Only the two events agy has an equivalent for and takes as
a flat handler list are generated: `SessionStart`, and `UserPromptSubmit`, which
runs on agy's `PreInvocation` (it fires before every model call, so the adapter
lets the hook through once per user message). A declared hook with any other event
is an error, not a silent skip: a registration that quietly lacks a handler is
how a guard goes missing.

Every handler is
    [ "${AGENTM_AGY_RECALL:-}" = off ] && <off> || \
        RECALL_TOKEN_BUDGET="${RECALL_TOKEN_BUDGET:-<budget>}" AGENTM_HOST=antigravity \
        python3 ./hooks/_agy_hook_adapter.py <Event> bash <installed hook script>

`RECALL_TOKEN_BUDGET` is the recall engine's own cap on what one injection carries
(its default is 20,000 estimated tokens, about 80 KB). agy cuts a single injected
message at 49,309 characters whatever it holds, keeping the head and replacing the
rest with `<truncated N bytes>` (measured on agy 1.4.12 with English text and with
hex text: the stored message was the same length both times, so it is a character
cap, not a token cap). Left at 20,000 the engine would hand agy a message it then
cuts mid-entry. For agy, SessionStart keeps a default of 10,000 (about 40 KB, leaving room
for header lines) so an always-load payload is not truncated (it is held to 9,000 characters regardless), while PreInvocation
(per-message prompt recall) defaults to 5,000 to conserve context on prompt turns. A
`RECALL_TOKEN_BUDGET` already in the environment wins.

`AGENTM_HOST=antigravity` is what tells the hook it is not on Claude Code, so it
leaves out the parts that are Claude's alone (see memory-recall-session-start).
`AGENTM_AGY_RECALL=off` in the environment of an `agy` run turns the recall off for
that run — for a script that shells out to `agy -p` and does not want the operator's
memory in it — and `agy plugin disable agentm` turns it off for good; a re-run of
the installer keeps a disabled plugin disabled. `<off>` answers `{}`. At SessionStart it
first runs agentm_scripted_run.py, which lists the conversation for the nightly lesson
compile to skip as a script's, adding nothing to the conversation itself.

The handlers point at the hook scripts under `<prefix>/hooks/`, the copies Claude
Code runs, not at copies inside the plugin: one script, one set of siblings
(`../lib/resolve-python.sh`, the context hook project-brief falls back to), and a
source-mode symlink install keeps following the clone.

Usage:
    emit_agy_hooks.py --prefix <install prefix> --out <plugin dir> [--version V]

Exit: 0 wrote the plugin; 3 no installed hook declares antigravity (nothing to
register); 1 a declared hook cannot be registered; 2 argument or setup error.
Stdlib only; Python 3.8+.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import shutil
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
ADAPTER_SRC = REPO_ROOT / "adapters" / "antigravity" / "hooks" / "_agy_hook_adapter.py"
ADAPTER_REL = "hooks/_agy_hook_adapter.py"
# agentm's own: records a scripted run's conversation for the lesson compile.
SCRIPTED_SRC = REPO_ROOT / "adapters" / "antigravity" / "agentm_scripted_run.py"
SCRIPTED_REL = "hooks/agentm_scripted_run.py"

HOST = "antigravity"
PLUGIN_NAME = "agentm"
_SKILL_BODY_LIMIT_BYTES = 23_000
_AGENTM_SKILLS = frozenset(
    {p.name for p in (REPO_ROOT / "harness" / "skills").iterdir() if p.is_dir()}
    | {p.name for p in (REPO_ROOT / "adapters" / "claude-code" / "skills").iterdir() if p.is_dir()}
)
_AGENTM_AGENTS = frozenset(
    p.name for p in (REPO_ROOT / "harness" / "agents").glob("*.md") if p.is_file()
)

# Estimated tokens (the engine counts characters / 4) one agy injection may carry:
# about 40 KB, under the 49,309-character cut agy makes. See the module docstring.
# SessionStart keeps 10,000; the always-load text is held to 9,000 characters regardless.
# PreInvocation (per-message prompt recall) defaults to 5,000 to conserve context on prompt turns.
AGY_SESSION_START_TOKEN_BUDGET = 10_000
AGY_PROMPT_SUBMIT_TOKEN_BUDGET = 5_000

# Claude event -> (agy event, True when agy wants matcher groups).
EVENT_MAP = {
    "SessionStart": ("SessionStart", False),
    "UserPromptSubmit": ("PreInvocation", False),
    "PreToolUse": ("PreToolUse", True),
    "PostToolUse": ("PostToolUse", True),
}
_AG_TOOL = {
    "Bash": "run_command",
    "Read": "read_file|view_file",
    "Write": "write_file|write_to_file",
    "Edit": "edit_file|replace_file_content|multi_replace_file_content",
}

_FRONTMATTER_RE = re.compile(r"\A---\n(.*?)\n---", re.S)
_HOSTS_RE = re.compile(r"^supported_hosts:\s*\[(.*?)\]\s*$", re.M)


class EmitError(Exception):
    """A declared hook cannot be registered."""


def supported_hosts(hook_md: Path) -> list[str]:
    try:
        text = hook_md.read_text(encoding="utf-8")
    except OSError:
        return []
    fm = _FRONTMATTER_RE.match(text)
    if not fm:
        return []
    m = _HOSTS_RE.search(fm.group(1))
    if not m:
        return []
    return [h.strip().strip("'\"") for h in m.group(1).split(",") if h.strip()]


def _ag_matcher(matcher: str | None) -> str:
    if matcher in (None, "", ".*", "*"):
        return "*"
    s = matcher.strip()
    if s.startswith("^(") and s.endswith(")$"):
        s = s[2:-2]
    elif s.startswith("^"):
        s = s[1:]
    if s.endswith("$"):
        s = s[:-1]
    mapped = [_AG_TOOL[t] for t in s.split("|") if t in _AG_TOOL]
    if mapped:
        return "|".join(mapped)
    return "|".join(_AG_TOOL.get(t, t) for t in s.split("|"))


def handler_command(event: str, script: Path) -> str:
    """The shell line agy runs for one handler (agy runs it with `sh -c`)."""
    if event in ("PreToolUse", "PostToolUse"):
        return f"AGENTM_HOST={HOST} python3 ./{ADAPTER_REL} {event} bash {shlex.quote(str(script))}"
    budget = (
        AGY_PROMPT_SUBMIT_TOKEN_BUDGET
        if event == "UserPromptSubmit"
        else AGY_SESSION_START_TOKEN_BUDGET
    )
    # With recall off, SessionStart records the conversation as a script's
    # (agentm_scripted_run.py prints nothing and never fails), then answers {}.
    off = ("{ python3 ./" + SCRIPTED_REL + " >/dev/null 2>&1; echo '{}'; }"
           if event == "SessionStart" else "echo '{}'")
    return (
        '[ "${AGENTM_AGY_RECALL:-}" = off ] && ' + off + ' || '
        f'RECALL_TOKEN_BUDGET="${{RECALL_TOKEN_BUDGET:-{budget}}}" AGENTM_HOST={HOST} '
        f"python3 ./{ADAPTER_REL} {event} bash {shlex.quote(str(script))}"
    )


def build_hooks(prefix: Path) -> dict:
    """hooks.json content: one named hook per installed hook that declares agy."""
    hooks_dir = prefix / "hooks"
    out: dict[str, dict] = {}
    if not hooks_dir.is_dir():
        return out
    for hook_dir in sorted(p for p in hooks_dir.iterdir() if p.is_dir()):
        name = hook_dir.name
        if HOST not in supported_hosts(hook_dir / "hook.md"):
            continue
        script = hook_dir / f"{name}.sh"
        frag_path = hook_dir / "settings-fragment-bash.json"
        if not script.is_file():
            raise EmitError(f"{name}: declares {HOST} but {script} is missing")
        if not frag_path.is_file():
            raise EmitError(f"{name}: declares {HOST} but has no settings-fragment-bash.json")
        try:
            fragment = json.loads(frag_path.read_text(encoding="utf-8"))
        except ValueError as e:
            raise EmitError(f"{name}: settings-fragment-bash.json is not valid JSON ({e})")
        events: dict[str, list] = {}
        for event, entries in (fragment.get("hooks") or {}).items():
            if event not in EVENT_MAP:
                raise EmitError(
                    f"{name}: declares {HOST} but registers on {event}, which this generator "
                    f"has no agy event for (it handles {', '.join(sorted(EVENT_MAP))})")
            ag_event, grouped = EVENT_MAP[event]
            handlers_by_matcher: list[tuple[str | None, list[dict]]] = []
            for entry in entries:
                handlers = []
                for h in entry.get("hooks", []):
                    if "command" not in h:
                        continue
                    handler = {"type": "command", "command": handler_command(event, script)}
                    if "timeout" in h:
                        handler["timeout"] = h["timeout"]
                    handlers.append(handler)
                if handlers:
                    handlers_by_matcher.append((entry.get("matcher"), handlers))
            if handlers_by_matcher:
                if grouped:
                    events.setdefault(ag_event, []).extend(
                        {"matcher": _ag_matcher(m), "hooks": hs}
                        for m, hs in handlers_by_matcher
                    )
                else:
                    events.setdefault(ag_event, []).extend(
                        h for _, hs in handlers_by_matcher for h in hs
                    )
        if "PostToolUse" in events:
            # agy drops a PostToolUse hook's output; the adapter queues it and
            # this handler gives it to the next model call.
            events.setdefault("PreInvocation", []).append({
                "type": "command",
                "command": f"AGENTM_HOST={HOST} python3 ./{ADAPTER_REL} PostToolUseFeedback",
                "timeout": 5,
            })
        if not events:
            raise EmitError(f"{name}: declares {HOST} but its fragment registers no command")
        out[name] = {"enabled": True, **events}
    return out


def _split_frontmatter(text: str) -> tuple[str | None, str]:
    if not text.startswith("---\n"):
        return None, text
    end = text.find("\n---", 4)
    if end == -1:
        return None, text
    return text[4:end], text[end + 4:]


def _join_frontmatter(fm: str, rest: str) -> str:
    return "---\n" + fm + "\n---" + rest


def _drop_keys(fm: str, keys: set[str]) -> str:
    out: list[str] = []
    skipping = False
    for line in fm.split("\n"):
        m = re.match(r"([A-Za-z_][\w-]*):", line)
        if m:
            skipping = m.group(1) in keys
        elif skipping and (not line.strip() or line[0] in " \t-"):
            continue
        else:
            skipping = False
        if not skipping:
            out.append(line)
    return "\n".join(out)


def _split_long_skill(skill_dir: Path) -> None:
    manifest = skill_dir / "SKILL.md"
    if not manifest.is_file():
        return
    fm, rest = _split_frontmatter(manifest.read_text(encoding="utf-8"))
    if fm is None or len(rest.encode("utf-8")) <= _SKILL_BODY_LIMIT_BYTES:
        return
    ref = skill_dir / "references"
    ref.mkdir(exist_ok=True)
    (ref / "SKILL.full.md").write_text(rest.lstrip("\n"), encoding="utf-8")
    stub = (
        f"The full instructions for the `{skill_dir.name}` skill exceed Antigravity's inline "
        f"SKILL.md size limit, so they sit in `references/SKILL.full.md` next to this file.\n\n"
        f"Before doing anything else, read `references/SKILL.full.md` and follow it exactly.\n"
    )
    manifest.write_text(_join_frontmatter(fm, "\n\n" + stub), encoding="utf-8")


def emit_skills(prefix: Path, out_dir: Path) -> None:
    skills_dir = prefix / "skills"
    if not skills_dir.is_dir():
        return
    dest_root = out_dir / "skills"
    ignore = shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store", ".pytest_cache")
    for src in sorted(skills_dir.iterdir()):
        if not src.is_dir() or src.name not in _AGENTM_SKILLS:
            continue
        skill_md = src / "SKILL.md"
        if not skill_md.is_file():
            continue
        hosts = supported_hosts(skill_md)
        if hosts and HOST not in hosts:
            continue
        dest_root.mkdir(parents=True, exist_ok=True)
        dest = dest_root / src.name
        shutil.copytree(src, dest, dirs_exist_ok=True, ignore=ignore)
        _split_long_skill(dest)


def emit_agents(prefix: Path, out_dir: Path) -> None:
    agents_dir = prefix / "agents"
    if not agents_dir.is_dir():
        return
    dest_root = out_dir / "agents"
    for src in sorted(agents_dir.glob("*.md")):
        if not src.is_file() or src.name not in _AGENTM_AGENTS:
            continue
        hosts = supported_hosts(src)
        if hosts and HOST not in hosts:
            continue
        text = src.read_text(encoding="utf-8")
        fm, rest = _split_frontmatter(text)
        if fm is not None:
            text = _join_frontmatter(_drop_keys(fm, {"tools", "model"}), rest)
        dest_root.mkdir(parents=True, exist_ok=True)
        (dest_root / src.name).write_text(text, encoding="utf-8")


def emit(prefix: Path, out_dir: Path, version: str) -> int:
    hooks = build_hooks(prefix)
    if not hooks:
        return 3
    if not ADAPTER_SRC.is_file():
        raise EmitError(f"the vendored adapter is missing: {ADAPTER_SRC}")
    # Rebuilt from nothing, so a hook that stopped declaring antigravity does not linger.
    shutil.rmtree(out_dir, ignore_errors=True)
    (out_dir / "hooks").mkdir(parents=True)
    manifest = {
        "name": PLUGIN_NAME,
        "version": version,
        "description": ("agentm for Antigravity: recall hooks, worktree/verify guards, "
                        "memory/console/doctor skills, and adapt-evaluator sub-agent."),
        "author": {"name": "alexherrero", "url": "https://github.com/alexherrero/agentm"},
    }
    (out_dir / "plugin.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    (out_dir / "hooks.json").write_text(json.dumps(hooks, indent=2) + "\n", encoding="utf-8")
    shutil.copyfile(ADAPTER_SRC, out_dir / ADAPTER_REL)
    shutil.copyfile(SCRIPTED_SRC, out_dir / SCRIPTED_REL)
    emit_skills(prefix, out_dir)
    emit_agents(prefix, out_dir)
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--prefix", required=True, help="the agentm install prefix (holds hooks/<name>/)")
    ap.add_argument("--out", required=True, help="directory to write the plugin into (replaced)")
    ap.add_argument("--version", default="0.0.0", help="plugin version (the harness version)")
    args = ap.parse_args(argv)
    # Absolute: agy runs a handler from the plugin's directory, so a relative
    # script path would resolve against the wrong place and the hook would do nothing.
    prefix = Path(os.path.abspath(os.path.expanduser(args.prefix)))
    if not prefix.is_dir():
        print(f"emit_agy_hooks: prefix {prefix} is not a directory", file=sys.stderr)
        return 2
    try:
        rc = emit(prefix, Path(args.out), args.version)
    except EmitError as e:
        print(f"emit_agy_hooks: {e}", file=sys.stderr)
        return 1
    if rc == 3:
        print("emit_agy_hooks: no installed hook declares antigravity in supported_hosts", file=sys.stderr)
    return rc


if __name__ == "__main__":
    sys.exit(main())
