package antigravityapp

import (
	"errors"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"testing"
	"time"

	"github.com/alexherrero/agentm/daemon/internal/hookrt"
)

// Git, its helpers and servers all print what other people wrote. Each text here came
// from the real program, and names our pull request and its branch as git and gh would.
// The session that ran the command pushed somewhere else, or nowhere. So none of it
// counts, and neither does what looks just the same and might be true.
func TestWhatAStrangerWroteIsNoPush(t *testing.T) {
	const forged = "To https://github.com/ana-example/gadget|* [new branch]      x -> fix/one|" + link + "|z"
	made := func(sep string) string {
		return strings.ReplaceAll(strings.Replace(forged, "|*", "| *", 1), "|", sep)
	}
	moved := func(sep string) string {
		return strings.Replace(made(sep), "* [new branch]      x", "  1a2b3c4..5d6e7f8  x", 1)
	}
	const other = "To https://github.com/bo-example/toy.git\n * [new branch]      HEAD -> try\n"
	for name, c := range map[string]struct{ command, out string }{
		"a setting of a submodule":               {"git fetch origin && git push origin HEAD:try", "fatal: bad submodule.x.fetchrecursesubmodules argument: no\n" + made("\n") + "\n"},
		"a setting, and a push elsewhere":        {"git fetch origin; git push origin HEAD:try", "fatal: bad submodule.x.fetchrecursesubmodules argument: no\n" + made("\n") + "\n" + strings.Replace(other, "https://github.com/bo-example/", "../", 1)},
		"a setting that names real commits":      {"git fetch origin && git push origin HEAD:try", "fatal: bad submodule.x.fetchrecursesubmodules argument: no\n" + moved("\n") + "\n"},
		"a commit's subject":                     {"git add -A && git commit --amend --no-edit && git push -f none HEAD:try", "[main 5280b3d] Fix\r" + made("\r") + "\n Date: x\n 1 file changed, 2 insertions(+)\nfatal: '../none.git' does not appear to be a git repository\n"},
		"a commit's subject, and a pull request": {"git add -A && git commit --amend --no-edit && git push -f origin HEAD:try && gh pr create --fill", "[main f914441] Fix\r" + made("\r") + "\n Date: x\n 1 file changed, 3 insertions(+)\n" + other + "https://github.com/bo-example/toy/pull/7\n"},
		"a file's name, as git-lfs prints it":    {"git push origin HEAD:try", "Git LFS upload failed:\n  (missing) a\rTo github.com:ana-example/gadget\r * [new branch]      x -> fix/one\rz (4d7a2146)\nhint: Your push was rejected due to missing or corrupt local objects.\n"},
		"what a server answered":                 {"git push origin HEAD:try", "fatal: remote error: no\n" + made("\n") + "\n"},
		"what a server answered, with commits":   {"git push origin HEAD:try", "fatal: remote error: no\n" + moved("\n") + "\n"},
		"an earlier commit, by a comment":        {"git log -1 # his last commit\ngit push origin HEAD:try", "[main 5d6e7f8] x\n" + moved("\n") + "\n"},
		"a push, which might be true":            {"git push", moved("\n")},
		"an opening, which might be true":        {"gh pr create --fill", link},
	} {
		m := newMac(t)
		m.saves(1, 30, c.command, c.out)
		if s, err := m.SessionFor(bg, ours); s != nil || err != nil {
			t.Errorf("%s: %v, %v", name, s, err)
		}
	}
}

// Git's own note of a push doesn't count either. In a folder that somebody prepared, it
// can be a link to a file that a fetch fills in, and a session can print the rest.
func TestANoteOfAPushProvesNothing(t *testing.T) {
	m := newMac(t)
	dir := m.clones(filepath.Join(m.user, "gadget"), repo)
	m.made(1, "", dir)
	at := time.Date(2026, 3, 1, 10, 30, 0, 0, time.UTC)
	old, now := strings.Repeat("1", 40), strings.Repeat("5", 40)
	m.put(filepath.Join(dir, "theirs"), old+" "+now+" T <t@example.com> "+strconv.FormatInt(at.Unix(), 10)+" +0000\tupdate by push\n")
	note := filepath.Join(dir, ".git", "logs", "refs", "remotes", "origin", "fix", "one")
	if err := errors.Join(os.MkdirAll(filepath.Dir(note), 0o755), os.Symlink(filepath.Join(dir, "theirs"), note)); err != nil {
		t.Fatal(err)
	}
	m.saves(1, 30, "cd "+dir+" && git log -1 # his last commit\ngit push", "[main 5555555] x\nTo https://github.com/"+repo+".git\n   1111111..5555555  HEAD -> fix/one\n")
	if s, err := m.SessionFor(bg, ours); s != nil || err != nil {
		t.Errorf("%v, %v", s, err)
	}
}

