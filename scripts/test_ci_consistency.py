"""test_ci_consistency.py — the local battery and CI must agree on "green".

The both-places rule (testInfra#3): every gate `scripts/check-all.sh` runs also
runs in CI — either as a direct workflow step, or via a documented unit-test
wrapper that subprocess-invokes the gate script from inside the auto-discovered
`scripts/test_*.py` suite. Nothing enforced this until now, which is how two
gates (`check-vault-lock-parity.sh` — testInfra#0, `verify-orchestration-briefing.sh`
— testInfra#1) went invisible to CI while the local battery stayed green.

This test parses the real files (text-level, on purpose — it asserts what the
files say, not what a YAML loader normalizes them into):

  1. Every `gate "<name>" <command...>` line in check-all.sh names a script that
     either appears as a step in tests-linux.yml, or is in `UNIT_WRAPPED` below
     with a wrapper file that actually references the gate by name (so the
     allowlist can't silently rot into "gate coverage none of us checked").
  2. The known gate flags ride along (--strict on check-wiki, --all on
     check-no-pii) in both check-all.sh and tests-linux.yml.
  3. ci-all.yml's WORKFLOWS list points at workflow FILES that exist — the
     aggregate waits by filename, so a rename silently breaks it.

Runs as part of the battery itself (unittest discovery over scripts/).
"""
import re
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
CHECK_ALL = REPO / "scripts" / "check-all.sh"
WORKFLOWS_DIR = REPO / ".github" / "workflows"
LINUX = WORKFLOWS_DIR / "tests-linux.yml"
CI_ALL = WORKFLOWS_DIR / "ci-all.yml"


def pr_gated_workflow_text():
    """Concatenated text of every workflow that runs on `pull_request`.

    Rule 1 asks whether a battery gate is visible to CI, and for most gates the
    answer lives in tests-linux.yml. The Go daemon's battery is the exception: it
    runs in its own matrix workflow (daemon.yml) because the per-OS Python
    workflows are what ci-all.yml polls, and extending those would couple the
    daemon's build to the aggregator's timing for no benefit.

    So the surface checked here is every pull_request-triggered workflow rather
    than one named file. That keeps the guarantee the rule exists for — a gate
    that gates a PR — while not requiring the daemon's gate to hide in a Python
    workflow. Restricting to `pull_request` is what keeps it a guarantee: a gate
    reachable only by manual dispatch would gate nothing.
    """
    parts = []
    for path in sorted(WORKFLOWS_DIR.glob("*.yml")):
        text = path.read_text(encoding="utf-8")
        head = text.split("jobs:", 1)[0]
        if "pull_request:" in head:
            parts.append(text)
    return "\n".join(parts)

GATE_FILE_RE = re.compile(r"[\w./*-]+\.(?:py|sh|ps1)\b")

# Gates that do not appear as a direct tests-linux.yml step but are exercised via
# a `scripts/test_*.py` file that subprocess-invokes (or, for check-worktree-slug
# and check-no-auto-worktree, both subprocess-invokes AND unit-tests the Python
# helper the gate delegates to) the gate script by name. Each entry is verified
# below to actually reference the gate — an allowlist entry whose wrapper no
# longer mentions the gate is exactly the silent-rot this test exists to prevent.
UNIT_WRAPPED = {
    # CONS-1: check-capability-resolver-one-way.py, check-opinion-resolver-one-way.py,
    # and check-process-seam-import-direction.sh were merged into
    # check-one-way-imports.py (one gate, three retargeted wrapper tests — any of
    # the three still mentions the merged gate by name).
    "check-one-way-imports.py": "test_process_seam.py",
    "check-kind-taxonomy.sh": "test_check_kind_taxonomy.py",
    "check-memory-root-consistency.py": "test_memory_root.py",
    "check-registry-hygiene.py": "test_check_registry_hygiene.py",
    # agentm-vault plan 05: the memory-root shape gate reads the live vault,
    # which CI has none of; its three states are unit-tested on fixtures.
    "check-memory-root-shape.py": "test_check_memory_root_shape.py",
    # agentm-vault plan 06: the three card gates read the live vault's class
    # directories (check-card-shape also its `personal/ideas/`, plan 13), which
    # CI has none of; each rule and both states are unit-tested on fixtures.
    "check-card-shape.py": "test_card_gates.py",
    "check-class-directories.py": "test_card_gates.py",
    "check-no-empty-tags.py": "test_card_gates.py",
    # agentm-vault plan 07: the root-notes gate reads the live vault, which CI
    # has none of; each rule and both states are unit-tested on fixtures.
    "check-root-notes.py": "test_map_gates.py",
    "check-calendar-root.py": "test_map_gates.py",
    # agentm-vault plan 09: the tracker gate reads the live projects space, which
    # CI has none of; its rules, places and self-test are unit-tested on fixtures.
    "check-tracker-schema.py": "test_check_tracker_schema.py",
    "check-multi-plan-naming.sh": "test_check_multi_plan_naming.py",
    "check-no-auto-worktree.sh": "test_worktree_slug_probe.py",
    "check-no-hardcoded-vault-path.py": "test_check_no_hardcoded_vault_path.py",
    "check-sync-artifacts.py": "test_drive_artifacts.py",
    "check-opinion-honesty.py": "test_check_opinion_honesty.py",
    "check-slop.py": "test_check_slop.py",
    # Needs a daemon, a vault and a warm embedder, none of which a runner has,
    # so the gate itself can only ever skip on CI. The wrapper covers everything
    # it decides *with* — the comparison, the exact paired test, and the refusal
    # to score an untrustworthy corpus — against fixtures.
    "check-retrieval-regression.sh": "test_eval_retrieval_shipped.py",
    # Needs crickets' real plugin set as ground truth, so it graceful-skips
    # wherever the sibling checkout is absent — including CI. Same posture (and
    # same reason) as check-slop.py's delegation to the crickets-side scanner.
    "check-crickets-plugin-refs.py": "test_check_crickets_plugin_refs.py",
    "check-storage-seam-no-path-leak.py": "test_storage_seam.py",
    "check-worktree-slug.sh": "test_worktree_slug_probe.py",
    # Report-only for now: it reads the repo's own wiki, so its findings are
    # the same everywhere, and the wrapper covers what it finds and skips.
    "check-insider-words.py": "test_check_insider_words.py",
}
# Note: check-vendored-parity.sh (CONS-1 merge of check-lib-parity.sh,
# check-vault-lock-parity.sh, check-storage-seam-vendor-parity.sh,
# check-hook-config-parity.sh, check-workflow-parity.sh) is NOT in this
# allowlist — it's a direct tests-linux.yml step, so rule 1 finds it there.


