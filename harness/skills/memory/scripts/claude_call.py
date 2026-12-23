"""claude_call.py — what every unattended `claude -p` call here has in common.

A call asks for a short name (`opus`, `sonnet`) and the installed CLI decides
which model that is, so the day the CLI updates, every nightly job changes model
at the same price and no log shows it (vault task 237, finding O5). `answered`
reads the full id from the reply, the only place it is stated, and `count` keeps
a run's tally for its record: `{"claude-opus-5-6": 12}`. The daemon keeps the
same shape in Go (`daemon/internal/enrich/usage.go`).

`UNATTENDED` is the flags every such call passes, whatever else it needs. Run it
from an empty folder too: the CLI loads the instruction files above its working
folder. `scripts/test_unattended_calls_isolated.py` holds every caller to both.

Stdlib only.
"""
from __future__ import annotations

UNATTENDED = (
    # The user's settings stay out, and with them the operator's global
    # `~/.claude/CLAUDE.md`, which the CLI loads whatever the folder.
    "--setting-sources", "project,local",
    # What the calls already ran at. Unstated, it is the CLI's own default, which
    # can change with a release (vault task 237, decision D-O3).
    "--effort", "medium",
)

# A reply that named no model. Counted, so a CLI that stops saying shows up.
UNKNOWN = "unknown"


def answered(envelope) -> str:
    """The full id of the model that wrote a reply, or `""` when it names none.

    When a reply used several models, the one that wrote the most counts, and a
    tie goes to the first by name."""
    usage = envelope.get("modelUsage") if isinstance(envelope, dict) else None
    best, most = "", -1
    for key, spent in usage.items() if isinstance(usage, dict) else []:
        spent = spent if isinstance(spent, dict) else {}
        # "claude-opus-5-6[1m]" is the same model with a longer window.
        model = str(spent.get("canonicalModel") or key.split("[", 1)[0])
        wrote = spent.get("outputTokens")
        wrote = wrote if isinstance(wrote, (int, float)) else 0
        if model and (wrote > most or (wrote == most and model < best)):
            best, most = model, wrote
    return best


def count(tally: dict, envelope) -> None:
    """Add one reply to a run's tally. No reply (None or empty: a time-out, a
    call that never started) was answered by nobody and is not counted; an error
    reply counts only when it names a model."""
    if not isinstance(envelope, dict) or not envelope:
        return
    model = answered(envelope) or ("" if envelope.get("is_error") else UNKNOWN)
    if model:
        tally[model] = tally.get(model, 0) + 1


def add(tally: dict, other) -> None:
    """Add another run's tally to this one; anything that is not one is left out."""
    for model, n in other.items() if isinstance(other, dict) else []:
        if isinstance(n, int) and not isinstance(n, bool):
            tally[str(model)] = tally.get(str(model), 0) + n
