#!/usr/bin/env python3
"""Tests for check_home_infra.py and its run inside check-no-pii.sh.

Each case builds a throwaway git repository holding the gate, the helper and a
term file, plants a string, and runs the gate the way check-all.sh does. The
last case runs the helper over this repository itself.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import check_home_infra as hi  # noqa: E402

TERMS = {
    "terms": [{"name": "NAS", "pattern": "\\bNAS\\b"}, {"name": "Gitea", "pattern": "\\b[Gg]itea\\b"}],
    "shipped": ["README.md", "wiki/*", "daemon/*.go"],
    "not_shipped": ["*_test.go"],
    "release_package": "scripts/build_release.py",
    "skip": [{"path": "scripts/fixtures/*", "why": "test data"}],
}
PACKAGER = 'def packaged(path):\n    return path.startswith("harness/")\n'
GIT_ENV = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}


class Repo(unittest.TestCase):
    def setUp(self):
        self.repo = Path(tempfile.mkdtemp(prefix="home-infra-"))
        self.addCleanup(shutil.rmtree, self.repo, ignore_errors=True)
        (self.repo / "scripts").mkdir()
        for name in ("check-no-pii.sh", "check_home_infra.py"):
            shutil.copy(HERE / name, self.repo / "scripts" / name)
        self.write("scripts/home-infra-terms.json", json.dumps(TERMS))
        self.write("scripts/build_release.py", PACKAGER)
        self.write("README.md", "A tool that remembers.\n")
        subprocess.run(["git", "init", "-q"], cwd=self.repo, check=True, env=GIT_ENV)

    def write(self, rel: str, text: str) -> None:
        p = self.repo / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")

    def helper(self, *args: str) -> int:
        subprocess.run(["git", "add", "-A"], cwd=self.repo, check=True, env=GIT_ENV)
        return hi.main(["--repo", str(self.repo), "--terms", str(self.repo / "scripts/home-infra-terms.json"),
                        *(args or ("--all",))])

    def gate(self) -> subprocess.CompletedProcess:
        subprocess.run(["git", "add", "-A"], cwd=self.repo, check=True, env=GIT_ENV)
        return subprocess.run(["bash", "scripts/check-no-pii.sh", "--all"], cwd=self.repo,
                              capture_output=True, text=True, env=GIT_ENV)


class TheCheck(Repo):
    def test_a_clean_repo_passes(self):
        self.assertEqual(self.helper(), 0)

    def test_a_planted_name_on_a_wiki_page_fails(self):
        self.write("wiki/how-to/Backup.md", "Push the vault to the NAS every night.\n")
        self.assertEqual(self.helper(), 1)

    def test_it_reports_file_line_and_name(self):
        self.write("wiki/Home.md", "Intro.\n\nThe remote is gitea.\n")
        cfg = hi.load_terms(self.repo / "scripts/home-infra-terms.json")
        self.assertEqual(hi.scan(self.repo, ["wiki/Home.md"], cfg),
                         ["wiki/Home.md:3: home-infra match: Gitea: gitea"])

    def test_a_packaged_file_counts(self):
        self.write("harness/skills/x.py", "# reads the NAS report\n")
        self.assertEqual(self.helper(), 1)

    def test_a_file_that_does_not_ship_is_not_read(self):
        self.write("scripts/test_backup.py", "REMOTE = 'gitea'  # NAS\n")
        self.write("daemon/internal/vcs/backup_test.go", "// gitea on the NAS\n")
        self.assertEqual(self.helper(), 0)

    def test_a_skipped_path_is_allowed_its_match(self):
        self.write("scripts/fixtures/gold.json", '{"path": "systems/NAS.md"}\n')
        self.write("wiki/fixtures-note.md", "fine\n")
        self.assertEqual(self.helper(), 0)

    def test_whole_words_only(self):
        self.write("wiki/Home.md", "Personas and canasta and DNASE are fine.\n")
        self.assertEqual(self.helper(), 0)

    def test_files_mode_reads_only_the_named_files(self):
        self.write("wiki/a.md", "the NAS\n")
        self.write("wiki/b.md", "clean\n")
        self.assertEqual(self.helper("--files", "wiki/b.md"), 0)
        self.assertEqual(self.helper("--files", "wiki/a.md"), 1)

    def test_a_bad_pattern_exits_2(self):
        bad = dict(TERMS, terms=[{"name": "broken", "pattern": "("}])
        self.write("scripts/home-infra-terms.json", json.dumps(bad))
        self.assertEqual(self.helper(), 2)

    def test_no_term_file_has_nothing_to_check(self):
        self.assertEqual(hi.main(["--repo", str(self.repo), "--terms", str(self.repo / "absent.json"), "--all"]), 0)


# Windows CI's `bash` is the WSL launcher with no distribution behind it, so the
# gate itself runs on POSIX only, like the other bash-driving suites here. The
# helper's own cases above still run on Windows.
@unittest.skipIf(os.name == "nt" or not shutil.which("bash"), "bash gate — POSIX only")
class TheGate(Repo):
    def test_check_no_pii_fails_on_a_planted_name_and_names_it(self):
        self.write("wiki/how-to/Backup.md", "Reach the NAS over the house tunnel.\n")
        r = self.gate()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("wiki/how-to/Backup.md:1: home-infra match: NAS: NAS", r.stderr)

    def test_check_no_pii_passes_a_clean_repo(self):
        r = self.gate()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_check_no_pii_stops_on_a_broken_term_file(self):
        self.write("scripts/home-infra-terms.json", "{not json")
        self.assertEqual(self.gate().returncode, 2)


class ThisRepository(unittest.TestCase):
    def test_what_this_repo_ships_names_no_home_infrastructure(self):
        self.assertEqual(hi.main(["--all"]), 0)


if __name__ == "__main__":
    unittest.main()
