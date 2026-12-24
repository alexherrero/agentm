#!/usr/bin/env python3
"""The weekly drills: does a planted fault show on the proof page?

A page that is green because nothing looks is worse than no page. So once a week
six faults are planted, one at a time, in a scratch copy, and the page's own row
is read there:

  * **a dead daemon**: a real daemon, killed.
  * **a lapsed login**: the real `claude`, with no login, asked to grade a card.
  * **a missed night**: the runner's own check, the morning after no job ran.
  * **a lost card**: a card deleted between dreaming's two askings.
  * **a stale index**: a real daemon whose pass over the notes never ends.
  * **a refused hook**: a real session with a hook that can't run.

Each drill reads the row twice. Healthy first: the row must say PROVEN, or the
drill would "catch" a fault that was there all along. Then with the fault in: the
row must say FAILED or STALE, and for that fault, not another. Anything else, a
crash too, is a drill that FAILED, and the page says so.

# What a drill can't touch

Everything runs in a folder made for it, with a home, notes, index, state and
transcripts of its own, and an environment built from nothing: no `AGENTM_`,
`MEMORY_` or `CLAUDE` setting is passed on. The daemon listens on a port of its
own and is asked which notes it serves before anything is written. The scratch
`claude` has no login and is pointed at a closed port, so it can neither reach a
model nor spend. Nothing here has a mail address, and the metrics door is not
configured there.

    proof_drills.py run                    # all six; keeps the result
    proof_drills.py run --only stale_index  # one, by hand; keeps nothing

A fault that goes unseen is a finding, and the page carries it. The job exits 0
either way, so the runner never parks the drills for doing their work.
"""
from __future__ import annotations

import argparse
import contextlib
import dataclasses
import datetime
import hashlib
import http.server
import json
import os
import pathlib
import shutil
import signal
import site
import socket
import subprocess
import sys
import tempfile
import threading
import time
from typing import Callable, Iterator, NamedTuple, Optional

_HERE = pathlib.Path(__file__).resolve().parent
_SCRIPTS = _HERE.parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

import canary  # noqa: E402  (also puts the memory skill's scripts on the path)
import card_grades  # noqa: E402
import dreaming_check  # noqa: E402
import night_records as nr  # noqa: E402
import proof_page as pp  # noqa: E402
import spend_ledger  # noqa: E402
from runner import gaps, manifest  # noqa: E402
from runner import state as runner_state  # noqa: E402

RECORD = pp.DRILLS
STEP_TIMEOUT_S = 180
EMBED_MODEL, EMBED_DIM = "embeddinggemma-300M-Q8_0", 768
CLOSED_PORT = "http://127.0.0.1:9"
FACT = "Always drain the relay queue before a restart, because a restart with a full queue drops every waiting job."
# Runs one of this folder's scripts with the clock moved, so a drill at noon can
# stand in the middle of a night. The wait between a check's tries is cut too.
_SHIFTED = """import sys, time
real, by = time.time, float(sys.argv[1])
time.time = lambda: real() + by
sys.path[:0] = [sys.argv[2]]
import importlib
m = importlib.import_module(sys.argv[3])
if hasattr(m, "RETRY_SECONDS"):
    m.RETRY_SECONDS = 0.5
sys.exit(m.main(sys.argv[4:]))
"""


class CannotDrill(Exception):
    """The scratch copy could not be set up, so the fault was never planted."""


class _FakeEmbedder(http.server.BaseHTTPRequestHandler):
    """Stands in for the embedding model: a vector from the words, so notes that
    share words come out close. No drill is about the model, and loading a second
    copy of it every week would cost more than the rest of the drills."""

    def _send(self, data) -> None:
        body = json.dumps(data).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        self._send({"status": "ok"})

    def do_POST(self) -> None:
        texts = json.loads(self.rfile.read(int(self.headers["Content-Length"])))["content"]
        out = []
        for i, text in enumerate(texts):
            v = [0.0] * EMBED_DIM
            v[0] = 0.01  # a text with no words still has a direction
            for w in text.lower().split():
                v[int(hashlib.sha256(w.encode()).hexdigest(), 16) % EMBED_DIM] += 1.0
            out.append({"index": i, "embedding": [v]})
        self._send(out)

    def log_message(self, *args) -> None:
        pass


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _stop_group(p: subprocess.Popen) -> None:
    """Kill a program started in a session of its own, and all it started."""
    try:
        os.killpg(p.pid, signal.SIGKILL)
    except (AttributeError, OSError):  # Windows has no groups; or it is gone
        with contextlib.suppress(OSError):
            p.kill()
    with contextlib.suppress(Exception):
        p.communicate(timeout=30)


