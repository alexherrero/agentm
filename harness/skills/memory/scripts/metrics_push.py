#!/usr/bin/env python3
"""Push AgentM's numbers to a metrics door (agentm task 212, step 4).

Once a night the runner runs this job. It reads a fixed set of numbers from
the memory daemon's status and the runner's own records, adds them to a local
queue with the time they were read, and sends the queue to the door: an
InfluxDB v2 write endpoint that takes line protocol with a token (Telegraf's
`influxdb_v2_listener`, for one). What it cannot send stays in the
queue and goes with the next run, each number with its original time, so a
night spent away from the network arrives later as that night.

Only numbers leave. Every line is `agentm <name>=<number> <seconds>`, the name
from `NAMES` below and nothing else: no tags, no text, no paths, titles or
addresses. A name not on the list or a value that is not a finite number is
refused when it is queued, and checked again before it is sent, so a queue
edited by hand carries nothing else out either.

Everything personal is configuration, under `plugins.autonomy.metrics` in
`.agentm-config.json`:

    "plugins.autonomy.metrics": {
        "url": "http://<host>:<port>",        the door; reach it over a private
                                              network, such as a tailnet name
        "keychain_item": "<service name>",    a macOS keychain generic password
        "keychain_account": "<account>"       optional
    }

With no `url` or no `keychain_item` it does nothing at all: it reads nothing,
queues nothing, sends nothing, and exits 0. The token is read from the keychain
inside the run that sends, put straight into the request's header, and never
printed, logged or kept.

Exit codes: 0 when the queue was sent, when it is kept because the door was out
of reach or busy (an offline night is normal), when nothing is configured, or
when another run holds the queue. 1 when the door refuses the token or a batch,
gives no HTTP answer, or when the keychain has no token: an opt-in that stops
working must be noticed. A batch the door refuses as malformed (400, 413) is set
aside in `metrics-queue.rejected.jsonl` beside the queue, so it cannot hold up
the numbers behind it, and kept there for a person to look at.

    python3 metrics_push.py              read, queue and send
    python3 metrics_push.py --dry-run    print the lines it would queue; no
                                         queue, no keychain, no network
    python3 metrics_push.py --send-only  send what is queued, read nothing new
"""
from __future__ import annotations

import argparse
import contextlib
import http.client
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterable, Optional

CONFIG_KEY = "plugins.autonomy.metrics"
MEASUREMENT = "agentm"
QUEUE_NAME = "metrics-queue.jsonl"
REJECTED_NAME = "metrics-queue.rejected.jsonl"
LOCK_NAME = "metrics-queue.lock"

# The jobs AgentM ships, by name. A job outside this list is counted and never
# named: a job a person wrote for themselves may be called anything.
# `scripts/test_metrics_push.py` holds it to `templates/jobs/`.
JOBS = frozenset({
    "agentmwatch", "canary", "capture-ingest-sweep", "card-grades", "corpus-scorecard", "crystallize-weekly",
    "docs-drift", "dream", "dreaming", "dreaming-check", "dreaming-check-before", "dreaming-lessons", "enrich-nightly",
    "field-brief-weekly", "health-pass", "judge-ideas-nightly", "machinery-doctor", "metrics-push",
    "model-release-watch", "morning-note", "observability-aggregator", "observability-digest-3day",
    "observability-digest-monthly", "observability-digest-weekly", "observability-email-daily",
    "observability-notify-daily", "online-recall-nightly", "proof-drills", "proof-page", "restated-nightly",
    "retrieval-gate-nightly", "urgent-lane", "vault-lint", "weekly-email", "weekly-report",
})


def missed_name(job: str) -> str:
    """The number that says when a job's newest missed run was due."""
    return "missed_at_" + job.replace("-", "_")


