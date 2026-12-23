#!/usr/bin/env python3
"""mail_drop.py — hand finished mail to another machine that sends it.

A laptop that sleeps is a poor mail server. With a mail drop configured, this
machine builds the weekly report and notices what is urgent, and an always-on
machine of the operator's does the sending: it mails the newest report on
Sunday, with its age, and an urgent message straight away (agentm task 212).

The hand-over is one SSH connection for one message. The key should be limited
on the other side to a single forced command, so it can drop a message off and
do nothing else. The command this side names is `report` or `urgent`, and the
message is one JSON object on stdin:

    report  {"format": 1, "kind": "report", "source": "agentm", "to": …,
             "built_at": <epoch seconds>, "subject": …, "text": …, "html": …}
    urgent  {"format": 1, "kind": "urgent", "source": "agentm", "to": …,
             "at": <epoch seconds>, "id": …, "key": …, "subject": …, "text": …}

The other side prints `accepted …` and exits 0, or prints `refused: <why>` and
exits 1. It reads nothing back to this one.

Everything personal is configuration, under `plugins.autonomy.mail_drop` in
`.agentm-config.json`:

    "plugins.autonomy.mail_drop": {
        "host": "<user>@<host>",         what ssh connects to
        "identity_file": "~/.ssh/<key>", optional; else ssh's own choice
        "to": "<address>",               optional; else plugins.autonomy.email_to
        "only_sender": false             true turns this machine's own mail off
    }

With no `host` there is no drop: nothing is built for it or sent to it.
`only_sender` counts only while the drop is usable, so a half-written
configuration never leaves nobody sending. `session_email.py` and the daemon
read the same switch; the three readers are pinned to one table of cases.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

CONFIG_KEY = "plugins.autonomy.mail_drop"
EMAIL_TO_KEY = "plugins.autonomy.email_to"
FORMAT = 1
SOURCE = "agentm"

ACCEPTED, REFUSED, UNREACHABLE = "accepted", "refused", "unreachable"

_TIMEOUT = 90
# No leading dash (ssh would read an option), no spaces, no shell characters.
_HOST = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.@:%-]*$")
# ssh exits 255 for all its own failures. These two are faults to fix rather
# than a machine that is out of reach, so they must not read as "try later".
_FAULT = re.compile(r"permission denied|host key verification failed|identity file .* not accessible",
                    re.IGNORECASE)


@dataclass(frozen=True)
class Drop:
    host: str
    to: str
    identity_file: Optional[str] = None
    only_sender: bool = False


@dataclass(frozen=True)
class Result:
    outcome: str                     # accepted | refused | unreachable
    detail: str = ""

    @property
    def ok(self) -> bool:
        return self.outcome == ACCEPTED


def _install_prefix() -> Path:
    return Path(os.environ.get("AGENTM_INSTALL_PREFIX") or (Path.home() / ".claude"))


def _text(value) -> str:
    return value.strip() if isinstance(value, str) else ""


def parse(data) -> tuple:
    """(Drop or None, why it is not usable). Both are empty when the operator
    has not asked for a drop at all."""
    cfg = data.get(CONFIG_KEY) if isinstance(data, dict) else None
    if cfg is None:
        return None, ""
    if not isinstance(cfg, dict):
        return None, f"{CONFIG_KEY} is not an object"
    host = _text(cfg.get("host"))
    if not host:
        return None, f"{CONFIG_KEY} names no host"
    if not _HOST.match(host):
        return None, f"{CONFIG_KEY}.host is not a name ssh can connect to"
    to = _text(cfg.get("to")) or _text(data.get(EMAIL_TO_KEY))
    if not to:
        return None, f"no recipient: set {CONFIG_KEY}.to or {EMAIL_TO_KEY}"
    return Drop(host=host, to=to, identity_file=_text(cfg.get("identity_file")) or None,
                only_sender=cfg.get("only_sender") is True), ""


def load(install_prefix: Optional[Path] = None) -> Optional[Drop]:
    """The configured drop, or None. Never raises."""
    return status(install_prefix)[0]


def status(install_prefix: Optional[Path] = None) -> tuple:
    path = (install_prefix or _install_prefix()) / ".agentm-config.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None, ""
    return parse(data)


# ── the messages ─────────────────────────────────────────────────────────────

def _one_line(subject: str) -> str:
    return re.sub(r"[\x00-\x1f]+", " ", subject).strip()


def report(drop: Drop, *, built_at: float, subject: str, text: str, html: Optional[str] = None) -> dict:
    out = {"format": FORMAT, "kind": "report", "source": SOURCE, "to": drop.to, "built_at": int(built_at),
           "subject": _one_line(subject), "text": text}
    if html:
        out["html"] = html
    return out


def urgent(drop: Drop, *, at: float, id: str, key: str, subject: str, text: str) -> dict:
    return {"format": FORMAT, "kind": "urgent", "source": SOURCE, "to": drop.to, "at": int(at),
            "id": re.sub(r"[^A-Za-z0-9._:-]", "-", id)[:100], "key": key,
            "subject": _one_line(subject), "text": text}


# ── the hand-over ────────────────────────────────────────────────────────────

def command(drop: Drop, kind: str) -> list:
    """The ssh command line. It never prompts, never trusts a host it has not
    met, and opens no tunnel."""
    argv = ["ssh", "-T"]
    for option in ("BatchMode=yes", "StrictHostKeyChecking=yes", "ConnectTimeout=15",
                   "ServerAliveInterval=10", "ServerAliveCountMax=3", "ClearAllForwardings=yes"):
        argv += ["-o", option]
    if drop.identity_file:
        argv += ["-o", "IdentitiesOnly=yes", "-i", os.path.expanduser(drop.identity_file)]
    return argv + [drop.host, kind]


def push(drop: Drop, message: dict, *, run: Callable = subprocess.run) -> Result:
    """Hand one message over. Never raises.

    `refused` is an answer, or a fault someone has to fix; `unreachable` is a
    machine that is away, and the same message can go later."""
    kind = message.get("kind")
    if kind not in ("report", "urgent"):
        return Result(REFUSED, "not a report or an urgent message")
    body = json.dumps(message, ensure_ascii=False).encode("utf-8")
    try:
        proc = run(command(drop, kind), input=body, capture_output=True, timeout=_TIMEOUT)
    except subprocess.TimeoutExpired:
        return Result(UNREACHABLE, f"no answer in {_TIMEOUT} seconds")
    except OSError as exc:
        return Result(REFUSED, f"ssh would not start ({type(exc).__name__})")
    out = (proc.stdout or b"").decode("utf-8", "replace")
    err = (proc.stderr or b"").decode("utf-8", "replace")
    if proc.returncode == 0 and out.lstrip().startswith(ACCEPTED):
        return Result(ACCEPTED, out.strip().splitlines()[0][:200])
    lines = [ln.strip() for ln in (err + "\n" + out).splitlines() if ln.strip()]
    said = next((ln for ln in lines if ln.startswith(("refused:", "failed:"))), lines[-1] if lines else "")[:200]
    if proc.returncode == 0:
        return Result(REFUSED, f"the other machine did not say it accepted: {said}")
    if said.startswith("failed:") or (proc.returncode == 255 and not _FAULT.search(err)):
        return Result(UNREACHABLE, said or "ssh could not connect")
    return Result(REFUSED, said or f"exit {proc.returncode}")
