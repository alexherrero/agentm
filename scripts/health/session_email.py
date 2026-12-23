#!/usr/bin/env python3
"""session_email.py — the opt-in daily email
(`wiki/designs/agentm-autonomy.md`'s "Delivery" subsection, third channel).

A once-daily email carrying the morning note (agentm-vault plan 04; the daily
digest before it, still the fallback), for a read away from the machine. Rides a first-party mail path the operator configures — their own
SMTP relay or an on-device mail agent — never a third-party push service.
Absent that configuration, the channel graceful-skips and the other two
channels (the SessionStart line, the on-device notification) carry
delivery on their own.

Contract, mirroring `session_notify.py`:
  - Never raises. An email channel must never block or crash the runner
    cycle it rides.
  - Graceful on every edge: unconfigured (either `email_to` or
    `email_smtp_url` absent), no vault, no digest ever run, SMTP send
    failure — every case is a silent no-op, never a stack trace in the
    runner log.
  - Calendar-day anti-fatigue, same shape as `session_notify.py`'s — at
    most one email per calendar day regardless of how many times the
    runner invokes this that day.
"""
from __future__ import annotations

import json
import os
import re
import smtplib
import sys
from datetime import datetime, timezone
from email.message import EmailMessage
from email.utils import formataddr
from pathlib import Path
from urllib.parse import urlparse

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import session_brief  # noqa: E402 — reuse the canonical digest reader, don't refork it

_EMAIL_TO_KEY = "plugins.autonomy.email_to"
_EMAIL_SMTP_URL_KEY = "plugins.autonomy.email_smtp_url"
_EMAIL_FROM_KEY = "plugins.autonomy.email_from"
_MAIL_DROP_KEY = "plugins.autonomy.mail_drop"
_DROP_HOST = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.@:%-]*$")


def _agentm_install_prefix() -> Path:
    """Resolve install prefix: $AGENTM_INSTALL_PREFIX → ~/.claude. Mirrors
    harness_memory.py's `_agentm_install_prefix()` exactly."""
    raw = os.environ.get("AGENTM_INSTALL_PREFIX", "").strip()
    if raw:
        return Path(os.path.expanduser(raw))
    return Path.home() / ".claude"


def drop_is_only_sender(data: dict) -> bool:
    """Whether the operator's mail drop (`mail_drop.py` in the memory skill)
    does all the sending, so this machine must send nothing. Only a usable drop
    counts: with `only_sender` set and no host, or no recipient, mail still
    goes from here rather than from nowhere. A copy of `mail_drop.parse`'s
    rule, which this folder does not import; `test_mail_drop.py` pins the two
    and the daemon's to one table of cases."""
    cfg = data.get(_MAIL_DROP_KEY)
    if not isinstance(cfg, dict) or cfg.get("only_sender") is not True:
        return False
    host = cfg.get("host")
    if not isinstance(host, str) or not _DROP_HOST.match(host.strip()):
        return False
    return any(isinstance(to, str) and to.strip() for to in (cfg.get("to"), data.get(_EMAIL_TO_KEY)))


def email_config(install_prefix: "Path | None" = None) -> "tuple[str, str, str | None] | None":
    """Read (`email_to`, `email_smtp_url`, `email_from`) from
    `.agentm-config.json`. Returns None unless BOTH `email_to` and
    `email_smtp_url` are present and non-empty — either one absent means the
    channel is unconfigured and graceful-skips. `email_from` is optional
    (some relays, e.g. Resend, require a domain-verified From distinct from
    the SMTP auth username; absent, the sender falls back to `email_to`).
    None too while a mail drop is the only sender: every mail this machine
    sends reads its settings here, so this is the one switch.
    Never raises."""
    if install_prefix is None:
        install_prefix = _agentm_install_prefix()
    config_path = install_prefix / ".agentm-config.json"
    if not config_path.is_file():
        return None
    try:
        data = json.loads(config_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError, OSError):
        return None
    if not isinstance(data, dict):
        return None
    if drop_is_only_sender(data):
        return None
    to_addr = data.get(_EMAIL_TO_KEY)
    smtp_url = data.get(_EMAIL_SMTP_URL_KEY)
    if not isinstance(to_addr, str) or not to_addr.strip():
        return None
    if not isinstance(smtp_url, str) or not smtp_url.strip():
        return None
    from_addr = data.get(_EMAIL_FROM_KEY)
    from_addr = from_addr.strip() if isinstance(from_addr, str) and from_addr.strip() else None
    return to_addr.strip(), smtp_url.strip(), from_addr