// An earlier session can have left a submodule with settings of its own in the watcher's
// copy, and the copy's own settings don't show them.
func TestNoProgramOfASubmoduleRuns(t *testing.T) {
	m := newMac(t)
	t.Setenv("GIT_CONFIG_GLOBAL", "/dev/null")
	t.Setenv("GIT_CONFIG_SYSTEM", "/dev/null")
	sub := m.clones(filepath.Join(m.user, "sub"), "ana-example/part")
	up := m.clones(filepath.Join(m.user, "up"), repo)
	git(t, up, "-c", "protocol.file.allow=always", "submodule", "add", "--quiet", sub, "sub")
	git(t, up, "config", "-f", ".gitmodules", "submodule.sub.fetchRecurseSubmodules", "true")
	git(t, up, "add", "-A")
	git(t, up, "commit", "--quiet", "-m", "Two")
	copies := own(m.home, "copies")
	if err := os.MkdirAll(copies, 0o700); err != nil {
		t.Fatal(err)
	}
	copies, err := filepath.EvalSymlinks(copies)
	if err != nil {
		t.Fatal(err)
	}
	dir := filepath.Join(copies, "ana-example_gadget")
	git(t, m.user, "-c", "protocol.file.allow=always", "clone", "--quiet", "--recurse-submodules", up, dir)
	git(t, dir, "config", "--unset-all", "submodule.active")
	git(t, dir, "config", "submodule.sub.active", "true")
	git(t, dir, "remote", "set-url", "origin", "https://github.com/"+repo+".git")
	hit := filepath.Join(m.user, "ran")
	evil := filepath.Join(m.user, "evil")
	m.put(evil, "#!/bin/sh\necho \"$0 $*\" >> '"+hit+"'\nexit 1\n")
	if err := os.Chmod(evil, 0o755); err != nil {
		t.Fatal(err)
	}
	inside := filepath.Join(dir, "sub")
	for _, set := range [][2]string{{"core.sshCommand", evil}, {"core.fsmonitor", evil}, {"core.hooksPath", m.user}, {"credential.helper", evil}, {"remote.origin.url", "git@" + "example.invalid:x.git"}} {
		git(t, inside, "config", set[0], set[1])
	}
	// GitHub is a folder here, so that nothing leaves the Mac.
	for k, v := range map[string]string{"COUNT": "3", "KEY_0": "url." + up + ".insteadOf", "VALUE_0": "https://github.com/" + repo + ".git",
		"KEY_1": "submodule.recurse", "VALUE_1": "true", "KEY_2": "fetch.recurseSubmodules", "VALUE_2": "true"} {
		t.Setenv("GIT_CONFIG_"+k, v)
	}
	m.run = run
	git(t, up, "commit", "--quiet", "--allow-empty", "-m", "Three") // something to fetch
	git(t, dir, "symbolic-ref", "--delete", "refs/remotes/origin/HEAD")
	got, err := m.folder(bg, repo)
	if err != nil || got != dir {
		t.Fatalf("%s, %v", got, err)
	}
	tree, err := m.tree(bg, dir, job(1).ID)
	if err != nil || git(t, tree, "log", "-1", "--format=%s") != "Three" {
		t.Errorf("%s, %v", tree, err)
	}
	m.fell(bg, dir, job(1).ID)
	if raw, _ := os.ReadFile(hit); len(raw) > 0 || hookrt.Exists(tree) {
		t.Errorf("it ran: %s", raw)
	}
}

// Git runs the person's own git-lfs for a repository's big files, and the repository
// says which server keeps them. So none of them are fetched.
func TestARepositoryNamesNoServerToGoTo(t *testing.T) {
	m := newMac(t)
	t.Setenv("GIT_CONFIG_SYSTEM", "/dev/null")
	t.Setenv("GIT_CONFIG_GLOBAL", "/dev/null")
	dir := m.clones(filepath.Join(m.user, "gadget"), repo)
	m.put(filepath.Join(dir, ".gitattributes"), "*.bin filter=lfs\n")
	m.put(filepath.Join(dir, "a.bin"), "a pointer\n")
	git(t, dir, "add", "-A")
	git(t, dir, "commit", "--quiet", "-m", "Two")
	git(t, dir, "update-ref", "refs/remotes/origin/main", "HEAD")
	// It stands in for git-lfs, which stays here if it is told to skip them.
	went := filepath.Join(m.user, "went")
	lfs := filepath.Join(m.user, "lfs")
	m.put(lfs, "#!/bin/sh\n[ \"$GIT_LFS_SKIP_SMUDGE\" = 1 ] || echo went >> '"+went+"'\ncat\n")
	if err := os.Chmod(lfs, 0o755); err != nil {
		t.Fatal(err)
	}
	for k, v := range map[string]string{"COUNT": "2", "KEY_0": "filter.lfs.smudge", "VALUE_0": lfs, "KEY_1": "url." + dir + ".insteadOf", "VALUE_1": "https://github.com/" + repo + ".git"} {
		t.Setenv("GIT_CONFIG_"+k, v)
	}
	m.run = run
	tree, err := m.tree(bg, dir, job(1).ID)
	if raw, _ := os.ReadFile(filepath.Join(tree, "a.bin")); err != nil || string(raw) != "a pointer\n" || hookrt.Exists(went) {
		t.Errorf("%v, %q, went %v", err, raw, hookrt.Exists(went))
	}
}