# The only names that may leave this machine. The door files each as
# `agentm_<name>` with the door's own `source` tag. Times are epoch seconds.
NAMES = frozenset({
    # the memory daemon (`agentmd status --json`)
    "daemon_up",              # 1 when it answered, else 0 and nothing below
    "health_alerts",          # red alerts raised now
    "unfiled",                # captures waiting to be filed
    "refused_captures",       # captures the storage contract refused
    "refused_cards",          # cards that stand refused at the filing pass
    "index_documents",
    "index_errors",
    "index_fresh",            # 1 or 0
    "embedder_stale",         # notes whose vectors are out of date
    "commit_failures",
    "backup_pending",         # commits the backup remote lacks
    "backup_last_push_at",
    "probe_ok",               # 1 or 0
    "probe_at",
    # the runner's records
    "runner_last_cycle_at",
    "runner_jobs_loaded",
    "runner_jobs_refused",
    "runner_jobs_failed",     # jobs whose last run exited non-zero
    "runner_missed_7d",       # missed runs recorded in the last 7 days
    # recall in sessions (recall_row.py, from the sorter's nightly records)
    "recall_nights_7d",       # nights in the last 7 with a usable record
    "recall_bad_nights_7d",   # nights the compile ran with no record, or one unreadable
    "recall_missed_7d",       # left out, never 0, when a night is bad
    "recall_given_unused_7d",
    "recall_unknown_7d",
    # crickets on the last full day (crickets_row.py). A count is left out,
    # never 0, when its records can't be read or crickets wasn't used
    "crickets_used_1d",       # 1 or 0
    "crickets_unreadable_1d",  # records that couldn't be read
    "hook_runs_1d",           # every hook a session recorded, not crickets' alone
    "hook_failed_1d",
    "hook_refused_1d",
    "done_check_passed_1d",
    "done_check_needs_work_1d",
    "review_findings_1d",
    "review_findings_real_1d",
    "doctor_ok",              # the machinery doctor's last daily result
    "doctor_warn",
    "doctor_fail",
    "doctor_unverified",
    "doctor_at",
    # the proof page (scripts/health/proof_page.py), hourly. A state is 0 PROVEN,
    # 1 UNCHECKED, 2 STALE or 3 FAILED; `_at` is when its evidence is from and
    # `_until` when that stops counting, past which it reads STALE
    *(f"proof_{row}_{part}" for part in ("state", "at", "until")
      for row in ("jobs", "capture", "card_shape", "card_quality", "dreaming", "search", "recall", "crickets")),
    "cards_new_good",         # last night's grades, left out when there are none
    "cards_new_graded",
    "cards_older_true",
    "cards_older_graded",
    "dreaming_lost",          # cards dreaming lost last night
    *(missed_name(job) for job in JOBS),  # when it was due, for 7 days
    "missed_other",           # missed runs of jobs not on the list above
    "checks_stopped",         # nightly checks the spending cap stopped
    "checks_spent_usd",
    "checks_cap_usd",
    *(f"drill_{key}_state" for key in ("dead_daemon", "lapsed_login", "missed_night", "lost_card",
                                       "stale_index", "refused_hook")),
    "drills_at",
    # the pusher itself
    "push_queued",            # numbers waiting when this run started
})

# Queued times must fall between 2000 and 2100: a time past that would not fit
# the door's nanoseconds, and the door would refuse its whole batch.
MIN_TS = int(datetime(2000, 1, 1, tzinfo=timezone.utc).timestamp())
MAX_TS = int(datetime(2100, 1, 1, tzinfo=timezone.utc).timestamp())

# The door refuses a body over 1 MiB or more than 5,000 numbers; a batch stays
# well under both. A queue past MAX_QUEUE drops its oldest numbers first.
BATCH = 1000
MAX_QUEUE = 100_000  # about three months of the proof page's hourly numbers
_TIMEOUT = 20
_LINE = re.compile(r"^agentm ([a-z0-9_]+)=(-?[0-9.]+(?:e[+-]?[0-9]+)?) ([0-9]+)$")


class Refused(ValueError):
    """A number that may not leave: an unlisted name, or a value or time that is
    not a number."""


