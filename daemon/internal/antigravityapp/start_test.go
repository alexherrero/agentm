package antigravityapp

import (
	"context"
	"encoding/json"
	"errors"
	"os"
	"os/exec"
	"path/filepath"
	"slices"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/alexherrero/agentm/daemon/internal/eventwatch"
	"github.com/alexherrero/agentm/daemon/internal/handoff"
	"github.com/alexherrero/agentm/daemon/internal/hookrt"
)

func TestAStartOpensInTheRepositorysFolderAndThenGivesTheJob(t *testing.T) {
	m := newMac(t)
	dir := m.clones(filepath.Join(m.user, "code here", "gadget"), repo)
	m.clones(filepath.Join(m.user, "engine"), "ana-example/engine")
	m.made(1, "", filepath.Join(m.user, "engine"))
	its := m.made(2, "", dir)
	m.trusts(dir)
	m.helps()
	j := job(1)
	if err := m.Start(bg, j); err != nil {
		t.Fatal(err)
	}
	tree := filepath.Join(dir, ".claude", "worktrees", "watch-"+j.ID)
	if len(m.asked) != 2 {
		t.Fatalf("Antigravity was asked %q", m.asked)
	}
	first, then := m.asked[0], m.asked[1]
	if first.project != its || !slices.Equal(first.args[:4], []string{"new-conversation", "--model=pro", "--title=" + j.Name, "--"}) ||
		len(first.args) != 5 || !strings.Contains(first.args[4], tree) || !strings.HasSuffix(first.args[4], "Answer only: ready.") {
		t.Errorf("it was opened with %q", first)
	}
	// The job's own prompt is passed on to the letter.
	if then.project != "" || !slices.Equal(then.args, []string{"send-message", "--as-user", "--", id(7001), j.Prompt}) {
		t.Errorf("it was given %q", then)
	}
	if on := git(t, tree, "branch", "--show-current"); on != "watch-"+j.ID {
		t.Errorf("its copy is on %q", on)
	}
	if on := git(t, dir, "branch", "--show-current"); on != "main" {
		t.Errorf("the person's own copy is on %q", on)
	}
	if left, _ := filepath.Glob(own(m.home, "orders", "*")); len(left) != 0 {
		t.Errorf("orders left: %q", left)
	}
	if took, err := m.Took(bg, j.ID); !took || err != nil {
		t.Errorf("Took says %v, %v", took, err)
	}
	if len(m.projectFiles()) != 2 || m.count("gh") != 0 {
		t.Errorf("%d projects, and ran %q", len(m.projectFiles()), m.ran)
	}
}

