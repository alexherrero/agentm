#!/usr/bin/env python3
"""test_plan_state_differential.py — two readers of plan state, one answer.

Where a repository's plans are, and which one a session is bound to, is asked by
Python (`harness_memory.py`, for crickets' commands) and by Go (`agentmd hook
harness-context`, `compaction-marker` and `compaction-reanchor`, since task 214).
Each case here is one machine: a config, a vault or none, a repository. Python's
four commands answer first what the hooks should do, and the hooks are held to it.

`project_brief.py`, which crickets' `/open` runs, and `agentmd hook project-brief`
print the same lines about a project, and are held to one answer the same way.

What the hooks do differently on purpose is in Go's own tests
(daemon/internal/planhook): they find the vault without the obsidian-vault plugin,
run git only in a repository, and take a folder with a space in its name whole.
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

_REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO / "scripts"))

import go_hook  # noqa: E402
import harness_memory as hm  # noqa: E402
import project_brief  # noqa: E402
import project_config  # noqa: E402
import vault_lock  # noqa: E402
from engine_state_isolation import isolate_module  # noqa: E402

# Every path in a case is under a scratch root, written {R}.
VAULT = {"storage.backend": "vault", "plugins.obsidian-vault.vault_path": "{R}/vault",
         "plugins.obsidian-vault.memory_root": "agent"}
LOCAL = {"storage.backend": "device-local"}
DEMO = {"proj/.harness/project.json": '{"vault_project": "demo"}'}
PAIR = {"proj/.harness/PLAN.md": "# plan\n", "proj/.harness/progress.md": "started\n"}
FRONT = ("---\nkind: tracker\ntitle: {title}\nproject: demo\ntask: {task}\nstatus: {status}\nopened: 2026-06-01\n"
         "updated: 2026-06-02\nclosed:{closed}\n{more}---\n\n")
BODY = "## Objective\n\nDone.\n\n## State\n\nHalf.\n\n## Next\n\nGo on.\n\n## Outcome\n"


def tracker(status: str, *, title="A task", task="x", closed="", more="", body=BODY) -> str:
    return FRONT.format(title=title, task=task, status=status, closed=closed, more=more) + body


def task(name: str, status="active", *, home="vault/projects/demo/tasks", text=None, log="started\n", plan="# plan\n") -> dict:
    files = {f"{home}/{name}/plan.md": plan, f"{home}/{name}/tracker.md": tracker(status) if text is None else text}
    if log is not None:
        files[f"{home}/{name}/progress.md"] = log
    return files


NESTED = {"vault/.obsidian/app.json": "{}", "vault/agent/memory/x.md": "x\n", "vault/projects/demo/project.yaml": "slug: demo\n"}
WORLD = {**NESTED, **DEMO, **task("001-cut", "done"), **task("002-align"), **task("003-paint", "queued")}


def bound(name: str) -> dict:
    return {"proj/.harness/active-plan": name}


def case(files: dict, config=VAULT, *, env=(), git=None, links=()) -> dict:
    return {"files": files, "config": config, "env": dict(env), "git": git, "links": dict(links)}


CASES = {
    # Which plan the session is bound to.
    "unbound": case(WORLD),
    "bound": case({**WORLD, **bound("002-align\n")}),
    "bound by the short name": case({**WORLD, **bound("align\n")}),
    "bound by a file name": case({**WORLD, **bound("PLAN-002-align.md\n")}),
    "bound to a finished task": case({**WORLD, **bound("001-cut\n")}),
    "bound to a task put away": case({**WORLD, **bound("000-old"), **task("000-old", "done", home="vault/projects/demo/completed/tasks")}),
    "put away and bound by the short name": case(
        {**WORLD, **bound("old"), **task("000-old", "done", home="vault/projects/demo/completed/tasks")}),
    "in both homes": case({**WORLD, **bound("align"), **task("002-align", "done", home="vault/projects/demo/completed/tasks",
                                                               log="the old log\n")}),
    "two tasks share the short name": case({**WORLD, **bound("align"), **task("004-align")}),
    "the short name is also a whole name": case({**WORLD, **bound("align"), **task("align")}),
    "bound to nothing there": case({**WORLD, **bound("009-gone\n")}),
    "bound to a task with no plan": case({**WORLD, **bound("005-empty"), "vault/projects/demo/tasks/005-empty/progress.md": "x\n"}),
    "bound to a blank plan": case({**WORLD, **bound("005-blank"), **task("005-blank", plan=" \n")}),
    "a blank binding": case({**WORLD, **bound(" \n")}),
    "a binding to the unnamed plan": case({**WORLD, **bound("PLAN.md")}),
    "a binding that climbs": case({**WORLD, **bound("../../other")}),
    "a log that is not there": case({**WORLD, **bound("005-new"), **task("005-new", log=None)}),
    "a blank log": case({**WORLD, **bound("005-new"), **task("005-new", log="\n \n")}),
    "a log with Windows line ends": case({**WORLD, **bound("005-win"), **task("005-win", log="one\r\ntwo\r\n")}),
    # Which tasks are open.
    "no tasks": case({**NESTED, **DEMO}),
    "a dropped task": case({**WORLD, **task("006-no", "dropped")}),
    "a task with no tracker": case({**WORLD, "vault/projects/demo/tasks/006-bare/plan.md": "# plan\n"}),
    "a tracker with a field of its own": case({**WORLD, **task("006-odd", text=tracker("done", more="owner: me\n"))}),
    "a tracker with a field twice": case({**WORLD, **task("006-odd", text=tracker("done", more="project: demo\n"))}),
    "a tracker with every field": case({**WORLD, **task("006-full", text=tracker(
        "done", title="\"A \\\"quoted\\\" title: one\"", closed=" 2026-06-03",
        more="importance: 3\nissue: 12\ndesign: 'it''s here'\nsensitivity: private\nactivity: 0.7\nlast_worked: 2026-06-02\n"))}),
    "a tracker with a bad issue": case({**WORLD, **task("006-odd", text=tracker("done", more="issue: twelve\n"))}),
    "a tracker with a bad activity": case({**WORLD, **task("006-odd", text=tracker("done", more="activity: low\n"))}),
    "a tracker with an odd activity": case({**WORLD, **task("006-odd", text=tracker("done", more="activity: 1_0.5e-1\n"))}),
    "a tracker with a hex activity": case({**WORLD, **task("006-odd", text=tracker("done", more="activity: 0x1p-2\n"))}),
    "a tracker with a broken quote": case({**WORLD, **task("006-odd", text=tracker("done", title='"a "b" c"'))}),
    "a tracker with a list": case({**WORLD, **task("006-odd", text=tracker("done", more="  - one\n"))}),
    "a tracker with links": case({**WORLD, **task("006-linked", text=tracker(
        "done", body="[[projects/demo/tasks/x/plan|Plan]] · [[projects/demo/tasks/x/progress|Progress log]]\n\n"
                     "Artifacts: [[projects/demo/tasks/x/run|run]]\n\n" + BODY))}),
    "a tracker with its links the wrong way round": case({**WORLD, **task("006-odd", text=tracker(
        "done", body="Artifacts: [[a/run|run]]\n\n[[a/plan|Plan]]\n\n" + BODY))}),
    "a tracker with a word before the sections": case({**WORLD, **task("006-odd", text=tracker("done", body="Hello.\n\n" + BODY))}),
    "a tracker with a section missing": case({**WORLD, **task("006-odd", text=tracker("done", body=BODY.replace("## State", "### State")))}),
    "a tracker with a section too many": case({**WORLD, **task("006-odd", text=tracker("done", body=BODY + "\n## Later\n"))}),
    "a tracker that never closes its head": case({**WORLD, **task("006-odd", text="---\nkind: tracker\nstatus: done\n")}),
    "a tracker of another kind": case({**WORLD, **task("006-odd", text=tracker("done").replace("kind: tracker", "kind: plan"))}),
    "a tracker with no closed line": case({**WORLD, **task("006-odd", text=tracker("done").replace("closed:\n", ""))}),
    "a tracker with Windows line ends": case({**WORLD, **task("006-win", text=tracker("done").replace("\n", "\r\n"))}),
    # Where the vault keeps the project.
    "a flat vault": case({**DEMO, **bound("002-align"), "vault/.obsidian/app.json": "{}",
                          **task("002-align")}, {**VAULT, "plugins.obsidian-vault.memory_root": ""}),
    "the older layout": case({**DEMO, **bound("002-align"), **task("002-align", home="vault/agent/desk/projects/demo/tasks")}),
    "the oldest layout": case({**DEMO, **bound("002-align"), **task("002-align", home="vault/agent/personal-projects/demo/tasks")}),
    "the newest layout wins": case({**WORLD, **bound("002-align"), **task("007-old", home="vault/agent/desk/projects/demo/tasks")}),
    "a projects folder beside a vault that is its own": case(
        {**DEMO, **bound("002-align"), **task("002-align"), "vault/.obsidian/app.json": "{}", "vault/agent/.obsidian/app.json": "{}"}),
    "a projects folder with no vault around it": case({**DEMO, **bound("002-align"), **task("002-align"), "vault/agent/memory/x.md": "x\n"}),
    "a project the vault does not hold": case({**NESTED, "proj/.harness/project.json": '{"vault_project": "new"}', **PAIR}),
    # What the project is called.
    "named by its repository": case({**WORLD, "proj/.harness/project.json": '{"github": {"repo": "me/demo.git"}}'}),
    "named by git": case({k: v for k, v in WORLD.items() if k not in DEMO}, git="https://example.com/me/demo.git/"),
    "named by git over ssh": case({k: v for k, v in WORLD.items() if k not in DEMO}, git="git@example.com:demo.git"),
    "named by git, through a link to a folder in the repository": case(
        {**{k: v for k, v in WORLD.items() if k not in DEMO}, "repo/sub/x.txt": "x\n", "repo/.git/HEAD": "ref: refs/heads/main\n",
         "repo/.git/objects/x": "", "repo/.git/refs/x": "",
         "repo/.git/config": "[core]\n\trepositoryformatversion = 0\n[remote \"origin\"]\n\turl = https://example.com/me/demo.git\n"},
        links={"proj": "repo/sub"}),
    "named by nothing": case({**{k: v for k, v in WORLD.items() if k not in DEMO}, **PAIR}),
    "a name that climbs": case({**WORLD, **PAIR, "proj/.harness/project.json": '{"vault_project": "../demo"}'}),
    "a project file that is not UTF-8": case(
        {**WORLD, "proj/.harness/project.json": b'{"vault_project": "other", "owner": "Jos\xe9"}'}, git="https://example.com/me/demo.git"),
    "a project file that is not JSON": case({**WORLD, **PAIR, "proj/.harness/project.json": "{"}),
    # The storage in use.
    "no config": case({**DEMO, **PAIR}, None),
    "a config that is not JSON": case({**DEMO, **PAIR}, "{"),
    "a config that is a list": case({**DEMO, **PAIR}, "[]"),
    "no storage named": case({**WORLD, **PAIR}, {k: v for k, v in VAULT.items() if k != "storage.backend"}),
    "a blank storage": case({**WORLD, **PAIR}, {**VAULT, "storage.backend": " "}),
    "a storage nobody has": case({**WORLD, **PAIR}, {**VAULT, "storage.backend": "tapes"}),
    "a vault that is gone": case({**DEMO, **PAIR}, VAULT),
    "the device's own storage": case({**WORLD, **PAIR}, {**VAULT, **LOCAL}),
    "a config from before storage.backend": case({**DEMO, **bound("002-align"), "vault/.obsidian/app.json": "{}", **task("002-align")},
                                                 {"vault_path": "{R}/vault"}),
    "an exported memory root": case({**WORLD, **bound("002-align")}, None, env={"MEMORY_ROOT": "{R}/vault/agent"}),
    "the old name of the export": case({**WORLD, **bound("002-align")}, None, env={"MEMORY_VAULT_PATH": "{R}/vault/agent"}),
    "an export that is not there": case({**WORLD, **PAIR}, None, env={"MEMORY_ROOT": "{R}/nowhere"}),
    "an export under device storage": case({**WORLD, **PAIR}, LOCAL, env={"MEMORY_ROOT": "{R}/vault/agent"}),
    "a dev session and the live vault": case({**WORLD, **PAIR, "home/.claude/.agentm-config.json": json.dumps(VAULT)}),
    "a dev session and storage of the device's own": case(
        {**WORLD, **PAIR, "home/.claude/.agentm-config.json": json.dumps(VAULT)}, {**VAULT, **LOCAL}),
    "a dev session, a new repository, the device's own list": case(
        {**NESTED, **DEMO, "device/_meta/repos.json": '{"repos": [{"slug": "demo"}]}',
         "home/.claude/.agentm-config.json": json.dumps(VAULT)}, {**VAULT, **LOCAL}, git=""),
    "a dev session, a new repository, no list": case(
        {**NESTED, **DEMO, "home/.claude/.agentm-config.json": json.dumps(VAULT)}, {**VAULT, **LOCAL}, git=""),
    "a dev session and a storage nobody has": case(
        {**WORLD, **PAIR, "home/.claude/.agentm-config.json": json.dumps(VAULT)}, {**VAULT, "storage.backend": "tapes"}),
    "a vault path with a space after it": case({**WORLD, **bound("002-align")}, {**VAULT, "plugins.obsidian-vault.vault_path": "{R}/vault "}),
    "a blank vault path and an old one": case(
        {**WORLD, **bound("002-align")}, {**VAULT, "plugins.obsidian-vault.vault_path": " ", "vault_path": "{R}/vault"}),
    "a blank export": case({**WORLD, **bound("002-align")}, env={"MEMORY_ROOT": " "}),
    "a blank export and one by the old name": case({**WORLD, **bound("002-align")},
                                                   env={"MEMORY_ROOT": " ", "MEMORY_VAULT_PATH": "{R}/vault/agent"}),
    "a blank export and one by the old name, no config": case(
        {**WORLD, **bound("002-align")}, None, env={"MEMORY_ROOT": " ", "MEMORY_VAULT_PATH": "{R}/vault/agent"}),
    "an install folder under ~": case({**WORLD, **PAIR}, env={"AGENTM_INSTALL_PREFIX": "~/../prefix "}),
    "a blank install folder": case({**WORLD, **PAIR, "home/.claude/.agentm-config.json": json.dumps(VAULT)}, LOCAL,
                                   env={"AGENTM_INSTALL_PREFIX": " ", "AGENTM_HOME": ""},
                                   links={"home/.local/share/agentm/current": _REPO}),
    # Plans kept in the repository.
    "a mode in UTF-16": case({**WORLD, **PAIR, **bound("002-align"), "proj/.harness/.project-mode": "local\r\n".encode("utf-16")}),
    "plans kept here": case({**WORLD, **PAIR, "proj/.harness/.project-mode": "Local\n"}),
    "this device keeps plans here": case({**WORLD, **PAIR}, {**VAULT, "state_mode": " LOCAL "}),
    "this repository uses the vault all the same": case({**WORLD, "proj/.harness/.project-mode": "vault"}, {**VAULT, "state_mode": "local"}),
    "a plan and no log": case({**DEMO, "proj/.harness/PLAN.md": "# plan\n"}, LOCAL),
    "a blank unnamed plan": case({**DEMO, **PAIR, "proj/.harness/PLAN.md": ""}, LOCAL),
    "named plans": case({**DEMO, **PAIR, **bound("b"), "proj/.harness/PLAN-b.md": "# b\n", "proj/.harness/progress-b.md": "b\n",
                         "proj/.harness/PLAN-a.md": "# a\n", "proj/.harness/PLAN.archive.20260601-c.md": "# c\n",
                         "proj/.harness/PLAN-a (conflicted copy 2026-06-12).md": "# a\n", "proj/.harness/PLAN-a [Conflict].md": "# a\n",
                         "proj/.harness/PLAN-a (2).md": "# a\n", "proj/.harness/PLAN-a(2).md": "# a\n"}, LOCAL),
    "a plan file with no name": case({**DEMO, **PAIR, "proj/.harness/PLAN-.md": "# x\n"}, LOCAL),
    "a named plan that is blank": case({**DEMO, **PAIR, **bound("b"), "proj/.harness/PLAN-b.md": "\n"}, LOCAL),
    "a named plan that is gone": case({**DEMO, **PAIR, **bound("b")}, LOCAL),
    "a repository's own tasks folder": case({**DEMO, "proj/.harness/tasks/001-x/plan.md": "# x\n"}, LOCAL),
    # Whether to offer to set the repository up.
    "a new repository": case({"proj/go.mod": "module x\n"}, LOCAL, git="https://example.com/me/x.git"),
    "a new repository, named by nothing": case({"proj/go.mod": "module x\n"}, VAULT, git=""),
    "a worktree": case({"proj/.git": "gitdir: {R}/nowhere\n"}, LOCAL),
    "the vault": case({"proj/agent/memory/x.md": "x\n"}, {**VAULT, "plugins.obsidian-vault.vault_path": "{R}/proj"}, git=""),
    "the vault, by a link": case({"proj/agent/memory/x.md": "x\n"}, {**VAULT, "plugins.obsidian-vault.vault_path": "{R}/linked"}, git="", links={"linked": "proj"}),
    "a repository inside the vault": case({"agent/memory/x.md": "x\n"}, {**VAULT, "plugins.obsidian-vault.vault_path": "{R}"}, git=""),
    "a repository beside the vault": case({"pro/agent/memory/x.md": "x\n"}, {**VAULT, "plugins.obsidian-vault.vault_path": "{R}/pro"}, git=""),
    "left alone": case({"proj/.agentm-no-register": ""}, LOCAL, git=""),
    "agentm's own source": case({"proj/harness/x.md": "x\n", "proj/scripts/harness_memory.py": ""}, LOCAL, git=""),
    "set up, by its own file": case({"proj/.harness/project.json": '{"skills": {"memory": {}}}'}, LOCAL, git=""),
    "a skills block with nothing in it": case({"proj/.harness/project.json": '{"skills": {}}'}, LOCAL, git=""),
    "set up, by the vault's file": case({**NESTED, **DEMO, "vault/projects/demo/desk/project.json": '{"skills": {"memory": {}}}'}, git=""),
    "set up here and not in the vault": case(
        {**NESTED, "proj/.harness/project.json": '{"vault_project": "demo", "skills": {"memory": {}}}'}, git=""),
    "set up, by the registry": case({**DEMO, "state/repos.json": '{"repos": [{"slug": "demo"}]}'}, LOCAL, git=""),
    "a registry that names others": case({**DEMO, "state/repos.json": '{"repos": [{"slug": "x"}]}'}, LOCAL, git=""),
    "a registry that is not JSON": case({**DEMO, "state/repos.json": "{"}, LOCAL, git=""),
    "set up, by the vault's registry": case({**NESTED, **DEMO, "vault/_meta/repos.json": '{"repos": [{"slug": "demo"}]}'}, git=""),
    "the vault's registry when the state folder has one": case(
        {**NESTED, **DEMO, "vault/_meta/repos.json": '{"repos": [{"slug": "demo"}]}', "state/repos.json": '{"repos": []}'}, git=""),
    "set up, by the device's registry": case({**DEMO, "device/_meta/repos.json": '{"repos": [{"slug": "demo"}]}'}, LOCAL, git=""),
    "a storage that is gone, in a new repository": case({**DEMO}, VAULT, git=""),
}


DEMO_DIR = "vault/projects/demo/"
MARKER = ("\n## compaction event — 2026-06-02T10:30:00Z\n- trigger: auto\n- branch: main\n"
          "- The session was compacted at this point. Entries above this marker\n"
          "  were written before the context was lost; the compaction summary\n"
          "  alone does not carry the per-file specifics /work needs.\n")
LONG = "## Objective\n\nDone.\n\n## State\n\n" + "\n\n".join(f"  state {i} " + "é" * 200 for i in range(6)) + \
    "\n\n## Next\n\n" + "\n".join(f"- [ ] next {i}" for i in range(5)) + "\n\n## Outcome\n"
OWN = {DEMO_DIR + "tracker.md": tracker("active", body=LONG)}


def capture(name: str, head: "str | bytes") -> dict:
    return {f"vault/agent/memory/{name}.md": head}


# What only the brief reads; each of CASES is asked too.
BRIEFS = {
    "a project and its task": case({**WORLD, **bound("002-align"), **OWN, DEMO_DIR + "tasks/002-align/tracker.md": tracker("active", body=LONG)}),
    "a project with no task bound": case({**WORLD, **OWN}),
    "a project bound to a task that is not there": case({**WORLD, **OWN, **bound("009-gone")}),
    "a project whose tracker says nothing": case({**WORLD, DEMO_DIR + "tracker.md": tracker(
        "active", body="## Objective\n\nDone.\n\n## State\n\n## Next\n\n## Outcome\n")}),
    "a project whose tracker cannot be read": case({**WORLD, DEMO_DIR + "tracker.md": "---\nkind: tracker\n"}),
    "a binding of two lines": case({**WORLD, **OWN, **bound("002-align\x0bmore\n")}),
    "a log that ends in markers": case({**WORLD, **bound("002-align"), DEMO_DIR + "tasks/002-align/progress.md": "one\ntwo\n" + MARKER + MARKER}),
    "a log that goes on after a marker": case(
        {**WORLD, **bound("002-align"), DEMO_DIR + "tasks/002-align/progress.md": "one\n" + MARKER + "- two\n- branch: x\n"}),
    "follow-ups": case({**WORLD, **OWN, DEMO_DIR + "followups.md": "- [ ] stray\n", DEMO_DIR + "docs/followups.md":
        "| Item | Status |\n|:--|--:|\n| A | ✅ |\n| B | open |\n| C |\n\n| Face | Count |\n|---|---|\n| D | 3 |\n\n- [ ] e\n- [x] f\n"}),
    "captures to file": case({**WORLD, **OWN, **capture("semantic/a", "---\nstatus: unfiled\nproject: demo\n---\n"),
                              **capture("semantic/b", "---\r\nstatus: \"unfiled\"\r\nproject: 'Demo' \r\n---\r\n"),
                              **capture("semantic/c", "---\nstatus: active\nproject: demo\n---\n"),
                              **capture("mocs/d", "---\nstatus: unfiled\nproject: demo\n---\n"),
                              **capture("procedural/e", b"---\nstatus: unfiled\ntitle: \xff\nproject: demo\n---\n"),
                              **capture("procedural/f", "status: unfiled\nproject: demo\n"),
                              **capture("procedural/g", "---\nstatus: unfiled\ntitle: " + "é" * 2100 + "\nproject: demo\n---\n")}),
    "a project kept to its folder, from inside": case({**WORLD, **OWN, DEMO_DIR + "project.yaml": "slug: demo\nrecall_cwd_match:\n  - /proj\n"}),
    "a project kept to its folder, from outside": case({**WORLD, **OWN, DEMO_DIR + "project.yaml": "slug: demo\nrecall_cwd_match:\n  - /else/\n"}),
    "a project kept to its folder, its name written another way": case(
        {**WORLD, **OWN, DEMO_DIR + "project.yaml": "slug: demo\nrecall_cwd_match:\n  - /else/\n",
         "proj/.harness/project.json": '{"vault_project": "demo/", "github": {"repo": "o/decoy"}}'}),
    "a project kept to its folder, its name in other letters": case(
        {"vault/projects/caf\u00e9/tracker.md": tracker("active"),
         "vault/projects/caf\u00e9/project.yaml": "slug: caf\u00e9\nrecall_cwd_match:\n  - /else/\n",
         "proj/.harness/project.json": '{"vault_project": "cafe\\u0301"}'}),
    "a project whose rule cannot be read": case({**WORLD, **OWN, DEMO_DIR + "project.yaml": "slug: demo\nrecall_cwd_match: /proj\n"}),
    "a project another one keeps out": case({**WORLD, **OWN, "vault/projects/other/project.yaml":
        "slug: other\nrecall_excludes: [demo]\ncode_paths:\n  - {R}/proj\n"}),
    "plans and trackers kept in the repository": case(
        {**DEMO, **bound("b"), "proj/.harness/PLAN-b.md": "# b\n", "proj/.harness/progress-b.md": "b\n", "proj/.harness/tracker-b.md": tracker("active")}, LOCAL),
    "a repository whose log is a link": case(
        {**DEMO, **bound("b"), "proj/.harness/PLAN-b.md": "# b\n", "proj/.harness/tracker-b.md": tracker("active"), "home/key": "private\n"}, LOCAL,
        links={"proj/.harness/progress-b.md": "home/key"}),
    "a repository whose tracker is a link": case(
        {**DEMO, **bound("b"), "proj/.harness/PLAN-b.md": "# b\n", "home/private.md": tracker("active")}, LOCAL,
        links={"proj/.harness/tracker-b.md": "home/private.md"}),
}


class OneAnswer(unittest.TestCase):
    def setUp(self) -> None:
        self.stub = Path(tempfile.mkdtemp(prefix="agentm-plan-stub-"))
        self.addCleanup(shutil.rmtree, self.stub, ignore_errors=True)
        (self.stub / "storage_vault.py").write_text("from vault_backend_stub import VaultBackend\nPROTOCOL = 'vault'\n",
                                                    encoding="utf-8")

    def build(self, c: dict) -> None:
        self.root = root = Path(tempfile.mkdtemp(prefix="agentm-plan-")).resolve()
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        for d in ("home", "proj", "prefix", "state", "tmp"):
            (root / d).mkdir()

        def put(rel: str, body: str) -> None:
            path = root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(body if isinstance(body, bytes) else body.replace("{R}", root.as_posix()).encode("utf-8"))

        for rel, body in c["files"].items():
            put(rel, body)
        for rel, target in c["links"].items():
            shutil.rmtree(root / rel, ignore_errors=True)
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).symlink_to(root / target, target_is_directory=(root / target).is_dir())
        if c["config"] is not None:
            put("prefix/.agentm-config.json", c["config"] if isinstance(c["config"], str) else json.dumps(c["config"]))
        self.env = {k: v for k, v in os.environ.items()
                    if not k.startswith(("AGENTM", "MEMORY_", "RECALL_", "XDG_", "CLAUDE", "GIT_", "OBSIDIAN"))}
        self.env.update(HOME=str(root / "home"), USERPROFILE=str(root / "home"), AGENTM_HOME=str(_REPO),
                        AGENTM_INSTALL_PREFIX=str(root / "prefix"), AGENTM_STATE_DIR=str(root / "state"),
                        AGENTM_DEVICE_LOCAL_ROOT=str(root / "device"), XDG_CACHE_HOME=str(root / "tmp" / "cache"),
                        OBSIDIAN_VAULT_SCRIPTS=str(self.stub), GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
                        GIT_CEILING_DIRECTORIES=str(root))
        self.env.update({k: v.replace("{R}", str(root)) for k, v in c["env"].items()})
        if c["git"] is not None:
            subprocess.run(["git", "init", "-q"], cwd=root / "proj", env=self.env, check=True, capture_output=True)
            if c["git"]:
                subprocess.run(["git", "remote", "add", "origin", c["git"]], cwd=root / "proj", env=self.env, check=True,
                               capture_output=True)

    def python(self, main, *args) -> tuple:
        """One command's exit code and lines; (None, []) for one that fell over."""
        out = io.StringIO()
        try:
            with mock.patch.dict(os.environ, self.env, clear=True), contextlib.redirect_stdout(out), \
                    contextlib.redirect_stderr(io.StringIO()):
                hm._reset_warn_state()
                return main(list(args)), out.getvalue().splitlines()
        except Exception:  # noqa: BLE001 — the hooks read a traceback as no answer
            return None, []

    def go(self, hook: str) -> str:
        r = go_hook.run(hook, {"cwd": str(self.root / "proj"), "trigger": "auto"}, self.env, cwd=self.root / "tmp")
        self.assertEqual((r.returncode, "goroutine" in r.stderr), (0, False), r.stderr)
        return r.stdout

    def files(self) -> dict:
        return {p.relative_to(self.root).as_posix(): p.read_bytes() for top in ("proj", "vault", "device")
                for p in (self.root / top).rglob("*") if p.is_file() and ".git" not in p.parts}

    def expected_context(self) -> dict:
        proj = self.root / "proj"
        code, lines = self.python(hm.main, "list-plans", "--project-root", str(proj))
        bound_to = [ln.partition("=")[2] for ln in lines if ln.startswith("active-binding=")]
        plans = [ln for ln in lines if not ln.startswith("active-binding=")]
        named = [p for p in plans if Path(p).name != "PLAN.md"]
        single = [p for p in plans if Path(p).name == "PLAN.md"]
        if named:
            at = None
            if bound_to:
                keys = {(Path(p).parent.name if Path(p).name == "plan.md" else Path(p).name[5:-3]): p for p in named}
                at = (bound_to[0], keys.get(bound_to[0], "DANGLING"))
            return {"paths": plans, "bound": at, "offer": False}
        if single and Path(single[0]).with_name("progress.md").is_file():
            return {"paths": [single[0], str(Path(single[0]).with_name("progress.md"))], "bound": None, "offer": False}
        code, _ = self.python(project_config.main, "should-nudge", str(proj))
        return {"paths": [], "bound": None, "offer": code == 0}

    def said_context(self) -> dict:
        out = self.go("harness-context")
        listed = [ln[ln.index(str(self.root)):] for ln in out.splitlines() if ln.startswith("  ") and str(self.root) in ln]
        at = None
        for ln in out.splitlines():
            if ln.startswith("Active plan (.harness/active-plan -> "):
                name, _, where = ln[len("Active plan (.harness/active-plan -> "):].partition("): ")
                at = (name, "DANGLING" if where.startswith("DANGLING - ") else where)
        return {"paths": listed, "bound": at, "offer": "[agentm] New project" in out}

    def expected_log(self) -> "str | None":
        code, lines = self.python(hm.main, "resolve-active-plan", "--project-root", str(self.root / "proj"))
        if code != 0:
            return None
        plan, log = lines[0].split("\t")
        return Path(log).name if Path(plan).is_file() and Path(log).is_file() else None

    def said_log(self) -> "str | None":
        out = self.go("compaction-reanchor")
        return out.partition("marker in ")[2].partition(" ")[0] if out else None

    def test_every_case(self) -> None:
        go_hook.agentmd()  # skip once, before the first case, where there is no Go
        for name, c in CASES.items():
            with self.subTest(name):
                self.build(c)
                before = self.files()
                # Go first: Python may rewrite an old config while it reads it.
                config = self.root / "prefix" / ".agentm-config.json"
                asked = config.read_bytes() if config.is_file() else None
                said, log = self.said_context(), self.said_log()
                self.assertEqual(self.files(), before, "a reading hook wrote something")
                self.go("compaction-marker")
                marked = {k: v for k, v in self.files().items() if before.get(k) != v}
                for rel in marked:
                    (self.root / rel).write_bytes(before[rel])

                want = self.expected_context()
                rewritten = config.read_bytes() if config.is_file() else None
                # The hook says nothing after half a second, so a loaded machine is
                # asked again, over the config Go read. Any other answer stands.
                for _ in range(3):
                    if said == want or said != {"paths": [], "bound": None, "offer": False}:
                        break
                    if asked is not None:
                        config.write_bytes(asked)
                    said = self.said_context()
                if rewritten is not None:
                    config.write_bytes(rewritten)
                self.assertEqual(said, want)
                self.assertEqual(log, self.expected_log())

                text = self.root / "tmp" / "text"
                text.write_text("\nMARK\n", encoding="utf-8")
                self.python(hm.main, "append-progress", "--project-root", str(self.root / "proj"), "--content-file", str(text))
                appended = {k: v for k, v in self.files().items() if before.get(k) != v}
                self.assertEqual(sorted(marked), sorted(appended), "the marker went to another log than Python's")
                for rel, body in marked.items():
                    self.assertEqual(appended[rel], before[rel] + b"\nMARK\n")
                    self.assertTrue(body.startswith(before[rel] + "\n## compaction event — ".encode("utf-8")), body)

    def brief(self) -> str:
        """Python's brief, or, where it has none, the plan block the hook prints in its place."""
        out = io.StringIO()
        with mock.patch.dict(os.environ, self.env, clear=True), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(io.StringIO()):
            code = project_brief.main(["--cwd", str(self.root / "proj")])
        if code == 0:
            return out.getvalue()
        self.env["AGENTM_PLAN_BLOCK_ONLY"] = "1"
        return self.go("harness-context")

    def test_every_brief(self) -> None:
        go_hook.agentmd()
        briefs = 0
        for name, c in {**CASES, **BRIEFS}.items():
            with self.subTest(name):
                self.build(c)
                before = self.files()
                said = self.go("project-brief")
                want = self.brief()
                if said != want:  # a loaded machine is asked once more
                    self.build(c)
                    said = self.go("project-brief")
                    want = self.brief()
                self.assertEqual(said, want)
                self.assertEqual(self.files(), before, "a reading hook wrote something")
                briefs += "Open follow-ups: " in want
        self.assertGreater(briefs, 30, "the cases no longer reach the brief")

    def test_the_marker_waits_for_a_python_writer(self) -> None:
        """The lock is the one Python takes, by the same key."""
        binary = go_hook.agentmd()
        for name, held in (("bound", "vault"), ("the older layout", "vault/agent")):
            with self.subTest(name):
                self.build(CASES[name])
                before = self.files()
                with vault_lock.vault_mutex(self.root / held, lock_root=self.root / "tmp" / "cache" / "agentm" / "locks"):
                    hook = subprocess.Popen([binary, "hook", "compaction-marker"], env=self.env, stdin=subprocess.PIPE,
                                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    hook.stdin.write(json.dumps({"cwd": str(self.root / "proj")}).encode("utf-8"))
                    hook.stdin.close()
                    with self.assertRaises(subprocess.TimeoutExpired, msg="the hook did not wait"):
                        hook.wait(timeout=1)
                    self.assertEqual(self.files(), before)
                self.assertEqual(hook.wait(timeout=30), 0)
                self.assertNotEqual(self.files(), before, "no marker once the lock was free")

    def test_the_cases_reach_both_answers(self) -> None:
        """A table where nothing is ever listed, bound, offered or marked would pass."""
        go_hook.agentmd()
        reached = set()
        for name in ("bound", "a new repository", "named plans", "plans kept here", "bound to nothing there"):
            self.build(CASES[name])
            want = self.expected_context()
            reached |= {k for k in ("paths", "bound", "offer") if want[k]}
            reached |= {"dangling"} if want["bound"] and want["bound"][1] == "DANGLING" else set()
            reached |= {"log"} if self.expected_log() else set()
        self.assertEqual(reached, {"paths", "bound", "offer", "dangling", "log"})


isolate_module(globals())

if __name__ == "__main__":
    unittest.main()
