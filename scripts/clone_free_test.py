#!/usr/bin/env python3
"""clone_free_test.py — an installed agentm works where no clone exists.

Run from a copy outside any checkout, with the built files and install.sh:

    python3 clone_free_test.py --dist DIR --install-sh FILE

It serves DIR as a release, installs it into a fresh HOME through
`install.sh --release`, and then, against a scratch vault: runs every hook the
Claude plugin registers, imports the Python engine, runs one `agentm-runner.sh run`, and a capture, search and
recall round trip through the installed daemon on a port of its own. Last,
`agentm-update --uninstall --purge` must leave nothing of agentm's in HOME but
the memory folder, and the vault as it was. One PASS or FAIL line each; exit 1
if any failed. Stdlib and PyYAML only.

    python3 clone_free_test.py --dist DIR --install-sh FILE --no-yaml

does the same with PyYAML hidden from every Python it starts, as on a machine
that never installed it, and skips the runner, whose jobs need PyYAML.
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

CANARY = "quokkaflange"
PINNED = "ALWAYS-LOAD-CANARY"


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a) -> None:
        pass


class Run:
    def __init__(self, dist: Path, install_sh: Path, root: Path, no_yaml: bool = False) -> None:
        self.dist, self.install_sh, self.root, self.no_yaml = dist, install_sh, root, no_yaml
        self.home = root / "home"
        self.current = self.home / ".local" / "share" / "agentm" / "current"
        self.vault = root / "vault"
        self.memory = self.vault / "agent"
        self.project = root / "project"
        self.failures: list[str] = []
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        for d in (self.home, self.memory / "memory", self.project):
            d.mkdir(parents=True)
        # A thin environment: four tools, the system's own, PyYAML, and nothing of agentm's.
        tools = root / "tools"
        tools.mkdir()
        for t in ("bash", "curl", "git"):
            (tools / t).symlink_to(shutil.which(t))
        # The interpreter by its real path: a link would lose its own library.
        (tools / "python3").write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n')
        (tools / "python3").chmod(0o755)
        if no_yaml:
            (root / "lib" / "yaml").mkdir(parents=True)
            (root / "lib" / "yaml" / "__init__.py").write_text(
                "raise ImportError('PyYAML is not installed here')\n", encoding="utf-8")
        else:
            import yaml
            shutil.copytree(Path(yaml.__file__).parent, root / "lib" / "yaml")
        self.env = {"HOME": str(self.home), "LANG": "C", "TERM": "dumb", "TMPDIR": str(root / "tmp"),
                    "PATH": os.pathsep.join([str(tools), "/usr/bin", "/bin", "/usr/sbin"]),
                    "PYTHONPATH": str(root / "lib"), "PYTHONNOUSERSITE": "1",
                    "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
        (root / "tmp").mkdir()
        # launchd does not follow HOME: on a Mac that already runs agentm, the
        # installers' real `launchctl kickstart` would restart the machine's own
        # memory daemon. A stand-in that knows no job, and notes each call in
        # launchctl.log, keeps every scratch install away from it.
        stub = tools / "launchctl-none"
        stub.write_text(f'#!/bin/sh\necho "$*" >> "{root / "launchctl.log"}"\nexit 113\n')
        stub.chmod(0o755)
        self.env["AGENTM_LAUNCHCTL"] = str(stub)
        # Nor does systemd. These tests start their own daemon on their own port;
        # the login service an install sets up is service_install_test.py's.
        self.env["AGENTM_SERVICE_MANAGER"] = "none"
        # No agent on this PATH, on purpose: the hooks are run here by hand.
        self.env["AGENTM_NO_HOST"] = "1"
        # crontab is the login user's too: uninstall only reads it, and here
        # it reads a stand-in with none.
        cron = tools / "crontab-none"
        cron.write_text("#!/bin/sh\necho 'no crontab' >&2\nexit 1\n")
        cron.chmod(0o755)
        self.env["AGENTM_CRONTAB"] = str(cron)

    def sh(self, argv: list, stdin: str = "", timeout: float = 180, **env: str) -> subprocess.CompletedProcess:
        return subprocess.run([str(a) for a in argv], input=stdin, capture_output=True, text=True, cwd=self.project,
                              env={**self.env, **env}, timeout=timeout)

    def check(self, name: str, ok: bool, detail: str = "") -> None:
        print(f"{'PASS' if ok else 'FAIL'}  {name}" + ("" if ok else f"\n      {detail.strip()[-1500:]}"), flush=True)
        if not ok:
            self.failures.append(name)

    # ── the install ──────────────────────────────────────────────────────────

    def install(self) -> None:
        site = self.root / "site" / "latest"
        site.mkdir(parents=True)
        (site / "download").symlink_to(self.dist)
        server = http.server.ThreadingHTTPServer(
            ("127.0.0.1", 0), functools.partial(Quiet, directory=str(site.parent)))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        r = self.sh(["bash", "-s", "--", "--release"], stdin=self.install_sh.read_text(encoding="utf-8"),
                    AGENTM_RELEASES_URL=f"http://127.0.0.1:{server.server_port}", timeout=300)
        self.check("install.sh --release, piped", r.returncode == 0, r.stdout + r.stderr)
        self.check("current names a release", (self.current / "VERSION").is_file())
        server.shutdown()

    def preflight(self) -> None:
        r = self.sh(["python3", "-c", "import yaml"])
        if self.no_yaml:
            self.check("PyYAML is hidden from every Python here", r.returncode != 0, r.stdout)

    def configure(self) -> None:
        """A vault of its own, seeded with the contract, and a daemon port nobody holds."""
        path = self.home / ".claude" / ".agentm-config.json"
        cfg = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"schema_version": 2}
        cfg.update({"plugins.obsidian-vault.vault_path": str(self.vault), "plugins.obsidian-vault.memory_root": "agent",
                    "daemon.port": self.port})
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(cfg), encoding="utf-8")
        # A project that keeps its plan beside itself, for the hooks that read one.
        harness = self.project / ".harness"
        harness.mkdir()
        (harness / "project.json").write_text(json.dumps({"vault_project": "clonefree"}), encoding="utf-8")
        (harness / ".project-mode").write_text("local\n", encoding="utf-8")
        (harness / "PLAN.md").write_text("# Plan: fixture\n", encoding="utf-8")
        (harness / "progress.md").write_text("2026-01-01 started\n", encoding="utf-8")
        # The vault as it is kept: a git repository, which the worktree guard asks about.
        self.sh(["git", "init", "-q", self.vault])
        pinned = self.vault / "standards"
        pinned.mkdir(exist_ok=True)
        (pinned / "canary.md").write_text(
            f"---\ntitle: canary\nkind: reference\ntags: [always-load]\n---\n\n{PINNED}\n", encoding="utf-8")

    # ── the hooks ────────────────────────────────────────────────────────────

    def payload(self, event: str) -> str:
        transcript = self.root / "session.jsonl"
        transcript.write_text(
            json.dumps({"type": "user", "message": {"role": "user", "content": f"Always check the {CANARY} gap before a release."}})
            + "\n" + json.dumps({"type": "assistant", "message": {"role": "assistant", "content": "noted"}}) + "\n",
            encoding="utf-8")
        note = self.home / ".claude" / "projects" / "x" / "memory" / "n.md"
        note.parent.mkdir(parents=True, exist_ok=True)
        note.write_text("x\n", encoding="utf-8")
        verify = self.home / ".claude" / "projects" / ".harness" / "verify.sh"
        verify.parent.mkdir(exist_ok=True)
        verify.write_text("#!/bin/sh\necho verified\n", encoding="utf-8")
        # A project's check runs only once it is allowed on this machine.
        self.sh([self.current / "bin" / "agentmd", "save-check", "allow", verify.parent.parent])
        return json.dumps({
            "hook_event_name": event, "session_id": "00000000-0000-0000-0000-000000000001", "cwd": str(self.project),
            "transcript_path": str(transcript), "source": "startup", "trigger": "manual",
            "prompt": f"what is the {CANARY} protocol for widget alignment?",
            "tool_name": "Bash" if event == "PreToolUse" else "Write",
            "tool_input": {"file_path": str(note), "command": f"git -C {self.vault} worktree add x"}})

    def run_hook(self, event: str, command: str) -> subprocess.CompletedProcess:
        plugin = self.current / "claude" / "agentm"
        # The command as Claude Code runs it: through a shell, with the plugin's root.
        return self.sh(["bash", "-c", command], stdin=self.payload(event), CLAUDE_PLUGIN_ROOT=str(plugin))

    def hooks(self) -> None:
        events = json.loads((self.current / "claude" / "agentm" / "hooks" / "hooks.json").read_text())["hooks"]
        n = 0
        for event, groups in events.items():
            for command in (h["command"] for g in groups for h in g["hooks"]):
                n += 1
                r = self.run_hook(event, command)
                name = (re.search(r"hooks/([\w-]+)/", command) or re.search(r"agentmd\" hook ([\w-]+)", command)).group(1)
                # 2 refuses the call, which is the worktree guard's answer here.
                want = 2 if name == "vault-worktree-guard" else 0
                said = f"exit {r.returncode}\n{r.stdout}\n{r.stderr}"
                self.check(f"hook {event} {name}",
                           r.returncode == want and "Traceback" not in r.stderr and "No such file" not in r.stderr, said)
                # A hook skips quietly when it finds no engine, so each one that
                # uses it is also asked for something only the engine does.
                did = {
                    "compaction-marker": lambda: "compaction event" in (self.project / ".harness" / "progress.md").read_text(),
                    "compaction-reanchor": lambda: "resumed from a **compaction**" in r.stdout,
                    "harness-context": lambda: "plan block left to project-brief" in r.stderr,
                    "automemory-note": lambda: any(
                        "n.md" in p.read_text(encoding="utf-8", errors="replace")
                        for p in (self.home / ".local" / "state" / "agentm").rglob("*.jsonl")),
                    "prompt-submit": lambda: CANARY in r.stdout,
                    "session-start": lambda: PINNED in r.stdout,
                    "reflect-stop": lambda: any((self.memory / "memory" / "episodic").glob("**/*.md")),
                    "project-brief": lambda: "PLAN.md" in r.stdout,
                    "vault-worktree-guard": lambda: "vault" in r.stderr.lower(),
                    "verify-dispatch": lambda: "verified" in r.stdout,
                    "read-only-sessions": lambda: not r.stdout + r.stderr,  # no session is held here
                }[name]
                self.check(f"  it did its work", did(), said)
        self.check("every registered hook was run", n == 13, f"{n} hooks")

    # ── the runner ───────────────────────────────────────────────────────────

    def runner(self) -> None:
        jobs = self.home / ".agentm" / "runner" / "jobs"
        seen = self.root / "seen"
        manifest = "schedule: daily\nlookback: 3d\ntier: T3\ndry_run: false\ncommand: {}\n"
        (jobs / "where.yaml").write_text(manifest.format(f'echo "$AGENTM_ROOT" > {seen}'), encoding="utf-8")
        real = {}
        for name in ("vault-lint", "corpus-scorecard", "morning-note"):
            text = (self.current / "templates" / "jobs" / f"{name}.yaml").read_text(encoding="utf-8")
            command = next(line.split(":", 1)[1].strip() for line in text.splitlines() if line.startswith("command:"))
            real[name] = command
            (jobs / f"{name}.yaml").write_text(manifest.format(command), encoding="utf-8")
        r = self.sh(["bash", self.current / "scripts" / "agentm-runner.sh", "run"], timeout=600)
        self.check("agentm-runner.sh run", r.returncode == 0, r.stdout + r.stderr)
        state = self.home / ".agentm" / "runner" / "state"
        self.check("  a job runs from the installed release",
                   seen.exists() and seen.read_text().strip() == os.path.realpath(self.current), r.stdout)
        for name, command in real.items():
            marker = state / f"{name}.json"
            got = json.loads(marker.read_text()) if marker.exists() else {}
            ok = got.get("status") == "done" and not got.get("failed")
            detail = "" if ok else self.sh(["bash", "-c", f"cd {os.path.realpath(self.current)}/scripts && {command}"],
                                           AGENTM_ROOT=os.path.realpath(self.current),
                                           MEMORY_ROOT=str(self.memory)).stderr
            self.check(f"  job {name}", ok, f"{got}\n{detail}")
        def runs() -> dict:
            return {n: json.loads((state / f"{n}.json").read_text())["last_run"]
                    for n in ("where", *real) if (state / f"{n}.json").exists()}
        before, cycle = runs(), (state / "last-cycle.json").read_text()
        seen.unlink(missing_ok=True)
        again = self.sh(["bash", self.current / "scripts" / "agentm-runner.sh", "run"], timeout=600)
        self.check("  a second cycle runs none of them again",
                   again.returncode == 0 and len(before) == 4 and runs() == before and not seen.exists()
                   and (state / "last-cycle.json").read_text() != cycle, again.stdout + again.stderr)

    def engine(self) -> None:
        """No hook or install runs the Python in the package: the skills, the jobs
        and crickets do, so a module that is missing shows nowhere else here."""
        r = self.sh(["python3", "-c", "import harness_memory, project_brief, runner.cli"], PYTHONPATH=str(self.current / "scripts"))
        self.check("the engine crickets and the skills call imports", r.returncode == 0, r.stdout + r.stderr)

    # ── the daemon ───────────────────────────────────────────────────────────

    def daemon(self) -> None:
        agentmd = self.home / ".local" / "bin" / "agentmd"
        r = self.sh([agentmd, "version"])
        version = (self.current / "VERSION").read_text().splitlines()[0]
        self.check("the installed daemon is the release's", f"v{version}" in r.stdout, r.stdout + r.stderr)
        r = self.sh([agentmd, "rules", "-init", self.vault / "standards" / "storage-rules.md"])
        self.check("the vault gets its contract", r.returncode == 0, r.stdout + r.stderr)
        log = open(self.root / "daemon.log", "w")
        proc = subprocess.Popen([str(agentmd), "serve", "-no-embedder", "-reconcile", "1s"], cwd=self.project,
                                env=self.env, stdout=log, stderr=subprocess.STDOUT)
        try:
            up = False
            for _ in range(120):
                try:
                    with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/health", timeout=2) as h:
                        up = h.status == 200
                except OSError:
                    up = False
                if up or proc.poll() is not None:
                    break
                time.sleep(0.5)
            self.check("the daemon answers on its own port", up, (self.root / "daemon.log").read_text())
            self.round_trip(agentmd)
            self.hooks()
        finally:
            proc.terminate()
            proc.wait(timeout=20)

    # ── uninstall ────────────────────────────────────────────────────────────

    def uninstall(self) -> None:
        """Nothing of agentm's is left in HOME but the memory folder, and the
        vault is as it was."""
        vault_before = sorted(str(p.relative_to(self.vault)) for p in self.vault.rglob("*") if ".git" not in p.parts)
        r = self.sh([self.home / ".local" / "bin" / "agentm-update", "--uninstall", "--purge"], timeout=300)
        self.check("agentm-update --uninstall --purge", r.returncode == 0, r.stdout + r.stderr)
        memory = self.home / "agentm-memory"
        # What this test itself put in HOME, standing in for Claude Code's own files.
        fixtures = {self.home / ".claude" / "projects" / "x" / "memory" / "n.md",
                    self.home / ".claude" / "projects" / ".harness" / "verify.sh"}
        # Not agentm's: Apple's python3 keeps its bytecode here, under any HOME.
        apple = self.home / "Library" / "Caches" / "com.apple.python"
        # The device-local backend's notes are memory too, and are kept.
        notes = self.home / ".agentm" / "memory"
        left = sorted(str(p) for p in self.home.rglob("*")
                      if (p.is_symlink() or not p.is_dir()) and p not in fixtures
                      and not any(k in p.parents for k in (memory, notes, apple)))
        self.check("HOME holds nothing of agentm's but the memory folder", not left, "\n".join(left[:60]))
        self.check("  the memory folder is still there", memory.is_dir())
        vault_after = sorted(str(p.relative_to(self.vault)) for p in self.vault.rglob("*") if ".git" not in p.parts)
        self.check("  the vault is as it was", vault_after == vault_before,
                   f"{set(vault_before) ^ set(vault_after)}")

    def round_trip(self, agentmd: Path) -> None:
        body = (f"The {CANARY} protocol governs widget alignment in the north hall: align the left flange "
                "first, then the right, and check the gap with the brass gauge.")
        r = self.sh([agentmd, "capture", "-title", f"The {CANARY} protocol", "-type", "reference",
                     "-why", "the clone-free round trip", body])
        self.check("capture", r.returncode == 0, r.stdout + r.stderr)
        found = ""
        for _ in range(30):
            r = self.sh([agentmd, "search", "-json", f"{CANARY} widget alignment"])
            found = r.stdout
            if CANARY in found:
                break
            time.sleep(1)
        self.check("search finds it", CANARY in found, found + r.stderr)
        events = json.loads((self.current / "claude" / "agentm" / "hooks" / "hooks.json").read_text())["hooks"]
        command = events["UserPromptSubmit"][0]["hooks"][0]["command"]
        r = self.run_hook("UserPromptSubmit", command)
        self.check("recall hands it to a prompt", CANARY in r.stdout, r.stdout + r.stderr)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--dist", required=True, type=Path, help="holds the package, the daemon archive and SHA256SUMS.txt")
    ap.add_argument("--install-sh", required=True, type=Path)
    ap.add_argument("--no-yaml", action="store_true", help="hide PyYAML, and skip the runner, whose jobs need it")
    ap.add_argument("--keep", action="store_true", help="leave the scratch folder for a look")
    args = ap.parse_args()
    here = Path(__file__).resolve().parent
    if any((p / ".git").exists() for p in (here, *here.parents)):
        print("clone_free_test: copy this file out of the checkout first", file=sys.stderr)
        return 2
    root = Path(os.path.realpath(tempfile.mkdtemp(prefix="agentm-clone-free-")))
    run = Run(args.dist.resolve(), args.install_sh.resolve(), root, no_yaml=args.no_yaml)
    try:
        run.preflight()
        run.install()
        if not run.failures:
            run.configure()
            run.daemon()
            run.engine()
            if not args.no_yaml:
                run.runner()
            run.uninstall()
    finally:
        if args.keep:
            print(f"kept {root}")
        else:
            shutil.rmtree(root, ignore_errors=True)
    print(f"\nclone-free: {len(run.failures)} failed" + (": " + ", ".join(run.failures) if run.failures else ""))
    return 1 if run.failures else 0


if __name__ == "__main__":
    sys.exit(main())