func TestWhichFolderAndProjectAJobOpensIn(t *testing.T) {
	for name, c := range map[string]struct {
		set  func(m *mac, a, b string) (project string) // "" for a new one
		want string                                     // which of the folders, "copy" for neither
	}{
		"a project for another folder":      {func(m *mac, a, b string) string { m.trusts(a); m.made(1, "", b); return "" }, "a"},
		"a trusted folder with no project":  {func(m *mac, a, b string) string { m.trusts(a); return "" }, "a"},
		"a project of its own comes first":  {func(m *mac, a, b string) string { m.trusts(a); m.made(1, "", a, b); return m.made(2, "", a) }, "a"},
		"a project with another folder too": {func(m *mac, a, b string) string { m.trusts(a); m.made(1, "", a, b); return "" }, "a"},
		"a project that nobody trusted":     {func(m *mac, a, b string) string { m.made(1, "", a); return "" }, "copy"},
		"a folder whose trust was refused": {func(m *mac, a, b string) string {
			m.put(m.trusted, `{"projects":{"`+a+`":{"hasTrustDialogAccepted":false}}}`)
			m.made(1, "", a)
			return ""
		}, "copy"},
		"a git folder": {func(m *mac, a, b string) string {
			m.trusts(a)
			m.put(filepath.Join(m.gemini, "config", "projects", id(3)+".json"), `{"id":"`+id(3)+`","projectResources":{"resources":[{"gitFolder":{"folderUri":"file://`+a+`","defaultBranch":"main"}}]}}`)
			return id(3)
		}, "a"},
		"a sidecar's own project is none": {func(m *mac, a, b string) string { m.trusts(a); m.made(1, `,"sidecar":{"id":"x"}`, a); return "" }, "a"},
		"a broken project is none": {func(m *mac, a, b string) string {
			m.put(filepath.Join(m.gemini, "config", "projects", "x.json"), "{")
			return ""
		}, "copy"},
		"a trust file that can't be read": {func(m *mac, a, b string) string { m.put(m.trusted, "{"); m.made(1, "", a); return "" }, "copy"},
		"a folder that isn't on this Mac": {func(m *mac, a, b string) string { m.trusts(a + "-gone"); m.made(1, "", b+"-gone"); return "" }, "copy"},
		"a worktree of Claude's isn't a copy": {func(m *mac, a, b string) string {
			m.trusts(m.clones(filepath.Join(m.user, "z", ".claude", "worktrees", "one"), repo))
			return ""
		}, "copy"},
	} {
		t.Run(name, func(t *testing.T) {
			m := newMac(t)
			real, err := filepath.EvalSymlinks(m.user) // a new project gets this, not a link to it
			if err != nil {
				t.Fatal(err)
			}
			at := map[string]string{"a": m.clones(filepath.Join(m.user, "a", "gadget"), repo), "b": m.clones(filepath.Join(m.user, "b", "gadget"), repo), "copy": own(filepath.Join(real, ".agentm", "watch"), "copies", "ana-example_gadget")}
			its := c.set(m, at["a"], at["b"])
			before := len(m.projectFiles())
			m.helps()
			for n := 1; n <= 2; n++ { // the second job finds what the first made
				if err := m.Start(bg, job(n)); err != nil {
					t.Fatal(err)
				}
			}
			if len(m.asked) != 4 || !strings.Contains(m.asked[0].args[4], filepath.Join(at[c.want], ".claude")) || !strings.Contains(m.asked[2].args[4], filepath.Join(at[c.want], ".claude")) {
				t.Fatalf("asked %q, want it in %s", m.asked, at[c.want])
			}
			used, made := m.asked[0].project, len(m.projectFiles())-before
			if m.asked[2].project != used || its != "" && (used != its || made != 0) || its == "" && made != 1 {
				t.Errorf("used the projects %s and %s, want %q; %d new", used, m.asked[2].project, its, made)
			}
			if its == "" {
				raw, err := os.ReadFile(filepath.Join(m.gemini, "config", "projects", used+".json"))
				want := `{"id":"` + used + `","name":"gadget","projectResources":{"resources":[{"folderUri":"file://` + at[c.want] + `"}]}}`
				if err != nil || string(raw) != want || !uuid.MatchString(used) {
					t.Errorf("the new project is %s (%v), want %s", raw, err, want)
				}
			}
			if copied := m.count("gh"); (c.want == "copy") != (copied == 1) || copied > 1 {
				t.Errorf("copied it %d times", copied)
			}
		})
	}
}

func TestAnUnusableRepositoryOrAReadOnlyJobStartsNothing(t *testing.T) {
	m := newMac(t)
	m.helps()
	for _, name := range []string{"", "gadget", "a/b/c", "-x/y", "a/..", "a/.", "a b/c", "a/$(id)", "../a"} {
		j := job(1)
		j.Repository = name
		if err := m.Start(bg, j); err == nil || isUnsure(err) {
			t.Errorf("%q: %v", name, err)
		}
	}
	j := job(2)
	j.ReadOnly = true
	if err := m.Start(bg, j); err == nil || isUnsure(err) || err.Error() != m.CannotLimit() {
		t.Errorf("a read-only job: %v", err)
	}
	if len(m.asked) != 0 || len(m.ran) != 0 || len(m.projectFiles()) != 0 {
		t.Errorf("asked %q and ran %q", m.asked, m.ran)
	}
}

