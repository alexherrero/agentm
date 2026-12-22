#!/usr/bin/env python3
"""machinery_doctor.py — is agentm's own operational machinery actually
installed and firing on THIS machine, not just present in the repo?

(Consolidation follow-ups batch, machinery-integrity lane, piece 2.)

The motivating question was the operator's own: "how do we know all these
structures are working consistently when we run doctor or check the
dashboard?" Two confirmed failure cases proved the gap was real — the
session-cost-capture hook sat merged-but-never-installed in agentm for
weeks (fixed by the CONS-9 chunk that added `.claude/hooks/
session-cost-capture.sh` + its `Stop` wiring in `.claude/settings.json`),
and crickets' cross-review Gemini fallback degraded silently until a
parallel lane made it self-report (`CROSS-REVIEW-DEGRADED`, crickets PR
#189). Both are "the source exists, but is it actually wired on THIS
machine" gaps — exactly what `/doctor`'s existing structural checks don't
ask, because they check the harness's OWN install surface (sub-agents,
skills, user-scope hooks merged by `install.sh`), not this repo's own
dev-loop machinery (its Stop hook, its scheduled runner jobs, its
cross-repo bridges).

This module composes over checks that mostly already exist rather than
building a new subsystem: `scripts/runner/manifest.py` + `scripts/runner/
state.py` for job registration + last-fired; a self-contained read of the
device-local telemetry event log (mirrors crickets' `event_log.py` schema,
no cross-repo import needed for a two-field read); `git rev-parse
--git-path hooks` for worktree-safe `.git/hooks/` resolution; `health/
session_notify.py` + `health/session_email.py`'s own config readers for
whether the autonomy delivery channels are actually configured; and a
plain file-presence read of crickets' cross-review + development-lifecycle
scripts when a sibling checkout is reachable.

A registered job is not the same as a working one. A third confirmed case
(2026-08-02) made that concrete: re-running `install.sh` wiped every
`plugins.autonomy.*` key out of `~/.claude/.agentm-config.json`, and both
observability delivery jobs went on reporting `registered (live)` here while
delivering nothing, because registration was all this module asked about.
`check_job_config()` closes that: it asks each autonomy channel's own reader
whether the settings it needs are still there.

Four status values, matching the "honest-dark" convention the console
lane's health-scorecard already uses, adapted to a per-machine liveness
axis rather than a design-vs-built one:

  OK           verified installed + wired on this machine right now.
  WARN         source/template exists but isn't installed on this
               machine, or is installed but has never fired — visible,
               non-fatal (a fresh clone or an opt-in-only job legitimately
               starts here).
  FAIL         installed/registered but broken (references a missing
               file, fails to parse) — a real regression, the exact shape
               of the two confirmed incidents above.
  UNVERIFIED   this repo alone can't determine liveness (usually: no
               crickets sibling checkout reachable) — named plainly with
               an owner, never silently omitted.

Read-only. Never installs, never mutates `.git/hooks/`, `.claude/
settings.json`, or `.harness/jobs/`. Stdlib-only (PyYAML already a
repo-wide dependency via `runner.manifest`).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

if str(_HERE / "health") not in sys.path:
    sys.path.insert(0, str(_HERE / "health"))

from runner import manifest as manifest_mod  # noqa: E402
from runner import home as home_mod  # noqa: E402
from runner import state as state_mod  # noqa: E402
from runner import watchdog as watchdog_mod  # noqa: E402
# The autonomy channels' own config readers — reused, never re-derived, so a
# key rename in either module can't drift from what this doctor asks about.
import session_email as session_email_mod  # noqa: E402
import session_notify as session_notify_mod  # noqa: E402

_VALID_STATUSES = ("OK", "WARN", "FAIL", "UNVERIFIED")


@dataclass
class Check:
    name: str
    status: str
    detail: str
    last_fired: Optional[float] = None
    owner: Optional[str] = None

    def __post_init__(self) -> None:
        if self.status not in _VALID_STATUSES:
            raise ValueError(f"invalid status {self.status!r} (expected one of {_VALID_STATUSES})")

    def to_dict(self) -> dict:
        return {
            "name": self.name, "status": self.status, "detail": self.detail,
            "last_fired": self.last_fired, "owner": self.owner,
        }


def repo_root() -> Path:
    """This script always lives at `<repo>/scripts/machinery_doctor.py` —
    unlike `console.py` (installed as a skill elsewhere), no upward search
    is needed; each worktree carries its own copy at the same relative
    path."""
    return _HERE.parent


# ── device-local telemetry event log (self-contained read; no crickets
#    import needed for a two-field scan) ─────────────────────────────────
def _telemetry_dir() -> Path:
    """Mirrors crickets' `event_log.telemetry_dir()`: `$AGENTM_TELEMETRY_DIR`
    override, else `~/.agentm/telemetry/`."""
    env = os.environ.get("AGENTM_TELEMETRY_DIR", "").strip()
    return Path(env) if env else Path.home() / ".agentm" / "telemetry"


def last_event_epoch(event_name: str, *, telemetry_root: Optional[Path] = None) -> Optional[float]:
    """Most recent `ts` (epoch seconds) among events named `event_name`
    across every monthly `events-*.jsonl` file. None if the log is
    absent/empty/unparseable — never raises."""
    root = telemetry_root if telemetry_root is not None else _telemetry_dir()
    if not root.is_dir():
        return None
    latest: Optional[float] = None
    try:
        log_files = sorted(root.glob("events-*.jsonl"))
    except OSError:
        return None
    for p in log_files:
        try:
            lines = p.read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        for line in lines:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(rec, dict) or rec.get("event") != event_name:
                continue
            ts_raw = rec.get("ts")
            if not isinstance(ts_raw, str):
                continue
            try:
                dt = datetime.strptime(ts_raw, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
            except ValueError:
                continue
            epoch = dt.timestamp()
            if latest is None or epoch > latest:
                latest = epoch
    return latest


# ── worktree-safe .git/hooks/ resolution ─────────────────────────────────
def git_hooks_dir(repo: Path) -> Optional[Path]:
    """`git rev-parse --git-path hooks` — resolves to the shared common
    git dir's hooks/ whether `repo` is the main checkout or one of its
    worktrees (a worktree's `.git` is a file, not a directory, so a bare
    `repo / '.git' / 'hooks'` join silently misses)."""
    try:
        proc = subprocess.run(
            ["git", "-C", str(repo), "rev-parse", "--git-path", "hooks"],
            capture_output=True, text=True, timeout=5, check=True,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    raw = proc.stdout.strip()
    if not raw:
        return None
    p = Path(raw)
    if not p.is_absolute():
        p = repo / p
    try:
        return p.resolve()
    except OSError:
        return None


def _crickets_plugins():
    """agentm's scripts/crickets_plugins.py, the one lookup of an installed
    crickets plugin (crickets task 107), loaded by path once."""
    import importlib.util
    module = sys.modules.get("agentm_crickets_plugins")
    if module is None:
        path = Path(__file__).resolve().parent / "crickets_plugins.py"
        spec = importlib.util.spec_from_file_location("agentm_crickets_plugins", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        sys.modules["agentm_crickets_plugins"] = module
    return module


# ── crickets plugins (mirrors console.py's own convention) ───────────────
def find_crickets_root() -> Optional[Path]:
    """A crickets checkout named by $CRICKETS_SCRIPTS_DIR (a developer's
    override), else None: the checks then read the installed plugins."""
    env = os.environ.get("CRICKETS_SCRIPTS_DIR", "").strip()
    if env:
        p = Path(env).expanduser()
        for candidate in (p, *p.parents):
            if (candidate / "src" / "github-projects").is_dir():
                return candidate
    return None


def crickets_file(crickets_root: Optional[Path], plugin: str, rel: str) -> Optional[Path]:
    """<rel> in crickets plugin <plugin>: from the checkout when one is named,
    else from the installed plugin (crickets_plugins.py, crickets task 107)."""
    if crickets_root is not None:
        p = crickets_root / "src" / plugin / rel
        return p if p.is_file() else None
    return _crickets_plugins().find(plugin, rel)


# ── individual checks ────────────────────────────────────────────────────
def is_installed_release(repo: Path) -> bool:
    """A release unpacked by agentm-update: it carries VERSION, and no git
    checkout does (task 209's package layout)."""
    return (repo / "VERSION").is_file() and not (repo / ".git").exists()


def check_stop_hook_wired(
    repo: Path, *, hook_filename: str = "session-cost-capture.sh",
    telemetry_root: Optional[Path] = None,
) -> Check:
    """The concrete regression this lane's motivating incident was:
    `.claude/hooks/session-cost-capture.sh` shipped in a commit, but
    nothing re-verified per-machine that `.claude/settings.json`'s `Stop`
    block still references it. Required (not merely optional), since both
    the script and its wiring are tracked, committed files in this repo —
    unlike the manually-installed git hooks below."""
    name = f"stop-hook:{hook_filename}"
    if is_installed_release(repo):
        # The hook and its wiring are the dev checkout's own files; a release ships neither.
        return Check(name, "UNVERIFIED", f"{repo} is an installed release, not an agentm dev checkout")
    settings_path = repo / ".claude" / "settings.json"
    if not settings_path.is_file():
        return Check(name, "FAIL", f"{settings_path} not found — Stop hook can't be wired")
    try:
        data = json.loads(settings_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        return Check(name, "FAIL", f"{settings_path} unreadable/invalid JSON ({e})")
    stop_entries = data.get("hooks", {}).get("Stop", []) if isinstance(data, dict) else []
    wired = False
    if isinstance(stop_entries, list):
        for entry in stop_entries:
            inner_hooks = entry.get("hooks", []) if isinstance(entry, dict) else []
            for inner in inner_hooks if isinstance(inner_hooks, list) else []:
                cmd = inner.get("command", "") if isinstance(inner, dict) else ""
                if isinstance(cmd, str) and hook_filename in cmd:
                    wired = True
    if not wired:
        return Check(name, "FAIL", f"settings.json has no Stop hook referencing {hook_filename} — re-run the wiring step")
    script_path = repo / ".claude" / "hooks" / hook_filename
    if not script_path.is_file():
        return Check(name, "FAIL", f"wired in settings.json but script missing on disk at {script_path}")
    last_fired = last_event_epoch("session-cost", telemetry_root=telemetry_root)
    return Check(name, "OK", f"wired in settings.json + script present at {script_path}", last_fired=last_fired)


def check_git_hook_installed(repo: Path, hook_name: str, *, note: str = "") -> Check:
    """Optional, manually-installed dev-safety git hooks (commit-msg-gate,
    coauthor-guard's prepare-commit-msg) — crickets' own group.yaml is
    explicit that "no automated installer wires it in yet," so an absent
    hook here is a real, visible per-machine state, not a regression:
    WARN, never FAIL."""
    name = f"git-hook:{hook_name}"
    hooks_dir = git_hooks_dir(repo)
    if hooks_dir is None:
        return Check(name, "UNVERIFIED", f"could not resolve .git hooks dir for {repo} (not a git repo?)")
    hook_path = hooks_dir / hook_name
    if not hook_path.is_file():
        suffix = f" — {note}" if note else ""
        return Check(name, "WARN", f"not installed at {hook_path} (manual install{suffix})")
    if not os.access(hook_path, os.X_OK):
        return Check(name, "WARN", f"installed at {hook_path} but not executable")
    return Check(name, "OK", f"installed at {hook_path}")


def check_runner_job(repo: Path, job_name: str, *, state_root: Optional[Path] = None) -> Check:
    """Registration + last-fired state for one `templates/jobs/<name>.yaml`
    template, reusing `runner.manifest` (parsing) and `runner.state`
    (per-job last-run marker) rather than re-deriving either."""
    template_path = repo / "templates" / "jobs" / f"{job_name}.yaml"
    if not template_path.is_file():
        return Check(job_name, "UNVERIFIED", f"no shipped template at {template_path}")
    registered_path = home_mod.jobs_dir() / f"{job_name}.yaml"
    marker = state_mod.read_marker(job_name, state_root=state_root)
    last_run = state_mod.last_run_epoch(marker)
    if not registered_path.is_file():
        return Check(
            job_name, "WARN",
            "template shipped but not registered on this machine "
            f"(copy to {registered_path} to enable)",
            last_fired=last_run,
        )
    jobs, refusals = manifest_mod.load_manifests_lenient(registered_path.parent)
    own = [r for r in refusals if Path(r.path).name == registered_path.name]
    if own:
        # This job's own manifest is the refused one. A sibling's refusal is
        # the `runner-cycle` row's to report, not this job's.
        return Check(job_name, "FAIL", f"registered manifest refused: {own[0].reason}")
    job = next((j for j in jobs if j.name == job_name), None)
    if job is None:
        return Check(job_name, "FAIL", f"{registered_path} present but not found by the loader")
    mode = "dry-run" if job.dry_run else "live"
    # A parked job outranks every other reading here. The watchdog's `stop`
    # rung is the runner's only hard gate, and it wrote to a JSON file no
    # surface read: `health-pass` sat parked from 2026-07-25 to 2026-09-07
    # while this row went on reporting "registered (live), last fired" with a
    # six-week-old timestamp — true, and the opposite of the point.
    health = watchdog_mod.read_health(job_name, state_root=state_root)
    if health.get("rung") == "stop":
        failures = health.get("consecutive_failures", 0)
        return Check(
            job_name, "FAIL",
            f"registered ({mode}) but PARKED by the watchdog after {failures} "
            f"consecutive failures — it will not run again until resumed "
            f"(`agentm-runner.sh resume {job_name}`)",
            last_fired=last_run,
        )
    # One rung below it the job still runs, and nothing said a streak was
    # building until the job was already parked (task 235).
    if job.enabled and health.get("rung") == "pause":
        failures = health.get("consecutive_failures", 0)
        left = watchdog_mod._RUNG_THRESHOLDS["stop"] - failures
        return Check(
            job_name, "WARN",
            f"registered ({mode}) but failed {failures} times in a row; "
            f"{left} more and the watchdog parks it",
            last_fired=last_run,
        )
    # `enabled: false` is the runner's own off switch: registered and
    # deliberately not run. It reads as a decision rather than a job that has
    # not fired yet; the only other way to turn a job off, leaving it
    # unregistered, reads as a template nobody has set up.
    if not job.enabled:
        return Check(job_name, "OK", "registered and switched off (enabled: false)", last_fired=last_run)
    if last_run is None:
        return Check(job_name, "WARN", f"registered ({mode}) but has never fired on this machine", last_fired=None)
    return Check(job_name, "OK", f"registered ({mode}), last fired", last_fired=last_run)


# ── job config completeness (installer data-loss regression, 2026-08-02) ────
def check_runner_cycle(
    *, state_root: Optional[Path] = None, now: Optional[float] = None,
    wake: Optional[float] = None, log: Optional[Path] = None,
) -> Check:
    """The last runner cycle's own account: what loaded, what it refused,
    what ran. One refused manifest used to stop every job with a traceback
    in a launchd log as the only trace (2026-09-05); the cycle leaves this
    summary now, and the session brief reads the same file.

    And when it was (task 198). A runner that cannot start leaves the last
    summary in place, and a summary days old read OK for twelve hours on
    2026-10-23. `runner_pulse` grades its age: WARN past one of the runner's
    intervals, FAIL past two, with the log's startup error in the detail. A
    `now` from a test skips reading the machine's wake time."""
    p = state_mod.cycle_summary_path(state_root)
    if not p.is_file():
        return Check("runner-cycle", "UNVERIFIED", f"no cycle recorded yet at {p}")
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        return Check("runner-cycle", "FAIL", f"{p}: unreadable ({e})")
    at = data.get("at") if isinstance(data, dict) else None
    refused = (data.get("refused") if isinstance(data, dict) else None) or []
    if refused:
        names = ", ".join(str(r.get("file")) for r in refused if isinstance(r, dict))
        return Check("runner-cycle", "FAIL",
                     f"the last cycle refused {len(refused)} manifest(s): {names} — every other job still ran",
                     last_fired=at)
    outcomes = (data.get("outcomes") if isinstance(data, dict) else None) or []
    ran = sum(1 for o in outcomes if isinstance(o, dict) and o.get("ran"))
    pulse = _runner_pulse().grade(p.parent, now=now, wake=wake, log=log, read_wake=now is None)
    return Check("runner-cycle", pulse.level,
                 f"loaded {data.get('loaded', 0)} manifest(s), {ran} ran; {pulse.detail}", last_fired=at)


def check_claude_login(*, engine_dir: Optional[Path] = None) -> Check:
    """Did the newest enrichment run reach the model, or had the `claude`
    login lapsed (task 198)?

    Every paid job shells out to `claude -p`, and an expired session fails
    them all alike at no cost: on 2026-11-01 the night read "7 failed" and the
    weekly brief before it exited 3, with nothing anywhere saying the login was
    the cause. The nightly enrichment is the canary, since it runs every night
    and records each call's error. Reported, never repaired: logging back in
    is the operator's.
    """
    name = "claude-login"
    _skill_dir()
    import claude_login  # noqa: PLC0415
    if engine_dir is None:
        import engine_state  # noqa: PLC0415
        engine_dir = engine_state.engine_state_dir()
    runs = Path(engine_dir) / "enrich-runs.jsonl"
    last = None
    try:
        for line in runs.read_text(encoding="utf-8").splitlines():
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(rec, dict):
                last = rec
    except OSError:
        return Check(name, "UNVERIFIED", f"no enrichment run recorded at {runs}")
    if last is None:
        return Check(name, "UNVERIFIED", f"no enrichment run recorded at {runs}")
    lapsed = claude_login.lapsed(last.get("errors") or [])
    at = last.get("at")
    try:
        fired = datetime.fromisoformat(str(at).replace("Z", "+00:00")).timestamp()
    except ValueError:
        fired = None
    if lapsed:
        return Check(name, "FAIL", f"{claude_login.ADVICE}: the enrichment run at {at} failed "
                     f"{lapsed} call(s) to authenticate", last_fired=fired)
    return Check(name, "OK", f"the enrichment run at {at} reached the model "
                 f"({last.get('model_calls', 0)} call(s))", last_fired=fired)


# agy writes one log per run here, named cli-YYYYMMDD_HHMMSS.log in local time.
AGY_LOG_DIR = Path.home() / ".gemini" / "antigravity-cli" / "log"
_AGY_SIGNED_IN = re.compile(r"Print mode: silent auth succeeded")
_AGY_SIGNED_OUT = re.compile(r"Print mode: (?:silent auth failed|auth timed out)")
_AGY_SESSION_SIGNED_IN = re.compile(r"OAuth: authenticated successfully")
_AGY_LOG_NAME = re.compile(r"^cli-(\d{8}_\d{6})\.log$")
_AGY_LOGS_READ = 300
_CLAUDE_EXPIRY_WARN_SECS = 2 * 86400
AGY_SIGN_IN = "run `agy` in a terminal and finish the sign-in it opens"
CLAUDE_SIGN_IN = "run `claude` in a terminal, then `/login`"


def _agy_login(log_dir: Path) -> "tuple[str, str]":
    """agy's sign-in as its own logs last saw it, from the newest print-mode
    run: every `agy -p` call, a cross-review included, logs "silent auth
    succeeded" or "silent auth failed" and then "auth timed out". Read from
    the logs because agy has no status command: with no session, any agy
    call starts a browser sign-in. An interactive session that signed in after
    a failed print-mode run makes it a WARN, not OK: on 2026-12-08 one signed
    in at 07:49 and a print-mode call two minutes later still failed."""
    try:
        logs = sorted((f for f in log_dir.iterdir() if _AGY_LOG_NAME.match(f.name)),
                      key=lambda f: f.name, reverse=True)[:_AGY_LOGS_READ]
    except OSError:
        return "UNVERIFIED", f"agy: no logs at {log_dir}"
    session_since = None
    for f in logs:
        stamp = datetime.strptime(_AGY_LOG_NAME.match(f.name).group(1), "%Y%m%d_%H%M%S")
        when = stamp.strftime("%Y-%m-%d %H:%M")
        try:
            text = f.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        verdict = None
        for line in text.splitlines():
            if _AGY_SIGNED_IN.search(line):
                verdict = "in"
            elif _AGY_SIGNED_OUT.search(line):
                verdict = "out"
        if verdict == "in":
            return "OK", f"agy: a print-mode call signed in at {when}"
        if verdict == "out":
            if session_since:
                return "WARN", (f"agy: a print-mode call could not sign in at {when}; an agy session signed in "
                                f"at {session_since} since, and the next review will confirm it")
            return "FAIL", f"agy is signed out (a print-mode call could not sign in at {when}): {AGY_SIGN_IN}"
        if session_since is None and _AGY_SESSION_SIGNED_IN.search(text):
            session_since = when
    return "UNVERIFIED", f"agy: no print-mode call in the newest {len(logs)} log(s) at {log_dir}"


def _claude_cli_login(run=subprocess.run, now: Optional[float] = None) -> "tuple[str, str]":
    """`claude auth status`, which makes no model call."""
    try:
        out = run(["claude", "auth", "status"], capture_output=True, text=True, timeout=20,
                  stdin=subprocess.DEVNULL)
        data = json.loads(out.stdout)
    except (OSError, subprocess.SubprocessError, ValueError) as e:
        return "UNVERIFIED", f"claude CLI: `claude auth status` gave no answer ({e.__class__.__name__})"
    if not isinstance(data, dict) or not isinstance(data.get("loggedIn"), bool):
        return "UNVERIFIED", "claude CLI: `claude auth status` printed no loggedIn field"
    if not data["loggedIn"]:
        return "FAIL", f"the claude CLI is signed out: {CLAUDE_SIGN_IN}"
    expires = data.get("loginExpiresAt")
    try:
        at = datetime.fromisoformat(str(expires).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return "OK", "claude CLI: signed in"
    left = at - (time.time() if now is None else now)
    day = datetime.fromtimestamp(at, tz=timezone.utc).strftime("%Y-%m-%d")
    if left <= 0:
        return "FAIL", f"the claude CLI's sign-in expired on {day}: {CLAUDE_SIGN_IN}"
    if left < _CLAUDE_EXPIRY_WARN_SECS:
        return "WARN", f"the claude CLI's sign-in expires on {day}: {CLAUDE_SIGN_IN} before then"
    return "OK", f"claude CLI: signed in until {day}"


def check_cross_review_logins(
    *, which=shutil.which, run=subprocess.run, agy_log_dir: Optional[Path] = None,
    now: Optional[float] = None,
) -> Check:
    """Are the CLIs cross-review.sh calls signed in? `agy` reviews on both
    hosts, and the `claude` CLI is the second reviewer on Antigravity.

    On 2026-11-26 both were signed out during an Antigravity /work run, every
    review pass fell back to a same-model reviewer, and nothing asked the
    operator to sign in. crickets code-review 2.4.0 now stops the review with
    CROSS-REVIEW-NEEDS-LOGIN; this row shows the same thing before a review
    runs. Reported, never repaired: signing in is the operator's."""
    name = "cross-review-logins"
    owner = "operator (sign in, in a terminal)"
    parts = []
    if which("agy"):
        parts.append(_agy_login(agy_log_dir if agy_log_dir is not None else AGY_LOG_DIR))
    else:
        parts.append(("UNVERIFIED", "agy: not installed"))
    if which("claude"):
        parts.append(_claude_cli_login(run, now))
    else:
        parts.append(("UNVERIFIED", "claude CLI: not installed"))
    statuses = {status for status, _ in parts}
    for status in ("FAIL", "WARN", "OK"):
        if status in statuses:
            break
    else:
        status = "UNVERIFIED"
    return Check(name, status, "; ".join(detail for _, detail in parts),
                 owner=owner if status in ("FAIL", "WARN") else None)


def _skill_dir() -> str:
    skill = str(repo_root() / "harness" / "skills" / "memory" / "scripts")
    if skill not in sys.path:
        sys.path.insert(0, skill)
    return skill


def _runner_pulse():
    """The memory skill's `runner_pulse`, which the morning note grades with too."""
    _skill_dir()
    import runner_pulse  # noqa: PLC0415
    return runner_pulse


# `check_runner_job()` above asks whether a job is REGISTERED. That is not the
# same question as whether it can do anything. The two autonomy delivery
# channels read their settings from `<prefix>/.agentm-config.json`; strip those
# settings and both jobs still fire, still report `registered (live)` here, and
# silently no-op forever. That is exactly what a re-run of `install.sh` did on
# 2026-08-02, when persist rebuilt the config from an allowlist and dropped
# every `plugins.autonomy.*` key. The installer bug is fixed; this row is the
# detector, so the next way those keys go missing is visible on the same day.
#
# Config-absent is WARN, not FAIL: declining to opt in is a legitimate state,
# and these channels are absent-by-default by design. The failure being caught
# is silence, not misconfiguration.
_JOB_CONFIG_CHECKS = (
    ("observability-notify-daily", "plugins.autonomy.notify_enabled"),
    ("observability-email-daily", "plugins.autonomy.email_to + .email_smtp_url"),
)


def _autonomy_config_present(job_name: str, install_prefix: Optional[Path]) -> bool:
    """Would this job's channel actually deliver? Delegates to the channel's
    own reader — the same call the job itself makes at fire time."""
    if job_name == "observability-notify-daily":
        return session_notify_mod.notify_enabled(install_prefix)
    if job_name == "observability-email-daily":
        return session_email_mod.email_config(install_prefix) is not None
    raise KeyError(job_name)


def check_job_config(
    repo: Path, job_name: str, keys_label: str, *,
    install_prefix: Optional[Path] = None,
) -> Check:
    """Registration says the job runs; this says it can do something when it does."""
    name = f"{job_name}:config"
    registered_path = home_mod.jobs_dir() / f"{job_name}.yaml"
    if not registered_path.is_file():
        return Check(
            name, "UNVERIFIED",
            f"job not registered on this machine — {keys_label} not applicable yet",
        )
    try:
        configured = _autonomy_config_present(job_name, install_prefix)
    except (KeyError, OSError) as e:
        return Check(name, "FAIL", f"config readable check failed: {e}")
    if configured:
        return Check(name, "OK", f"{keys_label} present in .agentm-config.json")
    return Check(
        name, "WARN",
        f"registered but {keys_label} absent from .agentm-config.json — the job "
        "fires and silently delivers nothing "
        "(set it via `python3 scripts/agentm_config.py --help`)",
    )


def job_names(repo: Path) -> list:
    jobs_dir = repo / "templates" / "jobs"
    if not jobs_dir.is_dir():
        return []
    return sorted(p.stem for p in jobs_dir.glob("*.yaml"))


# ── unattended merge-gate (V8-proving item 19) ──────────────────────────────
_UNATTENDED_DISPATCH_JOB = "n1-overnight"
_GH_PR_MERGE_RULE = "Bash(gh pr merge:*)"


def global_claude_settings_path() -> Path:
    """The *user-scope* Claude Code config — where the unattended-merge
    permission gate lives. Deliberately distinct from the repo-scope
    `<repo>/.claude/settings.json` the Stop-hook check reads: this gate is a
    property of the machine's global permission floor, not this project. Only
    read here, never written — provisioning it is the job of whatever manages
    the user's global settings (it owns the `permissions` block); agentm detects."""
    return Path.home() / ".claude" / "settings.json"


def _permission_lists(settings_path: Path) -> Optional[dict]:
    """{'allow': [...], 'ask': [...], 'deny': [...]} from a Claude Code
    settings.json, or None if unreadable/invalid. Missing lists → []."""
    try:
        data = json.loads(settings_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    perms = data.get("permissions", {})
    if not isinstance(perms, dict):
        perms = {}
    out = {}
    for key in ("allow", "ask", "deny"):
        val = perms.get(key, [])
        out[key] = val if isinstance(val, list) else []
    return out


def check_unattended_merge_gate(
    repo: Path, *, settings_path: Optional[Path] = None,
) -> Check:
    """Does the unattended merge-on-green step have a clear permission path?

    The V8-proving N1 retest (vault PROVING-LEDGER item 19, 2026-07-15) drove a
    real unattended dispatch all the way to `gh pr merge`, then stalled: the
    operator's *global* `~/.claude/settings.json` carried `Bash(gh pr merge:*)`
    in its `ask` list, and Claude Code resolves permissions `deny > ask > allow`
    — so an `ask` entry beats any `allow` at any scope. The fix is a *move*
    (ask → allow) in the global file, which only the global-config owner (the
    user, or the dotfiles that manage that file) provisions; agentm's role is to make the gap
    *visible* here, never to write the global file. See
    wiki/designs/agentm-autonomy.md's amendment log (2026-07-15) for the full
    ruling and the why-not-agentm-owns-it reasoning.

    Only meaningful when this machine actually runs the unattended-dispatch job
    — a checkout with no `n1-overnight` registered in `.harness/jobs/` (the CI
    case, since `.harness/` is gitignored) never exercises the gate, so this is
    a clean OK there, not a warning.

    ⚠️ The `deny > ask > allow` precedence is a load-bearing assumption. If it
    ever changes so a narrower scoped `allow` can override a broader global
    `ask`, the remedy (and the whole where-to-provision ruling) should be
    re-audited — see the design's re-audit trigger."""
    name = "unattended-merge-gate"
    registered = home_mod.jobs_dir() / f"{_UNATTENDED_DISPATCH_JOB}.yaml"
    if not registered.is_file():
        return Check(
            name, "OK",
            f"no unattended-dispatch job registered ({_UNATTENDED_DISPATCH_JOB}.yaml "
            "absent from the runner's jobs folder) — the merge gate isn't exercised on this machine",
        )
    path = settings_path if settings_path is not None else global_claude_settings_path()
    remedy = (
        f"run `bash {repo}/scripts/enable-unattended-merge.sh` to move it to `allow` "
        "(or make the same change in whatever manages your global settings)"
    )
    if not path.is_file():
        return Check(
            name, "WARN",
            f"{_UNATTENDED_DISPATCH_JOB} is registered but {path} is absent — can't confirm "
            f"`gh pr merge` won't block an unattended run. {remedy}",
        )
    perms = _permission_lists(path)
    if perms is None:
        return Check(
            name, "WARN",
            f"{_UNATTENDED_DISPATCH_JOB} is registered but {path} is unreadable/invalid JSON "
            f"— can't confirm the merge gate. {remedy}",
        )
    rule = _GH_PR_MERGE_RULE
    if rule in perms["deny"]:
        return Check(
            name, "WARN",
            f"`{rule}` is in the global `deny` list — an unattended merge-on-green run is "
            f"blocked at the merge step. {remedy}",
        )
    if rule in perms["ask"]:
        return Check(
            name, "WARN",
            f"`{rule}` is in the global `ask` list, which beats any `allow` (deny>ask>allow) — "
            f"an unattended merge-on-green run blocks at the merge step. {remedy}",
        )
    if rule in perms["allow"]:
        return Check(
            name, "OK",
            f"`{rule}` is allowed at global scope and not gated by ask/deny — "
            "an unattended merge-on-green run won't block at the merge step",
        )
    return Check(
        name, "WARN",
        f"`{rule}` is in neither `allow` nor `ask` at global scope — default prompt mode blocks "
        f"an unattended merge at the merge step. {remedy}",
    )


def check_storage_rules() -> Check:
    """The filing contract resolves and parses.

    This is the operator-facing half of the fail-closed arrangement. When the
    rules block will not parse, filing halts — notes wait as `unfiled` and
    nothing files anywhere — and this row is where an operator sees why without
    reading a nightly log. A vault with no rules file is not a failure: absence
    falls through to the packaged default by design, and the row says so.
    """
    name = "storage-rules"
    try:
        sys.path.insert(0, str(repo_root() / "harness" / "skills" / "memory" / "scripts"))
        import storage_rules as storage_rules_mod
    except ImportError as exc:
        return Check(name, "FAIL", f"the filing contract module will not import: {exc}")

    try:
        rules = storage_rules_mod.load()
    except Exception as exc:
        return Check(
            name, "FAIL",
            f"filing is halted — the rules block does not parse: {exc}. "
            f"Notes stay `unfiled` until it does.",
        )

    where = "packaged default" if rules.is_packaged_default else str(rules.source)
    status = "WARN" if rules.is_packaged_default else "OK"
    detail = (
        f"{len(rules.memory_types())} memory types, {len(rules.record_kinds())} record "
        f"kinds, hash {rules.content_hash()} — from {where}"
    )
    if rules.is_packaged_default:
        detail += " (no vault instance; edits to it will not take effect)"
    return Check(name, status, detail)


def check_payload_copies() -> list:
    """One row per local copy of the context payload, with its hash.

    The payload is the text pasted into claude.ai and the Gem, and every copy of
    it is derived from `templates/agentmemory-context.md`. Both copies were hand-
    kept until 2026-09-07 and both had drifted — one into a different document,
    the other into a July folder map that three chat surfaces served for two
    months. Drift here is silent by nature: a stale payload does not error, it
    just sends a surface looking for a folder that is not there, and the surface
    answers from its own knowledge instead. So the doctor prints the copy's hash
    beside the template's and names the one that differs.

    This is also the doctor half of the design's check 4.
    """
    name_prefix = "payload-copy"
    try:
        sys.path.insert(0, str(repo_root() / "scripts"))
        import payload_render as pr
    except Exception as exc:  # pragma: no cover — an unimportable renderer is the story
        return [Check(
            name=f"{name_prefix}", status="UNVERIFIED",
            detail=f"cannot load payload_render: {exc}",
            owner="agentm-vault design, group 11a",
        )]

    try:
        # One body, for every copy. The neutral/addressed pair retired with the
        # email door's capture address (agentm-vault plan 16): the write path is
        # a folder every machine has, so a difference between the Gemini copy
        # and the tracked Antigravity rule is drift rather than configuration.
        template = pr.read_template()
        body = pr.render_local(template)
    except Exception as exc:
        return [Check(
            name=f"{name_prefix}", status="FAIL",
            detail=f"the template will not render: {exc}",
            owner="agentm-vault design, group 11a",
        )]

    checks = []

    rule_path = pr.ANTIGRAVITY_RULE_PATH
    expected = pr.antigravity_rule(body)
    if not rule_path.is_file():
        checks.append(Check(
            name=f"{name_prefix}: antigravity rule", status="FAIL",
            detail=f"missing — expected {rule_path}",
            owner="/memory payload --write",
        ))
    else:
        actual = rule_path.read_text(encoding="utf-8")
        if actual == expected:
            checks.append(Check(
                name=f"{name_prefix}: antigravity rule", status="OK",
                detail=f"sha {pr.short(actual)} == template",
            ))
        else:
            checks.append(Check(
                name=f"{name_prefix}: antigravity rule", status="FAIL",
                detail=f"sha {pr.short(actual)} differs from template's {pr.short(expected)} — {rule_path}",
                owner="/memory payload --write",
            ))

    gemini_path = pr.GEMINI_RULES_PATH
    if not gemini_path.is_file():
        checks.append(Check(
            name=f"{name_prefix}: gemini managed section", status="UNVERIFIED",
            detail=f"no {gemini_path} on this machine (Antigravity not installed)",
        ))
    else:
        section = pr.managed_section(gemini_path.read_text(encoding="utf-8"))
        if section is None:
            checks.append(Check(
                name=f"{name_prefix}: gemini managed section", status="FAIL",
                detail=f"no {pr.MARKER} managed section in {gemini_path}",
                owner="/memory payload --write",
            ))
        elif section == body:
            checks.append(Check(
                name=f"{name_prefix}: gemini managed section", status="OK",
                detail=f"sha {pr.short(section)} == template",
            ))
        else:
            checks.append(Check(
                name=f"{name_prefix}: gemini managed section", status="FAIL",
                detail=f"sha {pr.short(section)} differs from template's {pr.short(body)} — {gemini_path}",
                owner="/memory payload --write",
            ))

    return checks


def check_crickets_sibling() -> Check:
    """Are the crickets plugins agentm runs installed? (The row keeps its old
    name so a dashboard reading it keeps working.)"""
    root = find_crickets_root()
    if root is not None:
        return Check("crickets-sibling", "OK", f"checkout named by $CRICKETS_SCRIPTS_DIR: {root}")
    found = _crickets_plugins().plugin_dirs("development-lifecycle")
    if not found:
        return Check(
            "crickets-sibling", "WARN",
            _crickets_plugins().missing("development-lifecycle", ".")
            + " — cross-repo bridges (spend rollup, board drift, cross-review) degrade to n/a",
        )
    return Check("crickets-sibling", "OK", f"crickets plugins installed at {found[0].parent}")


def check_cross_review_visible_degradation(crickets_root: Optional[Path]) -> Check:
    """Confirms the fix from crickets PR #189 is present: an agy (Gemini)
    fallback in `cross-review.sh` prints a `CROSS-REVIEW-DEGRADED` stdout
    marker instead of degrading silently — the transport moved from the
    standalone `gemini` CLI to `agy` in V8 proving Lane G (2026-07-13), the
    marker text and this check's source-presence probe are unchanged. This
    repo can't independently exercise the fallback (that needs a crickets
    checkout + the adversarial-reviewer-cross agent), so this only confirms
    the marker text ships — a source-presence check, not a live-behavior
    probe."""
    name = "cross-review-degradation-marker"
    owner = "crickets code-review plugin"
    script = crickets_file(crickets_root, "code-review", "scripts/cross-review.sh")
    if script is None:
        where = (f"not found in the crickets checkout {crickets_root}" if crickets_root is not None
                 else _crickets_plugins().missing("code-review", "scripts/cross-review.sh"))
        return Check(name, "UNVERIFIED", f"cross-review.sh {where}", owner=owner)
    try:
        text = script.read_text(encoding="utf-8", errors="replace")
    except OSError as e:
        return Check(name, "UNVERIFIED", f"could not read {script} ({e})", owner=owner)
    if "CROSS-REVIEW-DEGRADED" in text:
        return Check(
            name, "OK",
            "cross-review.sh emits a visible CROSS-REVIEW-DEGRADED marker on an agy (Gemini) fallback "
            "(crickets PR #189, retargeted to agy in V8 proving Lane G) — a degraded run self-reports, "
            "it does not silently pass",
        )
    return Check(name, "FAIL", "cross-review.sh has no visible degradation marker — an agy fallback would be silent")


def check_crickets_coordination_suite(crickets_root: Optional[Path]) -> Check:
    """The coordination checks the operator named (`doctor_worktrees.py`,
    `preflight_reconcile.py`, the `escalation_tripwire.py`, the
    `agentm_bridge.py` cascade) all live in
    crickets' `development-lifecycle` capability. Each already has its own
    dedicated crickets-side unit test (`scripts/test_<name>.py`) — this
    check confirms the scripts are present in the sibling checkout; it does
    not re-run crickets' own test suite from here (that would duplicate
    crickets CI, not compose over it)."""
    name = "crickets-coordination-suite"
    owner = "crickets development-lifecycle"
    if crickets_root is None and not _crickets_plugins().plugin_dirs("development-lifecycle"):
        return Check(name, "UNVERIFIED",
                     _crickets_plugins().missing("development-lifecycle", "scripts"), owner=owner)
    wanted = [
        "preflight_reconcile.py", "escalation_tripwire.py",
        "agentm_bridge.py", "doctor_worktrees.py",
    ]
    found = {n: crickets_file(crickets_root, "development-lifecycle", f"scripts/{n}") for n in wanted}
    missing = [n for n, p in found.items() if p is None]
    if missing:
        where = "crickets checkout" if crickets_root is not None else "installed development-lifecycle plugin"
        return Check(name, "FAIL", f"missing from the {where}: {', '.join(missing)}", owner=owner)
    scripts_dir = next(iter(found.values())).parent
    return Check(
        name, "OK",
        f"present in {scripts_dir} — each covered by its own crickets-side "
        "scripts/test_<name>.py (not re-run from agentm)",
    )


def check_memory_hook_interpreter(repo: Optional[Path] = None) -> Check:
    """Does the interpreter the memory hooks actually run work at all?

    This row exists because of a silent, years-long outage. The hooks used to
    end in a bare `python3`, a PATH lookup that resolves to Apple's system
    Python on a stock macOS box, and the vector index could never load there —
    so recall quietly returned nothing while every caller treated the failure
    as a graceful "not built yet" skip. Nothing went red, and `/doctor` had no
    row that would have said so.

    The vector index is gone (see wiki/designs/agentm-rescope-week1-
    experiment.md), so the sqlite-vec half of that question is moot. The half
    that is not moot is the one that made the outage possible: the hooks run
    whatever this resolver prints, and if that is not a working interpreter
    every memory hook fails the same quiet way. So this now asserts exactly
    that much, and stops asserting an extension nothing loads any more.

    It delegates rather than re-derives. The interpreter is whatever
    `harness/hooks/lib/resolve-python.sh` prints — the same script the hooks
    bootstrap through — so this cannot report a healthy interpreter the hooks
    never pick. A check that re-implemented the candidate list would be a
    second implementation to drift, which is the failure mode this whole area
    already has a scar from.

    Statuses:
      OK    the resolved interpreter runs
      FAIL  the resolver printed nothing, could not be run, or named an
            interpreter that does not execute
      WARN  the resolver is absent (partial checkout/install), so the hooks are
            on the bare-`python3` floor and this can't say what that resolves to
    """
    name = "memory-hook-interpreter"
    repo = repo if repo is not None else repo_root()
    resolver = repo / "harness" / "hooks" / "lib" / "resolve-python.sh"
    if not resolver.is_file():
        return Check(
            name, "WARN",
            f"{resolver} missing — the memory hooks fall back to a bare `python3`, "
            "whatever that resolves to on this box",
        )
    try:
        resolved = subprocess.run(
            ["bash", str(resolver)],
            capture_output=True, text=True, timeout=30,
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError) as e:
        return Check(name, "FAIL", f"could not run {resolver} ({e})")
    if not resolved:
        return Check(name, "FAIL", f"{resolver} printed nothing — it must always print an interpreter")

    # Ask the resolved interpreter itself, rather than inferring from its name.
    probe = (
        "import json, sys\n"
        "print(json.dumps({'version': '.'.join(str(p) for p in sys.version_info[:3])}))\n"
    )
    try:
        proc = subprocess.run([resolved, "-c", probe], capture_output=True, text=True, timeout=60)
        info = json.loads(proc.stdout.strip())
    except (OSError, subprocess.SubprocessError, ValueError) as e:
        return Check(name, "FAIL", f"resolved to `{resolved}` but could not run it ({e})")

    where = f"`{resolved}` (Python {info.get('version', '?')})"
    override = os.environ.get("AGENTM_PYTHON") or os.environ.get("AGENT_TOOLKIT_PYTHON")
    via = " — selected by your $AGENTM_PYTHON/$AGENT_TOOLKIT_PYTHON override" if override else ""
    return Check(name, "OK", f"{where} runs{via} — the memory hooks have a working interpreter")


# ── project.json vault pointers ─────────────────────────────────────────────
# Path-valued keys on a `project.json`, each paired with the vault surface it
# must sit under. `MEMORY_ROOT` (and its deprecated alias `MEMORY_VAULT_PATH`,
# the same meaning) names the memory tree itself and `items_source` addresses
# per-project state inside it, so all of them belong under
# `harness_memory.memory_root()`. `IDEAS_SURFACE_PATH` left the list in
# agentm-vault part 13: nothing reads it since `Ideas.md` became a file the
# dreaming binary generates at the vault root, so a check of it would be a check
# of nothing.
_PROJECT_JSON_PATH_KEYS = (
    # Filing-v2 2b put the project space at the vault root, beside the memory
    # root, so the board file is checked against the vault rather than the
    # memory root (the rule that read it as a stale pointer was the stale side).
    ("items_source", "vault"),
    ("env.MEMORY_ROOT", "memory"),
    ("env.MEMORY_VAULT_PATH", "memory"),
)


def _dotted(cfg: dict, key: str):
    """Read a one-level-dotted key (`env.MEMORY_ROOT`). None if absent."""
    node = cfg
    for part in key.split("."):
        if not isinstance(node, dict) or part not in node:
            return None
        node = node[part]
    return node if isinstance(node, str) and node.strip() else None


def _is_under(child: Path, parent: Path) -> bool:
    """True when `child` is `parent` or sits beneath it, comparing resolved
    paths so a symlinked vault root doesn't read as out-of-tree."""
    try:
        child_r, parent_r = child.resolve(), parent.resolve()
    except OSError:
        return False
    return child_r == parent_r or parent_r in child_r.parents


def check_project_json_pointers(
    config_path: Path, label: str, *,
    vault_root: Optional[Path] = None,
    mem_root: Optional[Path] = None,
) -> Check:
    """Do this `project.json`'s vault pointers still aim at the live vault?

    This row exists because of a silent 12-day staleness (2026-08-14). After the
    vault moved off the Google Drive mount and its internal layout was
    reorganized (`projects/` → `desk/projects/`), both `.harness/project.json`
    files still named the old root. That path *still existed on disk*, so
    nothing raised: every read simply returned a tree frozen at the day of the
    move. Wrong content is worse than absent content, because it reads as valid.

    No existing gate could have caught it. `check-no-hardcoded-vault-path` walks
    the filesystem and prunes `.harness/` by name (`_SKIP_DIRS`), and it only
    recognizes the retired cloud-drive mount literal anyway — a future move
    between two plain local roots would sail past it. This asks the general
    question instead: does each configured path exist, and does it sit inside
    the vault this machine actually resolves right now?

    Statuses:
      OK          every path-valued key present resolves inside the live vault
      FAIL        a key names a path that is missing, or one that exists but
                  lies outside the resolved vault — the silent-staleness shape
      WARN        no vault resolves on this machine, or the file won't parse,
                  so there is nothing to check the pointers against
    """
    name = f"project-json-pointers:{label}"
    if vault_root is None or mem_root is None:
        try:
            import harness_memory as _hm  # noqa: PLC0415 — optional, resolved per call
            vault_root = vault_root if vault_root is not None else _hm.vault_path()
            mem_root = mem_root if mem_root is not None else _hm.memory_root()
        except Exception as e:  # noqa: BLE001 — a doctor row never raises
            return Check(name, "WARN", f"could not resolve the vault ({e})")
    if vault_root is None or mem_root is None:
        return Check(
            name, "WARN",
            "no vault resolves on this machine — nothing to validate these "
            "pointers against (set one via `python3 scripts/agentm_config.py --vault-path`)",
        )
    try:
        cfg = json.loads(Path(config_path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        return Check(name, "WARN", f"{config_path} unreadable ({e})")
    if not isinstance(cfg, dict):
        return Check(name, "WARN", f"{config_path} is not a JSON object")

    roots = {"vault": Path(vault_root), "memory": Path(mem_root)}
    problems: list = []
    checked = 0
    for key, surface in _PROJECT_JSON_PATH_KEYS:
        raw = _dotted(cfg, key)
        if raw is None:
            continue  # not every project.json carries every key
        checked += 1
        target, root = Path(os.path.expanduser(raw)), roots[surface]
        if not target.exists():
            problems.append(f"{key} → {raw} (does not exist)")
        elif not _is_under(target, root):
            problems.append(f"{key} → {raw} (exists, but outside {root} — stale pointer, reads as valid)")
    if not checked:
        return Check(name, "OK", f"{config_path} carries no vault pointers to validate")
    if problems:
        return Check(
            name, "FAIL",
            f"{config_path}: " + "; ".join(problems)
            + f" — re-point at the resolved vault ({mem_root})",
        )
    return Check(name, "OK", f"{checked} vault pointer(s) in {config_path} resolve inside {vault_root}")


def _main_worktree_root(repo: Path) -> Optional[Path]:
    """The main clone's root, for a `repo` that may be a linked worktree.
    `--git-common-dir` points at the shared `.git` in every worktree; its
    parent is the checkout that owns the gitignored `.harness/`. None when
    git can't answer."""
    try:
        out = subprocess.run(
            ["git", "-C", str(repo), "rev-parse", "--git-common-dir"],
            capture_output=True, text=True, timeout=30,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    raw = out.stdout.strip()
    if out.returncode != 0 or not raw:
        return None
    common = Path(raw)
    if not common.is_absolute():
        common = (repo / common).resolve()
    return common.parent


def project_json_configs(repo: Path, *, mem_root: Optional[Path] = None) -> list:
    """Every `project.json` this repo's config is reachable through: the
    repo-local `.harness/` one, plus the vault-resident one for the same
    project slug (post-V4-#26 both exist and both are read by callers, so a
    row that covered only one would miss the other's drift).

    `.harness/` is gitignored, so a linked worktree does not carry the file —
    and agentm runs worktree-native by default. Falling back to the main
    clone keeps the row present in a worktree session instead of silently
    emitting nothing, which is the exact failure shape this check exists for.
    """
    found: list = []
    local = repo / ".harness" / "project.json"
    slug = repo.name
    if not local.is_file():
        main_root = _main_worktree_root(repo)
        if main_root is not None and main_root != repo:
            candidate = main_root / ".harness" / "project.json"
            if candidate.is_file():
                local, slug = candidate, main_root.name
    if local.is_file():
        found.append((local, "repo"))
        try:
            cfg = json.loads(local.read_text(encoding="utf-8"))
            if isinstance(cfg, dict) and isinstance(cfg.get("vault_project"), str):
                slug = cfg["vault_project"]
        except (OSError, ValueError):
            pass
    # Read the layout constant unconditionally, so an injected `mem_root`
    # (tests) traverses the same relative path production does.
    try:
        import harness_memory as _hm  # noqa: PLC0415
        projects_rel = getattr(_hm, "_VAULT_PROJECTS_REL_NEW", "desk/projects")
        if mem_root is None:
            mem_root = _hm.memory_root()
    except Exception:  # noqa: BLE001 — no vault reachable; the local row still stands
        return found
    if mem_root is None:
        return found
    # Filing-v2 2b: the vault-root `projects/` sibling is the newest generation;
    # probe it first, then the memory-root layout the constant names. A project
    # keeps its machine files, `project.json` among them, in its own `desk/`
    # (agentm-vault § Projects and tasks).
    import harness_memory as _hm_rs  # noqa: PLC0415 — the one root-space predicate
    candidates = []
    root_space = _hm_rs._root_projects_dir(Path(mem_root))
    if root_space is not None:
        candidates.append(root_space / slug / "desk" / "project.json")
    candidates.append(Path(mem_root).joinpath(*projects_rel.split("/"), slug, "desk", "project.json"))
    for vault_cfg in candidates:
        if vault_cfg.is_file():
            found.append((vault_cfg, "vault"))
            break
    return found


# ── harness-dirs (agentm-vault plan 15) ─────────────────────────────────────
# The name this row looks for, spelled once: the row catches a directory that
# came back, so it must name the one it refuses.
_RETIRED_STATE_DIRNAME = "_harness"  # harness-deprecation: the directory this row refuses


def _retired_state_dirs(projects_dir: Path) -> list:
    """Every directory named `_RETIRED_STATE_DIRNAME` under the projects space, at any depth,
    sorted. Hidden directories (`.git`, `.obsidian`, `.trash`) are not walked."""
    found = []
    for dirpath, dirs, _files in os.walk(projects_dir):
        for d in dirs:
            if d == _RETIRED_STATE_DIRNAME:
                found.append(Path(dirpath) / d)
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d != _RETIRED_STATE_DIRNAME)
    return sorted(found)


def _resolver_offenders(projects_dir: Path, backend) -> "tuple[list, int]":
    """Ask the plan resolver, as deployed, where each project's plans are, and
    return `(offenders, answers_checked)`.

    Every project directory under the projects space is asked twice over: once
    bare, which on a project that keeps its plans in tasks must refuse
    (`TaskNameRequired`, exit 4), and once per task directory, which must answer
    that task's own files. An answer inside the retired directory is an offender
    — the resolver still composing the retired directory, whatever the disk
    holds. `backend` is a synced backend rooted where `projects/` resolves."""
    import harness_memory as hm  # noqa: PLC0415

    offenders, checked = [], 0
    for project in sorted(p for p in projects_dir.iterdir()
                          if p.is_dir() and not p.name.startswith(".")):
        resolution = {
            "slug": project.name,
            "project_locator": backend.resolve(projects_dir.name, project.name),
            "backend": backend,
            "project_root": project,
            "layout": "root",
        }
        tasks = project / "tasks"
        names = ([None] + sorted(t.name for t in tasks.iterdir() if t.is_dir())
                 if tasks.is_dir() else [None])
        for name in names:
            checked += 1
            try:
                paths = hm.active_plan_paths(resolution, plan_arg=name)
            except Exception:  # noqa: BLE001 — a refusal is the answer a bare call wants
                continue
            for path in paths or ():
                if _RETIRED_STATE_DIRNAME in Path(path).parts:
                    offenders.append(f"{project.name} ({name or 'bare call'} → "
                                     f"{_vault_relative(Path(path), projects_dir)})")
                    break
    return offenders, checked


def _vault_relative(path: Path, projects_dir: Path) -> str:
    """`path` relative to the vault root, with forward slashes on every
    platform, so the row reads the same on Windows; absolute when it is not
    under the vault at all."""
    try:
        return path.relative_to(projects_dir.parent).as_posix()
    except ValueError:
        return path.as_posix()


def check_harness_dirs(*, projects_dir: Optional[Path] = None, backend=None) -> Check:
    """Whether the retired per-project state directory is gone from the
    projects space and stays gone.

    The projects migration dissolved every project's state directory, and plan 15
    retired the code that read or wrote one. A reader that composes the
    directory fails soft once it is gone, so the code gate catches the literal;
    this row catches the rest. It fails on any directory with the retired name
    anywhere under `projects/` — a writer or a charter that brought it back,
    the way the overnight job's handoff pack did seventeen hours after the move
    — and on a resolver whose answer for any project still names one.

    `projects_dir` and `backend` are injectable for tests; production derives
    both from the memory root and the selected storage backend."""
    name = "harness-dirs"
    try:
        import harness_memory as hm  # noqa: PLC0415
        if projects_dir is None:
            mem_root = hm.memory_root()
            if mem_root is None:
                return Check(name, "UNVERIFIED", "no vault configured on this machine")
            projects_dir = hm._root_projects_dir(Path(mem_root))
            if projects_dir is None:
                return Check(name, "UNVERIFIED", f"no projects space beside {mem_root}")
        if backend is None:
            import backend_selection  # noqa: PLC0415
            candidates = hm._root_projects_candidates(backend_selection.select_backend())
            if not candidates:
                return Check(name, "UNVERIFIED", f"no backend resolves {projects_dir}")
            backend = candidates[0][0]
    except Exception as exc:  # noqa: BLE001 — a doctor row reports, never raises
        return Check(name, "UNVERIFIED", f"the vault did not resolve: {exc}")

    projects_dir = Path(projects_dir)
    found = _retired_state_dirs(projects_dir)
    offenders, checked = _resolver_offenders(projects_dir, backend)
    problems = []
    if found:
        shown = ", ".join(_vault_relative(p, projects_dir) for p in found[:3])
        more = f" and {len(found) - 3} more" if len(found) > 3 else ""
        problems.append(f"{len(found)} `{_RETIRED_STATE_DIRNAME}/` director{'y' if len(found) == 1 else 'ies'} "
                        f"under projects/: {shown}{more}")
    if offenders:
        more = f" and {len(offenders) - 3} more" if len(offenders) > 3 else ""
        problems.append(f"the resolver answers `{_RETIRED_STATE_DIRNAME}/` for {'; '.join(offenders[:3])}{more}")
    if problems:
        return Check(name, "FAIL", " · ".join(problems)
                     + " — a project's state root is its own directory (`tasks/`, `desk/`)")
    projects = sum(1 for p in projects_dir.iterdir() if p.is_dir() and not p.name.startswith("."))
    return Check(name, "OK", f"no `{_RETIRED_STATE_DIRNAME}/` under {projects_dir} ({projects} projects); the resolver "
                             f"answers every project from its skeleton ({checked} answers checked)")



# ── a git worktree in the vault (task 189) ─────────────────────────────────
def check_dreaming_backlog(*, engine_dir: Optional[Path] = None) -> Check:
    """Is the dreaming run keeping up with what it has to read (task 227)?

    The lesson compile spends only its share of each weekly quota
    (`dreaming.quota_week_pct`) and records its backlog every night. This row
    reads the latest record and says WARN, in the morning note's own words,
    when any slice was deferred by the budget, the oldest waiting slice is over
    two days old, or the backlog grew three nights running. It is a WARN and
    never a FAIL: the budget deferring work is the budget working, and the
    runner's watchdog is not touched. Reported, never repaired.
    """
    name = "dreaming-backlog"
    try:
        _skill_dir()
        import dreaming_budget  # noqa: PLC0415
        if engine_dir is None:
            import engine_state  # noqa: PLC0415
            engine_dir = engine_state.engine_state_dir()
        history = dreaming_budget.read_backlog(
            Path(engine_dir) / dreaming_budget.STATE_SUBDIR / dreaming_budget.BACKLOG)
    except Exception as exc:  # noqa: BLE001 — a doctor row reports, never raises
        return Check(name, "UNVERIFIED", f"the backlog did not read: {exc}")
    if not history:
        return Check(name, "UNVERIFIED", "the compile has recorded no backlog yet (it records one each night)")
    last = history[-1]
    sentence = dreaming_budget.behind_sentence(history)
    if sentence:
        why = "; ".join(dreaming_budget.falling_behind(history))
        return Check(name, "WARN", f"{sentence} ({why}); as of {last.get('day')}. "
                                   f"Raise `{dreaming_budget.CONFIG_KEY}` to catch up faster")
    return Check(name, "OK", f"{int(last.get('waiting') or 0)} slice(s) waiting, none deferred by the budget "
                             f"(as of {last.get('day')})")


def check_antigravity_digests(*, engine_dir: Optional[Path] = None) -> Check:
    """Did the lesson compile's Antigravity half work, the last night it tried
    (task 235)? A failed half no longer fails the job, so that it cannot park
    the Claude half with it, and the job's own row stays OK through it: this
    row is where the failure shows. Reported, never repaired."""
    name = "antigravity-digests"
    try:
        _skill_dir()
        import lesson_compile  # noqa: PLC0415
        import morning_note  # noqa: PLC0415
        if engine_dir is None:
            import engine_state  # noqa: PLC0415
            engine_dir = engine_state.engine_state_dir()
        streak = lesson_compile.agy_failed_nights(morning_note.lesson_runs(Path(engine_dir)))
    except Exception as exc:  # noqa: BLE001 — a doctor row reports, never raises
        return Check(name, "UNVERIFIED", f"the compile's run records did not read: {exc}")
    n = streak["nights"]
    if n:
        return Check(name, "WARN", f"failed {n} night{'s' if n != 1 else ''} in a row since "
                                   f"{streak['since']}: {streak['reason']}")
    if streak["last_digest"]:
        return Check(name, "OK", f"last digested on {streak['last_digest']}")
    return Check(name, "UNVERIFIED", "no Antigravity digest on record yet")


def check_memory_reached_model(*, file: Optional[Path] = None, now: Optional[float] = None) -> Check:
    """Did memory reach the model? (task 230; the unhobbling audit's finding U28.)

    The recall and always-load hooks write one row each time they print
    (`hook_delivery.py`). Over the last 24 hours this reports the sessions that
    got recall, the injections sent, any output the clamp cut and any over the
    host's 10,000-character limit, and says WARN when output was cut or went
    over, or no memory reached any session on a day with sessions. UNVERIFIED
    when the counter has no rows to read, which is the case until the release
    that carries it is installed. Reported, never repaired."""
    name = "memory-reached-model"
    try:
        _skill_dir()
        import hook_delivery  # noqa: PLC0415
        rows = hook_delivery.read(now=now, hours=24, file=file)
        status, detail = hook_delivery.grade(rows)
    except Exception as exc:  # noqa: BLE001 — a doctor row reports, never raises
        return Check(name, "UNVERIFIED", f"the hook-delivery record did not read: {exc}")
    return Check(name, status, detail)


def check_cross_review_fallback_rate(*, repos: Optional[list] = None, projects_dir: Optional[Path] = None,
                                     now: Optional[float] = None) -> Check:
    """How often cross-review fell back to a same-model reviewer (task 230; finding U16).

    Counts `CROSS-REVIEW-DEGRADED` across the newest ten loop records of the
    last seven days in every registered repo, and says WARN at or above the
    pre-fix baseline, 21 of 38 (task 225, plan step 9). `repos` and
    `projects_dir` are injectable for tests; production reads the repo registry
    and the vault's projects space."""
    name = "cross-review-fallback-rate"
    try:
        _skill_dir()
        import cross_review_rate  # noqa: PLC0415
        if repos is None:
            repos = cross_review_rate.registry_repos()
        if projects_dir is None:
            import harness_memory as hm  # noqa: PLC0415
            mem_root = hm.memory_root()
            projects_dir = hm._root_projects_dir(Path(mem_root)) if mem_root is not None else None
        status, detail = cross_review_rate.measure(repos=repos, projects_dir=projects_dir, now=now)
    except Exception as exc:  # noqa: BLE001 — a doctor row reports, never raises
        return Check(name, "UNVERIFIED", f"the loop records did not read: {exc}")
    return Check(name, status, detail)


def check_model_release_watch(*, state_dir: Optional[Path] = None, now: Optional[float] = None) -> Check:
    """Can the daily model-release check read its two sources? (task 230; decision D14.)

    The job `model-release-watch` reads `agy models` and Anthropic's public
    models page. This row is how an unreadable source shows: UNVERIFIED, never a
    failure, because a missed read only delays a reminder. OK says what is known
    and what is waiting on the operator."""
    name = "model-release-watch"
    try:
        _skill_dir()
        import model_release_watch as mrw  # noqa: PLC0415
        state_dir = Path(state_dir) if state_dir else mrw.default_state_dir()
        status = mrw.read_status(state_dir)
        seen = mrw.read_seen(state_dir)
    except Exception as exc:  # noqa: BLE001
        return Check(name, "UNVERIFIED", f"the release record did not read: {exc}")
    if not status:
        return Check(name, "UNVERIFIED", "the check has not run yet (it runs once a day; register the "
                                         "`model-release-watch` job to start it)")
    bad = [f"{p}: {status[p].get('error') or 'unreadable'}" for p in mrw.PROVIDERS
           if isinstance(status.get(p), dict) and not status[p].get("ok", True)]
    note = [f"{p}: {status[p]['error']}" for p in mrw.PROVIDERS
            if isinstance(status.get(p), dict) and status[p].get("ok", True) and status[p].get("error")]
    known = ", ".join(f"{len(seen.get(p, {}).get('models', {}))} {p}" for p in mrw.PROVIDERS)
    if bad:
        return Check(name, "UNVERIFIED", "a source could not be read, so a new model there would go "
                                         "unnoticed: " + "; ".join(bad))
    if note:
        return Check(name, "UNVERIFIED", "; ".join(note))
    now_dt = time.time() if now is None else now
    stamps = [status[p].get("at") for p in mrw.PROVIDERS if isinstance(status.get(p), dict)]
    try:
        last = max(datetime.fromisoformat(s).timestamp() for s in stamps if s)
    except (ValueError, TypeError):
        last = None
    if last is not None and now_dt - last > 3 * 86400:
        return Check(name, "UNVERIFIED", f"the check last ran {int((now_dt - last) // 86400)} days ago "
                                         "(it should run daily)")
    waiting = len(mrw.read_releases(state_dir))
    return Check(name, "OK", f"both sources read; {known} models known; {waiting} release(s) recorded")


def check_vault_worktrees(*, vault: Optional[Path] = None) -> Check:
    """Whether a git worktree has got into the vault.

    On 2026-10-02 a background-task chip opened from a session in the vault
    made a worktree there. Drive uploaded it file by file, and the desktop app
    left `extensions.worktreeConfig` in the vault repository's config. The
    daemon's git library refuses that extension, so the daemon stopped
    committing on its next restart, a day later (#859). The vault-worktree-guard
    hook refuses the tool calls that make one. This row catches what came by a
    route no hook reaches, before the next restart rather than after it.

    Fails on any of three signs: the vault repository lists a worktree besides
    its main working tree, a `.claude/worktrees/` folder under the vault root
    holds something, or the repository's config carries an `extensions.` key.
    The empty folder at the vault root, left from 2026-08-16, is not a sign.
    Reported, never repaired: the doctor is read-only.
    """
    name = "vault-worktrees"
    try:
        if vault is None:
            import harness_memory as hm  # noqa: PLC0415
            vault = hm.vault_path()
            if vault is None:
                return Check(name, "UNVERIFIED", "no vault configured on this machine")
        sys.path.insert(0, str(repo_root() / "harness" / "skills" / "memory" / "scripts"))
        import vault_worktrees as vault_worktrees_mod  # noqa: PLC0415
    except Exception as exc:  # noqa: BLE001 — a doctor row reports, never raises
        return Check(name, "UNVERIFIED", f"the vault did not resolve: {exc}")
    report = vault_worktrees_mod.inspect(Path(vault))
    signs = vault_worktrees_mod.describe(report)
    if signs:
        remedy = ("archive the session that owns it in the desktop app, so the app's own cleanup "
                  "restores the config; after a raw `git worktree remove`, unset the key by hand")
        if any(prunable for _path, prunable in report.worktrees):
            remedy += "; `git worktree prune` removes the records of worktrees already gone"
        return Check(name, "FAIL", f"in {report.vault}: " + "; ".join(signs) + f" — {remedy}")
    if report.unverified:
        return Check(name, "UNVERIFIED", f"{report.vault}: " + "; ".join(report.unverified))
    return Check(name, "OK", f"no worktree in {report.vault}: git lists only the main working tree, "
                             "no `.claude/worktrees/` under it holds anything, and its config has no "
                             "`extensions.` key")


# ── the release every hook, skill and job runs (task 211) ───
def _git_out(repo: Path, *args: str) -> "tuple[int, str]":
    try:
        r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True,
                           text=True, timeout=30)
    except (OSError, subprocess.SubprocessError) as e:
        return 1, str(e)
    return r.returncode, r.stdout.strip()


def check_install_release(env: "Optional[dict]" = None, home: Optional[Path] = None) -> Check:
    """Which agentm every hook, skill and scheduled job runs, and its version.

    Task 211 replaced `install-head`, which asked whether the primary clone had
    the code that shipped: the clone was the installation then. Nothing runs
    from a clone now. The tree is `AGENTM_HOME` when set, else the installed
    release at `~/.local/share/agentm/current` — the lookup the hooks use
    (`harness/hooks/lib/locate_agentm.py`) — and its VERSION file names the
    release and the commit it was built from. Reported, never repaired.
    """
    env = os.environ if env is None else env
    named = env.get("AGENTM_HOME") or ""
    tree = (Path(named).expanduser() if named
            else (home if home is not None else Path.home()) / ".local" / "share" / "agentm" / "current")
    try:
        fields = (tree / "VERSION").read_text(encoding="utf-8").split()
    except OSError:
        fields = []
    if fields:
        built = f", built from {fields[1][:8]}" if len(fields) > 1 else ""
        return Check("install-release", "OK", f"{fields[0]}{built} — {tree}")
    if named:
        if (tree / "scripts" / "harness_memory.py").is_file():
            return Check("install-release", "OK",
                         f"a working copy named by AGENTM_HOME ({tree}); it has no VERSION")
        return Check("install-release", "FAIL",
                     f"AGENTM_HOME names {tree}, which is not an agentm tree — the hooks run nothing")
    return Check("install-release", "FAIL",
                 f"no release installed at {tree} — the hooks run nothing; run agentm-update")


def _daemon_binary(explicit: "Path | None" = None) -> "Path | None":
    """The binary the machine actually runs, or None when there is none.

    `install.sh` puts it on the PATH, so `which` is the honest answer; the
    `~/.local/bin` fallback is where every deploy runbook in this repo writes
    it when the PATH is not the caller's.
    """
    if explicit is not None:
        return explicit if explicit.is_file() else None
    found = shutil.which("agentmd")
    if found:
        return Path(found)
    fallback = Path.home() / ".local" / "bin" / "agentmd"
    return fallback if fallback.is_file() else None


_GO_DURATION_PART = re.compile(r"([0-9]*\.?[0-9]+)(ns|us|\u00b5s|ms|s|m|h)")
_GO_DURATION_UNITS = {"ns": 1e-9, "us": 1e-6, "\u00b5s": 1e-6, "ms": 1e-3,
                      "s": 1.0, "m": 60.0, "h": 3600.0}


def _parse_go_duration(text: str) -> "float | None":
    """Seconds from a Go duration string, or None when it is not one.

    Go prints what it has: `800ms` for a daemon that just started, `20m15s`
    after a while, `3h4m5s` after longer. Every part must be consumed — a
    parser that sums the parts it recognizes and ignores the rest reads
    `nonsense` as zero seconds, which this row would take for a daemon that
    started this instant.
    """
    raw = (text or "").strip()
    if not raw:
        return None
    if raw == "0":
        return 0.0
    parts = list(_GO_DURATION_PART.finditer(raw))
    if not parts or "".join(m.group(0) for m in parts) != raw:
        return None
    return sum(float(m.group(1)) * _GO_DURATION_UNITS[m.group(2)] for m in parts)


def check_install_binary(
    repo: "Path | None" = None, *, binary: "Path | None" = None,
    now: "float | None" = None, uptime_seconds: "float | None" = None,
) -> Check:
    """Whether the daemon the machine is running is the daemon that shipped.

    Until task 211 `install-head` asked whether this clone had the code. That was
    the whole answer for the Python half, because `~/.claude/hooks` and
    `~/.claude/skills` are symlinks into this clone: a fast-forward makes them
    live with no build step. The Go half does not work that way. The binary at
    `~/.local/bin/agentmd` only changes when somebody rebuilds it, so a commit
    that touches both `daemon/` and `harness/` half-deploys, and nothing said
    so until a human noticed.

    It has been noticed three times. Plan 03 of agentm-vault merged Go changes
    on 2026-09-10 and the resident binary stayed two days stale. PR #599
    renamed `MEMORY_VAULT_PATH` to `MEMORY_ROOT` across `config.go` and six
    hook scripts; somebody fast-forwarded this clone, and the live hooks
    exported a name the running daemon could not read. Each catch was somebody
    remembering to look.

    Two questions, because there are two ways to be behind:

      * **The binary predates the source.** The newest commit touching
        `daemon/` is newer than the file's own mtime, so a rebuild is owed.
      * **The process predates the binary.** Somebody rebuilt and did not
        restart, so the file on disk is current and the resident process is
        not. `agentmd status` prints full OK health from the old process in
        that state, because the client is new and the server kept its inode;
        the uptime is the only tell.

    mtime is a proxy and this row says so rather than pretending otherwise: a
    rebuild from a stale checkout carries a fresh mtime and old code. The row
    catches the failure that keeps happening, and the detail names the check
    that settles it — grep the binary for a string literal the commit added,
    taken from a production file, since literals in `_test.go` are never
    compiled in.

    Reported, never repaired, like every row here. Rebuilding somebody's
    daemon out from under them is not a diagnosis.
    """
    repo = repo if repo is not None else repo_root()
    name = "install-binary"

    path = _daemon_binary(binary)
    if path is None:
        return Check(name, "UNVERIFIED",
                     "no `agentmd` on PATH or at ~/.local/bin — nothing is installed to compare")
    if not (repo / "daemon").is_dir():
        return Check(name, "UNVERIFIED", f"no daemon/ tree at {repo} — nothing to compare against")

    rc, when = _git_out(repo, "log", "-1", "--format=%ct", "--", "daemon")
    if rc != 0 or not when.strip().isdigit():
        return Check(name, "UNVERIFIED",
                     "no commit touching daemon/ is reachable from HEAD")
    newest = int(when.strip())
    try:
        built = path.stat().st_mtime
    except OSError as e:
        return Check(name, "UNVERIFIED", f"{path} unreadable ({e})")

    notes = []
    if newest > built:
        rc_c, count = _git_out(repo, "rev-list", "--count", f"--since=@{int(built)}", "HEAD", "--", "daemon")
        n = count.strip() if rc_c == 0 and count.strip() else "?"
        notes.append(
            f"{path.name} was built before the newest daemon/ commit — {n} commit(s) "
            "touching daemon/ land after it, so the running daemon is older than this "
            "checkout; rebuild both binaries and `launchctl kickstart -k`")

    # The process half. Absent uptime is not a failure: the daemon may simply
    # be down, which other rows own.
    seconds = uptime_seconds
    if seconds is None:
        seconds = _daemon_uptime_seconds(path)
    if seconds is not None:
        moment = (now if now is not None else time.time()) - seconds
        if built > moment:
            notes.append(
                f"{path.name} on disk is newer than the running process (up {int(seconds)}s) — "
                "a rebuild without a restart; `agentmd status` reports the old process as healthy")

    if notes:
        return Check(name, "WARN", " · ".join(notes))
    return Check(name, "OK",
                 f"{path.name} is no older than the newest daemon/ commit, and the "
                 "running process is no older than it")


def _daemon_uptime_seconds(binary: Path) -> "float | None":
    """The resident daemon's uptime, or None when it cannot be asked."""
    payload = _daemon_status(binary)
    return _parse_go_duration(str(payload.get("uptime") or "")) if payload is not None else None


def _daemon_status(binary: Path) -> "dict | None":
    """The resident daemon's `status --json` payload, or None when it cannot be
    asked."""
    try:
        proc = subprocess.run([str(binary), "status", "--json"],
                              capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    try:
        payload = json.loads(proc.stdout or "{}")
    except json.JSONDecodeError:
        return None
    return payload if isinstance(payload, dict) and payload else None


def check_daemon_commits(*, binary: "Path | None" = None, status: "dict | None" = None) -> Check:
    """Whether the resident daemon is committing the vault.

    On 2026-10-04 the daemon failed every commit cycle from 00:32 to 11:30. The
    vault kept changing, the index kept up, and 214 paths reached neither
    history nor the backup. The only trace was a warning line every five
    minutes in a log nobody was reading, and the backup job logged "already
    current" twice because nothing new had been committed. The daemon now
    counts its run of failed cycles in `health.git.commit_failures` and pages
    as `commit-stalled` after half an hour. This row fails as soon as the run
    is longer than zero, so a doctor run catches it before the page does.

    Reported, never repaired. The remedy depends on the cause, and the last
    error names it.
    """
    name = "daemon-commits"
    if status is None:
        path = _daemon_binary(binary)
        if path is None:
            return Check(name, "UNVERIFIED", "no `agentmd` on PATH or at ~/.local/bin — nothing to ask")
        status = _daemon_status(path)
    if status is None:
        return Check(name, "UNVERIFIED",
                     "`agentmd status --json` did not answer — the daemon may be down, "
                     "which the liveness rows own")
    git_block = (status.get("health") or {}).get("git") or {}
    if git_block.get("state") not in (None, "healthy"):
        return Check(name, "UNVERIFIED",
                     f"git is {git_block.get('state')}: {git_block.get('detail') or 'no detail'} "
                     "— the daemon attempts no commits")
    failures = git_block.get("commit_failures")
    if failures is None:
        return Check(name, "UNVERIFIED",
                     "the running daemon does not report commit_failures — it predates "
                     "the commit-stall report (task 188); rebuild and restart it")
    if not isinstance(failures, int) or isinstance(failures, bool) or failures < 0:
        return Check(name, "UNVERIFIED", f"commit_failures is not a count: {failures!r}")
    if failures > 0:
        return Check(name, "FAIL",
                     f"{failures} commit cycle(s) in a row have failed since "
                     f"{git_block.get('first_commit_failure') or 'an unknown time'}: "
                     f"{git_block.get('last_commit_error') or 'no error recorded'} — vault "
                     "changes are not reaching history or the backup; the daemon log has every attempt")
    return Check(name, "OK", "the daemon's last commit cycle succeeded (0 failures in a row)")


def check_backup_push(*, binary: "Path | None" = None, status: "dict | None" = None) -> Check:
    """How long ago the vault backup last pushed, and whether it is behind.

    The backup is `vault-backup-push`, run every four hours by the
    `com.agentm.vault-backup` launchd job, fast-forwarding the vault's git
    backup remote. With one live backup leg a dead push is zero redundancy,
    and a stale remote looks just like a current one (#818). The daemon reads
    the push from the vault repository itself, the remote-tracking ref the
    push moves and that ref's reflog, and reports it as `health.backup`. This
    row says what the daemon says: FAIL once the job's last two runs failed
    with commits waiting, or a commit has waited past three of its runs, with
    the reason the daemon read from the job's own log (task 198); OK
    otherwise, with the last push's age and the last run either way.

    Reported, never repaired.
    """
    name = "backup-push"
    if status is None:
        path = _daemon_binary(binary)
        if path is None:
            return Check(name, "UNVERIFIED", "no `agentmd` on PATH or at ~/.local/bin — nothing to ask")
        status = _daemon_status(path)
    if status is None:
        return Check(name, "UNVERIFIED",
                     "`agentmd status --json` did not answer — the daemon may be down, "
                     "which the liveness rows own")
    block = (status.get("health") or {}).get("backup")
    if not isinstance(block, dict) or "state" not in block:
        return Check(name, "UNVERIFIED",
                     "the running daemon does not report the backup — it predates the "
                     "last-push row (task 194); rebuild and restart it")
    state = block.get("state")
    remote = block.get("remote") or "the backup remote"
    # `last_push_age` is omitted at zero (a push stamped ahead of the clock).
    last = (f"last push {block.get('last_push_age') or '0s'} ago" if block.get("last_push_at")
            else "no push recorded")
    pending = block.get("pending") or 0
    waiting = (f"{pending} commit(s) waiting, the oldest {block.get('oldest_pending_age')}"
               if pending else "nothing waiting")
    if state == "none":
        return Check(name, "UNVERIFIED", "the vault repository has no backup remote configured")
    if state == "unknown":
        return Check(name, "UNVERIFIED",
                     f"{remote}: {last}; the repository could not be read: {block.get('detail') or 'no detail'}")
    if state == "stale":
        # An older daemon gives no reason.
        why = block.get("reason") or "the job's log says why"
        return Check(name, "FAIL", f"{remote}: {last}, {waiting} — {why}")
    ran = f"; last run: {block['last_run']}" if block.get("last_run") else ""
    return Check(name, "OK", f"{remote}: {last}, {waiting}{ran}")


# ── composition ───────────────────────────────────────────────────────────
def run_inventory(
    repo: Optional[Path] = None, *, state_root: Optional[Path] = None,
    telemetry_root: Optional[Path] = None,
    install_prefix: Optional[Path] = None,
) -> list:
    repo = repo if repo is not None else repo_root()
    checks = [
        check_stop_hook_wired(repo, telemetry_root=telemetry_root),
        check_git_hook_installed(
            repo, "commit-msg",
            note="see crickets src/developer-safety/hooks/commit-msg-gate/hook.md",
        ),
        check_git_hook_installed(
            repo, "prepare-commit-msg",
            note="see crickets src/developer-safety/hooks/coauthor-guard/hook.md",
        ),
    ]
    checks.append(check_install_release())
    checks.append(check_install_binary(repo))
    checks.append(check_daemon_commits())
    checks.append(check_backup_push())
    checks.append(check_runner_cycle(state_root=state_root))
    checks.append(check_claude_login())
    checks.append(check_cross_review_logins())
    for job_name in job_names(repo):
        checks.append(check_runner_job(repo, job_name, state_root=state_root))
    for job_name, keys_label in _JOB_CONFIG_CHECKS:
        checks.append(check_job_config(repo, job_name, keys_label, install_prefix=install_prefix))
    checks.append(check_unattended_merge_gate(repo))
    checks.append(check_memory_hook_interpreter(repo))
    checks.append(check_storage_rules())
    checks.extend(check_payload_copies())
    for config_path, label in project_json_configs(repo):
        checks.append(check_project_json_pointers(config_path, label))
    checks.append(check_harness_dirs())
    checks.append(check_vault_worktrees())
    checks.append(check_dreaming_backlog())
    checks.append(check_antigravity_digests())
    checks.append(check_memory_reached_model())
    checks.append(check_cross_review_fallback_rate())
    checks.append(check_model_release_watch())
    crickets_check = check_crickets_sibling()
    checks.append(crickets_check)
    crickets_root = find_crickets_root()
    checks.append(check_cross_review_visible_degradation(crickets_root))
    checks.append(check_crickets_coordination_suite(crickets_root))
    return checks


def summarize(checks: list) -> dict:
    counts = {s: 0 for s in _VALID_STATUSES}
    for c in checks:
        counts[c.status] = counts.get(c.status, 0) + 1
    return counts


def render_text(checks: list) -> str:
    counts = summarize(checks)
    width = max((len(c.name) for c in checks), default=0)
    lines = ["machinery doctor:"]
    for c in checks:
        fired = ""
        if c.last_fired is not None:
            fired = " (last fired " + datetime.fromtimestamp(c.last_fired, tz=timezone.utc).strftime("%Y-%m-%d %H:%MZ") + ")"
        owner = f" [owner: {c.owner}]" if c.owner else ""
        lines.append(f"  [{c.status:<10}] {c.name:<{width}}  {c.detail}{fired}{owner}")
    lines.append("")
    lines.append(
        f"summary: {counts['OK']} OK, {counts['WARN']} WARN, "
        f"{counts['FAIL']} FAIL, {counts['UNVERIFIED']} UNVERIFIED"
    )
    return "\n".join(lines) + "\n"


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="machinery_doctor", description="Per-machine liveness check over agentm's operational machinery.",
    )
    p.add_argument("--format", choices=("text", "json"), default="text")
    p.add_argument("--repo", default=None, help="repo root override (default: this script's own repo)")
    return p


def main(argv: Optional[list] = None) -> int:
    args = _build_parser().parse_args(argv if argv is not None else sys.argv[1:])
    repo = Path(args.repo).resolve() if args.repo else repo_root()
    checks = run_inventory(repo)
    if args.format == "json":
        print(json.dumps({"checks": [c.to_dict() for c in checks], "summary": summarize(checks)}, indent=2))
    else:
        print(render_text(checks), end="")
    # Advisory, like vault_lint.py and doctor's own contract — never fails
    # a build on its own; FAIL rows are visible in the output, not in the
    # exit code, since this composes into /doctor's own reporting rather
    # than gating anything by itself.
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
