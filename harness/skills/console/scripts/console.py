#!/usr/bin/env python3
"""console.py — the /console skill's composition script (CONS-7, Consolidation
arc Wave 2, CONSOLIDATION-VERDICT.md Ruling 7 — "the management dashboard as a
product").

The terminal report is text. The HTML page is the same ten sections as data,
drawn by `console_page.py`. "Latest brief" reads the morning note, or the last
digest when there is none.

Builds nothing new underneath: every section below reads or shells out to a
surface that already exists and is independently invocable on its own --

    Health          -> scripts/status.py (reads health_score.py's history.jsonl)
    Plans           -> scripts/queue_status_lite.py
    Board drift     -> crickets' check_project_sync.py, the read-only detector
                       (never report_drift.py, which posts a GitHub comment)
    Spend           -> scripts/health/observability_console.py's rollup,
                       refreshed on demand by scripts/runner/aggregator.py
    Memory activity -> harness/skills/memory/scripts/recall.py heat-policy
                       + direct vault directory counts
    Machinery       -> scripts/machinery_doctor.py (Consolidation follow-ups
                       batch, machinery-integrity lane, piece 3)
    Vault doctor    -> crickets' src/obsidian-vault/scripts/doctor_vault.py
    Vault lint      -> harness/skills/memory/scripts/vault_lint.py's --audit
                       report under <vault>/_meta/ (piece 1's scheduled job)

Read-only report: never mutates repo, vault, or board state. Every section
degrades to a one-line "n/a: <reason>" instead of raising whenever a dev-only
surface (health/spend/board-drift) is absent -- e.g. this isn't agentm's own
dev checkout, or a crickets sibling isn't reachable. Freshness-bearing
sections (health, vault doctor, vault lint) follow an
honest-dark convention -- a check that has genuinely never run says so
plainly ("dark" / "never run") rather than being omitted, matching
scripts/health/dark-checks.jsonl's own verified-live / explicit-dark /
never-silently-absent shape.

Usage:
    python3 console.py                          # terminal report
    python3 console.py --html [--output PATH]    # the static console page
"""
from __future__ import annotations

import argparse
import io
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

_HERE = Path(__file__).resolve().parent  # harness/skills/console/scripts/ (or the installed equivalent)
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

import console_page  # noqa: E402  (beside this file; draws the HTML page)


# ── repo / vault / sibling resolution ────────────────────────────────────────
def find_repo_root(start: "Path | None" = None) -> "Path | None":
    """Walk up from `start` (default cwd) looking for the agentm dev-checkout
    marker (`scripts/check-all.sh`). Returns None outside an agentm dev
    checkout -- the health/plans/spend/board-drift sections degrade
    gracefully in that case; memory activity works independently (it only
    needs a resolvable vault, which ships to every install)."""
    p = Path(start or Path.cwd()).resolve()
    for candidate in (p, *p.parents):
        if (candidate / "scripts" / "check-all.sh").is_file():
            return candidate
    return None


def find_crickets_root() -> "Path | None":
    """`$CRICKETS_SCRIPTS_DIR`'s repo root if set (mirrors
    scripts/runner/aggregator.py's own override convention), else None: the
    sections then read the installed crickets plugins."""
    env = os.environ.get("CRICKETS_SCRIPTS_DIR", "").strip()
    if env:
        p = Path(env).expanduser()
        # env may point at the tokens scripts dir itself (aggregator's own
        # convention) or at a repo root -- accept either by walking up to
        # find a `src/` sibling.
        for candidate in (p, *p.parents):
            if (candidate / "src" / "github-projects").is_dir():
                return candidate
        return None
    return None


def crickets_file(plugin: str, rel: str) -> "tuple[Path | None, str]":
    """(<rel> in crickets plugin <plugin>, why not). From the checkout
    $CRICKETS_SCRIPTS_DIR names, else from the installed plugin through
    agentm's scripts/crickets_plugins.py (crickets task 107)."""
    root = find_crickets_root()
    if root is not None:
        p = root / "src" / plugin / rel
        return (p, "") if p.is_file() else (None, f"{plugin} plugin not found in the crickets checkout")
    plugins = _crickets_plugins()
    if plugins is None:
        return None, "agentm's crickets_plugins.py not found"
    found = plugins.find(plugin, rel)
    return (found, "") if found is not None else (None, plugins.missing(plugin, rel))