# ── configuration ────────────────────────────────────────────────────────────

def _install_prefix() -> Path:
    return Path(os.environ.get("AGENTM_INSTALL_PREFIX") or (Path.home() / ".claude"))


def load_config(install_prefix: Optional[Path] = None) -> dict:
    p = (install_prefix or _install_prefix()) / ".agentm-config.json"
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    cfg = data.get(CONFIG_KEY) if isinstance(data, dict) else None
    return cfg if isinstance(cfg, dict) else {}


def configured(cfg: dict) -> bool:
    url, item = cfg.get("url"), cfg.get("keychain_item")
    if not (isinstance(url, str) and url.strip() and isinstance(item, str) and item.strip()):
        return False
    return urllib.parse.urlsplit(url.strip()).scheme in ("http", "https")


def write_url(cfg: dict) -> str:
    return cfg["url"].strip().rstrip("/") + "/api/v2/write?" + urllib.parse.urlencode(
        {"bucket": MEASUREMENT, "precision": "s"})


def default_runner_state() -> Path:
    """`$AGENTM_RUNNER_HOME/state`, else `~/.agentm/runner/state` — the rule the
    runner's own `state.default_state_root` follows, kept as a copy because the
    skill's scripts stand alone once installed (as morning_note's is)."""
    env = os.environ.get("AGENTM_RUNNER_HOME")
    home = Path(env).expanduser() if env else Path.home() / ".agentm" / "runner"
    return home / "state"


# ── the line ─────────────────────────────────────────────────────────────────

def check(name, value, ts) -> tuple:
    """The one gate every number passes, on the way into the queue and again on
    the way out. Returns (name, float value, int seconds) or raises Refused."""
    if not isinstance(name, str) or name not in NAMES:
        raise Refused(f"not a listed name: {name!r}"[:80])
    if isinstance(value, bool):
        value = int(value)
    if not isinstance(value, (int, float)):
        raise Refused(f"{name}: the value is not a number")
    try:
        value = float(value)
    except OverflowError:
        raise Refused(f"{name}: the value is too large") from None
    if not math.isfinite(value):
        raise Refused(f"{name}: the value is not a finite number")
    if isinstance(ts, bool) or not isinstance(ts, int) or not MIN_TS <= ts <= MAX_TS:
        raise Refused(f"{name}: the time is not epoch seconds between 2000 and 2100")
    return name, value, ts


def line(name, value, ts) -> str:
    name, value, ts = check(name, value, ts)
    out = f"{MEASUREMENT} {name}={value!r} {ts}"
    if not _LINE.match(out):  # inf and nan are refused above; this is the backstop
        raise Refused(f"{name}: the line would not be numbers only")
    return out


# ── reading the numbers ──────────────────────────────────────────────────────

def _agentmd_status() -> dict:
    argv = [os.environ.get("AGENTMD", "agentmd"), "status", "--json"]
    proc = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", timeout=60)
    if proc.returncode != 0:
        raise RuntimeError(f"agentmd status exited {proc.returncode}")
    data = json.loads(proc.stdout)
    if not isinstance(data, dict):
        raise RuntimeError("agentmd status gave no object")
    return data