def _stopped(signum, _frame) -> None:
    raise SystemExit(128 + signum)


class Scratch:
    """A machine in a folder: its home, notes, state, daemon and sessions."""

    def __init__(self, root: pathlib.Path):
        self.root = pathlib.Path(root).resolve()
        self.home, self.vault = self.root / "home", self.root / "vault"
        self.memory = self.vault / "agent"
        self.state = self.root / "runner" / "state"
        self.claude_dir = self.home / ".claude"
        self.port = _free_port()
        self.procs: list = []
        self.embedder: Optional[http.server.ThreadingHTTPServer] = None
        for d in (self.claude_dir / "projects", self.vault / ".obsidian", self.vault / "projects", self.state,
                  self.memory / "memory" / "semantic", self.root / "work", self.root / "tmp"):
            d.mkdir(parents=True)
        self.configure()

    def configure(self, **more) -> None:
        (self.claude_dir / ".agentm-config.json").write_text(json.dumps({
            "plugins.obsidian-vault.vault_path": str(self.vault), "plugins.obsidian-vault.memory_root": "agent",
            "daemon.port": self.port, "daemon.reconcile_every": "1s", "daemon.embed_enabled": False,
            "daemon.rerank_enabled": False, **more}), encoding="utf-8")

    def env(self) -> dict:
        keep = ("PATH", "LANG", "LC_ALL", "TZ", "SYSTEMROOT", "PATHEXT", "COMSPEC")
        env = {k: os.environ[k] for k in keep if k in os.environ}
        # A program cut off leaves its own scratch files; they go with this folder.
        env.update(dict.fromkeys(("TMPDIR", "TEMP", "TMP"), str(self.root / "tmp")))
        env.update(
            HOME=str(self.home), USERPROFILE=str(self.home), CLAUDE_CONFIG_DIR=str(self.claude_dir),
            AGENTM_INSTALL_PREFIX=str(self.claude_dir), AGENTM_STATE_DIR=str(self.root / "engine-state"),
            AGENTM_RUNNER_HOME=str(self.root / "runner"), AGENTM_CLAUDE_PROJECTS=str(self.claude_dir / "projects"),
            AGENTM_RECALL_HISTORY=str(self.root / "recall-history.jsonl"), XDG_CACHE_HOME=str(self.root / "cache"),
            MEMORY_ROOT=str(self.memory), ANTHROPIC_BASE_URL=CLOSED_PORT, DISABLE_AUTOUPDATER="1",
            CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1", PYTHONDONTWRITEBYTECODE="1",
            # PyYAML may sit in the person's own site-packages, found by HOME.
            PYTHONUSERBASE=site.getuserbase() or "")
        if os.environ.get("AGENTMD"):
            env["AGENTMD"] = os.environ["AGENTMD"]
        return env

    def run(self, argv: list) -> subprocess.CompletedProcess:
        """Run one program to its end. One that overruns is stopped with whatever
        it started: a script here may be waiting on a `claude` of its own."""
        name = pathlib.Path(str(argv[0])).name
        try:
            p = subprocess.Popen([str(a) for a in argv], env=self.env(), cwd=str(self.root / "work"),
                                 stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                 encoding="utf-8", errors="replace", start_new_session=True)
        except OSError as e:
            raise CannotDrill(f"{name} could not be run ({type(e).__name__})") from None
        try:
            out, err = p.communicate(timeout=STEP_TIMEOUT_S)
        except BaseException as e:
            _stop_group(p)
            if isinstance(e, subprocess.TimeoutExpired):
                raise CannotDrill(f"{name} did not finish in {STEP_TIMEOUT_S}s") from None
            raise
        return subprocess.CompletedProcess(argv, p.returncode, out, err)

    def at(self, when: float, script: str, *args: str) -> subprocess.CompletedProcess:
        """Run a script of this folder as if it were `when`."""
        return self.run([sys.executable, "-c", _SHIFTED, repr(when - time.time()), _HERE, script, *args])

    def row(self, key: str, now: Optional[float] = None) -> dict:
        """The page's own row, as this scratch machine would show it."""
        p = self.run([sys.executable, _HERE / "proof_page.py", "show", "--json", "--row", key,
                      "--now", repr(time.time() if now is None else now)])
        try:
            r = json.loads(p.stdout)
            r["state"], r["why"]
        except (ValueError, KeyError, TypeError):
            raise CannotDrill(f"the page gave no row: {(p.stderr or '').strip()[-300:]}") from None
        return r

    def note(self, name: str, title: str, body: str, **more) -> pathlib.Path:
        front = {"title": title, "type": "reference", "status": "current", "lifecycle": "active", "slug": name,
                 "created": "2026-01-05", "updated": "2026-01-05", **more}
        p = self.memory / "memory" / "semantic" / f"{name}.md"
        p.write_text("---\n" + "".join(f"{k}: {v}\n" for k, v in front.items()) + f"---\n\n{body}\n", encoding="utf-8")
        return p

    # the daemon

    @property
    def agentmd(self) -> str:
        found = shutil.which(os.environ.get("AGENTMD", "").strip() or "agentmd")
        if not found:
            raise CannotDrill("agentmd is not installed")
        return found

    def status(self) -> dict:
        p = self.run([self.agentmd, "status", "--json"])
        try:
            got = json.loads(p.stdout) if p.returncode == 0 else {}
        except ValueError:
            got = {}
        return got if isinstance(got, dict) else {}

    def wait(self, done: Callable[[dict], bool], what: str, seconds: float = 30.0) -> None:
        end = time.monotonic() + seconds
        while not done(self.status()):
            if time.monotonic() > end:
                raise CannotDrill(f"{what} did not happen in {seconds:.0f}s")
            time.sleep(0.3)

    def serve(self) -> subprocess.Popen:
        with (self.root / "daemon.log").open("wb") as log:
            p = subprocess.Popen([self.agentmd, "serve"], env=self.env(), cwd=str(self.root / "work"),
                                 stdin=subprocess.DEVNULL, stdout=log, stderr=log)
        self.procs.append(p)
        self.wait(lambda s: bool(s.get("health")), "the scratch daemon's start")
        served = self.status().get("vault")
        if not served or pathlib.Path(served).resolve() != self.vault:
            raise CannotDrill("the daemon that answered serves other notes than the scratch copy's")
        return p

    def embed_with_a_stand_in(self) -> None:
        self.embedder = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _FakeEmbedder)
        threading.Thread(target=self.embedder.serve_forever, daemon=True).start()
        self.configure(**{"daemon.embed_enabled": True, "daemon.embed_model": EMBED_MODEL,
                          "daemon.embedder_url": f"http://127.0.0.1:{self.embedder.server_port}"})

    def close(self) -> None:
        for p in self.procs:
            with contextlib.suppress(OSError):
                p.kill()
            p.wait(timeout=30)
        if self.embedder:
            self.embedder.shutdown()
            self.embedder.server_close()

    # evidence for a healthy copy

    def passed_canary(self, now: float) -> None:
        nr.write(nr.path(canary.CHECK, nr.due_night(now), self.state), {
            "night": nr.due_night(now), "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now)),
            "ok": True, "stages": [{"stage": s, "ok": True, "detail": ""}
                                   for s in pp.CAPTURE_STAGES[:3] + pp.SEARCH_STAGES + pp.CAPTURE_STAGES[3:]]})

    def passed_gate(self, now: float) -> None:
        nr.write(self.memory / "diagnostics" / "health" / "latest_retrieval_gate.json", {
            "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now)), "verdict": "PASS", "measured": True})


def _last_morning(hour: int, minute: int = 0) -> float:
    """That time on the newest morning whose night is over."""
    night = nr.due_night(time.time())
    return nr.morning(night, hour) + minute * 60


# ── the drills ───────────────────────────────────────────────────────────────
#
# Each yields the page's row twice: from a healthy copy, then with its fault in.

def dead_daemon(s: Scratch) -> Iterator[dict]:
    s.note("greenhouse-pump", "The greenhouse pump trips above nine litres", "It trips above nine litres.")
    s.passed_canary(time.time())
    daemon = s.serve()
    probe = s.run([s.agentmd, "probe"])
    if probe.returncode != 0:
        raise CannotDrill(f"the scratch daemon's own test failed: {probe.stderr.strip()[-200:]}")
    yield s.row("capture")
    daemon.kill()
    daemon.wait(timeout=30)
    yield s.row("capture")


def lapsed_login(s: Scratch) -> Iterator[dict]:
    if not shutil.which("claude"):
        raise CannotDrill("claude is not installed")
    asked = _last_morning(3)
    # New cards: grading one asks the model and nothing else. Two, as a night
    # has several: the first keeps the login's own error, and the rest are not
    # asked.
    yesterday = datetime.date.fromtimestamp(asked - pp.DAY).isoformat()
    s.note("relay-restart", "Drain the relay queue before a restart", FACT, created=yesterday, updated=yesterday)
    s.note("greenhouse-pump", "The greenhouse pump trips above nine litres", "It trips above nine litres.",
           created=yesterday, updated=yesterday)
    p = nr.path(card_grades.CHECK, nr.due_night(time.time()), s.state)
    nr.write(p, {"night": p.stem, "at": asked, "stopped": "", "cost_usd": 0.0, "calls": 2,
                 "new": [{"card": "a.md", "graded": True, "good": True, "faults": {}}],
                 "older": [{"card": "b.md", "graded": True, "stale": False, "compared_with": ["c.md"]}]})
    yield s.row("card_quality")
    p.unlink()
    s.at(asked, "card_grades", "run")
    yield s.row("card_quality")


def missed_night(s: Scratch) -> Iterator[dict]:
    job = next(j for j in manifest.load_manifests(_SCRIPTS.parent / "templates" / "jobs") if j.name == "canary")
    job = dataclasses.replace(job, enabled=True, dry_run=False)
    ran = _last_morning(3) - pp.DAY
    runner_state.mark_done(job.name, now=ran, state_root=s.state)
    gaps.check([job], now=ran + 60, state_root=s.state)
    gaps.check([job], now=ran + 12 * pp.HOUR, state_root=s.state)
    nr.write(s.state / "last-cycle.json", {"at": ran + 12 * pp.HOUR, "loaded": 1, "refused": []})
    yield s.row("jobs", ran + 12 * pp.HOUR)
    # The machine sleeps through the whole window and wakes at eight.
    woke = _last_morning(8)
    gaps.check([job], now=woke, state_root=s.state)
    yield s.row("jobs", woke)


def lost_card(s: Scratch) -> Iterator[dict]:
    card = s.note("relay-restart", "Drain the relay queue before a restart", FACT)
    s.note("greenhouse-pump", "The greenhouse pump trips above nine litres", "It trips above nine litres.")
    nr.write(s.memory / "diagnostics" / "health" / dreaming_check.QUESTIONS_NAME, {"questions": [
        {"id": "relay-queue", "question": "What do I do with the relay queue before a restart?",
         "answer": [["drain"], ["queue"]]}]})
    s.embed_with_a_stand_in()
    s.serve()
    opens, read_at = _last_morning(2), _last_morning(8)
    s.at(opens + 60, "dreaming_check", "before")
    s.note("relay-colour", "The relay's lamp is green when it is idle", "Green means idle.")
    runner_state.mark_done("dreaming-lessons", now=opens + 1800, state_root=s.state)
    s.at(opens + 3 * pp.HOUR, "dreaming_check", "after")
    yield s.row("dreaming", read_at)
    card.unlink()
    s.wait(lambda st: ((st.get("health") or {}).get("index") or {}).get("documents") == 2, "forgetting the card")
    s.at(opens + 3 * pp.HOUR + 60, "dreaming_check", "after")
    yield s.row("dreaming", read_at)


def stale_index(s: Scratch) -> Iterator[dict]:
    s.note("greenhouse-pump", "The greenhouse pump trips above nine litres", "It trips above nine litres.")
    s.passed_canary(time.time())
    s.passed_gate(time.time())
    s.serve()

    def fresh(st: dict) -> Optional[bool]:
        return ((st.get("health") or {}).get("index") or {}).get("fresh")
    s.wait(lambda st: fresh(st) is True, "the first pass over the notes")
    yield s.row("search")
    # A note that opens and never ends holds the next pass for ever, while the
    # daemon goes on answering from what it read before.
    os.mkfifo(s.memory / "memory" / "semantic" / "never-ends.md")
    s.wait(lambda st: fresh(st) is False, "the index going stale")
    yield s.row("search")


def refused_hook(s: Scratch) -> Iterator[dict]:
    if not shutil.which("claude"):
        raise CannotDrill("claude is not installed")
    hook = s.home / "hooks" / "kill-switch" / "kill-switch.sh"
    hook.parent.mkdir(parents=True)
    hook.write_text("echo ok\n", encoding="utf-8")
    (s.claude_dir / "settings.json").write_text(json.dumps({"hooks": {"SessionStart": [{"hooks": [
        {"type": "command", "command": f"bash {hook}"}]}]}}), encoding="utf-8")

    def session_then_row() -> dict:
        s.run(["claude", "-p", "hello", "--output-format", "json"])
        # The row reads the last full day, so it is asked as of tomorrow.
        tomorrow = time.time() + pp.DAY
        nr.write(s.state / "machinery-doctor" / "latest.json",
                 {"at": tomorrow - pp.HOUR, "summary": {"OK": 1, "WARN": 0, "FAIL": 0, "UNVERIFIED": 0}, "failing": []})
        return s.row("crickets", tomorrow)
    yield session_then_row()
    hook.unlink()
    yield session_then_row()


class Drill(NamedTuple):
    key: str       # as sent: `drill_<key>_state`
    title: str
    row: str       # the page's row that must turn
    says: str      # what the row's reason must hold, so it turned for this fault
    plant: Callable[[Scratch], Iterator[dict]]


DRILLS = (
    Drill("dead_daemon", "A dead daemon", "capture", "daemon does not answer", dead_daemon),
    Drill("lapsed_login", "A lapsed login", "card_quality", "login has lapsed", lapsed_login),
    Drill("missed_night", "A missed night", "jobs", "missed: canary", missed_night),
    Drill("lost_card", "A lost card", "dreaming", "lost 1 of 1", lost_card),
    Drill("stale_index", "A stale index", "search", "index is stale", stale_index),
    Drill("refused_hook", "A hook that can't run", "crickets", "kill-switch at sessionstart", refused_hook),
)


def drill(d: Drill) -> dict:
    """Run one drill. Anything but a healthy PROVEN followed by the right fault
    showing is a drill that failed."""
    began = time.time()
    out = {"key": d.key, "caught": False, "why": "", "healthy": None, "planted": None}
    root = pathlib.Path(tempfile.mkdtemp(prefix="agentm-drill-"))
    s = None
    try:
        s = Scratch(root)
        rows = d.plant(s)
        healthy = next(rows)
        out["healthy"] = healthy["state"]
        if healthy["state"] != pp.PROVEN:
            out["why"] = f"nothing was planted: the healthy copy already read {healthy['state']} ({healthy['why']})"
            return out
        planted = next(rows)
        out["planted"] = planted["state"]
        if planted["state"] not in (pp.FAILED, pp.STALE):
            out["why"] = f"the fault went unseen: the row still read {planted['state']} ({planted['why']})"
        elif d.says not in planted["why"].lower():
            out["why"] = f"the row read {planted['state']}, but not for this fault ({planted['why']})"
        else:
            out.update(caught=True, why=f"the row turned {planted['state']}: {planted['why']}")
    except CannotDrill as e:
        out["why"] = f"the drill could not be run: {e}"
    except Exception as e:  # noqa: BLE001 — a drill that breaks has shown nothing
        out["why"] = f"the drill broke ({type(e).__name__}: {e})"[:500]
    finally:
        if s is not None:
            with contextlib.suppress(Exception):
                s.close()
        shutil.rmtree(root, ignore_errors=True)
        out["why"] = out["why"].replace(str(root.resolve()), "<scratch>").replace(str(root), "<scratch>")[:600]
        out["seconds"] = round(time.time() - began, 1)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("command", choices=("run",))
    ap.add_argument("--only", choices=[d.key for d in DRILLS], action="append",
                    help="this drill alone; its result is printed and not kept")
    args = ap.parse_args(argv)
    nr.safe_output()
    got = []
    for d in DRILLS:
        if args.only and d.key not in args.only:
            continue
        r = drill(d)
        got.append(r)
        print(f"{'caught' if r['caught'] else 'FAILED'}  {d.title} ({r['seconds']}s): {r['why']}", flush=True)
    if not args.only:
        nr.write(spend_ledger.default_state_dir() / RECORD / "latest.json", {"at": time.time(), "drills": got})
    return 0


if __name__ == "__main__":
    # Told to stop, clean up on the way out: no daemon or folder is left behind.
    for name in ("SIGTERM", "SIGHUP"):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), _stopped)
    sys.exit(main())