def _crickets_plugins():
    """agentm's scripts/crickets_plugins.py beside this skill, loaded once; None
    when this copy of console.py is not inside an agentm tree."""
    import importlib.util
    module = sys.modules.get("agentm_crickets_plugins")
    if module is None:
        path = Path(__file__).resolve().parents[4] / "scripts" / "crickets_plugins.py"
        if not path.is_file():
            return None
        spec = importlib.util.spec_from_file_location("agentm_crickets_plugins", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        sys.modules["agentm_crickets_plugins"] = module
    return module


def _memory_scripts_dir() -> "Path | None":
    """The `memory` compound skill's scripts/, resolved as a sibling of this
    skill's own install location -- `<skills>/console/scripts/../../memory/
    scripts` in both source-tree and installed-tree layouts, since `console`
    and `memory` are installed side by side under the same `skills/` parent
    on every host (Claude Code `.claude/skills/`, Antigravity `.agents/
    skills/`). No dependency on an agentm dev checkout."""
    candidate = _HERE.parent.parent / "memory" / "scripts"
    return candidate if candidate.is_dir() else None


def _agentm_install_prefix() -> Path:
    """$AGENTM_INSTALL_PREFIX -> ~/.claude -- mirrors harness_memory's own
    convention (and doctor_vault.py's copy of it)."""
    raw = os.environ.get("AGENTM_INSTALL_PREFIX", "").strip()
    if raw:
        return Path(os.path.expanduser(raw))
    return Path.home() / ".claude"


def _read_config_vault_path() -> "Path | None":
    """Inline read of `<install-prefix>/.agentm-config.json`'s vault_path --
    the same tiny read doctor_vault.py's `_resolve_vault_path()` does, for
    the same reason: this must resolve even when no agentm dev checkout is
    reachable to import harness_memory from. Checks the plugin-namespaced
    key first, falls back to the legacy flat key (mirrors
    harness_memory._read_config_vault_path's read order without needing the
    import)."""
    config_path = _agentm_install_prefix() / ".agentm-config.json"
    if not config_path.is_file():
        return None
    try:
        data = json.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    raw = data.get("plugins.obsidian-vault.vault_path") or data.get("vault_path")
    if not isinstance(raw, str) or not raw.strip():
        return None
    p = Path(os.path.expanduser(raw.strip()))
    return p if p.is_dir() else None


def resolve_vault_path() -> "Path | None":
    """Reuse harness_memory.vault_path() when this is an agentm dev checkout
    (the canonical resolver, since it also carries the fail-loud
    storage.backend=vault guard); otherwise fall back to the same
    $MEMORY_ROOT env / on-device .agentm-config.json read every
    install-side script (doctor_vault.py, the memory hooks) already uses --
    so memory-activity/vault-doctor/vault-lint/dreaming resolve the same
    vault from any repo, not just an agentm dev checkout."""
    repo_root = find_repo_root()
    if repo_root is not None:
        scripts_dir = repo_root / "scripts"
        if str(scripts_dir) not in sys.path:
            sys.path.insert(0, str(scripts_dir))
        try:
            import harness_memory as hm  # type: ignore

            p = hm.memory_root()
            if p is not None:
                return p
        except Exception:
            pass
    env = (os.environ.get("MEMORY_ROOT") or os.environ.get("MEMORY_VAULT_PATH", "")).strip()
    if env:
        p = Path(env).expanduser()
        return p if p.is_dir() else None
    return _read_config_vault_path()


# ── freshness formatting (shared by health / vault-doctor / vault-lint /
#    dreaming sections -- the "last-fired timestamp" half of honest-dark) ────
def _format_age(ts: float, *, now: "float | None" = None) -> str:
    """`<UTC timestamp> (<relative age> ago)` -- e.g. `2026-07-10 06:03Z
    (18.4h ago)`. `now` is injectable for deterministic tests."""
    now = now if now is not None else time.time()
    when = datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d %H:%MZ")
    delta = max(0.0, now - ts)
    if delta < 3600:
        age = f"{int(delta // 60)}m ago"
    elif delta < 86400:
        age = f"{delta / 3600:.1f}h ago"
    else:
        age = f"{delta / 86400:.1f}d ago"
    return f"{when} ({age})"


# ── subprocess helper (injectable for hermetic tests) ────────────────────────
def _run(cmd: list, *, cwd: "Path | None" = None, timeout: int = 30, runner=subprocess.run):
    """Best-effort subprocess run. Returns (returncode, stdout, stderr); on any
    OSError/timeout, returncode is None (never raises) so a section degrades
    to "n/a" instead of blocking the whole report."""
    try:
        proc = runner(cmd, cwd=str(cwd) if cwd else None, capture_output=True, text=True, timeout=timeout)
        return proc.returncode, proc.stdout, proc.stderr
    except (OSError, subprocess.SubprocessError) as e:
        return None, "", str(e)


# ── sections: health / plans / board drift / spend ───────────────────────────
def _health_history_path(repo_root: Path, *, resolve_fn=None) -> Path:
    """`health_score.resolve_history_path()`, imported from the repo's own
    `scripts/health/` -- the vault-resolved location (device-local fallback
    for vault-less installs) since V8 proving Lane S, 2026-07-13. Falls back
    to the pre-localization repo path if the module can't be imported (e.g.
    a stale/partial checkout), so this stays best-effort like every other
    console.py section. `resolve_fn` is injectable (tests pass one to avoid
    the real health_score module -- possibly already cached in sys.modules
    by another test file -- winning over a fixture's fake repo_root)."""
    if resolve_fn is not None:
        return resolve_fn()
    health_dir = repo_root / "scripts" / "health"
    if str(health_dir) not in sys.path:
        sys.path.insert(0, str(health_dir))
    try:
        import health_score as hs  # type: ignore

        return hs.resolve_history_path()
    except Exception:
        return repo_root / "scripts" / "health" / "history.jsonl"


def _read_health_history_row(repo_root: Path, *, resolve_fn=None) -> "dict | None":
    """The health-scorecard's last recorded row, read directly from the
    resolved history ledger -- a plain file read rather than calling
    health_score.read_latest_history_row(), so a malformed or missing ledger
    degrades to None instead of a raised exception."""
    path = _health_history_path(repo_root, resolve_fn=resolve_fn)
    if not path.is_file():
        return None
    last_line = None
    try:
        with open(path, "r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if line:
                    last_line = line
    except (OSError, UnicodeDecodeError):
        return None
    if last_line is None:
        return None
    try:
        row = json.loads(last_line)
    except json.JSONDecodeError:
        return None
    return row if isinstance(row, dict) else None


def _read_health_history_ts(repo_root: Path, *, resolve_fn=None) -> "float | None":
    """The last row's `ts` (epoch seconds), or None."""
    ts = (_read_health_history_row(repo_root, resolve_fn=resolve_fn) or {}).get("ts")
    return float(ts) if isinstance(ts, (int, float)) else None


def section_health(repo_root: "Path | None", *, runner=subprocess.run, now: "float | None" = None, resolve_fn=None) -> str:
    if repo_root is None:
        return "Health: n/a (not an agentm dev checkout)"
    rc, out, err = _run([sys.executable, "scripts/status.py"], cwd=repo_root, runner=runner)
    if rc is None:
        return f"Health: n/a ({err})"
    if rc != 0:
        return (
            "Health: no scorecard history yet -- run `bash scripts/health/run-fast-tier.sh "
            "| python3 scripts/health/health_score.py --history` at least once"
        )
    text = out.strip() or "Health: (empty report)"
    ts = _read_health_history_ts(repo_root, resolve_fn=resolve_fn)
    if ts is None:
        # Honest-dark: status.py above printed a real row (rc == 0), so this
        # is a genuinely unexpected shape (a ts-less legacy row, or the
        # ledger vanishing between the two reads) rather than "never run" --
        # said plainly rather than silently omitted.
        return text + "\nLast nightly run: unknown (no ts on the latest history.jsonl row)"
    return text + f"\nLast nightly run: {_format_age(ts, now=now)}"


def section_plans(repo_root: "Path | None", *, runner=subprocess.run) -> str:
    if repo_root is None:
        return "Plans: n/a (not an agentm dev checkout)"
    rc, out, err = _run([sys.executable, "scripts/queue_status_lite.py"], cwd=repo_root, runner=runner)
    if rc is None:
        return f"Plans: n/a ({err})"
    return out.strip() or "Plans: no active plans."


def section_board_drift(repo_root: "Path | None", *, runner=subprocess.run) -> str:
    checker, why = crickets_file("github-projects", "scripts/check_project_sync.py")
    if checker is None:
        return f"Board drift: n/a ({why})"
    cwd = repo_root if repo_root is not None else Path.cwd()
    rc, out, err = _run([sys.executable, str(checker)], cwd=cwd, runner=runner)
    if rc is None:
        return f"Board drift: n/a ({err})"
    lines = [ln for ln in out.splitlines() if ln.strip()]
    return lines[0] if lines else "Board drift: (no output)"


def section_spend(repo_root: "Path | None", *, runner=subprocess.run) -> str:
    data = _spend_data(repo_root, runner=runner)
    if data is None:
        return _spend_unavailable_reason(repo_root, runner=runner)
    return (
        f"Spend: ${data['all_spend_usd']:.4f} total spend, all recorded sessions; "
        f"${data['total_spend_usd']:.4f} spend in named plans across {data['plan_count']} plan(s) "
        f"(${data['cost_per_plan_usd']:.4f}/plan)"
    )


def _spend_modules(repo_root: Path):
    scripts_dir = repo_root / "scripts"
    for p in (scripts_dir, scripts_dir / "health"):
        if str(p) not in sys.path:
            sys.path.insert(0, str(p))
    from runner import aggregator as agg  # type: ignore
    import observability_console as oc  # type: ignore

    return agg, oc


def _spend_data(repo_root: "Path | None", *, runner=subprocess.run,
                budget_config: "Path | None" = None) -> "dict | None":
    if repo_root is None:
        return None
    # Best-effort refresh so the report reflects the latest telemetry; a
    # refresh failure (most commonly: no crickets sibling to reuse
    # analyzer._compute_windows()) degrades to whatever rollup already
    # exists on disk, if any -- never raises.
    _run([sys.executable, "-m", "runner.aggregator"], cwd=repo_root / "scripts", runner=runner)
    try:
        agg, oc = _spend_modules(repo_root)
    except ImportError:
        return None
    db_path = agg.default_db_path()
    if not db_path.is_file():
        return None
    try:
        return oc.compute_console_data(db_path, budget_config=budget_config)
    except ValueError:
        return None


def section_runner_jobs(repo_root: "Path | None", *, state_root: "Path | None" = None,
                         now: "float | None" = None) -> str:
    """Per-registered-job honesty surface (2026-07-17 finding: a launchd-
    triggered runner cycle can go dark for days -- wrong CWD-relative job
    discovery on this machine was one cause -- with zero visible error, and
    separately, `cycle.py`'s lookback re-anchor writes a "status": "done"
    marker that is byte-identical to a real completion in every field except
    `last_real_run`/`missed`). Reports each non-dry-run registered job's last
    GENUINE execution, flagged when the due-clock has been silently
    re-anchored past it without one."""
    jobs, why = _runner_jobs(repo_root, state_root=state_root)
    if why:
        return why
    now = now if now is not None else time.time()
    lines = []
    for job in jobs:
        if job["last"] is None:
            lines.append(f"  {job['name']}: never run for real")
            continue
        line = f"  {job['name']}: last real run {_format_age(job['last'], now=now)}"
        if job["overdue"]:
            line += " -- OVERDUE (re-anchored past its lookback without running)"
        lines.append(line)
    return "Runner jobs:\n" + "\n".join(lines)


def _runner_jobs(repo_root: "Path | None", *, state_root: "Path | None" = None) -> "tuple[list, str]":
    """(each registered job's name, last real run and overdue flag, by name; or
    why there are none)."""
    if repo_root is None:
        return [], "Runner jobs: n/a (not an agentm dev checkout)"
    scripts_dir = repo_root / "scripts"
    if str(scripts_dir) not in sys.path:
        sys.path.insert(0, str(scripts_dir))
    try:
        from runner import home as rhome
        from runner import manifest as rmanifest
        from runner import state as rstate
    except ImportError as e:
        return [], f"Runner jobs: n/a ({e})"
    try:
        jobs = rmanifest.load_manifests(rhome.jobs_dir())
    except (rmanifest.ManifestError, OSError) as e:
        # OSError (e.g. a directory matching *.yaml/*.yml under .harness/jobs/,
        # which load_manifests() doesn't itself guard against) alongside the
        # expected ManifestError -- this section must degrade like every
        # other one in this file, never raise past gather_report().
        return [], f"Runner jobs: n/a ({e})"
    real_jobs = [j for j in jobs if not j.dry_run]
    if not real_jobs:
        return [], f"Runner jobs: none registered (or all still dry-run) under {rhome.jobs_dir()}"
    out = []
    for job in sorted(real_jobs, key=lambda j: j.name):
        marker = rstate.read_marker(job.name, state_root=state_root)
        last = rstate.last_real_run_epoch(marker)
        out.append({"name": job.name, "last": last, "enabled": job.enabled,
                    "overdue": last is not None and bool(rstate.was_last_advance_a_miss(marker))})
    return out, ""


def _spend_unavailable_reason(repo_root: "Path | None", *, runner=subprocess.run) -> str:
    if repo_root is None:
        return "Spend: n/a (not an agentm dev checkout)"
    try:
        agg, oc = _spend_modules(repo_root)
    except ImportError as e:
        return f"Spend: n/a ({e})"
    db_path = agg.default_db_path()
    if not db_path.is_file():
        return "Spend: n/a (no rollup yet -- run `python3 -m runner.aggregator` from scripts/)"
    try:
        oc.compute_console_data(db_path)
    except ValueError as e:
        return f"Spend: n/a ({e})"
    return "Spend: n/a"


# ── section: memory activity ─────────────────────────────────────────────────
_INBOX_SKIP = {"_index.md", "readme.md", "_readme.md"}
_CURATED_SKIP_DIRS = {"_inbox", "_skill-watchlist", "_watchlist", "_archive", "_opinions"}


def count_inbox(vault: Path) -> "int | None":
    """How many memories are waiting to be looked at, or None when the queue
    cannot be read.

    Filing v2 removed the staging directory this used to count: a capture
    lands in its class folder carrying `status: unfiled` or a low confidence
    stamp, and the review queue became a query. Reading `memory/_inbox/`
    returned zero from the day the directory went until 2026-09-06.

    The query is the memory skill's `needs_review.py`, so the import puts
    `_memory_scripts_dir()` on `sys.path` first, as `heat_policy_report()`
    does. Until 2026-09-13 it imported the module bare.
    That worked only when an earlier call had already added the directory,
    and the import error it hit otherwise was counted as an empty queue. A
    queue this cannot read is None now, and `section_memory()` says n/a.

    NOTE: `agentmd hook session-start` counts the same queue for its briefing
    (daemon/internal/recallhook, countWaiting). test_go_session_records.py holds
    the two to one answer."""
    mem_dir = _memory_scripts_dir()
    if mem_dir is None:
        return None
    if str(mem_dir) not in sys.path:
        sys.path.insert(0, str(mem_dir))
    try:
        import needs_review  # type: ignore

        return int(needs_review.summary(vault).get("total", 0))
    except Exception:
        return None


def _is_supplement_home(p: Path, rel: Path) -> bool:
    """Filing-v2 part 3: the accumulate loop's lanes live under
    `crystallized/<opinion>/` and their served files beside the crystallized
    memories — supplements, not curated entries (the flat files are told by
    their kind)."""
    if tuple(rel.parts[:1]) != ("crystallized",):
        return False
    if len(rel.parts) > 2:
        return True
    try:
        with p.open(encoding="utf-8") as fh:
            head = fh.read(1024)
    except OSError:
        return False
    return "kind: opinion-supplement" in head.split("\n---", 1)[0]


def newest_curated_entries(vault: Path, n: int = 5) -> list:
    personal = vault / "memory"
    if not personal.is_dir():
        return []
    candidates = []
    try:
        for p in personal.rglob("*.md"):
            if not p.is_file():
                continue
            try:
                rel = p.relative_to(personal)
            except ValueError:
                continue
            if rel.parts and rel.parts[0] in _CURATED_SKIP_DIRS:
                continue
            if _is_supplement_home(p, rel):
                continue
            try:
                mtime = p.stat().st_mtime
            except OSError:
                continue
            candidates.append((mtime, rel.as_posix()))
    except OSError:
        return []
    candidates.sort(reverse=True)
    return [name for _, name in candidates[:n]]


def heat_policy_report(vault: "Path | None") -> str:
    if vault is None:
        return "Heat-policy: n/a (no vault resolved)"
    mem_dir = _memory_scripts_dir()
    if mem_dir is None:
        return "Heat-policy: n/a (memory skill not installed alongside console)"
    if str(mem_dir) not in sys.path:
        sys.path.insert(0, str(mem_dir))
    try:
        import heat_policy as hp  # type: ignore
    except ImportError as e:
        return f"Heat-policy: n/a ({e})"
    buf = io.StringIO()
    try:
        result = hp.run_policy(vault, dry_run=True, stderr=buf)
    except Exception as e:  # never let a heat-policy surprise sink the whole report
        return f"Heat-policy: n/a ({e})"
    if result.get("too_early"):
        detail = "too early to judge (not enough sessions recorded yet)"
    else:
        detail = f"{len(result['demoted'])} candidate(s) to demote, {len(result['promoted'])} to promote"
    extras = []
    if result.get("pinned_skipped"):
        extras.append(f"{len(result['pinned_skipped'])} pinned (skipped)")
    if result.get("floor_skipped"):
        extras.append(f"{result['floor_skipped']} skipped (always-load floor)")
    if extras:
        detail += "; " + "; ".join(extras)
    return f"Heat-policy (dry-run): {detail}"


def section_memory(vault: "Path | None") -> str:
    if vault is None:
        return (
            "Memory activity: n/a (no vault resolved -- set MEMORY_ROOT or "
            "configure plugins.obsidian-vault.vault_path)"
        )
    lines = []
    inbox_n = count_inbox(vault)
    if inbox_n is None:
        lines.append("Inbox: n/a (the memory skill's review queue could not be read)")
    else:
        lines.append(f"Inbox: {inbox_n} unreviewed entr{'y' if inbox_n == 1 else 'ies'}")
    newest = newest_curated_entries(vault)
    lines.append("Newest curated entries: " + (", ".join(newest) if newest else "none found"))
    lines.append(heat_policy_report(vault))
    # recall-trace (Loose Ends Release 8): a documented pointer, not a new
    # row -- "why did entry X surface" is a per-slug drill-down, not a
    # summary metric this section's always-rendered rollup should carry.
    lines.append("Drill down: `memory-recall trace <slug>` -- why did an entry surface")
    return "\n".join(lines)


# ── section: machinery integrity (Consolidation follow-ups batch, piece 3) ──
def section_machinery(repo_root: "Path | None", *, runner=subprocess.run) -> str:
    """Composes over `scripts/machinery_doctor.py` (piece 2) rather than
    re-deriving its checks -- the console's job is to surface the summary
    + every non-OK row, not to re-implement the inventory."""
    if repo_root is None:
        return "Machinery: n/a (not an agentm dev checkout)"
    rc, out, err = _run(
        [sys.executable, "scripts/machinery_doctor.py", "--format", "json"], cwd=repo_root, runner=runner
    )
    if rc is None:
        return f"Machinery: n/a ({err})"
    try:
        payload = json.loads(out)
    except (json.JSONDecodeError, TypeError):
        return "Machinery: n/a (unparseable machinery_doctor.py output)"
    summary = payload.get("summary", {}) if isinstance(payload, dict) else {}
    checks = payload.get("checks", []) if isinstance(payload, dict) else []
    line = (
        f"Machinery: {summary.get('OK', 0)} OK, {summary.get('WARN', 0)} WARN, "
        f"{summary.get('FAIL', 0)} FAIL, {summary.get('UNVERIFIED', 0)} UNVERIFIED"
    )
    concerning = [c for c in checks if isinstance(c, dict) and c.get("status") in ("FAIL", "UNVERIFIED")]
    if concerning:
        detail_lines = [f"  [{c.get('status')}] {c.get('name')}: {c.get('detail')}" for c in concerning]
        line += "\n" + "\n".join(detail_lines)
    return line


# ── section: vault doctor (Consolidation follow-ups batch, piece 3b) ────────
def section_vault_doctor(vault: "Path | None", *, runner=subprocess.run, now: "float | None" = None) -> str:
    """A live check, run fresh every console invocation (unlike vault-lint's
    dated report below) -- `doctor_vault.py` has no persisted run history of
    its own, so "when it ran" is honestly "just now, by this console call,"
    not a stale cached timestamp."""
    lines, why = _vault_doctor_lines(vault, runner=runner)
    if why:
        return why
    body = "\n".join(f"  {ln}" for ln in lines) if lines else "  (no output)"
    now = now if now is not None else time.time()
    checked = datetime.fromtimestamp(now, tz=timezone.utc).strftime("%Y-%m-%d %H:%MZ")
    return f"Vault doctor (live check, {checked}):\n{body}"


def _vault_doctor_lines(vault: "Path | None", *, runner=subprocess.run) -> "tuple[list, str]":
    """(the doctor's rows, or why it did not run)."""
    script, why = crickets_file("obsidian-vault", "scripts/doctor_vault.py")
    if script is None:
        return [], f"Vault doctor: n/a ({why})"
    args = [sys.executable, str(script)]
    if vault is not None:
        args += ["--vault-path", str(vault)]
    rc, out, err = _run(args, runner=runner)
    if rc is None:
        return [], f"Vault doctor: n/a ({err})"
    return [ln.strip() for ln in out.splitlines() if ln.strip() and not ln.startswith("[doctor_vault]")], ""


# ── section: vault lint (Consolidation follow-ups batch, piece 1 + 3b) ──────
_VAULT_LINT_SUMMARY_RE = re.compile(r"\*\*Summary:\*\*\s*(.+)")


def _extract_vault_lint_summary(path: Path) -> str:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return "(unreadable report)"
    m = _VAULT_LINT_SUMMARY_RE.search(text)
    return m.group(1).strip() if m else "(summary line not found in report)"


def _engine_state_dir() -> "Path":
    """The engine state directory (filing-v2 part 2a) — machine state left
    the vault. A deliberate tiny copy of the family resolver, pinned equal to
    the others by `scripts/test_engine_state_parity.py`."""
    import os
    from pathlib import Path as _P
    override = os.environ.get("AGENTM_STATE_DIR", "").strip()
    return _P(override).expanduser() if override else _P.home() / ".local" / "state" / "agentm"


def _lint_report_path(vault: Path) -> "Path | None":
    lint_dir = vault / "diagnostics" / "lint"
    # The lint keeps one page (task 201); a dated report is read only where
    # an older run left one and no page exists yet.
    page = lint_dir / "latest_vault_lint.md"
    if page.is_file():
        return page
    reports = sorted(lint_dir.glob("vault-lint-*.md")) if lint_dir.is_dir() else []
    return reports[-1] if reports else None


def section_vault_lint(vault: "Path | None", *, now: "float | None" = None) -> str:
    if vault is None:
        return "Vault lint: n/a (no vault resolved)"
    latest = _lint_report_path(vault)
    if latest is None:
        return (
            "Vault lint: dark -- no latest_vault_lint.md report under diagnostics/lint/ yet "
            "(the weekly job may not be registered on this machine or has never fired; "
            "see templates/jobs/vault-lint.yaml)"
        )
    summary = _extract_vault_lint_summary(latest)
    try:
        mtime = latest.stat().st_mtime
    except OSError:
        mtime = None
    when = _format_age(mtime, now=now) if mtime is not None else "unknown"
    return f"Vault lint: {summary} (report: {latest.name}, rendered {when})"


# ── section: latest brief (L1, ledger ruling 7 -- "seen" delivery home) ────
_H1_RE = re.compile(r"^#\s+(.+)$", re.MULTILINE)


def section_brief(vault: "Path | None", *, now: "float | None" = None) -> str:
    """The morning note's date and headline
    (`<vault>/diagnostics/morning/latest_morning_note.md`). With no morning
    note, the most recent digest under `<vault>/diagnostics/digests/`. This is
    the one section both views put first: the brief needs to actually be seen,
    not one more entry a triage pass could bury."""
    if vault is None:
        return "Latest brief: n/a (no vault resolved)"
    note = _morning_note(vault)
    if note is not None:
        when = _format_age(note["mtime"], now=now)
        return (f"Latest brief: Morning note {note['date'].isoformat()}: {note['headline']} "
                f"(file: {note['path'].name}, {when})")
    brief = _latest_digest(vault)
    if brief is None:
        return "Latest brief: dark -- no diagnostics/digests/*.md yet (no digest or park job has fired on this machine)"
    when = _format_age(brief["mtime"], now=now) if brief["mtime"] is not None else "unknown"
    return f"Latest brief: {brief['title']} (file: {brief['path'].name}, {when})"


def _morning_note(vault: Path) -> "dict | None":
    """{date, headline, path, mtime} from the morning note's frontmatter, as
    scripts/health/session_brief.py's `latest_morning_note` reads it, or None."""
    path = vault / "diagnostics" / "morning" / "latest_morning_note.md"
    try:
        text = path.read_text(encoding="utf-8")
        mtime = path.stat().st_mtime
    except (OSError, UnicodeDecodeError):
        return None
    if not text.startswith("---"):
        return None
    fields = {}
    for line in text.split("\n---", 1)[0].splitlines()[1:]:
        key, colon, value = line.partition(":")
        if colon and key in ("date", "headline"):
            fields[key] = value.strip()
    headline = fields.get("headline", "")
    if headline.startswith('"'):
        try:
            headline = str(json.loads(headline))
        except ValueError:
            headline = headline.strip('"')
    try:
        date = datetime.strptime(fields.get("date", ""), "%Y-%m-%d").date()
    except ValueError:
        return None
    return {"date": date, "headline": headline, "path": path, "mtime": mtime} if headline else None


def _latest_digest(vault: Path) -> "dict | None":
    """{title, path, mtime} of the digest written last (`inbox_digest.py` /
    `window_park.py`'s shared write target). A digest is one page per cadence,
    rewritten in place (task 201), so the newest page is the one written last;
    dated notes (`YYYYMMDD-...`, where lexicographic sort is chronological) are
    read only when no page exists."""
    briefs_dir = vault / "diagnostics/digests"
    briefs = sorted(briefs_dir.glob("*.md")) if briefs_dir.is_dir() else []
    if not briefs:
        return None
    pages = [p for p in briefs if p.name.startswith("latest_")]
    latest = max(pages, key=lambda p: (p.stat().st_mtime, p.name)) if pages else briefs[-1]
    try:
        text = latest.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        text = ""
    m = _H1_RE.search(text)
    try:
        mtime = latest.stat().st_mtime
    except OSError:
        mtime = None
    return {"title": m.group(1).strip() if m else latest.stem, "path": latest, "mtime": mtime}


# The dreaming auto-expire, sampled-audit, opinion-supplement and
# crystallize-candidate sections retired with what they reported on
# (agentm-vault plan 04): the Python cycle applies nothing, the sampled audit
# and the opinion lanes are gone, and a session no longer stages a
# crystallization marker. The night's account is the morning note.


# ── section: rich (HTML) view pointer (Consolidation follow-ups batch,
#    piece 4) -- printed at the end of every terminal run, not a mode the
#    operator has to remember exists ─────────────────────────────────────
def rich_view_line(output_path: "Path | None" = None) -> str:
    path = output_path if output_path is not None else default_html_output_path()
    if not path.is_file():
        return f"Rich view: not yet rendered -- run `python3 console.py --html` to generate {path}"
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return f"Rich view: {path} (last-rendered time unavailable)"
    return f"Rich view: {path} (last rendered {_format_age(mtime)})"


def _scorecard_path(repo_root: "Path | None") -> Path:
    fallback = Path.home() / ".cache" / "agentm" / "telemetry" / "scorecard.html"
    if repo_root is None:
        return fallback
    health_dir = repo_root / "scripts" / "health"
    if str(health_dir) not in sys.path:
        sys.path.insert(0, str(health_dir))
    try:
        import health_score as hs  # type: ignore

        return hs.default_html_output_path()
    except Exception:
        return fallback


def scorecard_html_line(repo_root: "Path | None") -> str:
    """Points at the health scorecard's own fixed-path HTML render (V8
    proving Lane S, 2026-07-13) -- a sibling of console.html, produced by
    the local runner's daily health-pass job (`health_score.py --html`),
    never by console.py itself."""
    default_path = _scorecard_path(repo_root)
    if not default_path.is_file():
        return f"Scorecard (rich HTML): not yet rendered -- the local runner's daily health-pass job writes {default_path}"
    try:
        mtime = default_path.stat().st_mtime
    except OSError:
        return f"Scorecard (rich HTML): {default_path} (last-rendered time unavailable)"
    return f"Scorecard (rich HTML): {default_path} (last rendered {_format_age(mtime)})"


# ── report assembly ───────────────────────────────────────────────────────────
def gather_report(repo_root: "Path | None" = None, vault: "Path | None" = None, *, runner=subprocess.run) -> dict:
    return {
        "brief": section_brief(vault),
        "health": section_health(repo_root, runner=runner),
        "plans": section_plans(repo_root, runner=runner),
        "board_drift": section_board_drift(repo_root, runner=runner),
        "spend": section_spend(repo_root, runner=runner),
        "runner_jobs": section_runner_jobs(repo_root),
        "memory": section_memory(vault),
        "machinery": section_machinery(repo_root, runner=runner),
        "vault_doctor": section_vault_doctor(vault, runner=runner),
        "vault_lint": section_vault_lint(vault),
    }


def render_terminal(report: dict, *, html_path: "Path | None" = None, repo_root: "Path | None" = None) -> str:
    lines = ["AgentM Console", "=" * len("AgentM Console"), ""]
    for title, key in (
        ("Latest brief", "brief"),
        ("Health", "health"), ("Plans", "plans"),
        ("Board drift", "board_drift"), ("Spend", "spend"),
        ("Runner jobs", "runner_jobs"),
        ("Memory activity", "memory"), ("Machinery", "machinery"),
        ("Vault doctor", "vault_doctor"), ("Vault lint", "vault_lint"),
    ):
        if key not in report:
            continue
        lines.append(f"-- {title} --")
        lines.append(report[key])
        lines.append("")
    # Piece 4: the rich HTML view link/path is always one command away --
    # printed at the end of every terminal run, not a mode the operator has
    # to remember exists.
    lines.append(rich_view_line(html_path))
    lines.append(scorecard_html_line(repo_root))
    return "\n".join(lines).rstrip() + "\n"


# ── the HTML page: the same sources, as data ─────────────────────────────────
# `console_page.py` draws it. Each function here reads its source once and
# returns one section: a status, a count, the main figure and what is inside.
# A source that is missing or broken gives a section that says why.

def _sec(name: str, status: str, *, count: str = "", figure: str = "", blocks=(), number=None) -> dict:
    return {"name": name, "status": status, "count": count, "figure": figure,
            "blocks": list(blocks), "number": number}


def _note(text: str) -> dict:
    return {"type": "note", "text": text}


def _none(name: str, why: str, *, figure: str = "", blocks=()) -> dict:
    """A section with no data: neutral, with its reason."""
    return _sec(name, "nodata", figure=figure, blocks=[_note(why), *blocks])


def _count_of(n: int, one: str, many: str = "") -> str:
    return f"{n:,} {one if n == 1 else many or one + 's'}"


def _why(reason: str) -> str:
    """A terminal report's reason in plain words."""
    text = reason.split(": ", 1)[-1]
    if text.startswith("n/a"):
        text = text[3:].strip()
        if text.startswith("(") and text.endswith(")"):
            text = text[1:-1]  # the one pair around the reason, not its own
        text = "Not available: " + (text or "the source gave no reason")
    for before, after in (("not an agentm dev checkout", "this isn't an agentm development copy"),
                          ("(or all still dry-run)", "(or every one is still a trial run that changes nothing)"),
                          ("dry-run", "trial run that changes nothing"),
                          ("rollup", "spend summary")):
        text = text.replace(before, after)
    return text[:1].upper() + text[1:]


_NOT_DEV = "Not available: this isn't an agentm development copy."


def page_brief(vault: "Path | None", *, now: float) -> dict:
    name = "Latest brief"
    if vault is None:
        return _none(name, "No vault was found.")
    note = _morning_note(vault)
    if note is not None:
        old = (datetime.fromtimestamp(now).date() - note["date"]).days > 2
        day = f"{note['date'].day} {console_page.MONTHS[note['date'].month - 1]}"
        return _sec(name, "look" if old else "ok", count="Morning note", figure=day, blocks=[
            _note(note["headline"]),
            {"type": "facts", "items": [("Note dated", note["date"].isoformat()),
                                        ("Written", {"time": note["mtime"]})]}])
    brief = _latest_digest(vault)
    if brief is None or brief["mtime"] is None:
        return _none(name, "No morning note or digest has been written yet.")
    when = datetime.fromtimestamp(brief["mtime"])
    return _sec(name, "look" if now - brief["mtime"] > 2 * 86400 else "ok", count="Digest",
                figure=f"{when.day} {console_page.MONTHS[when.month - 1]}", blocks=[
                    _note(brief["title"]),
                    {"type": "facts", "items": [("File", brief["path"].name), ("Written", {"time": brief["mtime"]})]}])


def _family_weights(repo_root: Path) -> dict:
    health_dir = str(repo_root / "scripts" / "health")
    if health_dir not in sys.path:
        sys.path.insert(0, health_dir)
    try:
        import health_score as hs  # type: ignore

        return dict(hs.FAMILY_WEIGHTS)
    except Exception:
        return {}


def families_without_checks(index: float, families: dict, weights: dict) -> set:
    """The families that had no checks. The history keeps only each score, and
    a family with none scores 0 and is left out of the index. So it had none
    when it scores 0 and the index is the weighted mean of the others. Where
    more than one reading fits the index, only what all of them agree on
    counts, and a 0 that might be real stays a 0."""
    weighted = {a: weights[a] for a in families if a in weights}
    zeros = sorted(a for a in weighted if families[a] == 0)
    if not zeros or len(zeros) > 12:
        return set()
    agreed = None
    for mask in range(2 ** len(zeros)):
        out = {a for i, a in enumerate(zeros) if mask >> i & 1}
        total = sum(w for a, w in weighted.items() if a not in out)
        mean = sum(w * families[a] for a, w in weighted.items() if a not in out) / total if total else 0.0
        if abs(mean - index) <= 0.011:
            agreed = out if agreed is None else agreed & out
    return agreed or set()


def page_health(repo_root: "Path | None", *, resolve_fn=None, now: float) -> dict:
    name = "Health"
    if repo_root is None:
        return _none(name, _NOT_DEV)
    row = _read_health_history_row(repo_root, resolve_fn=resolve_fn)
    if row is None:
        return _none(name, "No health history yet. Run `bash scripts/health/run-fast-tier.sh | "
                           "python3 scripts/health/health_score.py --history` once.")
    index, families = row["health_index"], row.get("families") or {}
    unchecked = families_without_checks(index, families, _family_weights(repo_root))
    rows, low = [], index < 100
    for axis, score in sorted(families.items()):
        if axis in unchecked:
            rows.append([axis, {"text": "no checks", "sort": -1, "num": True}])
            continue
        low = low or score < 100
        rows.append([axis, {"text": f"{score:.2f}", "sort": score, "num": True,
                            **({"mark": "look"} if score < 100 else {})}])
    dark = row.get("dark_count")
    ts = row.get("ts")
    # Said on the closed row, so an "OK" never covers a family nothing checked.
    said = _count_of(len(families), "family", "families")
    if unchecked:
        said += f", {len(unchecked)} had no checks"
    return _sec(name, "look" if low else "ok", count=said,
                figure=f"{round(index, 2):g}", number=f"{round(index, 2):g}", blocks=[
                    {"type": "facts", "items": [
                        ("Health index, out of 100", f"{index:.2f}"),
                        ("Checks designed but not running", "not recorded" if dark is None else str(dark)),
                        ("Last nightly run", {"time": ts if isinstance(ts, (int, float)) else None,
                                              "never": "unknown"})]},
                    {"type": "table", "title": "Health families", "columns": ["Family", "Score"],
                     "rows": rows, "sort": (0, "ascending"), "fit": True}])


def _plan_state_dir(repo_root: Path) -> "tuple":
    """(the queue-status module, the folder it would read from this checkout)."""
    scripts_dir = str(repo_root / "scripts")
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    import queue_status_lite as qsl  # type: ignore

    return qsl, qsl.hm.state_dir(qsl.hm.resolve_project({"cwd": repo_root}))


def page_plans(repo_root: "Path | None") -> dict:
    name = "Plans"
    if repo_root is None:
        return _none(name, _NOT_DEV)
    qsl, state = _plan_state_dir(repo_root)
    if state is None or not Path(state).is_dir():
        return _none(name, "There is no plan folder to read.")
    plans = qsl.collect_plan_statuses(Path(state))
    rows = [[re.sub(r"^tasks/(.*)/plan\.md$", r"\1", p.plan_name), p.status, p.progress_head] for p in plans]
    return _sec(name, "info", count=_count_of(len(rows), "active plan"), figure=str(len(rows)),
                number=str(len(rows)), blocks=[
                    _note(f"Active plans in {state}"),
                    {"type": "table", "title": "Active plans", "columns": ["Plan", "Status", "Last progress"],
                     "rows": rows, "sort": (0, "ascending"), "width": 520, "empty": "No active plans.",
                     "stack": {"full": [2], "label": [1]}}])


def page_board_drift(repo_root: "Path | None", *, runner=subprocess.run) -> dict:
    name = "Board drift"
    checker, why = crickets_file("github-projects", "scripts/check_project_sync.py")
    if checker is None:
        return _none(name, _why(f"x: n/a ({why})"))
    rc, out, err = _run([sys.executable, str(checker)], cwd=repo_root or Path.cwd(), runner=runner)
    if rc is None:
        return _none(name, _why(f"x: n/a ({err})"))
    lines = [ln.strip() for ln in out.splitlines() if ln.strip()]
    if not lines:
        return _none(name, "The board check printed nothing.")
    first = lines[0].replace("check_project_sync: ", "")
    first = first[:1].upper() + first[1:]
    if first.startswith("FAIL"):
        return _sec(name, "act", count=_count_of(len(lines) - 1, "difference"), figure="Out of sync",
                    blocks=[_note(first), {"type": "lines", "lines": lines[1:]}])
    if first.startswith("PASS"):
        return _sec(name, "ok", figure="In sync", blocks=[_note(first)])
    return _none(name, first, figure="Skipped", blocks=[{"type": "lines", "lines": lines[1:]}] if lines[1:] else [])


def _spend_table(title: str, label: str, rows: list, names: list) -> dict:
    top = max((r["cost_usd"] for r in rows), default=0) or 1
    pairs = sorted(zip(names, rows), key=lambda p: (-p[1]["cost_usd"], p[0]))
    return {"type": "table", "title": title, "columns": [label, "Cost", "Events"], "sort": (1, "descending"),
            "fit": True, "rows": [[{"text": n, "share": r["cost_usd"] / top}, {"money": r["cost_usd"]},
                                    {"int": r["event_count"]}] for n, r in pairs]}


def _epoch(stamp: str) -> "float | None":
    try:
        return datetime.fromisoformat(stamp.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def page_spend(repo_root: "Path | None", *, runner=subprocess.run) -> dict:
    name = "Spend"
    budget = repo_root / ".harness" / "budget.yaml" if repo_root is not None else None
    data = _spend_data(repo_root, runner=runner, budget_config=budget)
    if data is None:
        if repo_root is None:
            return _none(name, _NOT_DEV)
        reason = _spend_unavailable_reason(repo_root, runner=runner)
        return _none(name, _why(reason) if reason != "Spend: n/a" else "The spend summary can't be read.")
    window, ceiling = data["current_window"], data["window_ceiling_usd"]
    past = bool(window and ceiling and window["cost_usd"] > ceiling)
    facts = [("Total spend, all recorded sessions", {"money": data["all_spend_usd"]}),
             ("Spend in named plans", {"money": data["total_spend_usd"]}),
             ("Per named plan", {"money": data["cost_per_plan_usd"]})]
    if window:
        util = data["window_utilization_pct"]
        facts.append(("Current five-hour window", {
            "money": window["cost_usd"],
            **({"sub": f"{util:.1f}% of the {console_page.money(ceiling)} ceiling"} if util is not None else {})}))
        facts.append(("Window started", {"time": _epoch(window["window_start"]), "never": window["window_start"]}))
    top = max((r["cost_usd"] for r in data["by_window"]), default=0) or 1
    windows = [[{"time": _epoch(r["window_start"]), "never": r["window_start"], "share": r["cost_usd"] / top},
                {"money": r["cost_usd"]}, {"int": r["event_count"]}] for r in reversed(data["by_window"])]
    return _sec(name, "look" if past else "info", count=_count_of(data["plan_count"], "named plan"),
                figure=console_page.money(data["all_spend_usd"]), number=f"${data['all_spend_usd']:,.0f}", blocks=[
                    {"type": "facts", "items": facts},
                    _note("Total spend is each session's lifetime, not a period's. Cost per named plan is a "
                          "stand-in for cost per merged pull request: nothing joins spend to merges."),
                    _spend_table("Spend by plan", "Plan", data["by_plan"], [r["plan"] for r in data["by_plan"]]),
                    _spend_table("Spend by model", "Model", data["by_model"], [r["model"] for r in data["by_model"]]),
                    _spend_table("Spend by task", "Plan / task", data["by_task"],
                                 [f"{r['plan']} / {r['task']}" for r in data["by_task"]]),
                    {"type": "table", "title": "Five-hour windows", "columns": ["Window started", "Cost", "Events"],
                     "rows": windows, "sort": (0, "descending"), "fit": True}])


def page_runner_jobs(repo_root: "Path | None", *, state_root: "Path | None" = None) -> dict:
    name = "Runner jobs"
    jobs, why = _runner_jobs(repo_root, state_root=state_root)
    if why:
        return _none(name, _NOT_DEV if repo_root is None else _why(why))
    # (word, sort, mark). A job switched off in its manifest is never run, so it
    # is neither late nor on time.
    states = {"late": ("Overdue", 1, "look"), "never": ("Never run", 1, "look"),
              "on": ("On time", 0, "ok"), "off": ("Switched off", -1, "info")}
    found = [(states["off" if not j["enabled"] else "never" if j["last"] is None else
                     "late" if j["overdue"] else "on"], j) for j in jobs]
    rows = [[job["name"], {"text": word, "sort": rank, "mark": mark}, {"time": job["last"]}]
            for (word, rank, mark), job in sorted(found, key=lambda f: (-f[0][1], f[1]["name"]))]
    late = sum(1 for state, _ in found if state[1] > 0)
    off = sum(1 for state, _ in found if state[1] < 0)
    all_off = off == len(found)
    return _sec(name, "look" if late else "info" if all_off else "ok",
                count=_count_of(len(rows), "job") + (f", {off} switched off" if off else ""),
                figure=f"{late} late" if late else "All switched off" if all_off else "All on time",
                number=str(late), blocks=[
                    {"type": "table", "title": "Jobs", "columns": ["Job", "State", "Last real run"],
                     "rows": rows, "sort": (1, "descending"), "fit": True}])


def page_memory(vault: "Path | None") -> dict:
    name = "Memory activity"
    if vault is None:
        return _none(name, "No vault was found. Set MEMORY_ROOT or plugins.obsidian-vault.vault_path.")
    waiting = count_inbox(vault)
    newest = newest_curated_entries(vault)
    policy = _why(heat_policy_report(vault).replace("Heat-policy (dry-run): ", "Heat-policy: "))
    blocks = [
        {"type": "facts", "items": [("Waiting for review", "could not be read" if waiting is None else str(waiting))]},
        {"type": "lines", "title": "Newest curated entries", "lines": newest or ["None found."]},
        {"type": "lines", "title": "Always-loaded memories (a trial run that changes nothing)", "lines": [policy]},
        _note("To see why an entry surfaced, run `memory-recall trace <slug>`."),
    ]
    if waiting is None:
        return _none(name, "The review queue could not be read.", blocks=blocks)
    return _sec(name, "info", count=f"{waiting:,} waiting for review", figure=f"{waiting:,} waiting", blocks=blocks)


_DOCTOR_RANK = {"FAIL": 3, "WARN": 2, "UNVERIFIED": 1, "OK": 0}
_DOCTOR_MARK = {"FAIL": "act", "WARN": "look", "UNVERIFIED": "look", "OK": "ok"}


def _status_cell(status: str) -> dict:
    word = status if status == "OK" else status.capitalize()
    return {"text": word, "sort": _DOCTOR_RANK.get(status, 1), "mark": _DOCTOR_MARK.get(status, "look")}


def _checked(name: str, total: int, fails: int, warns: int, unverified: int, blocks: list) -> dict:
    parts = [p for n, p in ((fails, _count_of(fails, "failure")), (warns, _count_of(warns, "warning")),
                            (unverified, f"{unverified} unverified")) if n]
    return _sec(name, "act" if fails else "look" if warns or unverified else "ok",
                count=_count_of(total, "check"), figure=", ".join(parts) or "All OK", blocks=blocks)


def page_machinery(repo_root: "Path | None", *, runner=subprocess.run) -> dict:
    name = "Machinery"
    if repo_root is None:
        return _none(name, _NOT_DEV)
    rc, out, err = _run(
        [sys.executable, "scripts/machinery_doctor.py", "--format", "json"], cwd=repo_root, runner=runner)
    if rc is None:
        return _none(name, _why(f"x: n/a ({err})"))
    try:
        payload = json.loads(out)
        summary, checks = payload["summary"], payload["checks"]
    except (ValueError, TypeError, KeyError):
        return _none(name, "The machinery check's output can't be read.")
    odd = sorted((c for c in checks if c.get("status") != "OK"),
                 key=lambda c: (-_DOCTOR_RANK.get(c.get("status"), 1), str(c.get("name"))))
    rows = [[_status_cell(str(c.get("status"))), {"text": str(c.get("name")), "key": True}, str(c.get("detail"))]
            for c in odd]
    return _checked(name, len(checks), summary.get("FAIL", 0), summary.get("WARN", 0), summary.get("UNVERIFIED", 0), [
        {"type": "table", "title": "Checks that aren't OK", "columns": ["Status", "Check", "Detail"],
         "rows": rows, "sort": (0, "descending"), "width": 520, "empty": f"All {len(checks)} checks are OK.",
         "stack": {"full": [2]}}])


_DOCTOR_ROW_RE = re.compile(r"^\[(OK|WARN|FAIL|UNVERIFIED)\s*\]\s+(\S+)\s*(.*)$")


def page_vault_doctor(vault: "Path | None", *, runner=subprocess.run) -> dict:
    name = "Vault doctor"
    lines, why = _vault_doctor_lines(vault, runner=runner)
    if why:
        return _none(name, _why(why))
    found, other = [], []
    for line in lines:
        m = _DOCTOR_ROW_RE.match(line)
        found.append(m.groups()) if m else other.append(line)
    rest = [{"type": "lines", "title": "Other output", "lines": other}] if other else []
    if not found:
        return _none(name, "The vault doctor reported no checks.", blocks=rest)
    found.sort(key=lambda r: -_DOCTOR_RANK[r[0]])
    n = {s: sum(1 for r in found if r[0] == s) for s in _DOCTOR_RANK}
    table = {"type": "table", "title": "Vault doctor checks", "columns": ["Status", "Check", "Detail"],
             "rows": [[_status_cell(s), {"text": check, "key": True}, detail] for s, check, detail in found],
             "sort": (0, "descending"), "width": 520, "stack": {"full": [2]}}
    return _checked(name, len(found), n["FAIL"], n["WARN"], n["UNVERIFIED"], [table, *rest])


_LINT_RANK = {"error": 3, "warn": 2, "info": 1}
_LINT_SEV = {"Errors": "error", "Warnings": "warn", "Info": "info"}


def parse_lint_report(text: str) -> "tuple[list, list]":
    """(findings, lines that are not part of the report's shape) from
    `vault_lint.build_report`'s Markdown. One line of the report is one
    finding; a group of the same message is one, with its count and paths."""
    lines = text.splitlines()
    if lines and lines[0].strip() == "---":
        end = next((i for i, ln in enumerate(lines[1:], 1) if ln.strip() == "---"), 0)
        lines = lines[end + 1:]
    findings, other, severity, check, current = [], [], "", "", None
    for line in lines:
        head = re.match(r"^## (Errors|Warnings|Info) \(\d+\)\s*$", line)
        named = re.match(r"^### `([^`]+)` \(\d+\)\s*$", line)
        one = re.match(r"^- `([^`]+)` — (.*)$", line)
        many = re.match(r"^- \*\*(\d+)×\*\* (.*)$", line)
        if head:
            severity, check, current = _LINT_SEV[head.group(1)], "", None
        elif named:
            check, current = named.group(1), None
        elif (one or many) and severity:
            current = {"severity": severity, "check": check, "fix": "",
                       "count": 1 if one else int(many.group(1)),
                       "message": (one or many).group(2), "paths": [one.group(1)] if one else []}
            findings.append(current)
        elif current is not None and line.startswith("  → ") and not current["fix"]:
            current["fix"] = line[4:]
        elif current is not None and line.startswith("  Entries: "):
            current["paths"] = re.findall(r"`([^`]+)`", line)
        elif not line.strip() or line.startswith(("# ", "**Summary:**", "> Read-only audit.")):
            continue
        else:
            other.append(line.strip())
    return findings, other


def page_vault_lint(vault: "Path | None") -> dict:
    name = "Vault lint"
    if vault is None:
        return _none(name, "No vault was found.")
    path = _lint_report_path(vault)
    if path is None:
        return _none(name, "No report yet. The weekly vault-lint job writes it; see templates/jobs/vault-lint.yaml.")
    text = path.read_text(encoding="utf-8")
    findings, other = parse_lint_report(text)
    summary = re.search(r"\*\*Summary:\*\*\s*(\d+) error · (\d+) warn · (\d+) info", text)
    rest = [{"type": "lines", "title": "Other lines in the report", "lines": other}] if other else []
    report = {"type": "facts", "items": [("Report", path.name), ("Written", {"time": path.stat().st_mtime})]}
    if not summary and not findings:
        return _none(name, "The report can't be read as a list of findings.", blocks=[report, *rest])
    if summary:
        errors, warns, infos = (int(g) for g in summary.groups())
    else:
        errors, warns, infos = (sum(f["count"] for f in findings if f["severity"] == s) for s in _LINT_RANK)
    rows = []
    for f in sorted(findings, key=lambda f: (-_LINT_RANK[f["severity"]], -f["count"])):
        # The row stays three lines high: the rest of a message, a fix or the
        # paths is folded inside it, not dropped.
        paths = f["paths"]
        rest_of = paths[1:]
        unnamed = f["count"] - len(paths)
        if paths and unnamed > 0:
            rest_of = [*rest_of, f"and {unnamed:,} more that the report doesn't name"]
        where = {"text": paths[0] if paths else "", "clip": True}
        if rest_of:
            where["more"] = {"label": f"{f['count'] - 1:,} more", "lines": rest_of}
        rows.append([
            {"text": f["severity"].capitalize(), "sort": _LINT_RANK[f["severity"]],
             "mark": {"error": "act", "warn": "look", "info": "info"}[f["severity"]]},
            {"text": f["check"], "key": True},
            {"text": f["message"], "clip": True, "sub": f"Fix: {f['fix']}" if f["fix"] else ""},
            where,
            {"int": f["count"]},
        ])
    return _sec(name, "act" if errors else "ok",
                count=f"{_count_of(errors, 'error')} · {_count_of(warns, 'warning')} · {infos:,} info",
                figure=_count_of(errors, "error"), number=f"{errors:,}", blocks=[
                    report,
                    {"type": "table", "title": "Findings",
                     "columns": ["Severity", "Check", "What is wrong", "Where", "Count"],
                     "rows": rows, "sort": (0, "descending"), "width": 900, "empty": "No findings.",
                     "cols": [90, 156, None, None, 82], "stack": {"full": [2, 3], "label": [4]}},
                    *rest])


def _page_scorecard(repo_root: "Path | None", *, now: float) -> str:
    path = _scorecard_path(repo_root)
    if not path.is_file():
        return f"Health scorecard page: not made yet. The runner's daily health-pass job writes {path}"
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return f"Health scorecard page: {path} (when it was made can't be read)"
    return (f"Health scorecard page: {path} (made {console_page.when(mtime, now)}, "
            f"{console_page.age(mtime, now)})")


def gather_page(repo_root: "Path | None" = None, vault: "Path | None" = None, *, runner=subprocess.run,
                now: "float | None" = None) -> dict:
    """The page's data, each source read once, in the terminal report's order."""
    now = now if now is not None else time.time()
    sources = (
        ("Latest brief", lambda: page_brief(vault, now=now)),
        ("Health", lambda: page_health(repo_root, now=now)),
        ("Plans", lambda: page_plans(repo_root)),
        ("Board drift", lambda: page_board_drift(repo_root, runner=runner)),
        ("Spend", lambda: page_spend(repo_root, runner=runner)),
        ("Runner jobs", lambda: page_runner_jobs(repo_root)),
        ("Memory activity", lambda: page_memory(vault)),
        ("Machinery", lambda: page_machinery(repo_root, runner=runner)),
        ("Vault doctor", lambda: page_vault_doctor(vault, runner=runner)),
        ("Vault lint", lambda: page_vault_lint(vault)),
    )
    sections = []
    for name, source in sources:
        try:
            sections.append(source())
        except Exception as e:  # a broken source costs its own section, never the page
            sections.append(_none(name, f"This section's source failed: {type(e).__name__}: {e}"))
    number = {s["name"]: s.get("number") for s in sections}
    return {
        "made": now,
        "numbers": [("Health", number["Health"]), ("Spend", number["Spend"]),
                    ("Active plans", number["Plans"]), ("Late jobs", number["Runner jobs"]),
                    ("Vault check errors", number["Vault lint"])],
        "sections": sections,
        "scorecard": _page_scorecard(repo_root, now=now),
    }


def render_html_report(page: dict) -> str:
    return console_page.render(page)


def default_html_output_path() -> Path:
    return Path.home() / ".cache" / "agentm" / "telemetry" / "console.html"


# ── CLI ───────────────────────────────────────────────────────────────────────
def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="console", description="Compose agentm's observability surfaces into one report.",
    )
    p.add_argument("--html", action="store_true", help="render an HTML report instead of the terminal report")
    p.add_argument("--output", default=None, help="HTML output path (default: ~/.cache/agentm/telemetry/console.html)")
    p.add_argument(
        "--repo-root", default=None,
        help="override the agentm dev-checkout root (default: auto-detected from cwd)",
    )
    return p


def main(argv: "list[str] | None" = None) -> int:
    args = build_arg_parser().parse_args(argv if argv is not None else sys.argv[1:])
    repo_root = Path(args.repo_root).resolve() if args.repo_root else find_repo_root()
    vault = resolve_vault_path()
    if args.html:
        # The page gathers its own data, so no source runs twice.
        page = gather_page(repo_root=repo_root, vault=vault)
        out_path = Path(args.output) if args.output else default_html_output_path()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(render_html_report(page), encoding="utf-8", errors="replace")
        print(f"console: wrote {out_path}")
        return 0
    print(render_terminal(gather_report(repo_root=repo_root, vault=vault), repo_root=repo_root))
    return 0


if __name__ == "__main__":
    sys.exit(main())
