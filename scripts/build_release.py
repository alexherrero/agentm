#!/usr/bin/env python3
"""build_release.py — the agentm release package.

    python3 scripts/build_release.py --version X --out DIR

writes `agentm-X.tar.gz` and adds its line to `SHA256SUMS.txt` in DIR. Two
builds of one commit are the same bytes: the files are sorted, owners and times
are fixed, and modes are 644 or 755.

The package unpacks to `agentm-X/`, laid out as the repository is, with two
generated parts: `claude/` (build_claude_plugin.py) and `VERSION`, whose first
line is the version and whose second is the commit. The version is the plain
`X` it is given, never `git describe`'s: a candidate and the release it becomes
are the same file, so a candidate's number is only in its git tag.

What goes in is the list below, and nothing else: the files a hook, a skill, a
job, the Antigravity plugin or a crickets lookup runs. scripts/test_build_release.py
fails when a packaged file needs one that is not here. No test is packaged, and
no check that only a developer runs; the few `check-*` files here are ones a hook
or a job calls.

Exit: 0 written; 1 cannot build (a dirty tree, a missing file); 2 argument error.
Stdlib only.
"""
from __future__ import annotations

import argparse
import fnmatch
import gzip
import hashlib
import io
import re
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
VERSION_RE = re.compile(r"\d+\.\d+\.\d+")

# fnmatch patterns over tracked paths; `*` crosses directories.
INCLUDE = (
    "LICENSE", "LICENSE-CONTENT", "NOTICE",
    "harness/hooks/*", "harness/skills/*",
    "adapters/antigravity/*", "adapters/claude-code/*", "adapters/gemini/settings.json",
    "opinions/*",
    "templates/agentmemory-context.md", "templates/inbox-card-prompt.md", "templates/jobs/*",
    "templates/scripts/telemetry.sh", "templates/standards/*",
    "templates/services/*", "templates/triggers/*", "templates/vault-verify.*", "templates/verify.*",
    # ── engine ──
    "scripts/agentm-runner.sh", "scripts/agentm_config.py",
    "scripts/backend_selection.py", "scripts/capability_resolver.py", "scripts/capability_version_match.py",
    "scripts/corpus_gate.py", "scripts/crickets_plugins.py",
    "scripts/detect_project.py",
    "scripts/docs_drift_job.py",
    "scripts/goal_contract.py", "scripts/governs_resolver.py", "scripts/harness_memory.py",
    "scripts/machinery_doctor.py", "scripts/merge-managed-section.py", "scripts/opinion_resolver.py",
    "scripts/payload_render.py",
    "scripts/process_seam.py", "scripts/project_brief.py", "scripts/project_config.py",
    "scripts/queue_status_lite.py", "scripts/repo_registry.py", "scripts/runner/*.py",
    "scripts/status.py", "scripts/storage_device_local.py",
    "scripts/storage_seam.py", "scripts/tracker.py", "scripts/vault_backend_stub.py",
    "scripts/vault_lock.py",
    "scripts/vault_note_check.py", "scripts/vault_project.py",
    # ── called by a hook or a job ──
    "scripts/check-payload-parity.py",
    "scripts/check-retrieval-regression.sh", "scripts/check-tracker-schema.py",
    "scripts/check-vault-frontmatter.py",
    "scripts/find-agentmd.sh",
    "scripts/verify-dreaming.sh", "scripts/verify-hook-resolution.sh", "scripts/verify-memory-roundtrip.sh",
    "scripts/verify-orchestration-briefing.sh", "scripts/verify-phases.sh", "scripts/verify-reflection.sh",
    "scripts/verify-state-routing.sh", "scripts/verify-v4.sh",
    "scripts/health/__init__.py", "scripts/health/agreement.py", "scripts/health/always_valid.py",
    "scripts/health/canary.py", "scripts/health/card_grades.py", "scripts/health/dreaming_check.py",
    "scripts/health/night_records.py", "scripts/health/proof_drills.py", "scripts/health/proof_page.py",
    "scripts/health/build_label_worksheet.py", "scripts/health/completeness_grade.py",
    "scripts/health/eval_retrieval_shipped.py", "scripts/health/eval_v6_*.py", "scripts/health/v6_eval_paths.py",
    "scripts/health/health_score.py", "scripts/health/inbox_digest.py", "scripts/health/jsonl_emit.sh",
    "scripts/health/observability_console.py", "scripts/health/online_recall_*.py", "scripts/health/panel.py",
    "scripts/health/recall_traffic.py", "scripts/health/retrieval_gate_job.py", "scripts/health/run-fast-tier.sh",
    "scripts/health/scorecard_delivery.py", "scripts/health/session_*.py", "scripts/health/spend_ledger.py",
    "scripts/health/sufficient_context.py", "scripts/health/typed_prompts.py",
    "scripts/health/verify-efficiency.py",
    "scripts/health/fixtures/completeness-v1/*", "scripts/health/fixtures/online-recall-v1/*",
    "scripts/health/fixtures/slop-sample*", "scripts/health/fixtures/v6-eval/*",
    "scripts/health/fixtures/week1-gold/gold-set-v3.json", "scripts/health/fixtures/week1-gold/shipped-baseline.json",
)
# Inside an included directory, and still not packaged.
EXCLUDE = ("*/test_*", "*/__pycache__/*", "harness/skills/*/fixtures/*")


