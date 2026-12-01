#!/usr/bin/env python3
"""promote_release.py, against a stub `gh`, and the two release workflows.

Run: python3 scripts/test_promote_release.py
"""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import shutil
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml

_HERE = Path(__file__).resolve().parent
_REPO = _HERE.parent
sys.path.insert(0, str(_HERE))

import promote_release as pr  # noqa: E402

_VERSION, _CAND, _REL, _SHA = "1.2.3", "v1.2.3-rc.2", "v1.2.3", "c" * 40


class FakeGitHub:
    """Releases as folders. Stands in for `gh`, and notes what was uploaded."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.commits = {_CAND: _SHA, _REL: _SHA}
        self.pre = {_CAND: True, _REL: False}
        self.uploads: list[str] = []

    def __call__(self, *argv: str) -> str:
        if argv[0] == "api":
            return self.commits[argv[1].rsplit("/", 1)[1]] + "\n"
        tag = argv[2]
        folder = self.root / tag
        if not folder.is_dir():
            raise pr.Refused("gh release view: release not found")
        if argv[1] == "view":
            return json.dumps({"isPrerelease": self.pre[tag], "assets": [{"name": p.name} for p in folder.iterdir()]})
        if argv[1] == "download":
            for p in folder.iterdir():
                shutil.copy(p, argv[4])
            return ""
        if argv[1] == "upload":
            assert "--clobber" not in argv
            name = Path(argv[3]).name
            assert not (folder / name).exists()
            shutil.copy(argv[3], folder / name)
            self.uploads.append(name)
            return ""
        raise AssertionError(argv)


class TestPromote(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(prefix="agentm-promote-test-")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cand = self.root / _CAND
        self.rel = self.root / _REL
        self.cand.mkdir()
        self.rel.mkdir()
        self.package(f"{_VERSION}\n{_SHA}\n")
        for n in pr.names(_VERSION)[1:]:
            (self.cand / n).write_bytes(n.encode())
        self.sums()
        self.gh = FakeGitHub(self.root)
        p = mock.patch.object(pr, "gh", self.gh)
        p.start()
        self.addCleanup(p.stop)

    def package(self, version_file: str) -> None:
        with tarfile.open(self.cand / f"agentm-{_VERSION}.tar.gz", "w:gz") as tar:
            info = tarfile.TarInfo(f"agentm-{_VERSION}/VERSION")
            info.size = len(version_file)
            tar.addfile(info, io.BytesIO(version_file.encode()))

    def sums(self) -> None:
        (self.cand / pr.SUMS).write_text("".join(
            f"{hashlib.sha256((self.cand / n).read_bytes()).hexdigest()}  {n}\n" for n in pr.names(_VERSION)))

    def run_it(self, candidate: str = _CAND, release: str = _REL) -> tuple:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = pr.main(["--candidate", candidate, "--release", release])
        return rc, err.getvalue()

    def refused(self, saying: str) -> None:
        rc, err = self.run_it()
        self.assertEqual(rc, 1)
        self.assertIn(saying, err)
        self.assertEqual(self.gh.uploads, [])

    def test_the_release_gets_the_same_files(self) -> None:
        self.assertEqual(self.run_it(), (0, ""))
        self.assertEqual({p.name: p.read_bytes() for p in self.rel.iterdir()},
                         {p.name: p.read_bytes() for p in self.cand.iterdir()})
        self.assertEqual(self.gh.uploads[-1], pr.SUMS)

    def test_a_second_run_uploads_nothing(self) -> None:
        self.run_it()
        self.gh.uploads.clear()
        self.assertEqual(self.run_it(), (0, ""))
        self.assertEqual(self.gh.uploads, [])

    def test_an_interrupted_run_is_finished(self) -> None:
        shutil.copy(self.cand / pr.names(_VERSION)[0], self.rel)
        self.assertEqual(self.run_it()[0], 0)
        self.assertEqual(len(self.gh.uploads), 6)

    def test_a_changed_file_is_refused(self) -> None:
        for n in pr.names(_VERSION):
            good = (self.cand / n).read_bytes()
            (self.cand / n).write_bytes(good + b"x")
            self.refused(f"{n} does not match")
            (self.cand / n).write_bytes(good)

    def test_a_different_file_already_released_is_refused(self) -> None:
        (self.rel / pr.names(_VERSION)[1]).write_bytes(b"other")
        self.refused("already holds a different")

    def test_different_checksums_already_released_are_refused(self) -> None:
        (self.rel / pr.SUMS).write_text("other\n")
        self.refused("already holds a different SHA256SUMS.txt")

    def test_a_missing_or_an_extra_file_is_refused(self) -> None:
        (self.cand / "extra.txt").write_text("x")
        self.refused("extra.txt")
        (self.cand / "extra.txt").unlink()
        (self.cand / pr.names(_VERSION)[2]).unlink()
        self.refused("a 1.2.3 release is")

    def test_another_commit_is_refused(self) -> None:
        self.gh.commits[_REL] = "d" * 40
        self.refused("is not the commit")

    def test_a_package_built_from_elsewhere_is_refused(self) -> None:
        for said in (f"{_VERSION}\n{'d' * 40}\n", f"1.2.4\n{_SHA}\n", f"{_VERSION}\n{_SHA}-dirty\n"):
            self.package(said)
            self.sums()
            self.refused("the package says it is")

    def test_another_version_is_refused(self) -> None:
        rc, err = self.run_it(release="v1.2.4")
        self.assertEqual(rc, 1)
        self.assertIn("is not a candidate of", err)

    def test_a_candidate_that_is_not_a_prerelease_is_refused(self) -> None:
        self.gh.pre[_CAND] = False
        self.refused("is not a prerelease")

    def test_a_release_that_does_not_exist_is_refused(self) -> None:
        shutil.rmtree(self.rel)
        self.refused("release not found")

    def test_only_real_tags(self) -> None:
        for c, r in (("v1.2.3", _REL), (_CAND, "1.2.3"), (_CAND, "v1.2.3-rc.2"), ("--help", _REL)):
            with self.assertRaises(SystemExit) as e, contextlib.redirect_stderr(io.StringIO()):
                pr.main([f"--candidate={c}", f"--release={r}"])
            self.assertEqual(e.exception.code, 2)


class TestWorkflows(unittest.TestCase):
    def load(self, name: str) -> dict:
        return yaml.safe_load((_REPO / ".github" / "workflows" / name).read_text(encoding="utf-8"))

    def test_the_daemon_workflow_folded_in(self) -> None:
        self.assertFalse((_REPO / ".github" / "workflows" / "daemon-release.yml").exists())
        for p in (_REPO / ".github" / "workflows").glob("*.yml"):
            self.assertNotIn("git describe", p.read_text(encoding="utf-8"), p.name)

    def test_a_candidate_tag_builds_and_a_pull_request_rehearses(self) -> None:
        wf = self.load("release.yml")
        on = wf.get("on", wf.get(True))
        self.assertEqual(on["push"]["tags"], ["v*-rc.*"])
        self.assertIn("pull_request", on)
        self.assertEqual(wf["permissions"], {"contents": "read"})
        self.assertEqual(wf["jobs"]["publish"]["if"], "github.event_name == 'push'")
        self.assertEqual(wf["jobs"]["publish"]["permissions"], {"contents": "write"})

    def test_every_target_the_promotion_expects_is_built(self) -> None:
        script = (_HERE / "build-daemon-release.sh").read_text(encoding="utf-8")
        built = next(line for line in script.splitlines() if line.startswith("TARGETS="))
        self.assertEqual({t.split(".")[0] for t in pr.TARGETS}, {t.replace("/", "-") for t in built.split('"')[1].split()})

    def test_the_clone_free_job_and_the_rehearsal_gate_a_merge(self) -> None:
        text = (_REPO / ".github" / "workflows" / "ci-all.yml").read_text(encoding="utf-8")
        self.assertIn('WORKFLOWS="tests-linux tests-mac tests-windows daemon clone-free release"', text)
        wf = self.load("clone-free.yml")
        on = wf.get("on", wf.get(True))
        self.assertTrue({"pull_request", "workflow_dispatch"} <= set(on))
        self.assertEqual(wf["jobs"]["clone-free"]["strategy"]["matrix"]["os"], ["ubuntu-latest", "macos-latest"])


if __name__ == "__main__":
    unittest.main()
