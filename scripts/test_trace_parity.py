#!/usr/bin/env python3
"""test_trace_parity.py — two programs write a session's trace, and they agree.

`agentmd hook reflect-stop` writes the trace at the end of every turn (task 214).
`episodic_trace.py` and `reflect.py` stay for the night's jobs and the memory
skill, which read, summarize and re-write the same notes. So each session here
is made up from a fixed seed, written by both into a copy of one vault, turn by
turn, and every file of the two vaults must hold the same bytes. The same is
held for the queue of auto-memory notes.

More sessions, when a rule changes: python3 scripts/test_trace_parity.py --sessions 5000 --seed 7
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import random
import re
import shutil
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

_REPO = Path(__file__).resolve().parent.parent
for _p in (_REPO / "scripts", _REPO / "harness" / "skills" / "memory" / "scripts"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import episodic_trace  # noqa: E402
import go_hook  # noqa: E402
import lesson_compile  # noqa: E402

SESSIONS, SEED = 60, 214
WROTE: list = []  # the traces each session left

# What an operator might type, with a line for each rule the miner has, and
# near misses of each.
SAID = """I prefer tabs over spaces in every file of this repo
from now on I want the gates run before you push anything
always run the full battery before a commit
Never push on a Friday, whatever the plan says about it
use the small model instead of the large one for digests
don't add a trailer to the commit message
Don't use a stash in a worktree; other sessions share it
no, that is wrong and the second half is missing
actually, the count looks broken to me
you should not have pushed that
you shouldn't have deleted the branch
I told you to keep the old name
we should also add a dark theme for the console
we could later split the runner out of the engine
idea: a weekly digest of what changed
Idea:
ideas - one page per project, idea: one per person
later, maybe the index could be split by year
in the future this might want its own daemon
this could be its own project
yes, and then please file a follow-up
ok
sounds good, go ahead
1. agree, 2. private on github ok, 3) later
let's do step two next
come back to this in a few days
please file a note about the flaky test
leave the old hook for now
should we always rebase here?
can you check whether we never do that?
shouldn't we always squash?
do we want the long form or the short one
the build failed because the cache was stale. It was fixed by clearing the cache.
the bug was caused by a bad merge; a workaround is to pin the version
| fixed by | because | table |
# resolved by a heading because of it
The error in the parser was, as far as I can tell, due to the last change.
back to the plan
[Image: original 2560x1600, displayed at 1280x800]
[Request interrupted by user]
The app was quit while you were working on it
/Users/x/notes/plan.md
@"/tmp/some file.txt" have a look
`/etc/hosts` is wrong
C:\\\\Users\\\\someone\\\\plan.md
what I want is a plain answer. Nothing else! Really? Yes
Please align the widget, torque the flange and then write down what you did so the next person can follow it without asking
tool_result: nothing
""".splitlines()

# Text that reads differently by the byte, by the character and by Python's re.
ODD = ["é", "ß", "naïve", "日本語", "Ω", "ѣ", "½", "²", "٣", "५", "Ⅳ", "\u00a0", "\u2003", "\u3000", "\u2028", "\u0085", "\x1c", "\x1f",
       "\t", "\x0b", "\x07", "\x7f", "’", "‘", "“", "”", "—", "–", "…", "...", "×", "\u017f", "\u0130", "\u0131", "\u212a", "😀", "👩\u200d💻",
       "e\u0301", "\u200b", "\ufeff", "```", "```sh", "<", ">", "|", "#", "## Ideas", "---", "{", "}", "[[x]]", "\"", "'", "\\", "`", "1", "0x1F",
       "https://example.com/a/very/long/path/that/goes/on/and/on?with=a&query=string", "f" * 90]

ENVELOPES = ["<system-reminder>\nalways do this\n</system-reminder>", "<system-reminder>never closed", "<command-name>/model</command-name>",
             "<command-name>/plan</command-name> <command-args>build the thing I want always</command-args>",
             "<local-command-stdout>set</local-command-stdout>", "<!-- BEGIN x --> never <!-- END x -->", "<!-- BEGIN open", "<persisted-output>x</persisted-output>",
             "<scheduled-task name=\"x\">The user is not present</scheduled-task>", "<scheduled-task>open", "<!-- agentm:handoff — agent-authored -->",
             "<command-name> / </command-name>", "<user-prompt-submit-hook>I want x</user-prompt-submit-hook>"]

NOTES = ["projects/widget/plan.md", "projects/widget/tasks/001-a/plan.md", "projects/widget/ROADMAP.md", "agent/memory/semantic/flange-torque.md",
         "agent/memory/semantic/Spring-Rates.md", "agent/memory/semantic/café-notes.md", "standards/user-preferences.md", "roadmap.md", "x.md"]


class Maker:
    """One made-up session, and the vault it finds."""

    def __init__(self, rng: random.Random):
        self.rng = rng
        self.day = datetime(2026, 6, 1, 9, tzinfo=timezone.utc) + timedelta(days=rng.randrange(20), minutes=rng.randrange(900))
        self.session = "".join(rng.choice("0123456789abcdef") for _ in range(8)) + "-0000-4000-8000-000000000214"
        self.captures = 0
        self.idle = rng.random() < 0.15  # started ahead of its work, and told to say so

    def words(self, n: int = 0) -> str:
        r = self.rng
        lines = [r.choice(SAID) for _ in range(n or r.choice([1, 1, 1, 2, 3, 5]))]
        text = r.choice(["\n", " ", ". ", "\n\n", ".\n", "  \n ", ", "]).join(lines)
        for _ in range(r.choice([0, 0, 1, 2, 6])):
            i = r.randrange(len(text) + 1)
            text = text[:i] + r.choice(ODD) + text[i + r.choice([0, 0, 1]):]
        if r.random() < 0.05:
            text = " ".join([text] * r.randrange(5, 30))  # a run-on, or past what anyone types
        if r.random() < 0.05:
            text = r.choice([text.upper(), text.title(), text.replace(" ", "\n"), text.replace(".", "")])
        return text

    def content(self, text: str):
        r = self.rng
        if r.random() < 0.6:
            return text
        cut = r.randrange(len(text) + 1)
        return [{"type": "text", "text": text[:cut]}, {"type": "image", "source": {}}, {"type": "text", "text": text[cut:]},
                r.choice([{"type": "text"}, "loose", {"type": "thinking", "thinking": "always"}])]

    def user(self) -> dict:
        r = self.rng
        text = self.words()
        if self.idle and r.random() < 0.9:
            text = r.choice(["Answer only: ready.", "Say READY", "Reply with exactly the word ready",
                             "Read the brief at projects/widget/plan.md and then answer with the single word ready",
                             "already done", "I prefer tabs. Say ready"])
        if r.random() < 0.25:
            e = r.choice(ENVELOPES)
            text = r.choice([e, e + "\n" + text, text + " " + e, e + r.choice(ENVELOPES)])
        m = {"type": "user", "message": {"role": "user", "content": self.content(text)}}
        for key, values, chance in (("origin", [{"kind": "human"}, {"kind": "peer"}, {}, "x"], .15), ("turnOrigin", ["human", "sdk", "peer", ""], .15),
                                    ("isMeta", [True, False, None], .08), ("isSidechain", [True, False], .08), ("isCompactSummary", [True], .04),
                                    ("entrypoint", ["sdk-cli", "cli", "cli"], .2), ("promptSource", ["sdk", "typed"], .06)):
            if r.random() < chance:
                m[key] = r.choice(values)
        return m

    def assistant(self) -> list:
        r = self.rng
        blocks = [{"type": "text", "text": self.words()}] if r.random() < 0.8 else []
        if self.idle and r.random() < 0.95:
            blocks = [{"type": "text", "text": r.choice(["Ready.", "**ready**", "READY!", "`ready`", " ready\n", "", "Ready…"])}]
            if r.random() < 0.3:
                blocks.append({"type": "tool_use", "id": "toolu_0", "name": r.choice(["Read", "Read", "Read", "Bash"]), "input": {}})
            return [{"type": "assistant", "message": {"role": "assistant", "content": blocks}}]
        out = [{"type": "assistant", "message": {"role": "assistant", "content": blocks}}]
        if r.random() < 0.5:
            tool = r.choice(["Bash", "mcp__agentmemory__memory_search", "mcp__agentmemory__memory_capture", "memory_search"])
            self.captures += 1
            use = f"toolu_{self.captures}"
            blocks.append({"type": "tool_use", "id": use, "name": tool, "input": {}})
            picks = [r.choice(NOTES + ["memory/semantic/gone.md", "x.txt", "agent/memory/semantic/a.b.md"]) for _ in range(r.randrange(4))]
            answer = json.dumps({"path": picks[0]} if tool.endswith("capture") and picks else {"results": [{"path": p} for p in picks] + [None]})
            answer = r.choice([answer, "Found:\n" + answer, answer + " and more", "nothing", answer[:-1]])
            out.append({"type": "user", "message": {"role": "user", "content": [{
                "type": "tool_result", "tool_use_id": use, "content": answer if r.random() < 0.5 else [{"type": "text", "text": answer}]}]}})
        return out

    def turn(self, cwd: str) -> list:
        r, out = self.rng, []
        for _ in range(r.randrange(1, 6)):
            out += [self.user()] if r.random() < 0.6 else self.assistant()
        for m in out:
            self.day += timedelta(seconds=r.randrange(1, 4000))
            if r.random() < 0.95:
                m["timestamp"] = self.day.strftime("%Y-%m-%dT%H:%M:%S.") + f"{r.randrange(1000):03d}Z"
            if r.random() < 0.9:
                m["uuid"] = f"m-{r.randrange(10 ** 9)}"
            if r.random() < 0.9:
                m["cwd"] = cwd
        rows = [json.dumps(m, ensure_ascii=r.random() < 0.5) for m in out]
        if r.random() < 0.15:
            title = r.choice(["Align the widget", "Résumé ✨ of the day", "  ", "slug: x", self.words(1),
                              "trial-123-gap-0", "watch-TRIAL-1", "Trial: a copy", "Trial️ run", "trialé", "Snooze trial: x",
                              "Throwaway night C", "watch-throwaway-1", "remove-throwaway-x", "throwaways", "Throwaway️ run"])
            rows.append(json.dumps({"type": "custom-title", "customTitle": title}))
        if r.random() < 0.1:
            rows.insert(r.randrange(len(rows) + 1), r.choice(['{"type":"user","message', "", "not json", '{"type":"attachment","cwd":"/x"}']))
        return rows

    def vault(self, root: Path) -> None:
        r = self.rng
        (root / "vault" / ".obsidian").mkdir(parents=True)
        for rel in NOTES:
            body = f"---\ntitle: {rel}\nrelated: [\"2026-06-01-old-name-{self.session[:8]}\"]\n---\n\nSee [[2026-06-01-old-name-{self.session[:8]}|it]].\n"
            write(root / "vault" / rel, body if r.random() < 0.3 else "a note\n")
        write(root / "vault" / "standards" / "house-rules.md", "\n".join(r.sample(SAID, 3)) + "\n")
        write(root / "vault" / "projects" / "widget" / "project.yaml", f"slug: widget\ncode_paths:\n  - {root.as_posix()}/proj\n")
        write(root / "home" / ".claude" / "CLAUDE.md", "\n".join(r.sample(SAID, 2)) + "\n")
        write(root / "proj" / "AGENTS.md", r.choice(SAID) + "\n")
        if r.random() < 0.5:
            write(root / "proj" / ".harness" / "active-plan", r.choice(["001-a\n", "PLAN-b.md", "", "../x"]))
        rows = []
        for _ in range(r.randrange(6)):
            at = self.day + timedelta(minutes=r.randrange(-60, 600))
            rows.append(json.dumps({"ts": at.isoformat(), "hit_slugs": r.sample(["flange-torque", "spring-rates", "roadmap", "ROADMAP", "gone", "CAFÉ-notes", "x"], 3)}))
        write(root / "home" / ".cache" / "agentm" / "telemetry" / "recall-history.jsonl", "\n".join(rows + r.sample(["junk", "{}"], 1)) + "\n")

    def by_hand(self, path: Path) -> None:
        """What the operator, or the night, does to a trace between two turns."""
        r = self.rng
        text = path.read_text(encoding="utf-8")
        did = r.randrange(7)
        if did == 0:
            text = episodic_trace.summarized_text(text, title="The night's " + r.choice(ODD), outcome=self.words(1), day="2026-06-21")
        elif did == 1:
            text = text.replace("## Ideas\n", "## Ideas\n\nA line of mine.\n", 1)
        elif did == 2:
            text += "\n## My notes\n\n" + self.words(2) + "\n"
        elif did == 3:
            text = text.replace("\ncreated:", "\nextra: x\ncreated:", 1).replace("\nproject: ", "\nproject:   ", 1)
        elif did == 4:
            lines = text.split("\n")
            at = r.randrange(len(lines))
            # Python gives up on a trace whose header has no title, or no end to it; Go writes it.
            if lines[at] != "---" and not lines[at].startswith("title:"):
                del lines[at]
            text = "\n".join(lines)
        elif did == 5:
            text = text.replace(" — “", " (×2) — “", 1)
        path.write_text(text, encoding="utf-8")


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def files(root: Path) -> dict:
    return {p.relative_to(root).as_posix(): p.read_bytes().replace(b"\r\n", b"\n")
            for p in sorted(root.rglob("*")) if p.is_file()}


def compare(rng: random.Random, tmp: Path) -> "str | None":
    """One session, written by both. None when the two agree, else what differs."""
    made = Maker(rng)
    root = tmp / "w"
    made.vault(root)
    cwd = str(root / rng.choice(["proj", "proj", "proj/sub", "elsewhere"]))
    folder = "".join(c if c.isascii() and (c.isalnum() or c == "-") else "-" for c in str(root / "proj"))
    transcript = root / "home" / ".claude" / "projects" / rng.choice([folder, folder + "--claude-worktrees-a", "other"]) / f"{made.session}.jsonl"
    transcript.parent.mkdir(parents=True)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("AGENTM", "MEMORY_", "RECALL_"))}
    env.update(HOME=str(root / "home"), USERPROFILE=str(root / "home"), AGENTM_HOME=str(_REPO), MEMORY_ROOT=str(root / "vault" / "agent"),
               AGENTM_STATE_DIR=str(root / "state"))
    kept = {who: tmp / who for who in ("python", "go")}
    for who in kept:
        shutil.copytree(root / "vault", kept[who])
    for turn in range(rng.randrange(1, 5)):
        with transcript.open("a", encoding="utf-8") as f:
            f.write("\n".join(made.turn(cwd)) + "\n")
        for who, vault in kept.items():
            shutil.rmtree(root / "vault")
            shutil.copytree(vault, root / "vault")
            said = ""
            if who == "go":
                r = go_hook.run("reflect-stop", {"session_id": made.session, "transcript_path": str(transcript), "cwd": cwd}, env)
                if r.returncode or r.stdout or r.stderr:
                    return f"turn {turn}: agentmd exited {r.returncode}: {r.stdout}{r.stderr}"
            else:
                err = io.StringIO()
                with mock.patch.dict(os.environ, env, clear=True), contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
                    code = episodic_trace.main([str(transcript), "--session", made.session, "--surface", "claude-code"])
                said = err.getvalue() or (f"exited {code}" if code else "")
            if said:
                return f"turn {turn}: episodic_trace.py: {said}"
            shutil.rmtree(vault)
            shutil.copytree(root / "vault", vault)
        a, b = files(kept["python"]), files(kept["go"])
        for rel in sorted(set(a) | set(b)):
            if a.get(rel) != b.get(rel):
                return (f"turn {turn}, {rel}\n--- python\n{a.get(rel, b'(none)').decode()}\n--- go\n{b.get(rel, b'(none)').decode()}")
        traces = sorted(kept["go"].glob("agent/memory/episodic/*.md"))
        if traces and rng.random() < 0.4:
            made.by_hand(traces[0])
            shutil.copyfile(traces[0], kept["python"] / traces[0].relative_to(kept["go"]))
    WROTE.append(len(traces))
    return None


class TraceParity(unittest.TestCase):
    def test_both_programs_write_the_same_trace(self) -> None:
        go_hook.agentmd()
        WROTE.clear()
        for n in range(SESSIONS):
            with self.subTest(session=n), tempfile.TemporaryDirectory(prefix="trace-parity-") as tmp:
                differs = compare(random.Random(f"{SEED}:{n}"), Path(os.path.realpath(tmp)))
                self.assertIsNone(differs, f"python3 scripts/test_trace_parity.py --seed {SEED} --only {n}\n{differs}")
        self.assertGreater(sum(WROTE), SESSIONS / 2, "most sessions leave a trace; two that write nothing agree too")

    def test_both_programs_queue_the_same_note(self) -> None:
        notes = ("/Users/x/.claude/projects/-Users-x-p/memory/a.md", "C:\\Users\\x\\.claude\\projects\\C--p\\memory\\é.md")
        for path in (*notes, "/Users/x/.claude/projects/-Users-x-p/memory/MEMORY.md", "/Users/x/.claude/projects/p/memory/sub/a.md",
                     "/Users/x/.claude/projects/p/memory/a.txt", "/Users/x/src/a.md", None, 5):
            with self.subTest(path=path), tempfile.TemporaryDirectory() as tmp:
                payload = {"session_id": "s", "tool_name": "Write", "tool_input": {"file_path": path}}
                rows = []
                for who in ("python", "go"):
                    env = dict(os.environ, AGENTM_STATE_DIR=str(Path(tmp) / who), AGENTM_HOME=str(_REPO), HOME=tmp, USERPROFILE=tmp)
                    with mock.patch.dict(os.environ, env, clear=True):
                        if who == "python":
                            lesson_compile.note_automemory(payload)
                        else:
                            r = go_hook.run("automemory-note", payload, env)
                            self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))
                        queue = lesson_compile.automemory_queue()
                        text = queue.read_text(encoding="utf-8") if queue.is_file() else ""
                    # All of the file but the clock.
                    text, times = re.subn(r'"ts": "\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\+00:00"', '"ts": 0', text)
                    self.assertEqual(times, 1 if path in notes else 0, text)
                    rows.append(text)
                self.assertEqual(rows[0], rows[1])
                self.assertEqual(bool(rows[0]), path in notes)


def main() -> int:
    import argparse
    ap = argparse.ArgumentParser(description="compare the two trace writers over many made-up sessions")
    ap.add_argument("--sessions", type=int, required=False, default=SESSIONS)
    ap.add_argument("--seed", default=str(SEED))
    ap.add_argument("--only", type=int, default=None)
    a = ap.parse_args()
    bad = 0
    for n in ([a.only] if a.only is not None else range(a.sessions)):
        with tempfile.TemporaryDirectory(prefix="trace-parity-") as tmp:
            differs = compare(random.Random(f"{a.seed}:{n}"), Path(os.path.realpath(tmp)))
        if differs:
            bad += 1
            print(f"== session {n}: {differs}\n")
            if bad == 5:
                break
    print(f"{bad} differ")
    return 1 if bad else 0


if __name__ == "__main__":
    if any(x.startswith("--s") or x.startswith("--only") for x in sys.argv[1:]):
        sys.exit(main())
    unittest.main()