def default_state_path() -> Path:
    return Path.home() / ".cache" / "agentm" / "telemetry" / "email-state.json"


def _today_str(now: datetime) -> str:
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    return now.strftime("%Y-%m-%d")


def _already_sent_today(state_path: Path, today: str) -> bool:
    try:
        d = json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(d, dict) and d.get("last_sent_date") == today


def _record_sent(state_path: Path, today: str) -> None:
    try:
        state_path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps({"last_sent_date": today}, sort_keys=True) + "\n"
        tmp = state_path.with_name(f"{state_path.name}.{os.getpid()}.tmp")
        tmp.write_text(payload, encoding="utf-8")
        os.replace(tmp, state_path)
    except OSError:
        pass


def email_body(vault: Path, *, now: "datetime | None" = None) -> "tuple[str, str] | None":
    """Build (subject, body). The morning note is the body (agentm-vault plan
    04) when this morning's or yesterday's is on disk — the whole note, its
    frontmatter aside. An older note is not re-sent as if it were news: the
    email falls back to the digest reader session_brief uses (`latest_digest()`
    — the newest delivered note, regardless of staleness; staleness/deadman
    handling is the SessionStart line's job, not email's). Returns None when
    there is honestly nothing to say."""
    now = now or datetime.now(timezone.utc)
    morning = session_brief.latest_morning_note(vault)
    if morning is not None and (now.date() - morning["date"].date()).days <= 1:
        try:
            text = morning["path"].read_text(encoding="utf-8")
        except OSError:
            text = ""
        if text:
            if text.startswith("---"):
                end = text.find("\n---", 3)
                if end != -1:
                    text = text[end + 4:].lstrip("\n")
            return f"AgentM morning — {morning['headline']}", text
    digest = session_brief.latest_digest(vault)
    if digest is None:
        return None
    subject = f"AgentM daily digest — {digest['headline']}"
    body_lines = [digest["headline"], ""]
    try:
        body_lines.append(digest["path"].read_text(encoding="utf-8"))
    except OSError:
        pass
    return subject, "\n".join(body_lines)


def _capture_data_reply(server, box: list) -> None:
    """`send_message()` throws away the relay's reply to DATA, which is where a
    relay such as Resend reports the id of the message it accepted. Wrap this
    one connection's `data()` so the id survives; the class is untouched."""
    original = server.data

    def data(msg, *args, **kwargs):
        code, text = original(msg, *args, **kwargs)
        box.append(text.decode("utf-8", "replace") if isinstance(text, bytes) else str(text))
        return code, text

    server.data = data


def _send_smtp(
    smtp_url: str, to_addr: str, subject: str, body: str, *, from_addr: "str | None" = None,
) -> bool:
    """Send via the configured first-party SMTP relay/mail agent. Parses
    `smtp://[user[:password]@]host[:port]` — credentials are the operator's
    own, for their own configured relay (e.g. a transactional-email service
    account they hold, like Resend), never a third-party push service; the
    operator's own URL is the only destination this ever talks to.

    Auth + TLS: when the URL carries a password, logs in only after a secure
    channel is actually established — implicit TLS (`SMTP_SSL`) on port 465,
    otherwise `STARTTLS`. **Credentials never go out over a connection that
    didn't actually negotiate TLS**: if `STARTTLS` isn't supported (or a
    network attacker strips it from the EHLO response — the classic
    STARTTLS-stripping downgrade), the send refuses rather than silently
    falling back to a plaintext `login()`. A URL with no password sends
    unauthenticated over whatever channel is available (no credential to
    protect), matching a local/on-device relay that needs none.

    `from_addr` (optional) is the domain-verified sending address some
    relays require distinct from the auth username; falls back to `to_addr`
    (mail-to-self) when absent.

    Returns True iff the send completed without raising; False on any
    failure, including the refuse-to-downgrade case above."""
    return _deliver(smtp_url, to_addr, subject, body, from_addr=from_addr)[0]


