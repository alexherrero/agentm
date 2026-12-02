#!/usr/bin/env python3
"""candidate_test.py — test a release candidate before it is promoted.

    candidate_test.py TAG [--dist DIR] [--current DIR] [--install-sh FILE] [--keep]

TAG is the candidate's git tag (`v10.12.0-rc.1`). Its files — the package, this
machine's daemon archive and SHA256SUMS.txt — are downloaded from that GitHub
release (`$AGENTM_RELEASES_URL/download/TAG`), or taken from `--dist` for a
candidate built locally. The release it would replace is the latest published
one, or `--current` for one built locally. Everything happens in scratch
HOMEs; nothing of the machine's own install is read or changed, and launchd is
never asked about (agentm-update and install.sh get a stand-in for launchctl,
so a restart can never reach this machine's daemon).
A job that calls a model gets a stand-in `claude` that answers with an empty,
well-formed result: no login, no spend, and the job's own plumbing still runs.

One PASS or FAIL line per check, and exit 1 if any failed:

    download          the candidate's files match its SHA256SUMS.txt
    crickets' obsidian-vault plugin, which the vault backend needs (from
                      `--crickets DIR`, else crickets `stable`, downloaded)
    clean install     install.sh --release into an empty HOME
    hook <name>       every hook the Claude plugin registers runs and does its work
    memory            a capture, search and recall round trip through the installed daemon
    job <name>        every job the release ships runs once against a scratch vault
    plans             a task's plan, progress and tracker resolve from the vault
    upgrade           from the current release, with agentm-update --from
    rollback          agentm-update --rollback puts back the release and daemon before it

Stdlib and PyYAML only. Python 3.8+.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import clone_free_test as cft  # noqa: E402

RELEASES_URL = "https://github.com/alexherrero/agentm/releases"


def releases_url() -> str:
    return os.environ.get("AGENTM_RELEASES_URL", RELEASES_URL).rstrip("/")


def host_target() -> str:
    import platform
    arch = {"x86_64": "amd64", "amd64": "amd64", "arm64": "arm64", "aarch64": "arm64"}.get(platform.machine().lower())
    system = {"Darwin": "darwin", "Linux": "linux"}.get(platform.system())
    return f"{system}-{arch}"


def read_sums(path: Path) -> dict:
    out = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        parts = line.split()
        if len(parts) == 2:
            out[parts[1]] = parts[0]
    return out


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def package_version(sums: dict) -> str:
    found = [n[len("agentm-"):-len(".tar.gz")] for n in sums
             if n.startswith("agentm-") and n.endswith(".tar.gz") and n.count("-") == 1]
    if len(found) != 1:
        raise ValueError(f"SHA256SUMS.txt names {len(found)} packages")
    return found[0]


def fetch(base: str, dest: Path) -> Path:
    """The release at `base` into `dest`: SHA256SUMS.txt, the package and this
    machine's daemon archive."""
    dest.mkdir(parents=True, exist_ok=True)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def get(name: str) -> None:
        req = urllib.request.Request(f"{base}/{name}", headers={"User-Agent": "agentm-candidate-test"})
        with opener.open(req, timeout=120) as r, (dest / name).open("wb") as f:
            shutil.copyfileobj(r, f)

    get("SHA256SUMS.txt")
    version = package_version(read_sums(dest / "SHA256SUMS.txt"))
    for name in (f"agentm-{version}.tar.gz", f"agentm-{version}-{host_target()}.tar.gz"):
        get(name)
    return dest


CRICKETS_STABLE = "https://codeload.github.com/alexherrero/crickets/tar.gz/refs/heads/stable"
OBSIDIAN_VAULT = "dist/claude-code/plugins/obsidian-vault"


