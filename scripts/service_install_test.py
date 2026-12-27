#!/usr/bin/env python3
"""service_install_test.py — the one-line release install leaves a working memory.

    python3 service_install_test.py --dist DIR --install-sh FILE [--memory-folder DIR]
    python3 service_install_test.py --dist DIR --install-sh FILE --stand-in

It serves DIR as a release and pipes `install.sh --release` into bash, with
PyYAML hidden from every Python the install starts. Then it checks that the
install left a memory folder set, the memory daemon running as a login service
and answering /health, and the memory tools registered with `claude` and `agy`
where those are on PATH (and ~/.gemini exists, for agy). A second install must
change nothing: the config, the service file, the daemon's process and the
registrations stay as they were. Last, `agentm-update --uninstall --purge` must
leave no service, no registration, no plugin in either host, nothing of
agentm's in ~/.gemini/GEMINI.md, ~/.local or ~/.claude, and the memory folder
where it was.

By default it uses this HOME and the machine's own launchd or systemd user
manager, as on a fresh CI runner, and refuses a machine that already runs
agentm. --stand-in is for a Mac that does: a scratch HOME, a daemon port of its
own, and a stand-in launchctl that runs the job's program itself, so the
machine's own daemon is never touched. One PASS or FAIL line per check; exit 1
if any failed.
"""
from __future__ import annotations

import argparse
import functools
import http.server
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

LABEL = "com.agentm.daemon"
UNIT = "agentmd.service"

# launchd's part, for a scratch HOME: bootstrap and kickstart run the job's
# ProgramArguments in the background, print answers while it is loaded, and
# bootout stops it. It never calls the real launchctl.
_STAND_IN = r'''#!/bin/bash
echo "$*" >> "$STAND_IN/calls.log"
D="$STAND_IN"
alive() { [[ -f "$D/$1.pid" ]] && kill -0 "$(cat "$D/$1.pid")" 2>/dev/null; }
start() {
  python3 -c 'import os, plistlib, sys; a = plistlib.load(open(sys.argv[1], "rb"))["ProgramArguments"]; os.execv(a[0], a)' \
    "$(cat "$D/$1.plist")" >> "$D/$1.log" 2>&1 &
  echo $! > "$D/$1.pid"
}
stop() { alive "$1" && kill "$(cat "$D/$1.pid")"; for _ in 1 2 3 4 5 6 7 8 9 10; do alive "$1" || break; sleep 0.5; done; rm -f "$D/$1.pid"; }
case "$1" in
  print) l="${2##*/}"; [[ -f "$D/$l.plist" ]] || exit 113; echo "	path = $(cat "$D/$l.plist")"; echo "	pid = $(cat "$D/$l.pid" 2>/dev/null)" ;;
  bootstrap) l="$(basename "$3" .plist)"; [[ -f "$D/$l.plist" ]] && exit 5; echo "$3" > "$D/$l.plist"; start "$l" ;;
  kickstart) if [[ "$2" == -k ]]; then l="${3##*/}"; stop "$l"; start "$l"; else l="${2##*/}"; alive "$l" || start "$l"; fi ;;
  bootout) l="${2##*/}"; [[ -f "$D/$l.plist" ]] || exit 113; stop "$l"; rm -f "$D/$l.plist" ;;
  *) exit 0 ;;
esac
'''


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a) -> None:
        pass


def answers(url: str) -> bool:
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(url, timeout=2) as r:
            return r.status == 200
    except (OSError, ValueError):
        return False