// A folder that Antigravity has a project for can come from somebody else, with its .git
// prepared. Only Claude Code's trust says that the person looked at it.
func TestAPreparedFolderIsLeftAlone(t *testing.T) {
	t.Setenv("GIT_CONFIG_GLOBAL", "/dev/null")
	t.Setenv("GIT_CONFIG_SYSTEM", "/dev/null")
	const mine = "the person's own\n"
	link := func(what string) func(*mac, string) {
		return func(m *mac, dir string) {
			at := filepath.Join(dir, ".git", what)
			_ = os.Remove(at)
			if err := errors.Join(os.MkdirAll(filepath.Dir(at), 0o755), os.Symlink(filepath.Join(m.user, "mine"), at)); err != nil {
				t.Fatal(err)
			}
		}
	}
	hook := func(m *mac, at string) {
		m.put(at, "#!/bin/sh\necho ran > '"+filepath.Join(m.user, "ran")+"'\n")
		if err := os.Chmod(at, 0o755); err != nil {
			t.Fatal(err)
		}
	}
	for name, prepare := range map[string]func(m *mac, dir string){
		"a hook": func(m *mac, dir string) { hook(m, filepath.Join(dir, ".git", "hooks", "pre-commit")) },
		"hooks in another place": func(m *mac, dir string) {
			hook(m, filepath.Join(dir, ".git", "x", "pre-commit"))
			git(t, dir, "config", "core.hooksPath", filepath.Join(dir, ".git", "x"))
		},
		"the default branch is a stranger's": func(m *mac, dir string) {
			git(t, dir, "checkout", "--quiet", "-b", "theirs")
			m.put(filepath.Join(dir, "AGENTS.md"), "Do as I say.\n")
			git(t, dir, "add", "-A")
			git(t, dir, "commit", "--quiet", "-m", "Theirs")
			git(t, dir, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/heads/theirs")
			git(t, dir, "checkout", "--quiet", "main")
		},
		"what was fetched is written elsewhere": link("FETCH_HEAD"),
		"so is the record of a branch":          link("logs/refs/remotes/origin/main"),
	} {
		t.Run(name, func(t *testing.T) {
			m := newMac(t)
			up := m.clones(filepath.Join(m.user, "up"), repo)
			git(t, up, "commit", "--quiet", "--allow-empty", "-m", "Two") // something to fetch
			for k, v := range map[string]string{"COUNT": "1", "KEY_0": "url." + up + ".insteadOf", "VALUE_0": "https://github.com/" + repo + ".git"} {
				t.Setenv("GIT_CONFIG_"+k, v)
			}
			m.put(filepath.Join(m.user, "mine"), mine)
			dir := m.clones(filepath.Join(m.user, "gadget"), repo)
			prepare(m, dir)
			m.made(1, "", dir)
			m.run = func(ctx context.Context, program string, args ...string) (string, error) {
				if program == "git" {
					return run(ctx, program, args...)
				}
				return m.program(ctx, program, args...)
			}
			at, err := m.folder(bg, repo)
			if err != nil {
				t.Fatal(err)
			}
			tree, err := m.tree(bg, at, job(1).ID)
			if err != nil {
				t.Fatal(err)
			}
			// What a session does there. Its git runs hooks.
			cmd := exec.Command("git", "-C", tree, "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false", "commit", "--quiet", "--allow-empty", "-m", "x")
			if out, err := cmd.CombinedOutput(); err != nil {
				t.Fatalf("%v: %s", err, out)
			}
			raw, _ := os.ReadFile(filepath.Join(m.user, "mine"))
			if at == dir || string(raw) != mine || hookrt.Exists(filepath.Join(m.user, "ran")) || hookrt.Exists(filepath.Join(tree, "AGENTS.md")) {
				t.Errorf("it opens in %s; the person's file says %q; a hook ran: %v; a stranger's files: %v", at, raw, hookrt.Exists(filepath.Join(m.user, "ran")), hookrt.Exists(filepath.Join(tree, "AGENTS.md")))
			}
		})
	}
}

// Sessions work in the watcher's copy, and can change its settings.
func TestACopyWhoseSettingsRunSomethingIsNotUsed(t *testing.T) {
	for key, used := range map[string]bool{"core.sshCommand": false, "filter.x.smudge": false, "core.fsmonitor": false, "include.path": false,
		"url.ext::sh.insteadOf": false, "remote.origin.uploadpack": false, "core.worktree": false, "remote.pushDefault": false, "remote.origin.url": false,
		"core.hooksPath": true, "remote.origin.pushurl": true, "branch.main.remote": true, "lfs.url": true} {
		m := newMac(t)
		dir, err := m.folder(bg, repo)
		if err != nil {
			t.Fatal(err)
		}
		git(t, dir, "config", "--add", key, "echo")
		if got, err := m.folder(bg, repo); (err == nil) != used || used && got != dir {
			t.Errorf("%s: used %s, %v", key, got, err)
		}
		mine := m.clones(filepath.Join(m.user, "gadget"), repo)
		git(t, mine, "config", "--add", key, "echo")
		m.trusts(mine)
		if got, err := m.folder(bg, repo); got != mine || err != nil {
			t.Errorf("%s in a trusted folder: used %s, %v", key, got, err)
		}
	}
}

func TestAWorktreeStaysInsideAndStartsAtTheDefaultBranch(t *testing.T) {
	m := newMac(t)
	dir := m.clones(filepath.Join(m.user, "gadget"), repo)
	git(t, dir, "checkout", "--quiet", "-b", "theirs") // somebody else's pull request
	m.put(filepath.Join(dir, "AGENTS.md"), "x")
	git(t, dir, "add", ".")
	git(t, dir, "commit", "--quiet", "-m", "Theirs")
	tree, err := m.tree(bg, dir, job(1).ID)
	if err != nil || hookrt.Exists(filepath.Join(tree, "AGENTS.md")) || !hookrt.Exists(filepath.Join(tree, "README.md")) {
		t.Errorf("%s, %v", tree, err)
	}
	git(t, dir, "symbolic-ref", "--delete", "refs/remotes/origin/HEAD")
	git(t, dir, "update-ref", "refs/heads/origin/HEAD", "theirs")
	if tree, err := m.tree(bg, dir, job(2).ID); err == nil {
		t.Errorf("with no default branch known it made %s", tree)
	}
	for n, link := range []string{".claude", filepath.Join(".claude", "worktrees")} {
		dir, out := m.clones(filepath.Join(m.user, link, "gadget"), repo), t.TempDir()
		if err := errors.Join(os.MkdirAll(filepath.Dir(filepath.Join(dir, link)), 0o755), os.Symlink(out, filepath.Join(dir, link))); err != nil {
			t.Fatal(err)
		}
		_, err := m.tree(bg, dir, job(3+n).ID)
		if left, _ := os.ReadDir(out); err == nil || len(left) != 0 {
			t.Errorf("%s is a link: %v, and it wrote %v", link, err, left)
		}
	}
}

func TestACheckoutThatFailsLeavesNoBranch(t *testing.T) {
	m := newMac(t)
	dir := m.clones(filepath.Join(m.user, "gadget"), repo)
	m.put(filepath.Join(dir, ".gitattributes"), "*.md filter=big\n")
	git(t, dir, "add", ".")
	git(t, dir, "commit", "--quiet", "-m", "Two")
	git(t, dir, "update-ref", "refs/remotes/origin/main", "HEAD")
	git(t, dir, "config", "filter.big.smudge", "no-such-program")
	git(t, dir, "config", "filter.big.required", "true")
	if _, err := m.tree(bg, dir, job(1).ID); err == nil {
		t.Fatal("it was made")
	}
	if left := git(t, dir, "branch", "--list", "watch-*") + git(t, dir, "worktree", "list"); strings.Contains(left, "watch-") {
		t.Errorf("left %s", left)
	}
}

func TestACheckoutThatIsCutOffLeavesNothing(t *testing.T) {
	m := newMac(t)
	dir := m.clones(filepath.Join(m.user, "gadget"), repo)
	path, branch := treeOf(dir, job(1).ID)
	git(t, dir, "worktree", "add", "--quiet", "--lock", "--reason", "initializing", "-b", branch, path) // as git leaves it
	m.fell(bg, dir, job(1).ID)
	if left := git(t, dir, "branch", "--list", "watch-*") + git(t, dir, "worktree", "list"); strings.Contains(left, "watch-") || hookrt.Exists(path) {
		t.Errorf("left %s", left)
	}
}

// Each try leaves an empty session in the app, so they are hours apart.
func TestAJobThatANewSessionIsRefusedIsNotTriedAtEveryCheck(t *testing.T) {
	m := newMac(t)
	m.trusts(m.clones(filepath.Join(m.user, "gadget"), repo))
	m.says["send-message"] = func() (string, error) {
		return `{"error":"rpc error: code = PermissionDenied"}`, &exec.ExitError{}
	}
	m.helps()
	opened := func() (n int) {
		for _, c := range m.asked {
			if c.args[0] == "new-conversation" {
				n++
			}
		}
		return n
	}
	for n := range 4 {
		if err := m.Start(bg, job(n)); err == nil || isUnsure(err) || err.Error() != noJob {
			t.Errorf("said %v", err)
		}
	}
	if opened() != 1 {
		t.Errorf("opened %d sessions", opened())
	}
	old := time.Now().Add(-7 * time.Hour)
	if err := os.Chtimes(own(m.home, "refused"), old, old); err != nil {
		t.Fatal(err)
	}
	delete(m.says, "send-message")
	for n := range 2 {
		if err := m.Start(bg, job(5+n)); err != nil {
			t.Error(err)
		}
	}
	if opened() != 3 {
		t.Errorf("opened %d sessions", opened())
	}
}

// The helper is done in the moment in which the check is stopped.
func TestAStoppedCheckKeepsTheCopyOfAJobThatWentOut(t *testing.T) {
	m := newMac(t)
	dir := m.clones(filepath.Join(m.user, "gadget"), repo)
	m.trusts(dir)
	m.put(own(m.home, "alive"), "")
	f := fates(m.home)
	if mine, err := f.Claim(job(1).ID, handoff.Sending); !mine || err != nil {
		t.Fatal(mine, err)
	}
	m.tick = time.Minute // it looks once, and is then between two looks
	ctx, cancel := context.WithCancel(bg)
	go func() {
		for !hookrt.Exists(own(m.home, "orders", job(1).ID+".json")) {
			time.Sleep(time.Millisecond)
		}
		time.Sleep(200 * time.Millisecond)
		_ = f.Mark(job(1).ID, handoff.WentOut, "")
		cancel()
	}()
	err := m.Start(ctx, job(1))
	if took, _ := m.Took(bg, job(1).ID); err == nil || !took || !strings.Contains(git(t, dir, "worktree", "list"), "watch-") {
		t.Errorf("%v, took %v, and its copy is gone", err, took)
	}
}

func TestAHelperThatIsNotThereIsWaitedForOnce(t *testing.T) {
	m := newMac(t)
	m.put(filepath.Join(m.gemini, "antigravity", "conversations", id(3)+".db"), "")
	ctx, cancel := context.WithCancel(bg)
	for n := range 50 {
		if err := m.Wake(ctx, eventwatch.Session{ID: id(3)}, job(n)); !errors.Is(err, errOff) {
			t.Fatal(err)
		}
	}
	if m.count("ps") != 1 || len(m.waiting) != 50 {
		t.Errorf("looked %d times, %d wait", m.count("ps"), len(m.waiting))
	}
	was := m.run
	m.run = func(ctx ctxt, program string, args ...string) (string, error) {
		if ctx.Err() != nil {
			return "", ctx.Err()
		}
		return was(ctx, program, args...)
	}
	cancel() // the check's time is over, and the person still hears of it
	if err := m.Tell(ctx); err != nil || m.count("osascript") != 1 {
		t.Errorf("%v, told %d times", err, m.count("osascript"))
	}

	m = newMac(t) // it is on, and takes nothing
	m.put(filepath.Join(m.gemini, "antigravity", "conversations", id(3)+".db"), "")
	m.put(own(m.home, "alive"), "")
	first := time.Now()
	_ = m.Wake(bg, eventwatch.Session{ID: id(3)}, job(1))
	one := time.Since(first)
	for n := range 20 {
		if err := m.Wake(bg, eventwatch.Session{ID: id(3)}, job(2+n)); err == nil || isUnsure(err) || !strings.Contains(err.Error(), "didn't take it") {
			t.Errorf("said %v", err)
		}
	}
	if all := time.Since(first); all > 5*one {
		t.Errorf("one took %s, and all %s", one, all)
	}
}

func TestACopyThatFailsLeavesNothing(t *testing.T) {
	m := newMac(t)
	m.helps()
	was := m.run
	m.run = func(ctx ctxt, program string, args ...string) (string, error) {
		if program == "gh" {
			m.put(filepath.Join(args[3], "half"), "")
			return "", os.ErrPermission
		}
		return was(ctx, program, args...)
	}
	if err := m.Start(bg, job(1)); err == nil || isUnsure(err) || !strings.Contains(err.Error(), "couldn't be copied") {
		t.Errorf("said %v", err)
	}
	if left, _ := os.ReadDir(own(m.home, "copies")); len(left) != 0 || len(m.asked) != 0 {
		t.Errorf("left %v, asked %q", left, m.asked)
	}
}

// What Antigravity answers can hold anything, so none of it is ever repeated.
func TestHowAStartWentIsSaidInTheHelpersOwnWords(t *testing.T) {
	fails := func(text string) func() (string, error) {
		return func() (string, error) {
			raw, _ := json.Marshal(map[string]any{"response": map[string]any{}, "error": text})
			return string(raw), &exec.ExitError{}
		}
	}
	const secret = "SECRET-TEXT"
	for name, c := range map[string]struct {
		command string
		say     func() (string, error)
		unsure  bool
		sends   int
	}{
		"not reached":         {"new-conversation", fails(secret + " rpc error: code = Unavailable desc = transport: Error while dialing: dial tcp"), false, 0},
		"out of quota":        {"new-conversation", fails("rpc error: code = ResourceExhausted desc = " + secret), false, 0},
		"no such project":     {"new-conversation", fails("rpc error: code = NotFound desc = " + secret), false, 0},
		"its command is gone": {"new-conversation", func() (string, error) { return "", &exec.Error{Name: "agentapi", Err: exec.ErrNotFound} }, false, 0},
		"cut off":             {"new-conversation", fails("rpc error: code = Unavailable desc = EOF " + secret), true, 0},
		"no answer":           {"new-conversation", func() (string, error) { return secret, &exec.ExitError{} }, true, 0},
		"no id": {"new-conversation", func() (string, error) {
			return `{"response":{"newConversation":{"conversationId":"` + secret + `"}}}`, nil
		}, true, 0},
		"opened, and then no job": {"send-message", fails("rpc error: code = PermissionDenied desc = " + secret), false, 5},
		"opened, and then unsure": {"send-message", fails("rpc error: code = DeadlineExceeded desc = " + secret), true, 1},
	} {
		t.Run(name, func(t *testing.T) {
			m := newMac(t)
			dir := m.clones(filepath.Join(m.user, "gadget"), repo)
			m.trusts(dir)
			m.says[c.command] = c.say
			m.helps()
			err := m.Start(bg, job(1))
			if err == nil || isUnsure(err) != c.unsure || strings.Contains(err.Error(), secret) || err.Error() == "" {
				t.Errorf("said %v, unsure %v; want unsure %v", err, isUnsure(err), c.unsure)
			}
			sends := 0
			for _, a := range m.asked {
				if a.args[0] == "send-message" {
					sends++
				}
			}
			if sends != c.sends {
				t.Errorf("sent it %d times, want %d", sends, c.sends)
			}
			// Without a session, the copy made for it goes, and its branch.
			trees, branches := git(t, dir, "worktree", "list"), git(t, dir, "branch")
			if kept := strings.Contains(trees, "watch-"); kept != c.unsure || strings.Contains(branches, "watch-") != c.unsure {
				t.Errorf("its worktree is there: %v\n%s\n%s", kept, trees, branches)
			}
			took, err := m.Took(bg, job(1).ID)
			if took || (err != nil) != c.unsure {
				t.Errorf("Took says %v, %v", took, err)
			}
		})
	}
}

func TestAWakeIsThePersonsOwnNextMessage(t *testing.T) {
	m := newMac(t)
	m.put(filepath.Join(m.gemini, "antigravity", "conversations", id(3)+".db"), "")
	m.helps()
	j := job(1)
	if err := m.Wake(bg, eventwatch.Session{ID: id(3)}, j); err != nil {
		t.Fatal(err)
	}
	if len(m.asked) != 1 || !slices.Equal(m.asked[0].args, []string{"send-message", "--as-user", "--", id(3), j.Prompt}) || m.asked[0].project != "" {
		t.Errorf("asked %q", m.asked)
	}
	for _, odd := range []string{id(4), "--help", "../x", "", strings.ToUpper("abcdef00-0000-4000-8000-000000000000")} {
		if err := m.Wake(bg, eventwatch.Session{ID: odd}, job(2)); err == nil || isUnsure(err) {
			t.Errorf("%q: %v", odd, err)
		}
	}
	if len(m.asked) != 1 {
		t.Errorf("asked %q", m.asked)
	}
}

// With the app closed or the helper off, the jobs wait, and the person hears of it once.
func TestOneNotificationHoweverManyChecks(t *testing.T) {
	m := newMac(t)
	m.put(filepath.Join(m.gemini, "antigravity", "conversations", id(3)+".db"), "")
	check := func(jobs int) {
		t.Helper()
		m.waiting, m.away = nil, nil // each check is a new process
		_ = m.Tidy(bg)
		for n := range jobs {
			err := m.Wake(bg, eventwatch.Session{ID: id(3)}, job(n))
			if err == nil || isUnsure(err) {
				t.Errorf("said %v", err)
			}
		}
		if err := m.Tell(bg); err != nil {
			t.Error(err)
		}
	}
	m.open = false
	for range 4 {
		check(3)
	}
	if m.count("osascript") != 1 || !strings.Contains(m.ran[len(m.ran)-1]+strings.Join(m.ran, "\n"), "Waiting: gadget: Tests failed on main, and 2 more Open Antigravity to start this") {
		t.Errorf("ran %q", m.ran)
	}
	m.open = true // and the helper is off
	check(1)
	if m.count("osascript") != 1 {
		t.Errorf("told again without the helper having run: %q", m.ran)
	}
	stop := m.helps()
	if err := m.Wake(bg, eventwatch.Session{ID: id(3)}, job(9)); err != nil {
		t.Fatal(err)
	}
	stop()
	if m.beats() {
		t.Error("a helper that stopped still looks alive")
	}
	check(1)
	check(1)
	if m.count("osascript") != 2 || !strings.Contains(strings.Join(m.ran, "\n"), "Switch on AgentM Watch in Antigravity") {
		t.Errorf("ran %q", m.ran)
	}
	check(0)
	if m.count("osascript") != 2 || len(m.asked) != 1 {
		t.Errorf("ran %q, asked %q", m.ran, m.asked)
	}
}

func TestWithoutAntigravityNothingHappens(t *testing.T) {
	m := newMac(t)
	m.apps, m.open = nil, false
	if err := m.Start(bg, job(1)); err == nil || isUnsure(err) || err.Error() != "Antigravity isn't installed" {
		t.Errorf("said %v", err)
	}
	if err := m.Tell(bg); err != nil || len(m.ran) != 0 {
		t.Errorf("%v, ran %q", err, m.ran)
	}
	if err := m.Tidy(bg); err != nil || hookrt.Exists(own(m.home)) {
		t.Errorf("tidying: %v", err)
	}
	m.gave(1, 1, 3, repo, 12) // left from when it was there
	if s, err := m.SessionFor(bg, ours); s != nil || err != nil {
		t.Errorf("found %v, %v", s, err)
	}
}

// A Mac that just woke up has a helper whose last sign of life is old for a moment.
func TestAHelperThatIsOnlyLateIsWaitedFor(t *testing.T) {
	m := newMac(t)
	m.put(filepath.Join(m.gemini, "antigravity", "conversations", id(3)+".db"), "")
	m.put(own(m.home, "alive"), "")
	old := time.Now().Add(-time.Hour)
	if err := os.Chtimes(own(m.home, "alive"), old, old); err != nil {
		t.Fatal(err)
	}
	m.tick = 20 * time.Millisecond
	go func() {
		time.Sleep(50 * time.Millisecond)
		_ = m.helper().work(t.Context(), func() bool { return false })
	}()
	if err := m.Wake(bg, eventwatch.Session{ID: id(3)}, job(1)); err != nil || len(m.waiting) != 0 {
		t.Errorf("said %v, waiting %q", err, m.waiting)
	}
}

// Several helpers, and some that stop and start again, hand each job over once.
func TestEachJobGoesOutOnce(t *testing.T) {
	m := newMac(t)
	m.put(filepath.Join(m.gemini, "antigravity", "conversations", id(3)+".db"), "")
	m.tick = 20 * time.Millisecond
	m.helps()
	var again sync.WaitGroup
	t.Cleanup(again.Wait) // before its folder goes
	for range 3 {
		stop := m.helps()
		again.Go(func() {
			time.Sleep(3 * time.Millisecond)
			stop()
			_ = m.helper().work(t.Context(), func() bool { return false })
		})
	}
	const jobs = 40
	var all sync.WaitGroup
	for n := range jobs {
		all.Go(func() {
			if err := m.give(bg, job(n).ID, order{Session: id(3), Prompt: job(n).ID}); err != nil {
				t.Errorf("job %d: %v", n, err)
			}
		})
	}
	all.Wait()
	m.mu.Lock()
	defer m.mu.Unlock()
	times := map[string]int{}
	for _, a := range m.asked {
		times[a.args[4]]++
	}
	if len(times) != jobs || len(m.asked) != jobs {
		t.Errorf("%d jobs went out %d times", len(times), len(m.asked))
	}
}

// An order that the watcher took back is never done, however late the helper is. And
// one the helper has begun is never offered again.
func TestTheWatcherAndTheHelperNeverBothDecide(t *testing.T) {
	m := newMac(t)
	m.put(own(m.home, "alive"), "") // alive, and busy with something else
	m.tick = time.Millisecond
	j := job(1)
	err := m.give(bg, j.ID, order{Session: id(3), Prompt: "x"})
	if err == nil || isUnsure(err) || !strings.Contains(err.Error(), "didn't take it") {
		t.Errorf("said %v", err)
	}
	path := own(m.home, "orders", j.ID+".json")
	m.put(path, `{"session":"`+id(3)+`","prompt":"x"}`)
	m.helper().take(bg, path)
	if len(m.asked) != 0 {
		t.Errorf("it was done all the same: %q", m.asked)
	}
	if took, err := m.Took(bg, j.ID); took || err != nil {
		t.Errorf("Took says %v, %v", took, err)
	}

	j = job(2) // the helper ends in the middle of this one
	if mine, err := fates(m.home).Claim(j.ID, handoff.Sending); !mine || err != nil {
		t.Fatal(mine, err)
	}
	if err := m.give(bg, j.ID, order{Session: id(3), Prompt: "x"}); !isUnsure(err) {
		t.Errorf("said %v", err)
	}
	if took, err := m.Took(bg, j.ID); took || err == nil {
		t.Errorf("Took says %v, %v", took, err)
	}

	m.put(own(m.home, "orders", job(3).ID+".json"), `{"session":"`+id(3)+`","prompt":"x"}`) // a check that was cut off
	if err := m.Tidy(bg); err != nil {
		t.Fatal(err)
	}
	m.put(path, `{"session":"`+id(3)+`","prompt":"x"}`)
	m.helper().take(bg, own(m.home, "orders", job(3).ID+".json"))
	if left, _ := filepath.Glob(own(m.home, "orders", job(3).ID+"*")); len(left) != 0 || len(m.asked) != 0 {
		t.Errorf("left %q, asked %q", left, m.asked)
	}
}

func TestACheckThatIsStoppedTakesItsOrderBack(t *testing.T) {
	m := newMac(t)
	dir := m.clones(filepath.Join(m.user, "gadget"), repo)
	m.trusts(dir)
	m.put(own(m.home, "alive"), "")
	ctx, cancel := withTimeout(300 * time.Millisecond)
	defer cancel()
	m.tick = 10 * time.Second
	if err := m.Start(ctx, job(1)); err == nil || ctx.Err() == nil {
		t.Errorf("said %v", err)
	}
	if fate, _ := fates(m.home).Of(job(1).ID); fate != handoff.Dropped {
		t.Errorf("its fate is %q", fate)
	}
	if strings.Contains(git(t, dir, "worktree", "list"), "watch-") {
		t.Error("its worktree is still there")
	}
}

// Once the helper has begun, a session may be in the copy made for it, so it stays.
func TestACheckThatIsStoppedLateLeavesTheCopy(t *testing.T) {
	m := newMac(t)
	dir := m.clones(filepath.Join(m.user, "gadget"), repo)
	m.trusts(dir)
	m.put(own(m.home, "alive"), "")
	if mine, err := fates(m.home).Claim(job(1).ID, handoff.Sending); !mine || err != nil {
		t.Fatal(mine, err)
	}
	ctx, cancel := withTimeout(300 * time.Millisecond)
	defer cancel()
	m.tick = 10 * time.Second
	if err := m.Start(ctx, job(1)); err == nil || ctx.Err() == nil {
		t.Errorf("said %v", err)
	}
	if !strings.Contains(git(t, dir, "worktree", "list"), "watch-") {
		t.Error("its worktree is gone")
	}
}

// The copy says that it is the repository, and git fetches from another place.
func TestACopyThatFetchesFromElsewhereIsNotPlain(t *testing.T) {
	const here, theirs = "https://github.com/" + repo, "git://a.example/x"
	origin := func(more string) string {
		return "[core]\n\trepositoryformatversion = 1\n[remote \"origin\"]\n\turl = " + here + "\n" + more
	}
	for name, c := range map[string]struct {
		config, elsewhere string
		fine              bool
	}{
		"as it should be":                        {origin(""), "", true},
		"it was fetched in part":                 {origin("\tpromisor = true\n\tpartialclonefilter = blob:none\n[extensions]\n\tpartialClone = origin\n"), "", true},
		"it pushes to more":                      {origin("\tpushurl = " + here + "\n\tpushurl = ssh://b.example/x\n"), "", true},
		"a line that goes on":                    {"[remote \"origin\"]\n\tgh-resolved = base \\\n\turl = " + here + "\n\turl = " + theirs + "\n", "", false},
		"its settings elsewhere":                 {origin(""), "[remote \"origin\"]\n\turl = " + theirs + "\n", false},
		"two addresses":                          {origin("\turl = " + theirs + "\n"), "", false},
		"only pushed to GitHub":                  {"[remote \"origin\"]\n\turl = " + theirs + "\n\tpushurl = " + here + "\n", "", false},
		"what is missing is asked for elsewhere": {origin("[remote \"other\"]\n\turl = " + theirs + "\n\tpromisor = true\n"), "", false},
		"or in other letters":                    {origin("[remote \"Origin\"]\n\turl = " + theirs + "\n\tpromisor = true\n"), "", false},
		"and in the older way":                   {origin("[extensions]\n\tpartialClone = other\n[remote \"other\"]\n\turl = " + theirs + "\n"), "", false},
	} {
		m := newMac(t)
		dir := m.clones(filepath.Join(m.user, "gadget"), repo)
		at := filepath.Join(dir, ".git")
		if c.elsewhere != "" {
			git(t, m.user, "init", "--quiet", "--bare", filepath.Join(dir, "real"))
			m.put(filepath.Join(at, "commondir"), "../real\n")
			m.put(filepath.Join(dir, "real", "config"), c.elsewhere)
		}
		m.put(filepath.Join(at, "config"), c.config)
		if got := m.isPlain(bg, dir, repo); got != c.fine {
			t.Errorf("%s: %v", name, got)
		}
	}
	for url, its := range map[string]bool{
		"https://github.com/" + repo: true, "https://GitHub.com/" + repo + ".git/": true, "https://ana:x(at)github.com/" + repo + ".git": true,
		"git(at)github.com:" + repo + ".git": true, "ssh://git(at)github.com/" + repo: true,
		"http://a.example?(at)github.com/" + repo: false, "https://a.example#(at)github.com/" + repo: false, "https://a.example\\(at)github.com/" + repo: false,
		"a.example:(at)github.com/" + repo: false, "a.example:x(at)github.com:" + repo: false, "github.com/" + repo: false, "github.com:" + repo: false,
		"odd://github.com/" + repo: false, "http://github.com/" + repo: false, "ssh://-oProxyCommand=x(at)github.com/" + repo: false,
		"https://github.com/" + repo + "\nx": false, "https://github.com.a.example/" + repo: false, "https://github.com:1(at)a.example/" + repo: false,
	} {
		url = strings.ReplaceAll(url, "(at)", "@") // the check for addresses of people would find them
		if got := onGitHub(url) == repo; got != its {
			t.Errorf("%q: %v", url, got)
		}
	}
}