def obsidian_vault_scripts(crickets: "Path | None", root: Path) -> Path:
    """The crickets obsidian-vault plugin's scripts, which a machine keeping its
    plans in the vault has: from a crickets checkout, else from crickets
    `stable` (where installs come from), downloaded."""
    if crickets is not None:
        return Path(crickets).resolve() / OBSIDIAN_VAULT / "scripts"
    import tarfile
    archive = root / "crickets-stable.tar.gz"
    url = os.environ.get("AGENTM_CRICKETS_ARCHIVE_URL", CRICKETS_STABLE)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(urllib.request.Request(url, headers={"User-Agent": "agentm-candidate-test"}), timeout=120) as r, \
            archive.open("wb") as f:
        shutil.copyfileobj(r, f)
    out = root / "crickets"
    with tarfile.open(archive, "r:gz") as tar:
        members = [m for m in tar.getmembers()
                   if m.isfile() and m.name.split("/", 1)[-1].startswith(OBSIDIAN_VAULT + "/")]
        for m in members:
            rel = m.name.split("/", 1)[1]
            dest = out / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(tar.extractfile(m).read())
    return out / OBSIDIAN_VAULT / "scripts"


CLAUDE_STAND_IN = """#!/bin/sh
# The candidate test's claude: no login, no model, no spend. It answers any
# prompt with one empty, well-formed result, so a job that calls a model runs
# its own plumbing end to end. The model's answer is not what is under test.
echo "$*" >> "%s"
echo '{"type":"system","subtype":"init","model":"stand-in","tools":[]}'
echo '{"type":"result","subtype":"success","is_error":false,"result":"{\\"items\\": []}","total_cost_usd":0,"num_turns":1,"duration_ms":1}'
"""


def launchctl_stub(root: Path) -> Path:
    """A launchctl that knows no job and changes nothing, and logs each call."""
    stub = root / "tools" / "launchctl-stub"
    stub.parent.mkdir(parents=True, exist_ok=True)
    stub.write_text(f'#!/bin/sh\necho "$*" >> "{root / "launchctl.log"}"\nexit 113\n', encoding="utf-8")
    stub.chmod(0o755)
    return stub


class Home(cft.Run):
    """One scratch HOME, installed from `dist`, with launchd stubbed out."""

    def __init__(self, dist: Path, install_sh: Path, root: Path, report: "Report",
                 obsidian: "Path | None" = None) -> None:
        root.mkdir(parents=True)
        super().__init__(dist, install_sh, root)
        self.env["AGENTM_LAUNCHCTL"] = str(launchctl_stub(root))
        # Where the installer puts agentmd and agentm-update, on PATH as on a
        # real machine: jobs call `agentmd` by name.
        self.env["PATH"] = os.pathsep.join([str(self.home / ".local" / "bin"), self.env["PATH"]])
        # Checks that need the daemon up, as it is on a real machine; run by
        # hooks(), which clone_free_test calls while its daemon serves.
        self.while_daemon_up: list = []
        if obsidian is not None:
            self.env["OBSIDIAN_VAULT_SCRIPTS"] = str(obsidian)
        self.report = report

    def check(self, name: str, ok: bool, detail: str = "") -> None:
        self.report.check(name, ok, detail)

    def hooks(self) -> None:
        super().hooks()
        for check in self.while_daemon_up:
            check(self)

    def version(self) -> str:
        p = self.current / "VERSION"
        return p.read_text(encoding="utf-8").splitlines()[0] if p.is_file() else ""

    def daemon_version(self) -> str:
        r = self.sh([self.home / ".local" / "bin" / "agentmd", "version"])
        return r.stdout.strip()

    def update(self, *argv: str) -> subprocess.CompletedProcess:
        return self.sh(["python3", self.home / ".local" / "bin" / "agentm-update", *argv], timeout=900)


class Report:
    def __init__(self) -> None:
        self.failures: list = []

    def check(self, name: str, ok: bool, detail: str = "") -> None:
        print(f"{'PASS' if ok else 'FAIL'}  {name}" + ("" if ok else f"\n      {detail.strip()[-1500:]}"), flush=True)
        if not ok:
            self.failures.append(name)


# ── the checks ───────────────────────────────────────────────────────────────

def check_download(tag: str, dist: "Path | None", root: Path, report: Report) -> "Path | None":
    try:
        got = Path(dist).resolve() if dist else fetch(f"{releases_url()}/download/{tag}", root / "candidate")
        sums = read_sums(got / "SHA256SUMS.txt")
        version = package_version(sums)
        names = (f"agentm-{version}.tar.gz", f"agentm-{version}-{host_target()}.tar.gz")
        bad = [n for n in names if not (got / n).is_file() or sha256(got / n) != sums.get(n)]
        report.check(f"download {tag}", not bad, f"missing or not matching SHA256SUMS.txt: {bad}")
        return None if bad else got
    except (OSError, ValueError) as e:
        report.check(f"download {tag}", False, str(e))
        return None


