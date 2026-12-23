#!/usr/bin/env python3
"""hook_output_cap.py — keep a hook's output under what the host will show whole.

Claude Code replaces any hook output over 10,000 characters with a ~2 KB
`<persisted-output>` preview, so a hook that prints more than that has its
text mostly never reach the model. Over 14 days 1,075 of 1,191 recall
injections and all 331 always-load injections were replaced this way.

`HOST_LIMIT` is that threshold (`BY_HOST` has Antigravity's). `CAP` is what an agentm hook aims at: the
host's number with headroom, because the hook's own framing lines and anything
else the same event prints (the pending-state briefing follows the always-load
text) share the limit. `clamp()` is the last guard, not the plan: the callers
choose what to send so that it fits, and the clamp only keeps a case nobody
planned for (a note that grew, a vault with more notes than any test had) from
costing the whole injection.

The unit is characters, which is what the host counts.
"""
from __future__ import annotations

HOST_LIMIT = 10_000
CAP = 9_000

# host: (what recall's output is cut at, what the host itself takes). The Go
# hooks hold the same numbers (daemon/internal/recallhook/limits.go). agy cuts one
# message at 49,309 characters.
BY_HOST = {
    "claude-code": (CAP, HOST_LIMIT),
    "antigravity": (40_000, 49_309),
}

CUT_NOTE = (
    "> [!NOTE] Output cut to fit the host's 10,000-character hook limit; "
    "the rest is in the vault."
)


def clamp(text: str, cap: int = CAP, note: str = CUT_NOTE) -> str:
    """`text`, or its head cut at a line boundary plus `note`, within `cap`.

    A line is never cut in two: half a rule reads as the whole rule. When even
    the first line is longer than the room, it is cut by characters instead, so
    the result is always within `cap`.
    """
    if len(text) <= cap:
        return text
    room = cap - len(note) - 1
    if room <= 0:
        return note[:cap]
    head = text[:room]
    cut = head.rfind("\n")
    head = head[:cut] if cut > 0 else head
    return head.rstrip("\n") + "\n" + note