class Test:
    def __init__(self, args: argparse.Namespace, root: Path) -> None:
        self.args, self.root, self.failures = args, root, []
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("AGENTM", "MEMORY"))}
        # PyYAML hidden from every Python the install starts.
        hidden = root / "no-yaml" / "yaml"
        hidden.mkdir(parents=True)
        (hidden / "__init__.py").write_text("raise ImportError('PyYAML is not installed here')\n", encoding="utf-8")
        self.env.update(PYTHONPATH=str(hidden.parent), PYTHONNOUSERSITE="1", PYTHONDONTWRITEBYTECODE="1")
        self.port = 7821
        if args.stand_in:
            self.home = root / "home"
            self.home.mkdir()
            with socket.socket() as s:
                s.bind(("127.0.0.1", 0))
                self.port = s.getsockname()[1]
            (self.home / ".claude").mkdir()
            (self.home / ".claude" / ".agentm-config.json").write_text(
                json.dumps({"schema_version": 2, "daemon.port": self.port}), encoding="utf-8")
            stand_in = root / "stand-in"
            stand_in.mkdir()
            (stand_in / "launchctl").write_text(_STAND_IN, encoding="utf-8")
            (stand_in / "launchctl").chmod(0o755)
            # crontab is the login user's: uninstall only reads it, here a stand-in's.
            (stand_in / "crontab").write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
            (stand_in / "crontab").chmod(0o755)
            self.env.update(HOME=str(self.home), STAND_IN=str(stand_in), AGENTM_LAUNCHCTL=str(stand_in / "launchctl"),
                            AGENTM_SERVICE_MANAGER="launchd", AGENTM_CRONTAB=str(stand_in / "crontab"),
                            TMPDIR=str(root))
        else:
            self.home = Path.home()
        self.manager = "launchd" if sys.platform == "darwin" else "systemd"
        self.folder = Path(os.path.abspath(os.path.expanduser(args.memory_folder))) if args.memory_folder \
            else self.home / "agentm-memory"
        self.current = self.home / ".local" / "share" / "agentm" / "current"
        self.url = f"http://127.0.0.1:{self.port}"

    def sh(self, argv: list, stdin: str = "", timeout: float = 300) -> subprocess.CompletedProcess:
        return subprocess.run([str(a) for a in argv], input=stdin, capture_output=True, text=True,
                              env=self.env, timeout=timeout, cwd=self.root)

    def check(self, name: str, ok: bool, detail: str = "") -> None:
        print(f"{'PASS' if ok else 'FAIL'}  {name}" + ("" if ok else f"\n      {detail.strip()[-1500:]}"), flush=True)
        if not ok:
            self.failures.append(name)

    # ── what is there ────────────────────────────────────────────────────────

    def service_file(self) -> Path:
        if self.manager == "launchd":
            return self.home / "Library" / "LaunchAgents" / f"{LABEL}.plist"
        return Path(self.env.get("XDG_CONFIG_HOME") or self.home / ".config") / "systemd" / "user" / UNIT

    def launchctl(self, *argv: str) -> subprocess.CompletedProcess:
        return self.sh([self.env.get("AGENTM_LAUNCHCTL", "launchctl"), *argv])

    def systemctl(self, *argv: str) -> subprocess.CompletedProcess:
        return self.sh(["systemctl", "--user", *argv])

    def loaded(self) -> bool:
        if self.manager == "launchd":
            return self.launchctl("print", f"gui/{os.getuid()}/{LABEL}").returncode == 0
        return self.systemctl("is-enabled", "--quiet", UNIT).returncode == 0

    def pid(self) -> str:
        if self.manager == "launchd":
            m = re.search(r"^\s*pid = (\d+)", self.launchctl("print", f"gui/{os.getuid()}/{LABEL}").stdout, re.M)
            return m.group(1) if m else ""
        return self.systemctl("show", "-p", "MainPID", "--value", UNIT).stdout.strip()

    def hosts(self) -> dict:
        """What each host on PATH lists of the memory tools."""
        out = {}
        if shutil.which("claude", path=self.env["PATH"]):
            out["claude"] = self.sh(["claude", "mcp", "get", "agentmemory"]).stdout
        if (self.home / ".gemini").is_dir() and shutil.which("agy", path=self.env["PATH"]):
            out["agy"] = "\n".join(l for l in self.sh(["agy", "mcp", "list"]).stdout.splitlines() if "agentmemory" in l)
        return out

    def snapshot(self) -> dict:
        config = self.home / ".claude" / ".agentm-config.json"
        unit = self.service_file()
        return {"config": config.read_bytes() if config.exists() else b"",
                "service file": (unit.read_bytes(), unit.stat().st_mtime_ns) if unit.exists() else None,
                "daemon process": self.pid(), "releases": sorted(p.name for p in self.current.parent.glob("releases/*")),
                "registrations": self.hosts()}

    # ── the test ─────────────────────────────────────────────────────────────

    def install(self) -> subprocess.CompletedProcess:
        argv = ["bash", "-s", "--", "--release"]
        if self.args.memory_folder:
            argv += ["--memory-folder", str(self.folder)]
        return self.sh(argv, stdin=self.args.install_sh.read_text(encoding="utf-8"))

    def run(self) -> None:
        if not self.args.stand_in:
            if (self.home / ".local" / "share" / "agentm").exists() or answers(f"{self.url}/health"):
                self.check("a machine that runs no agentm (use --stand-in on one that does)", False,
                           f"{self.home}/.local/share/agentm exists, or {self.url}/health answers")
                return
        r = self.sh([sys.executable, "-c", "import yaml"])
        self.check("PyYAML is hidden from the install", r.returncode != 0, r.stdout)
        site = self.root / "site" / "latest"
        site.mkdir(parents=True)
        (site / "download").symlink_to(self.args.dist)
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(site.parent)))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.env["AGENTM_RELEASES_URL"] = f"http://127.0.0.1:{server.server_port}"
        try:
            self.first()
            if not self.failures:
                self.again()
            self.removal()
        finally:
            server.shutdown()

    def first(self) -> None:
        r = self.install()
        self.check("install.sh --release, piped, with no PyYAML", r.returncode == 0, r.stdout + r.stderr)
        config = json.loads((self.home / ".claude" / ".agentm-config.json").read_text(encoding="utf-8"))
        held = config.get("plugins.obsidian-vault.vault_path")
        self.check(f"the memory folder is {self.folder}", held == str(self.folder) and self.folder.is_dir(), str(held))
        self.check(f"the daemon is a {self.manager} login service", self.service_file().is_file() and self.loaded(),
                   str(self.service_file()))
        self.check(f"it answers on {self.url}/health", answers(f"{self.url}/health"), r.stdout + r.stderr)
        hosts = self.hosts()
        for host, listed in hosts.items():
            self.check(f"{host} lists the memory tools", f"{self.url}/mcp" in listed, listed)
        if not hosts:
            print("note  neither claude nor agy is on PATH: no registration to check", flush=True)

    def again(self) -> None:
        before = self.snapshot()
        r = self.install()
        self.check("a second install exits 0", r.returncode == 0, r.stdout + r.stderr)
        after = self.snapshot()
        for key in before:
            self.check(f"a second install leaves the {key} as it was", before[key] == after[key],
                       f"{before[key]!r}\n      -> {after[key]!r}")

    def plugins(self) -> dict:
        """What each host on PATH lists of agentm's plugin."""
        out = {}
        if shutil.which("claude", path=self.env["PATH"]):
            out["claude plugin"] = [p.get("id") for p in json.loads(self.sh(["claude", "plugin", "list", "--json"]).stdout or "[]")
                                    if "agentm@" in str(p.get("id"))]
            out["claude marketplace"] = [m.get("name") for m in json.loads(
                self.sh(["claude", "plugin", "marketplace", "list", "--json"]).stdout or "[]") if m.get("name") == "agentm"]
        if (self.home / ".gemini").is_dir() and shutil.which("agy", path=self.env["PATH"]):
            out["agy plugin"] = [p.get("name") for p in json.loads(self.sh(["agy", "plugin", "list", "--json"]).stdout or "[]")
                                 if p.get("name") == "agentm"]
        return out

    def removal(self) -> None:
        before = self.plugins()
        for what, listed in before.items():
            self.check(f"before uninstall, {what} lists agentm", bool(listed), str(listed))
        r = self.sh([self.home / ".local" / "bin" / "agentm-update", "--uninstall", "--purge"], timeout=300)
        self.check("agentm-update --uninstall --purge", r.returncode == 0, r.stdout + r.stderr)
        for what, listed in self.plugins().items():
            self.check(f"{what} no longer lists agentm", not listed, str(listed))
        gemini = self.home / ".gemini" / "GEMINI.md"
        self.check("~/.gemini/GEMINI.md keeps no agentm section",
                   not gemini.exists() or "AGENTMEMORY" not in gemini.read_text(encoding="utf-8"))
        for left in (self.current.parent, self.home / ".local" / "bin" / "agentmd",
                     self.home / ".local" / "bin" / "agentmdream", self.home / ".local" / "bin" / "agentmwatch", self.home / ".local" / "bin" / "agentm-update",
                     self.home / ".claude" / ".agentm-config.json", self.home / ".agentm"):
            self.check(f"{left} is gone", not os.path.lexists(left))
        self.check("no service file is left", not self.service_file().exists(), str(self.service_file()))
        self.check(f"{self.manager} no longer knows the daemon", not self.loaded())
        gone = False
        for _ in range(40):
            gone = not answers(f"{self.url}/health")
            if gone:
                break
            time.sleep(0.5)
        self.check("the daemon has stopped", gone)
        for host, listed in self.hosts().items():
            self.check(f"{host} no longer lists the memory tools", "agentmemory" not in listed and "/mcp" not in listed,
                       listed)
        self.check("the memory folder is still there", self.folder.is_dir())

    def cleanup(self) -> None:
        """A stand-in daemon still running, if a check stopped the test early."""
        if self.args.stand_in:
            pid = self.root / "stand-in" / f"{LABEL}.pid"
            if pid.exists():
                subprocess.run(["kill", pid.read_text().strip()], capture_output=True)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--dist", required=True, type=Path, help="the package, the daemon archive and SHA256SUMS.txt")
    ap.add_argument("--install-sh", required=True, type=Path)
    ap.add_argument("--memory-folder", help="pass --memory-folder to the install")
    ap.add_argument("--stand-in", action="store_true", help="a scratch HOME and a stand-in launchctl (macOS)")
    ap.add_argument("--keep", action="store_true", help="leave the scratch folder for a look")
    args = ap.parse_args()
    if args.stand_in and sys.platform != "darwin":
        ap.error("--stand-in stands in for launchd; on Linux run it against a systemd user manager")
    args.dist, args.install_sh = args.dist.resolve(), args.install_sh.resolve()
    root = Path(os.path.realpath(tempfile.mkdtemp(prefix="agentm-service-")))
    test = Test(args, root)
    try:
        test.run()
    finally:
        test.cleanup()
        if args.keep:
            print(f"kept {root}")
        else:
            shutil.rmtree(root, ignore_errors=True)
    print(f"\nservice install: {len(test.failures)} failed" + (": " + ", ".join(test.failures) if test.failures else ""))
    return 1 if test.failures else 0


if __name__ == "__main__":
    sys.exit(main())