def _epoch(stamp) -> Optional[float]:
    if not isinstance(stamp, str) or not stamp.strip():
        return None
    try:
        dt = datetime.fromisoformat(stamp.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None or dt.year < 2000:
        return None
    return dt.timestamp()


def _num(v) -> Optional[float]:
    if isinstance(v, bool):
        return int(v)
    if isinstance(v, (int, float)) and math.isfinite(v):
        return v
    return None


def _read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def daemon_numbers(ask: Callable[[], dict]) -> dict:
    try:
        status = ask()
    except Exception:
        return {"daemon_up": 0}
    h = status.get("health") if isinstance(status.get("health"), dict) else {}
    sub = lambda k: h.get(k) if isinstance(h.get(k), dict) else {}
    queue, index, emb, git, backup, probe = (sub(k) for k in ("queue", "index", "embedder", "git", "backup", "probe"))
    alerts = h.get("alerts")
    out = {
        "daemon_up": 1,
        "health_alerts": len(alerts) if isinstance(alerts, list) else None,
        "unfiled": _num(queue.get("unfiled")),
        "refused_captures": _num(sub("contract").get("refused_captures")),
        "refused_cards": _num(queue.get("refused")),
        "index_documents": _num(index.get("documents")),
        "index_errors": _num(index.get("errors")),
        "index_fresh": _num(index.get("fresh")),
        "embedder_stale": _num(emb.get("stale")),
        "commit_failures": _num(git.get("commit_failures")),
        "backup_pending": _num(backup.get("pending")),
        "backup_last_push_at": _epoch(backup.get("last_push_at")),
        "probe_ok": _num(probe.get("ok")),
        "probe_at": _epoch(probe.get("at")),
    }
    return {k: v for k, v in out.items() if v is not None}


def runner_numbers(state: Path, now: float) -> dict:
    out = {}
    last = _read_json(state / "last-cycle.json")
    if isinstance(last, dict):
        out["runner_last_cycle_at"] = _num(last.get("at"))
        out["runner_jobs_loaded"] = _num(last.get("loaded"))
        refused = last.get("refused")
        out["runner_jobs_refused"] = len(refused) if isinstance(refused, list) else None
        jobs = [o.get("job") for o in last.get("outcomes") or [] if isinstance(o, dict)]
        failed = 0
        for job in jobs:
            if isinstance(job, str) and re.fullmatch(r"[A-Za-z0-9._-]+", job):
                marker = _read_json(state / f"{job}.json")
                if isinstance(marker, dict) and marker.get("status") == "done" and marker.get("failed"):
                    failed += 1
        out["runner_jobs_failed"] = failed
    missed = _read_json(state / "missed-runs.json")
    if isinstance(missed, dict) and isinstance(missed.get("gaps"), list):
        week = now - 7 * 86400
        out["runner_missed_7d"] = sum(
            1 for g in missed["gaps"]
            if isinstance(g, dict) and isinstance(_num(g.get("due_at")), (int, float)) and g["due_at"] >= week)
    return {k: v for k, v in out.items() if v is not None}


def _gated(got: dict, now: float) -> dict:
    """A row's numbers, without any the gate refuses."""
    out = {}
    for name, value in got.items():
        try:
            check(name, value, int(now))
        except Refused:
            continue
        out[name] = value
    return out


def recall_numbers(now: float) -> dict:
    """The recall row's numbers. The row only reads files; anything it can't
    do leaves the recall numbers out and the rest of the push goes on."""
    try:
        import recall_row
        return _gated(recall_row.numbers(recall_row.row(now=now)), now)
    except Exception:
        return {}


def crickets_numbers(now: float) -> dict:
    """The crickets row's numbers, on the same terms as recall's."""
    try:
        import crickets_row
        return _gated(crickets_row.numbers(crickets_row.row(now=now)), now)
    except Exception:
        return {}


def collect(now: float, *, ask: Callable[[], dict] = _agentmd_status,
            state: Optional[Path] = None,
            recall: Callable[[float], dict] = recall_numbers,
            crickets: Callable[[float], dict] = crickets_numbers) -> dict:
    out = daemon_numbers(ask)
    out.update(runner_numbers(state or default_runner_state(), now))
    out.update(recall(now))
    out.update(crickets(now))
    return out


# ── the queue ────────────────────────────────────────────────────────────────

def read_queue(path: Path) -> tuple:
    """The queued numbers that still pass the gate, and how many did not."""
    good, bad = [], 0
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return good, bad
    for raw in text.splitlines():
        if not raw.strip():
            continue
        try:
            rec = json.loads(raw)
            good.append(check(rec.get("n"), rec.get("v"), rec.get("t")))
        except (ValueError, AttributeError, TypeError, OverflowError):
            bad += 1
    return good, bad


def _record(name, value, ts) -> str:
    return json.dumps({"n": name, "v": value, "t": ts}) + "\n"


def write_queue(path: Path, records: list) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.writelines(_record(*r) for r in records)
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def hold_queue(state: Path):
    """An exclusive lock on the queue for the whole run, or None when another
    run holds it. Where there is no fcntl the run goes unlocked."""
    try:
        import fcntl
    except ImportError:
        return object()
    state.mkdir(parents=True, exist_ok=True)
    f = open(state / LOCK_NAME, "a")
    try:
        fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return None
    return f


def enqueue(path: Path, numbers: dict, ts: int) -> tuple:
    """Add the numbers at one time. Every one is checked first, so one refused
    number queues nothing. Returns (records now queued, oldest dropped)."""
    new = [check(n, v, ts) for n, v in sorted(numbers.items())]
    records, _ = read_queue(path)
    records += new
    dropped = max(0, len(records) - MAX_QUEUE)
    records = records[dropped:]
    write_queue(path, records)
    return len(records), dropped


# ── sending ──────────────────────────────────────────────────────────────────

def keychain_token(cfg: dict) -> Optional[str]:
    """The token, from the macOS keychain. Read here and passed straight to the
    request; never printed, logged or kept."""
    if sys.platform != "darwin":
        return None
    argv = ["security", "find-generic-password", "-s", cfg["keychain_item"].strip()]
    account = cfg.get("keychain_account")
    if isinstance(account, str) and account.strip():
        argv += ["-a", account.strip()]
    argv.append("-w")
    try:
        proc = subprocess.run(argv, capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    tok = proc.stdout.strip() if proc.returncode == 0 else ""
    return tok or None


def http_post(url: str, body: bytes, token: str) -> Optional[int]:
    """POST one batch. The HTTP status, or None when the door could not be
    reached. Only http and https: the opener is built by hand, because the
    default one also opens file: URLs."""
    if urllib.parse.urlsplit(url).scheme not in ("http", "https"):
        return None
    opener = urllib.request.OpenerDirector()
    for handler in (urllib.request.HTTPHandler(), urllib.request.HTTPSHandler(),
                    urllib.request.HTTPDefaultErrorHandler(), urllib.request.HTTPErrorProcessor()):
        opener.add_handler(handler)
    req = urllib.request.Request(url, data=body, method="POST", headers={
        "Authorization": "Token " + token, "Content-Type": "text/plain; charset=utf-8"})
    try:
        with opener.open(req, timeout=_TIMEOUT) as resp:
            return resp.status
    except urllib.error.HTTPError as exc:
        return exc.code
    except (urllib.error.URLError, OSError):
        return None
    except (http.client.HTTPException, ValueError):
        # Something answered that is not HTTP, or the request could not be
        # written (a token that cannot go in a header). A fault, not a delay.
        return 0


def send(path: Path, url: str, token: str, post: Callable = http_post) -> tuple:
    """Send the queue oldest first, in batches, removing each batch the door
    took. A batch refused as malformed (400, 413) is set aside in the rejected
    file and the next one is tried; any other refusal stops the send.
    Returns (sent, kept, rejected, status of the last attempt or None)."""
    records, bad = read_queue(path)
    done, sent, rejected, status, last = 0, 0, 0, 204, None
    while done < len(records):
        batch = records[done:done + BATCH]
        body = ("\n".join(line(*r) for r in batch) + "\n").encode("utf-8")
        status = post(url, body, token)
        if status in (200, 204):
            sent += len(batch)
        elif status in (400, 413):
            with (path.parent / REJECTED_NAME).open("a", encoding="utf-8") as f:
                f.writelines(_record(*r) for r in batch)
            rejected += len(batch)
            last = status
        else:
            last = status
            break
        done += len(batch)
    if done or bad:
        write_queue(path, records[done:])
    return sent, len(records) - done, rejected, last


def _why(status: Optional[int]) -> str:
    if status is None:
        return "the door was out of reach"
    if status == 0:
        return "no HTTP answer, or the request could not be made"
    if status in (401, 403):
        return f"the door refused the token ({status})"
    if status == 429:
        return "the door is busy (429)"
    return f"the door answered {status}"


# ── the run ──────────────────────────────────────────────────────────────────

def _deliver(queue: Path, cfg: dict, token: Callable, post: Callable) -> int:
    """Send what is queued and say how it went. The exit code of a run."""
    tok = token(cfg)
    if not tok:
        print("metrics push: no token in the configured keychain item; the queue is kept")
        return 1
    sent, kept, rejected, status = send(queue, write_url(cfg), tok, post)
    del tok
    if rejected:
        print(f"metrics push: the door refused {rejected} as malformed ({status}); "
              f"set aside in {REJECTED_NAME}")
    if not kept:
        print(f"metrics push: sent {sent}; the queue is empty")
        return 1 if rejected else 0
    print(f"metrics push: sent {sent}, kept {kept}: {_why(status)}")
    if rejected:
        return 1
    return 0 if status is None or status == 429 or status >= 500 else 1


def push(numbers: dict, *, now: float, state: Optional[Path] = None, cfg: Optional[dict] = None,
         token: Callable[[dict], Optional[str]] = keychain_token, post: Callable = http_post) -> int:
    """Queue and send numbers another script read, on this script's terms: the
    same list, the same queue, the same door. With nothing configured it does
    nothing."""
    cfg = load_config() if cfg is None else cfg
    if not configured(cfg):
        return 0
    state = state or default_runner_state()
    held = hold_queue(state)
    if held is None:
        print("metrics push: another run holds the queue; these numbers are left out")
        return 0
    try:
        _, dropped = enqueue(state / QUEUE_NAME, _gated(numbers, now), int(now))
        if dropped:
            print(f"metrics push: the queue is full; the oldest {dropped} dropped")
        return _deliver(state / QUEUE_NAME, cfg, token, post)
    finally:
        if hasattr(held, "close"):
            held.close()


def main(argv: Optional[Iterable[str]] = None, *, now: Optional[float] = None,
         cfg: Optional[dict] = None, ask: Callable[[], dict] = _agentmd_status,
         state: Optional[Path] = None, token: Callable[[dict], Optional[str]] = keychain_token,
         post: Callable = http_post) -> int:
    ap = argparse.ArgumentParser(description="Push AgentM's numbers to the metrics door.")
    ap.add_argument("--dry-run", action="store_true",
                    help="print the lines it would queue; no queue, keychain or network")
    ap.add_argument("--send-only", action="store_true", help="send what is queued; read nothing new")
    args = ap.parse_args(list(argv) if argv is not None else None)

    cfg = load_config() if cfg is None else cfg
    if not configured(cfg):
        print(f"metrics push: not configured ({CONFIG_KEY}); nothing read, queued or sent")
        return 0
    now = time.time() if now is None else now
    state = state or default_runner_state()
    queue = state / QUEUE_NAME
    held = hold_queue(state)
    if held is None:
        print("metrics push: another run holds the queue; nothing done")
        return 0

    try:
        if not args.send_only:
            numbers = collect(now, ask=ask, state=state)
            waiting, _ = read_queue(queue)
            numbers["push_queued"] = len(waiting)
            if args.dry_run:
                for name, value in sorted(numbers.items()):
                    print(line(name, value, int(now)))
                return 0
            queued, dropped = enqueue(queue, numbers, int(now))
            print(f"metrics push: read {len(numbers)} numbers; {queued} queued"
                  + (f", the oldest {dropped} dropped" if dropped else ""))
        elif args.dry_run:
            waiting, _ = read_queue(queue)
            print(f"metrics push: {len(waiting)} queued; dry run, nothing sent")
            return 0

        return _deliver(queue, cfg, token, post)
    finally:
        if hasattr(held, "close"):
            held.close()


if __name__ == "__main__":
    sys.exit(main())
