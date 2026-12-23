#!/usr/bin/env python3
"""agy_install_test.py — a release install gives Antigravity a plugin it loads.

Run with the built files, install.sh, and a real `agy` on PATH (or --agy):

    python3 agy_install_test.py --dist DIR --install-sh FILE [--break KIND]

It installs DIR as a release, through `install.sh --release`, into a fresh HOME
that has a `~/.gemini` folder, the sign that Antigravity is in use, so the
installer builds the `agentm` plugin and hands it to `agy plugin install`. Then it
asks `agy` itself about the result. `agy plugin list` must show the plugin
enabled with every hook, skill and agent the plugin folder holds, and
`agy plugin validate --strict` must pass it with no warning. These two commands
need no sign-in and no model call. The test also checks two things agy does not:
the program each hook command runs is in the release install, and
`~/.gemini/GEMINI.md` carries the managed section.

Last, `agentm-update --uninstall` must take the plugin out of `agy plugin list`
and the managed section out of GEMINI.md, keeping the rules that were there.

`--break KIND` damages the installed plugin before the checks, so a CI step can
prove the test notices: `hooks-json` leaves `hooks.json` unreadable, and
`hook-program` deletes a release file that a hook command runs. One PASS or FAIL
line per check; exit 1 if any failed. Imports clone_free_test.py from beside it.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from clone_free_test import Run  # noqa: E402

BREAKS = ("hooks-json", "hook-program")
# How a command names the installed release when it runs the release's own binary.
CURRENT = "${AGENTM_HOME:-$HOME/.local/share/agentm/current}"
MARKER = "<!-- AGENTMEMORY:BEGIN"


def commands(node) -> list[str]:
    """Every handler command in hooks.json, flat lists and matcher groups alike."""
    if isinstance(node, list):
        return [c for item in node for c in commands(item)]
    if isinstance(node, dict):
        own = [node["command"]] if isinstance(node.get("command"), str) else []
        return own + [c for k, v in node.items() if k != "command" for c in commands(v)]
    return []


def hook_programs(hooks: dict, home: Path) -> list[Path]:
    """Every file under HOME that a hook command runs: the release's binary, or a script of it."""
    pattern = re.compile(re.escape(str(home)) + r"/[^\s\"';|&]+")
    current = f"{home}/.local/share/agentm/current"
    return [Path(p) for c in commands(hooks) for p in dict.fromkeys(pattern.findall(c.replace(CURRENT, current)))]


def damage(plugin: Path, home: Path, kind: str) -> None:
    hooks_json = plugin / "hooks.json"
    if kind == "hooks-json":
        hooks_json.write_text("{ not json", encoding="utf-8")
    elif kind == "hook-program":
        hook_programs(json.loads(hooks_json.read_text(encoding="utf-8")), home)[0].unlink()
    else:
        raise ValueError(kind)