def _deliver(
    smtp_url: str, to_addr: str, subject: str, body: str, *, from_addr: "str | None" = None,
    html: "str | None" = None, sender_name: "str | None" = None,
) -> "tuple[bool, str | None]":
    """`_send_smtp`'s whole behaviour, plus the relay's reply to DATA (its id for
    the accepted message) when it gave one. `(False, None)` on any failure.
    `html`, when given, rides as the HTML alternative to the plain-text body;
    `sender_name` is the display name on From."""
    replies: list = []
    try:
        parsed = urlparse(smtp_url)
        host = parsed.hostname
        if not host:
            return False, None
        port = parsed.port or 25
        username = parsed.username
        password = parsed.password
        sender = from_addr or to_addr
        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = formataddr((sender_name, sender)) if sender_name else sender
        msg["To"] = to_addr
        msg.set_content(body)
        if html:
            msg.add_alternative(html, subtype="html")

        if port == 465:
            with smtplib.SMTP_SSL(host, port, timeout=10) as server:
                if password:
                    server.login(username or sender, password)
                _capture_data_reply(server, replies)
                server.send_message(msg)
        else:
            with smtplib.SMTP(host, port, timeout=10) as server:
                tls_established = False
                try:
                    server.starttls()
                    tls_established = True
                except smtplib.SMTPNotSupportedError:
                    pass
                if password:
                    if not tls_established:
                        # Refuse to send credentials over an unencrypted
                        # channel — never silently downgrade auth to plaintext.
                        return False, None
                    server.login(username or sender, password)
                _capture_data_reply(server, replies)
                server.send_message(msg)
        return True, (replies[-1] if replies else None)
    except (smtplib.SMTPException, OSError, ValueError):
        return False, None


def send(subject: str, body: str, *, install_prefix: "Path | None" = None,
         html: "str | None" = None, sender_name: "str | None" = None) -> dict:
    """The entry point for a caller with a message of its own (the weekly field
    brief is the first). It reads the same config and rides the same sender as
    the daily email, and it carries none of the daily send's rules: no
    once-a-day state, no body of its own. Whether to send twice is the caller's
    to decide.

    Never raises. Returns `{"sent", "configured", "skipped", "relay_reply"}`:
    `skipped` says why nothing went out, in words that name no credential, so a
    caller can log it; `configured` tells an absent mail path (a skip, never an
    error) from a configured one that failed (a failure worth a non-zero exit);
    `relay_reply` is the relay's id for the accepted message, when it gave one."""
    try:
        cfg = email_config(install_prefix)
        if cfg is None:
            return {"sent": False, "configured": False, "relay_reply": None,
                    "skipped": "no mail path configured (plugins.autonomy.email_to and email_smtp_url), "
                               "or the mail drop is the only sender"}
        to_addr, smtp_url, from_addr = cfg
        ok, reply = _deliver(smtp_url, to_addr, subject, body, from_addr=from_addr,
                             html=html, sender_name=sender_name)
        return {"sent": ok, "configured": True, "relay_reply": reply,
                "skipped": None if ok else "the relay refused the message or did not answer"}
    except Exception as e:
        return {"sent": False, "configured": True, "relay_reply": None,
                "skipped": f"the send failed ({type(e).__name__})"}


def run(
    *, install_prefix: "Path | None" = None, vault: "Path | None" = None,
    now: "datetime | None" = None, state_path: "Path | None" = None,
) -> bool:
    """The entry point. Returns True iff an email was actually sent.
    Swallows every error → False (never blocks the runner cycle)."""
    try:
        cfg = email_config(install_prefix)
        if cfg is None:
            return False
        to_addr, smtp_url, from_addr = cfg
        if vault is None:
            vault = session_brief.resolve_vault()
        if vault is None:
            return False
        if now is None:
            now = datetime.now(timezone.utc)
        today = _today_str(now)
        state_path = Path(state_path) if state_path is not None else default_state_path()
        if _already_sent_today(state_path, today):
            return False
        built = email_body(vault, now=now)
        if built is None:
            return False
        subject, body = built
        sent = _send_smtp(smtp_url, to_addr, subject, body, from_addr=from_addr)
        if sent:
            _record_sent(state_path, today)
        return sent
    except Exception:
        return False


def main(argv: "list[str] | None" = None) -> int:
    run()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