def battery_gate_lines():
    """The `gate "<name>" <command...>` lines from check-all.sh.

    A `gate_count` line is a gate that also shows its count in the table, so
    it is held to the same rule.
    """
    lines = []
    for line in CHECK_ALL.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if stripped.startswith(('gate "', 'gate_count "')):
            lines.append(stripped)
    return lines


class TestBatteryMatchesLinuxWorkflow(unittest.TestCase):
    """Rule 1: every battery gate is either a direct CI step or unit-wrapped."""

    def setUp(self):
        self.linux = LINUX.read_text(encoding="utf-8")
        self.ci_surface = pr_gated_workflow_text()
        self.gates = battery_gate_lines()
        self.assertGreaterEqual(
            len(self.gates), 6, "check-all.sh should declare at least 6 gates"
        )

    def test_every_battery_gate_visible_or_unit_wrapped(self):
        for gate in self.gates:
            tokens = GATE_FILE_RE.findall(gate)
            self.assertTrue(tokens, f"no script token found in gate line: {gate}")
            for token in tokens:
                # check-all runs scripts via their path; the workflow may too —
                # match on the basename so `scripts/x.py` == `x.py`.
                basename = token.rsplit("/", 1)[-1]
                if basename in self.ci_surface:
                    continue
                self.assertIn(
                    basename,
                    UNIT_WRAPPED,
                    f"battery gate references {basename!r} but no "
                    f"pull_request-triggered workflow runs it and it is not in "
                    f"UNIT_WRAPPED — the both-places rule is broken "
                    f"(gate line: {gate})",
                )

    def test_unit_wrapped_allowlist_entries_still_reference_their_gate(self):
        for gate_basename, wrapper_name in UNIT_WRAPPED.items():
            wrapper = REPO / "scripts" / wrapper_name
            self.assertTrue(
                wrapper.is_file(),
                f"UNIT_WRAPPED[{gate_basename!r}] names {wrapper_name!r}, which "
                f"does not exist — the allowlist entry is stale",
            )
            text = wrapper.read_text(encoding="utf-8")
            gate_slug = gate_basename.rsplit(".", 1)[0]
            self.assertIn(
                gate_slug,
                text.replace("_", "-"),
                f"{wrapper_name} no longer mentions {gate_basename!r} — the "
                f"UNIT_WRAPPED allowlist entry has rotted",
            )

    def test_gate_flags_match(self):
        battery = CHECK_ALL.read_text(encoding="utf-8")
        for script, flag in (("check-wiki.py", "--strict"), ("check-no-pii.sh", "--all")):
            for name, text in (("check-all.sh", battery), ("tests-linux.yml", self.linux)):
                pattern = re.compile(re.escape(script) + r"[^\n]*" + re.escape(flag))
                self.assertRegex(
                    text,
                    pattern,
                    f"{name} must run {script} with {flag}",
                )


class TestAggregateFilenameCoupling(unittest.TestCase):
    """Rule 3: ci-all.yml's WORKFLOWS list matches real workflow files."""

    def test_workflows_list_files_exist(self):
        text = CI_ALL.read_text(encoding="utf-8")
        m = re.search(r'WORKFLOWS="([^"]+)"', text)
        self.assertIsNotNone(m, 'ci-all.yml must declare WORKFLOWS="..."')
        names = m.group(1).split()
        # The three per-OS Python workflows and the Go daemon workflow (added
        # 2026-09-05: `aggregate` is the one required check, and a workflow
        # missing from this list gates nothing — #554 merged with the Go
        # suite red). The clone-free install and the release build joined with
        # task 209.
        self.assertEqual(
            sorted(names),
            ["clone-free", "daemon", "release", "tests-linux", "tests-mac", "tests-windows"],
            "ci-all.yml's WORKFLOWS list changed — update this test + the CI design",
        )
        for name in names:
            self.assertTrue(
                (WORKFLOWS_DIR / f"{name}.yml").is_file(),
                f"ci-all.yml waits on {name}.yml, which does not exist — "
                f"the aggregate (and the badge) would hang/fail",
            )


if __name__ == "__main__":
    unittest.main()