class AgyRun(Run):
    def __init__(self, dist: Path, install_sh: Path, root: Path, agy: Path) -> None:
        super().__init__(dist, install_sh, root)
        (root / "tools" / "agy").symlink_to(agy)
        self.env["AGY_CLI_DISABLE_AUTO_UPDATE"] = "1"
        # Run already hands the installers a stand-in launchctl (see clone_free_test).
        self.gemini = self.home / ".gemini"
        self.plugin = self.gemini / "config" / "plugins" / "agentm"
        self.gemini.mkdir()
        # Rules of the user's own, which the install adds to and uninstall keeps.
        self.own_rules = "# My rules\n\nAlways answer in English.\n"
        (self.gemini / "GEMINI.md").write_text(self.own_rules, encoding="utf-8")
        # agy is the agent here: the install's prerequisite check must find it.
        self.env.pop("AGENTM_NO_HOST", None)
        # A daemon port nobody holds: a daemon already running on this machine
        # must not be registered with the scratch HOME's agy.
        config = self.home / ".claude" / ".agentm-config.json"
        config.parent.mkdir(parents=True)
        config.write_text(json.dumps({"schema_version": 2, "daemon.port": self.port}), encoding="utf-8")

    def agy(self, *args: str) -> subprocess.CompletedProcess:
        return self.sh(["agy", *args], timeout=120)

    def checks(self) -> None:
        self.check("the installer handed agy a plugin", (self.plugin / "plugin.json").is_file(),
                   f"no plugin at {self.plugin}")
        if self.failures:
            return
        self.listed()
        self.validated()
        self.programs_exist()
        rules = self.gemini / "GEMINI.md"
        self.check("GEMINI.md carries the managed section",
                   rules.is_file() and MARKER in rules.read_text(encoding="utf-8"), f"{rules}")

    def uninstalled(self) -> None:
        r = self.sh([self.home / ".local" / "bin" / "agentm-update", "--uninstall"], timeout=300)
        self.check("agentm-update --uninstall", r.returncode == 0, r.stdout + r.stderr)
        listed = self.agy("plugin", "list", "--json")
        try:
            names = [p.get("name") for p in json.loads(listed.stdout)]
        except ValueError:
            names = ["(no JSON)"]
        self.check("  agy plugin list no longer shows agentm", "agentm" not in names, listed.stdout + listed.stderr)
        rules = self.gemini / "GEMINI.md"
        got = rules.read_text(encoding="utf-8") if rules.is_file() else "(gone)"
        self.check("  GEMINI.md is the user's own rules again", got == self.own_rules, got)

    def listed(self) -> None:
        r = self.agy("plugin", "list", "--json")
        try:
            entry = next(p for p in json.loads(r.stdout) if p.get("name") == "agentm")
        except (ValueError, StopIteration):
            self.check("agy plugin list shows agentm", False, r.stdout + r.stderr)
            return
        self.check("agy plugin list shows agentm, enabled, from HOME",
                   entry.get("enabled") is True and Path(entry.get("path", "")).resolve() == self.plugin.resolve(),
                   json.dumps(entry))
        try:
            want_hooks = sorted(json.loads((self.plugin / "hooks.json").read_text(encoding="utf-8")))
        except ValueError as e:
            want_hooks = [f"hooks.json unreadable: {e}"]
        want = {"hooks": want_hooks,
                "skills": sorted(p.parent.name for p in self.plugin.glob("skills/*/SKILL.md")),
                "agents": sorted(p.stem for p in self.plugin.glob("agents/*.md"))}
        for kind, names in want.items():
            # The plugin ships no agent since adapt-evaluator retired (GH #840);
            # an empty folder must then show as none loaded, not as a pass.
            self.check(f"agy loads every one of its {kind}",
                       (bool(names) or kind == "agents") and sorted(entry.get(kind) or []) == names,
                       f"folder: {names}\nagy:    {sorted(entry.get(kind) or [])}")

    def validated(self) -> None:
        r = self.agy("plugin", "validate", str(self.plugin), "--strict", "--json")
        try:
            findings = [f for f in json.loads(r.stdout).get("findings", []) if f.get("severity") != "note"]
        except ValueError:
            findings = [{"message": "validate printed no JSON"}]
        self.check("agy plugin validate --strict passes it", r.returncode == 0 and not findings,
                   f"exit {r.returncode}\n{json.dumps(findings, indent=1)}\n{r.stderr}")

    def programs_exist(self) -> None:
        try:
            hooks = json.loads((self.plugin / "hooks.json").read_text(encoding="utf-8"))
        except ValueError as e:
            self.check("every hook's program is there", False, f"hooks.json: {e}")
            return
        programs = hook_programs(hooks, self.home)
        missing = [str(p) for p in programs if not p.is_file()]
        outside = [str(p) for p in programs if self.current.resolve() not in p.resolve().parents]
        nameless = [name for name, spec in hooks.items()
                    if any(not hook_programs({"command": c}, self.home) for c in commands(spec))]
        self.check("every hook's program is there", bool(programs) and not missing and not nameless,
                   f"{len(programs)} named; missing: {missing}; hooks naming none: {nameless}")
        self.check("  and is in the release install", not outside, f"outside current: {outside}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--dist", required=True, type=Path, help="holds the package, the daemon archive and SHA256SUMS.txt")
    ap.add_argument("--install-sh", required=True, type=Path)
    ap.add_argument("--agy", type=Path, help="the agy binary (default: agy on PATH)")
    ap.add_argument("--break", dest="breaks", choices=BREAKS, help="damage the installed plugin first")
    ap.add_argument("--keep", action="store_true", help="leave the scratch folder for a look")
    args = ap.parse_args()
    agy = args.agy or (Path(shutil.which("agy")) if shutil.which("agy") else None)
    if agy is None or not agy.is_file():
        print("agy_install_test: no agy binary (install it, or pass --agy)", file=sys.stderr)
        return 2
    root = Path(os.path.realpath(tempfile.mkdtemp(prefix="agentm-agy-")))
    run = AgyRun(args.dist.resolve(), args.install_sh.resolve(), root, Path(os.path.realpath(agy)))
    try:
        print(run.agy("--version").stdout.strip() or "agy --version printed nothing", flush=True)
        run.install()
        if not run.failures:
            if args.breaks and run.plugin.is_dir():
                damage(run.plugin, run.home, args.breaks)
                print(f"broke the plugin: {args.breaks}", flush=True)
            run.checks()
            if not args.breaks:
                run.uninstalled()
    finally:
        if args.keep:
            print(f"kept {root}")
        else:
            shutil.rmtree(root, ignore_errors=True)
    print(f"\nagy install: {len(run.failures)} failed" + (": " + ", ".join(run.failures) if run.failures else ""))
    return 1 if run.failures else 0


if __name__ == "__main__":
    sys.exit(main())