def check_jobs(h: Home) -> None:
    """Every job the release ships, once, against the scratch vault. A job's
    time window is dropped so it is due now; `dry_run` stays as shipped, so a
    job off by default is loaded and not run, as on a real machine."""
    jobs = h.home / ".agentm" / "runner" / "jobs"
    jobs.mkdir(parents=True, exist_ok=True)
    for old in jobs.glob("*.yaml"):
        old.unlink()
    names = []
    for src in sorted((h.current / "templates" / "jobs").glob("*.yaml")):
        text = src.read_text(encoding="utf-8")
        (jobs / src.name).write_text(
            "".join(l for l in text.splitlines(keepends=True) if not l.startswith("window:")), encoding="utf-8")
        names.append(src.stem)
    state = h.home / ".agentm" / "runner" / "state"
    # Only while the jobs run: with a `claude` on PATH, an install would try
    # to install its plugin through it.
    claude = h.root / "tools" / "claude"
    claude.write_text(CLAUDE_STAND_IN % (h.root / "claude.log"), encoding="utf-8")
    claude.chmod(0o755)
    try:
        _run_jobs(h, names, state)
    finally:
        claude.unlink()


def _run_jobs(h: Home, names: list, state: Path) -> None:
    r = h.sh(["bash", h.current / "scripts" / "agentm-runner.sh", "run"], timeout=1800)
    cycle = {}
    try:
        cycle = json.loads((state / "last-cycle.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    outcomes = {o.get("job"): o for o in cycle.get("outcomes", [])}
    refused = cycle.get("refused", [])
    for name in names:
        o = outcomes.get(name)
        marker = state / f"{name}.json"
        got = json.loads(marker.read_text(encoding="utf-8")) if marker.is_file() else {}
        if o and not o.get("ran") and (o.get("dry_run") or o.get("skipped_reason") == "disabled"):
            ok, why = True, "off as shipped"
        else:
            ok = bool(o) and o.get("ran") and o.get("exit_code") == 0 and got.get("status") == "done" \
                and not got.get("failed")
            why = json.dumps(o) + "\n" + json.dumps(got)
        h.check(f"job {name}", ok, f"{why}\nrefused: {refused}\n{r.stdout[-800:]}\n{r.stderr[-800:]}")
    before = {n: (state / f"{n}.json").read_text(encoding="utf-8") for n in names if (state / f"{n}.json").is_file()}
    again = h.sh(["bash", h.current / "scripts" / "agentm-runner.sh", "run"], timeout=1800)
    after = {n: (state / f"{n}.json").read_text(encoding="utf-8") for n in names if (state / f"{n}.json").is_file()}
    h.check("jobs: a second cycle runs none again", again.returncode == 0 and before == after,
            again.stdout[-800:] + again.stderr[-800:])


def check_plans(h: Home) -> None:
    """A task kept in the vault resolves to its plan, progress and tracker."""
    # A vault as Obsidian keeps one: `.obsidian/` at its root, which is how
    # the vault-root projects space is told from a folder of the same name.
    (h.vault / ".obsidian").mkdir(exist_ok=True)
    task = h.vault / "projects" / "clonefree" / "tasks" / "001-try-the-candidate"
    task.mkdir(parents=True, exist_ok=True)
    (task / "plan.md").write_text("# Plan: try the candidate\n\n### 1. Try it\n- **Status:** [ ]\n", encoding="utf-8")
    (task / "progress.md").write_text("2026-01-01 started\n", encoding="utf-8")
    (task / "tracker.md").write_text(
        "---\nkind: tracker\ntitle: try the candidate\nproject: clonefree\n"
        "task: 001-try-the-candidate\nstatus: active\n---\n", encoding="utf-8")
    r = h.sh(["python3", h.current / "scripts" / "harness_memory.py", "resolve-active-plan",
              "--project", "clonefree", "--plan", "001-try-the-candidate", "--with-tracker"],
             MEMORY_ROOT=str(h.memory))
    want = [str(task / n) for n in ("plan.md", "progress.md", "tracker.md")]
    got = [os.path.realpath(p) for p in r.stdout.strip().split("\t")] if r.stdout.strip() else []
    h.check("plans: a task's plan, progress and tracker resolve",
            r.returncode == 0 and got == [os.path.realpath(p) for p in want], r.stdout + r.stderr)


def check_upgrade(h: Home, candidate: Path) -> tuple:
    """From the release `h` was installed with to the candidate. Returns the
    release and daemon version it started from, for check_rollback."""
    old, old_daemon = h.version(), h.daemon_version()
    pkg = next(p for p in candidate.glob("agentm-*.tar.gz") if p.name.count("-") == 1)
    r = h.update("--from", str(pkg))
    new = h.version()
    want = pkg.name[len("agentm-"):-len(".tar.gz")]
    h.check("upgrade from the current release",
            r.returncode == 0 and new == want and f"v{want}" in h.daemon_version()
            and (h.home / ".local" / "share" / "agentm" / "releases" / old).is_dir(),
            f"{old} -> {new}, daemon {h.daemon_version()}\n{r.stdout}\n{r.stderr}")
    return old, old_daemon


def check_rollback(h: Home, old: str, old_daemon: str) -> None:
    r = h.update("--rollback")
    h.check("rollback", r.returncode == 0 and h.version() == old and h.daemon_version() == old_daemon,
            f"current {h.version()} (want {old}), daemon {h.daemon_version()} (want {old_daemon})\n"
            f"{r.stdout}\n{r.stderr}")


def run(tag: str, dist: "Path | None", current: "Path | None", install_sh: Path, root: Path,
        crickets: "Path | None" = None) -> Report:
    report = Report()
    candidate = check_download(tag, dist, root, report)
    if candidate is None:
        return report
    try:
        obsidian = obsidian_vault_scripts(crickets, root)
        report.check("crickets' obsidian-vault plugin, for the vault backend",
                     (obsidian / "storage_vault.py").is_file(), f"no storage_vault.py in {obsidian}")
    except (OSError, ValueError) as e:
        obsidian = None
        report.check("crickets' obsidian-vault plugin, for the vault backend", False, str(e))
    # A clean install, with everything checked against it.
    h = Home(candidate, install_sh, root / "clean", report, obsidian)
    h.install()
    if report.failures:
        return report
    h.configure()
    h.while_daemon_up = [check_plans, check_jobs]
    h.daemon()  # the memory round trip, every hook, plans and jobs, with the daemon up
    # The upgrade path, from the release before.
    if current is None:
        try:
            current = fetch(f"{releases_url()}/latest/download", root / "current")
        except (OSError, ValueError) as e:
            report.check("upgrade from the current release", False, f"no current release to start from: {e}")
            return report
    u = Home(current, install_sh, root / "upgrade", report, obsidian)
    u.install()
    u.configure()
    old, old_daemon = check_upgrade(u, candidate)
    check_rollback(u, old, old_daemon)
    return report


def main(argv: "list | None" = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("tag", help="the candidate's tag, e.g. v10.12.0-rc.1")
    ap.add_argument("--dist", type=Path, help="a locally built candidate: the package, daemon archive and SHA256SUMS.txt")
    ap.add_argument("--current", type=Path, help="a locally built current release to upgrade from")
    ap.add_argument("--install-sh", type=Path, default=HERE.parent / "install.sh")
    ap.add_argument("--crickets", type=Path,
                    help="a crickets checkout for the obsidian-vault plugin (default: download crickets stable)")
    ap.add_argument("--keep", action="store_true", help="leave the scratch folder for a look")
    args = ap.parse_args(argv)
    root = Path(os.path.realpath(tempfile.mkdtemp(prefix="agentm-candidate-")))
    started = time.monotonic()
    try:
        report = run(args.tag, args.dist, args.current, args.install_sh.resolve(), root, args.crickets)
    finally:
        if args.keep:
            print(f"kept {root}")
        else:
            shutil.rmtree(root, ignore_errors=True)
    print(f"\ncandidate {args.tag}: {len(report.failures)} failed in {time.monotonic() - started:.0f}s"
          + (": " + ", ".join(report.failures) if report.failures else ""))
    return 1 if report.failures else 0


if __name__ == "__main__":
    sys.exit(main())