class BuildError(Exception):
    """The package cannot be built as asked."""


def _git(repo: Path, *argv: str) -> str:
    r = subprocess.run(["git", "-C", str(repo), *argv], capture_output=True, text=True)
    if r.returncode != 0:
        raise BuildError(f"git {argv[0]}: {r.stderr.strip()}")
    return r.stdout


def packaged(path: str) -> bool:
    return (any(fnmatch.fnmatchcase(path, p) for p in INCLUDE)
            and not any(fnmatch.fnmatchcase(path, p) for p in EXCLUDE))


def release_files(repo: Path) -> dict[str, bool]:
    """Every tracked path that goes in, and whether git says it is executable. A
    listed file that is not tracked is an error."""
    out = {}
    for line in _git(repo, "ls-files", "-s", "-z").split("\0"):
        meta, _, path = line.partition("\t")
        if path and packaged(path):
            out[path] = meta.startswith("100755")
    for pattern in INCLUDE:
        if not any(fnmatch.fnmatchcase(p, pattern) for p in out):
            raise BuildError(f"nothing tracked matches {pattern}")
    return dict(sorted(out.items()))


def _commit(repo: Path, files: dict[str, bool], allow_dirty: bool) -> str:
    sha = _git(repo, "rev-parse", "HEAD").strip()
    # An untracked file would reach `claude/`, which is built from directories.
    status = _git(repo, "status", "--porcelain", "--untracked-files=all", "--no-renames").splitlines()
    dirty = sorted(p for p in (line[3:].strip('"') for line in status) if p in files or packaged(p))
    if dirty and not allow_dirty:
        raise BuildError("uncommitted changes in " + ", ".join(dirty[:5]))
    return sha + ("-dirty" if dirty else "")


def _entry(name: str, data: bytes, executable: bool) -> tuple[tarfile.TarInfo, io.BytesIO]:
    info = tarfile.TarInfo(name)
    info.size = len(data)
    info.mode = 0o755 if executable else 0o644
    info.mtime = 0
    return info, io.BytesIO(data)


def contents(repo: Path, version: str, allow_dirty: bool = False) -> dict[str, tuple[bytes, bool]]:
    """Package path -> (bytes, executable)."""
    sys.path.insert(0, str(repo / "scripts"))
    try:
        import build_claude_plugin
        import emit_agy_hooks
        import payload_render
    finally:
        sys.path.remove(str(repo / "scripts"))

    files = release_files(repo)
    out = {p: ((repo / p).read_bytes(), executable) for p, executable in files.items()}
    with tempfile.TemporaryDirectory(prefix="agentm-claude-") as tmp:
        build_claude_plugin.build(repo, Path(tmp), version, only=frozenset(files))
        for p in sorted(Path(tmp).rglob("*")):
            rel = p.relative_to(tmp).as_posix()
            if p.is_file():
                out[f"claude/{rel}"] = (p.read_bytes(), p.suffix == ".sh")
        agy = Path(tmp) / "agy"
        if emit_agy_hooks.emit(Path(tmp) / "agentm", agy, version) != 0:
            raise BuildError("no hook declares antigravity")
        for p in sorted(agy.rglob("*")):
            if p.is_file():
                out[f"antigravity/agentm/{p.relative_to(agy).as_posix()}"] = (p.read_bytes(), p.suffix == ".sh")
    rules = payload_render.render_local(payload_render.read_template(repo / "templates" / "agentmemory-context.md"))
    out["antigravity/GEMINI.md"] = (rules.encode(), False)
    out["VERSION"] = (f"{version}\n{_commit(repo, files, allow_dirty)}\n".encode(), False)
    return out


def build(repo: Path, version: str, out_dir: Path, allow_dirty: bool = False) -> Path:
    items = contents(repo, version, allow_dirty)
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / f"agentm-{version}.tar.gz"
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w", format=tarfile.PAX_FORMAT) as tar:
        for name in sorted(items):
            tar.addfile(*_entry(f"agentm-{version}/{name}", *items[name]))
    with open(target, "wb") as fh, gzip.GzipFile(filename="", mode="wb", fileobj=fh, mtime=0) as gz:
        gz.write(raw.getvalue())
    add_checksum(out_dir, target)
    return target


def add_checksum(out_dir: Path, target: Path) -> None:
    """Put `target`'s line in SHA256SUMS.txt, replacing an earlier one."""
    sums = out_dir / "SHA256SUMS.txt"
    lines = sums.read_text(encoding="utf-8").splitlines() if sums.exists() else []
    lines = [line for line in lines if line.split("  ", 1)[-1] != target.name]
    lines.append(f"{hashlib.sha256(target.read_bytes()).hexdigest()}  {target.name}")
    sums.write_text("\n".join(sorted(lines, key=lambda line: line[66:])) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--version", required=True, help="plain X.Y.Z")
    ap.add_argument("--out", required=True, help="directory for the archive and SHA256SUMS.txt")
    ap.add_argument("--allow-dirty", action="store_true", help="build uncommitted changes; VERSION says so")
    args = ap.parse_args(argv)
    if not VERSION_RE.fullmatch(args.version):
        ap.error(f"--version {args.version!r} is not a plain X.Y.Z")
    try:
        print(build(REPO, args.version, Path(args.out), args.allow_dirty))
    except (BuildError, OSError) as e:
        print(f"build_release: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
