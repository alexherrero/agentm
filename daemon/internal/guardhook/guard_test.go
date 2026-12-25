package guardhook

import (
	"bytes"
	"encoding/json"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"runtime"
	"strings"
	"testing"
	"time"

	"github.com/alexherrero/agentm/daemon/internal/hookrt"
)

// The cases of scripts/test_vault_worktree_guard.py, held against the Go guard,
// under the names they had there. The hook judges a command and never runs it,
// so no case here makes a worktree.

type world struct {
	t                                        *testing.T
	root, home, vault, vaultGit, code, alike string
	env                                      map[string]string
}

func newWorld(t *testing.T) *world {
	t.Helper()
	root := realPath(t.TempDir())
	w := &world{t: t, root: root, home: filepath.Join(root, "home"), vault: filepath.Join(root, "vault"),
		vaultGit: filepath.Join(root, "vault-git", "vault.git"), code: filepath.Join(root, "code"),
		alike: filepath.Join(root, "vault-copy")} // a name that starts with the vault's
	config := w.write("gitconfig", "[maintenance]\n\tauto = false\n") // or its lock file is there when the folder goes
	for k, v := range map[string]string{"GIT_CONFIG_GLOBAL": config, "GIT_CONFIG_NOSYSTEM": "1",
		"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com",
		"AGENTM_HOME": "", "HOME": w.home, "USERPROFILE": w.home} {
		t.Setenv(k, v)
	}
	w.write("home/.local/share/agentm/current/scripts/harness_memory.py", "")
	w.write("vault/projects/pixelton/note.md", "# note\n")
	w.write("vault-git/keep", "")
	// The live vault's git folder sits outside it, behind a pointer file.
	w.git(w.root, "init", "-q", "--separate-git-dir="+w.vaultGit, w.vault)
	w.git(w.vault, "commit", "-qm", "seed", "--allow-empty")
	for _, repo := range []string{w.code, w.alike} {
		w.git(w.root, "init", "-q", repo)
		w.git(repo, "commit", "-qm", "seed", "--allow-empty")
	}
	w.env = map[string]string{"HOME": w.home, "USERPROFILE": w.home, "MEMORY_ROOT": w.vault}
	return w
}

func (w *world) write(rel, text string) string {
	w.t.Helper()
	p := filepath.Join(w.root, filepath.FromSlash(rel))
	if err := os.MkdirAll(filepath.Dir(p), 0o755); err != nil {
		w.t.Fatal(err)
	}
	if err := os.WriteFile(p, []byte(text), 0o644); err != nil {
		w.t.Fatal(err)
	}
	return p
}

func (w *world) git(dir string, args ...string) {
	w.t.Helper()
	cmd := exec.Command("git", args...)
	cmd.Dir = dir
	if out, err := cmd.CombinedOutput(); err != nil {
		w.t.Fatalf("git %v: %v\n%s", args, err, out)
	}
}

func (w *world) fire(payload string) (string, string, int) {
	var out, errs bytes.Buffer
	code := hookrt.Main(GuardHook, nil, strings.NewReader(payload), &out, &errs,
		hookrt.Env{Getenv: func(k string) string { return w.env[k] }})
	return out.String(), errs.String(), code
}

func (w *world) call(tool string, input map[string]any, cwd string) (string, int) {
	w.t.Helper()
	b, _ := json.Marshal(map[string]any{"session_id": "s", "hook_event_name": "PreToolUse", "cwd": cwd,
		"tool_name": tool, "tool_input": input})
	out, errs, code := w.fire(string(b))
	if out != "" {
		w.t.Fatalf("stdout %q", out)
	}
	return errs, code
}

func (w *world) refused(tool string, input map[string]any, cwd string, says ...string) {
	w.t.Helper()
	errs, code := w.call(tool, input, cwd)
	if code != 2 {
		w.t.Fatalf("%s %v from %s: exit %d, want a refusal; stderr %q", tool, input, cwd, code, errs)
	}
	for _, s := range append(says, "Refused by vault-worktree-guard", "#859") {
		if !strings.Contains(errs, s) {
			w.t.Errorf("%s %v: the refusal does not say %q:\n%s", tool, input, s, errs)
		}
	}
}

func (w *world) allowed(tool string, input map[string]any, cwd string) {
	w.t.Helper()
	if errs, code := w.call(tool, input, cwd); code != 0 || errs != "" {
		w.t.Fatalf("%s %v from %s: exit %d, stderr %q; want it to pass", tool, input, cwd, code, errs)
	}
}

type in = map[string]any

const (
	chip  = "mcp__ccd_session__spawn_task"
	enter = "EnterWorktree"
	agent = "Agent" // root-casing: Claude Code's subagent tool, not a vault path
)

// sh is a path as a command line holds it: a backslash is an escape there.
func sh(p string) string { return filepath.ToSlash(p) }

func bash(command string) in { return in{"command": command} }

func TestTheVaultRefuses(t *testing.T) {
	w := newWorld(t)
	inside := filepath.Join(w.vault, "projects", "pixelton")
	v, vg, root, code := sh(w.vault), sh(w.vaultGit), sh(w.root), sh(w.code)

	t.Run("enter_worktree_from_inside_the_vault_with_the_reason", func(t *testing.T) {
		w.t = t
		w.refused(enter, in{"name": "x"}, inside, "EnterWorktree", w.vault, "Google Drive", "extensions.worktreeConfig")
		w.refused(enter, in{"path": inside}, w.code)
	})
	// The 2026-10-02 route: the chip's session starts in a worktree under its cwd.
	t.Run("a_chip_spawned_from_a_vault_session", func(t *testing.T) {
		w.t = t
		w.refused(chip, in{"title": "t", "prompt": "p", "tldr": "t"}, inside, "chip", "Pass `cwd`")
	})
	t.Run("a_chip_pointed_at_the_vault_from_elsewhere", func(t *testing.T) {
		w.t = t
		w.refused(chip, in{"title": "t", "prompt": "p", "tldr": "t", "cwd": w.vault}, w.code, "chip")
	})
	t.Run("a_worktree_isolated_subagent_in_the_vault", func(t *testing.T) {
		w.t = t
		w.refused(agent, in{"prompt": "p", "isolation": "worktree"}, w.vault, `isolation "worktree"`)
		w.refused("Task", in{"prompt": "p", "isolation": "worktree"}, w.vault, `isolation "worktree"`)
	})
	for name, command := range map[string]string{
		"git_dash_c_vault_worktree_add": "git -C " + v + " worktree add ../wt",
		// A worktree of the vault repository leaves the config key wherever it sits.
		"cd_into_the_vault_with_the_worktree_outside_it":          "cd " + v + " && git worktree add " + root + "/elsewhere",
		"a_worktree_of_another_repository_placed_under_the_vault": "git -C " + code + " worktree add " + v + "/scratch",
		"git_dir_with_an_equals_sign":                             "git --git-dir=" + vg + " worktree add " + root + "/w1",
		"git_dir_as_two_words":                                    "git --git-dir " + vg + " worktree add " + root + "/w2",
		"the_GIT_DIR_assignment":                                  "GIT_DIR=" + vg + " git worktree add " + root + "/w3",
		"bash_dash_c_is_read_through":                             `bash -c "cd ` + v + ` && git worktree add -b x ../y"`,
		"a_hash_inside_a_word_does_not_hide_the_command":          "echo a#b; git -C " + v + " worktree add ../z",
		"a_comment_line_does_not_join_the_next_line":              "cd " + v + " # it's the vault\ngit worktree add ../z",
		"a_multi_line_command_across_its_continuations":           "git -C " + v + " \\\n  worktree add ../w",
		"a_path_across_a_continuation":                            "git worktree add -b x \\\n  " + v + "/scratch \\\n  main",
		"the_verb_across_a_continuation":                          "git worktree\\\n  add " + v + "/scratch",
		"a_script_handed_to_a_shell":                              `bash -lc "cd ` + v + ` && git worktree add ../w"`,
		"a_here_document_fed_to_a_shell":                          "bash <<'EOF'\ncd " + v + "\ngit worktree add ../w\nEOF",
		"the_second_worktree_of_two":                              "git worktree add ../fine; git worktree add " + v + "/x",
		"bash_dash_c_dash_dash":                                   "bash -c -- 'git worktree add " + v + "/x'",
		"bash_dash_co_errexit":                                    "bash -co errexit 'git worktree add " + v + "/x'",
		"env_dash_S":                                              "env -S 'git worktree add " + v + "/x'",
		"after_an_escaped_blank_and_a_hash":                       `echo foo\ #1 && git worktree add ` + v + "/x",
		"in_a_here_document_with_a_half_quoted_end":               "bash <<E'O'F\ngit worktree add " + v + "/x\nEOF",
		"after_a_here_document_with_a_half_quoted_end":            "cat <<E'O'F\nx\nEOF\ngit worktree add " + v + "/x",
		"in_a_quoted_command_substitution":                        `echo "$(git worktree add ` + v + `/x)"`,
		"in_a_quoted_command_substitution_after_a_cd":             "cd " + v + ` && echo "$(git worktree add ../w)"`,
		"after_a_shift":                                           "echo $((1 << n))\ngit worktree add " + v + "/x",
		"after_a_shift_without_blanks":                            "echo $((1<<2))\ngit worktree add " + v + "/x",
		"after_a_here_string":                                     "cat <<< foo\ngit worktree add " + v + "/x",
		"in_a_here_string_fed_to_a_shell":                         "bash <<< 'git worktree add " + v + "/x'",
		"after_a_here_string_and_a_here_document":                 "cat <<< foo - <<EOF\nx\nEOF\ngit worktree add " + v + "/x",
		"env_dash_C_into_the_vault":                               "env -C " + v + " git worktree add ../w",
	} {
		t.Run(name, func(t *testing.T) {
			w.t = t
			w.refused("Bash", bash(command), w.code, "adds a git worktree")
		})
	}
	t.Run("a_symlink_to_the_vault_is_the_vault", func(t *testing.T) {
		w.t = t
		link := filepath.Join(w.root, "link-to-vault")
		if err := os.Symlink(w.vault, link); err != nil {
			t.Skip("no links here")
		}
		w.refused(enter, in{}, filepath.Join(link, "projects"))
		w.refused("Bash", bash("git -C "+sh(link)+" worktree add ../q"), w.code)
		// A link to a folder that is not there yet, inside the vault.
		if err := os.Symlink(filepath.Join(w.vault, "new"), filepath.Join(w.root, "to-new")); err != nil {
			t.Fatal(err)
		}
		w.refused("Bash", bash("git worktree add ../to-new/w"), w.code)
	})
	t.Run("the_vault_spelled_in_another_case_on_a_case_blind_disk", func(t *testing.T) {
		w.t = t
		other := filepath.Join(w.root, "VAULT")
		if !hookrt.Exists(other) {
			t.Skip("this disk tells the two apart")
		}
		w.refused("Bash", bash("git worktree add "+sh(other)+"/scratch"), w.code)
		w.refused("Bash", bash("git worktree add "+sh(other)), w.code)
	})
	t.Run("a_worktree_of_the_vault_kept_elsewhere", func(t *testing.T) {
		w.t = t
		away := filepath.Join(w.root, "away")
		w.git(w.vault, "worktree", "add", "-q", away)
		w.refused(enter, in{}, away)
	})
}

func TestElsewherePasses(t *testing.T) {
	w := newWorld(t)
	v := sh(w.vault)
	for _, dir := range []string{w.code, w.alike} {
		w.allowed(enter, in{"name": "x"}, dir)
		w.allowed("Bash", bash("git worktree add .claude/worktrees/x"), dir)
		w.allowed("Bash", bash("git -C "+sh(dir)+" worktree add ../w"), w.code)
		w.allowed(agent, in{"prompt": "p", "isolation": "worktree"}, dir)
		w.allowed(chip, in{"prompt": "p", "title": "t", "tldr": "t"}, dir)
	}
	// A chip from a vault session, pointed at a code repository.
	w.allowed(chip, in{"title": "t", "prompt": "p", "tldr": "t", "cwd": w.code}, w.vault)
	// Ordinary calls in the vault.
	w.allowed("Bash", bash("git status && ls"), w.vault)
	w.allowed("Bash", bash("git worktree list"), w.vault)
	w.allowed(agent, in{"prompt": "p"}, w.vault)
	w.allowed("Read", in{"file_path": "x"}, w.vault)
	// The command as text: in a here-document, or a commit message.
	for _, command := range []string{
		"cat > notes.md <<'EOF'\ngit worktree add ../x\nEOF\necho done",
		`git commit -m $'don\'t document worktree add'`,
		"git commit -m \"$(cat <<'EOF'\nKeep the worktree add out of the vault\nEOF\n)\"",
	} {
		w.allowed("Bash", bash(command), w.vault)
	}
	// The forms the guard once missed, aimed at another repository.
	for _, command := range []string{
		`echo "$(git worktree add ../w)"`,
		"echo $((1 << n))\ngit worktree add ../w",
		"echo $((1<<2))\ngit worktree add ../w",
		"cat <<< foo\ngit worktree add ../w",
		"bash <<< 'git worktree add ../w'",
	} {
		w.allowed("Bash", bash(command), w.code)
	}
	w.allowed("Bash", bash("env -C "+sh(w.code)+" git worktree add ../w"), w.vault)
	w.allowed("Bash", bash("cat <<< 'git worktree add ../w'"), w.vault)
	// A `cd` into the vault that a subshell undoes does not count.
	for _, command := range []string{
		"(cd " + v + " && ls) && git worktree add ../w",
		"x=$(cd " + v + " && pwd); git worktree add ../w",
		"pushd " + v + "; ls; popd; git worktree add ../w",
		"env -C " + v + " ls; git worktree add ../w",
		`echo "$(cd ` + v + ` && ls)"; git worktree add ../w`,
	} {
		w.allowed("Bash", bash(command), w.code)
	}
}

func TestWhatItCannotReadPasses(t *testing.T) {
	w := newWorld(t)
	for _, raw := range []string{"", "not json", "[]", `{"tool_name": "Bash", "tool_input": "git worktree add x"}`, `{"tool_name": "EnterWorktree`} {
		if out, errs, code := w.fire(raw); out != "" || errs != "" || code != 0 {
			t.Errorf("%q: exit %d, stdout %q, stderr %q", raw, code, out, errs)
		}
	}
	delete(w.env, "MEMORY_ROOT") // no vault configured
	w.allowed(enter, in{"name": "x"}, w.vault)
}

// The guard is asked on every Bash call, so a wrong AGENTM_HOME is said only by
// the ones that make a worktree, and blocks none.
func TestAWrongAgentmHomeIsSaidAndBlocksNothing(t *testing.T) {
	w := newWorld(t)
	w.env["AGENTM_HOME"] = filepath.Join(w.root, "gone")
	w.allowed("Bash", bash("ls"), w.vault)
	errs, code := w.call(enter, in{}, w.vault)
	if code != 0 || !strings.Contains(errs, "AGENTM_HOME") {
		t.Fatalf("exit %d, stderr %q", code, errs)
	}
}

// A dev session has no business with the live vault, not even to ask about it.
func TestADevSessionLeavesTheLiveVaultAlone(t *testing.T) {
	w := newWorld(t)
	w.write("home/.claude/.agentm-config.json", `{"plugins.obsidian-vault.vault_path": "`+sh(w.vault)+`"}`)
	w.refused(enter, in{}, w.vault)
	dev := filepath.Join(w.root, "work")
	w.write("work/scripts/harness_memory.py", "")
	w.write("work/.git", "")
	t.Setenv("AGENTM_HOME", dev)
	w.env["AGENTM_HOME"] = dev
	w.allowed(enter, in{}, w.vault)
}

func TestTheSessionsOwnGitDirIsNotAsked(t *testing.T) {
	w := newWorld(t)
	t.Setenv("GIT_DIR", w.vaultGit)
	w.allowed(enter, in{}, w.code)
	t.Setenv("GIT_DIR", filepath.Join(w.code, ".git"))
	w.refused("Bash", bash("git -C "+sh(w.vault)+" worktree add ../wt"), w.code)
}

// slowGit puts a git on PATH that takes seconds to say whose repository a
// folder is, but for folders matching quick, and is git for everything else.
func (w *world) slowGit(seconds, quick string) {
	w.t.Helper()
	if runtime.GOOS == "windows" {
		w.t.Skip("the stand-in is a shell script")
	}
	real, err := exec.LookPath("git")
	if err != nil {
		w.t.Fatal(err)
	}
	p := w.write("slow/git", fmt.Sprintf("#!/bin/sh\ncase \"$PWD:$*\" in\n%s:*) ;;\n*--git-common-dir*) sleep %s ;;\nesac\nexec '%s' \"$@\"\n", quick, seconds, real))
	if err := os.Chmod(p, 0o755); err != nil {
		w.t.Fatal(err)
	}
	w.t.Setenv("PATH", filepath.Dir(p)+string(os.PathListSeparator)+os.Getenv("PATH"))
}

func judgeWithin(t *testing.T, d time.Duration) {
	was := judgeTime
	judgeTime = d
	t.Cleanup(func() { judgeTime = was })
}

const tooSlow = "the guard could not tell within"

func TestAGitTooSlowToAnswerRefusesTheWorktree(t *testing.T) {
	add := "git worktree add ../w"
	for name, c := range map[string]struct {
		seconds, quick, command string
		within                  time.Duration
	}{
		"about_the_vault": {"20", "none", add, 300 * time.Millisecond},
		// The vault answered, and the other repository did not.
		"about_the_repository": {"20", "*/vault", add, time.Second},
		// No one call is too slow. Together they are.
		"about_several": {"0.3", "none", strings.Repeat(add+"; ", 6), time.Second},
	} {
		t.Run(name, func(t *testing.T) {
			w := newWorld(t)
			w.slowGit(c.seconds, c.quick)
			judgeWithin(t, c.within)
			errs, code := w.call("Bash", bash(c.command), w.code)
			if code != 2 || !strings.Contains(errs, tooSlow) {
				t.Fatalf("exit %d, stderr %q; want a refusal", code, errs)
			}
			// agy blocks on exit 0 with a deny, and on nothing else.
			b, _ := json.Marshal(in{"conversationId": "c", "workspacePaths": []string{w.code},
				"toolCall": in{"name": "run_command", "args": in{"CommandLine": c.command}}})
			out, _, code := w.fire(string(b))
			var answer struct{ Decision, Reason string }
			if err := json.Unmarshal([]byte(out), &answer); err != nil || code != 0 ||
				answer.Decision != "deny" || !strings.Contains(answer.Reason, tooSlow) {
				t.Fatalf("agy is told %q, exit %d", out, code)
			}
		})
	}
	t.Run("for_the_other_tools", func(t *testing.T) {
		w := newWorld(t)
		w.slowGit("20", "*/vault")
		judgeWithin(t, time.Second)
		if errs, code := w.call(enter, in{}, w.code); code != 2 || !strings.Contains(errs, tooSlow) {
			t.Fatalf("exit %d, stderr %q", code, errs)
		}
	})
}

// Reading a long command and resolving its paths counts too: each `cd` to a folder
// that is not there makes the next path longer. bash goes on past them all.
func TestAPaddedCommandIsRefusedWhenTimeRunsOut(t *testing.T) {
	w := newWorld(t)
	judgeWithin(t, 300*time.Millisecond)
	padding := strings.Repeat("cd a;", 3_000)
	began := time.Now()
	errs, code := w.call("Bash", bash(padding+"git worktree add "+sh(w.vault)+"/x"), w.code)
	if code != 2 || !strings.Contains(errs, tooSlow) {
		t.Errorf("exit %d, stderr %q; want a refusal", code, errs)
	}
	w.allowed("Bash", bash(padding+"git worktree list"), w.code)
	if took := time.Since(began); took > 5*time.Second {
		t.Errorf("took %v", took)
	}
}

// nested is a command inside that many shells.
func nested(command string, shells int) string {
	for range shells {
		command = "bash -c '" + strings.ReplaceAll(command, "'", `'\''`) + "'"
	}
	return command
}

const unreadable = "cannot read it to its end"

// A command the guard cannot read to its end is refused where it may be about the
// vault, and only when it could make a worktree at all.
func TestACommandTooLongOrTooDeepToRead(t *testing.T) {
	w := newWorld(t)
	v := sh(w.vault)
	long := "echo " + strings.Repeat("x", maxCommand) + "; "
	for name, make := range map[string]func(string) string{
		"long":  func(command string) string { return long + command },
		"deep":  func(command string) string { return nested(command, maxDepth+1) },
		"split": func(command string) string { return "env " + strings.Repeat("-S", 1_000) + " " + command },
	} {
		t.Run(name, func(t *testing.T) {
			w.t = t
			add := make("git worktree add ../w")
			w.refused("Bash", bash(add), w.vault, unreadable, "Split it", w.vault)
			w.refused("Bash", bash(add), filepath.Join(w.vault, "projects", "pixelton"), unreadable)
			for _, named := range []string{v, `"` + v + `/x"`, v[:len(v)-1] + `\t`, sh(w.vaultGit)} {
				w.refused("Bash", bash(make("git -C "+named+" worktree add ../w")), w.code, unreadable)
			}
			w.allowed("Bash", bash(add), w.code)
			w.allowed("Bash", bash(make("git -C "+sh(w.alike)+" worktree add ../w")), w.code) // `<vault>-copy`
			w.allowed("Bash", bash(make("git status; ls "+v)), w.vault)                       // no worktree
			w.allowed("Bash", bash(make("ls worktree "+v)), w.vault)                          // no git
		})
	}
	// As much as it reads is judged as ever, the vault named or not.
	w.allowed("Bash", bash(nested("git worktree list; ls "+v, maxDepth)), w.vault)
	w.refused("Bash", bash(nested("git worktree add "+v+"/x", maxDepth)), w.code, "adds a git worktree")
}

func TestTheVaultIsNamedInEveryWayAPathIsWritten(t *testing.T) {
	home := filepath.Join(realPath(t.TempDir()), "home")
	v := vault{root: filepath.Join(home, "My Vault")}
	env := hookrt.Env{Getenv: func(k string) string { return map[string]string{"HOME": home, "USERPROFILE": home}[k] }}
	root := sh(v.root)
	for text, want := range map[string]bool{
		"cd '" + root + "'": true, "cd " + strings.ReplaceAll(root, " ", `\ `) + "/x": true, "cd " + strings.ToUpper(root): true,
		`cd "$HOME//My Vault"`: true, "cd " + strings.Replace(v.root, "My", `"My`, 1) + `"`: true,
		`cd ~/"My Vault"`: true, `cd "$HOME/My Vault"/x`: true, `cd "${HOME}/My Vault"`: true, "see " + root + ".": true,
		"cd '" + root + "-copy' '" + root + "'": true,
		"bash -c \"cd '" + strings.ReplaceAll(v.root, string(filepath.Separator), strings.Repeat(string(filepath.Separator), 2)) + "'\"": true,
		"cd '" + root + "-copy'": false, "cd '" + root + "2'": false, "cd '" + root + ".old'": false, "cd ~/Vault": false, "": false,
	} {
		if v.namedIn(text, env) != want {
			t.Errorf("%q: %v", text, !want)
		}
	}
}

const oldMark = "__vault_worktree_guard_heredoc_0__"

// A command that names the guard's own marker cannot have a here-document read
// in one folder and run in another.
func TestAHereDocumentIsReadWhereItRuns(t *testing.T) {
	w := newWorld(t)
	run := "bash <<X\ngit worktree add ../x\nX\n"
	w.refused("Bash", bash("bash <<\\"+oldMark+"\ncd "+sh(w.vault)+"\n"+run), w.code)
	w.allowed("Bash", bash("bash <<\\"+oldMark+"\n"+run), w.code)
}

// Whether a command makes a worktree is read before the clock starts, so no
// command may make that slow.
func TestReadingTheLongestCommandIsQuick(t *testing.T) {
	names := "export"
	for i := range 6_000 {
		names += fmt.Sprintf(" a%d=1", i)
	}
	// A marker the guard once used, typed into the command, asked for a body again.
	forged := func(body string, times int) string {
		return "cat <<X\n" + body + "\nX\n" + strings.Repeat("bash <<\\"+oldMark+"\n", times)
	}
	for name, padding := range map[string]string{
		"documents_again":        forged(strings.Repeat("a;", 24_000), 1_000),
		"documents_again_inside": forged(strings.ReplaceAll(forged(strings.Repeat("a;", 10_000), 400), "X", "Y"), 400),
		"split_strings":          "env " + strings.Repeat("-S -i ", 10_000) + "ls;",
		"split_in_split":         "env " + strings.Repeat("-S", 45_000) + " ls;",
		"exports":                names + ";", "folders": "", "subshells": strings.Repeat("(", 50_000), "shifts": strings.Repeat("((1<<2", 8_000) + ";", "shifts_closed": strings.Repeat("$((1<<", 5_000) + strings.Repeat("))", 5_000) + ";",
		"substitutions": `echo ` + strings.Repeat(`"$(`, 10_000) + strings.Repeat(`)"`, 10_000) + ";", "substitutions_open": strings.Repeat(`"$(`, 10_000),
		"substitutions_in_shells": "true " + strings.Repeat(`bash -c "$(ls)";`, 3_000), "cases": strings.Repeat("case ", 10_000) + ";", "documents": strings.Repeat("<<a ", 10_000) + "\n",
	} {
		command := padding + strings.Repeat("cd a;", (maxCommand-len(padding)-100)/5) + "git worktree add x"
		began := time.Now()
		r := &reader{blind: true}
		found := r.spawns(command, "")
		if took := time.Since(began); took > 2*time.Second {
			t.Errorf("%s: took %v", name, took)
		}
		// Documents that never end hold all that follows, one inside another, and so
		// do quotes that never close.
		if deep := strings.HasPrefix(name, "documents") || name == "split_in_split"; name != "documents" && name != "substitutions_open" && (r.unread != deep || !deep && len(found) != 1) {
			t.Errorf("%s: found %d worktrees, unread %v", name, len(found), r.unread)
		}
	}
}

func TestASlowGitHoldsUpNoOtherCommand(t *testing.T) {
	w := newWorld(t)
	w.slowGit("20", "none")
	judgeWithin(t, time.Minute) // past the test's own patience: a git asked here shows
	began := time.Now()
	for _, command := range []string{"ls", "git status", "git worktree list", "git commit -m 'worktree add'", "grep worktree notes.md"} {
		w.allowed("Bash", bash(command), w.vault)
	}
	w.allowed(agent, in{"prompt": "p"}, w.vault)
	if took := time.Since(began); took > 15*time.Second {
		t.Errorf("took %v: git was asked", took)
	}
}

func TestNoGitAtAllStillPasses(t *testing.T) {
	w := newWorld(t)
	t.Setenv("PATH", w.root)
	w.allowed("Bash", bash("git worktree add ../w"), w.code)
}

// The hosts stop a hook at the time it is registered with, and read that as "allow".
func TestTheGuardAnswersBeforeItsHostStopsIt(t *testing.T) {
	for _, name := range []string{"settings-fragment-bash.json", "settings-fragment-pwsh.json"} {
		b, err := os.ReadFile(filepath.Join("..", "..", "..", "harness", "hooks", "vault-worktree-guard", name))
		if err != nil {
			t.Fatal(err)
		}
		m := regexp.MustCompile(`"timeout": (\d+)`).FindSubmatch(b)
		if m == nil {
			t.Fatalf("%s names no timeout", name)
		}
		limit, _ := time.ParseDuration(string(m[1]) + "s")
		if judgeTime+3*time.Second > limit {
			t.Errorf("%s: %v to judge and %v to run", name, judgeTime, limit)
		}
	}
}

func TestBothRegistrationsNameTheFourTools(t *testing.T) {
	for _, name := range []string{"settings-fragment-bash.json", "settings-fragment-pwsh.json"} {
		b, err := os.ReadFile(filepath.Join("..", "..", "..", "harness", "hooks", "vault-worktree-guard", name))
		if err != nil {
			t.Fatal(err)
		}
		var f struct {
			Hooks map[string][]struct {
				Matcher string
				Hooks   []struct{ Command string }
			}
		}
		if err := json.Unmarshal(b, &f); err != nil {
			t.Fatal(err)
		}
		pre := f.Hooks["PreToolUse"]
		if len(f.Hooks) != 1 || len(pre) != 1 || len(pre[0].Hooks) != 1 || pre[0].Hooks[0].Command != "agentmd hook vault-worktree-guard" {
			t.Fatalf("%s registers %+v", name, f.Hooks)
		}
		matcher := regexp.MustCompile(pre[0].Matcher)
		for tool, want := range map[string]bool{"Bash": true, enter: true, agent: true, "Task": true, chip: true,
			"Read": false, "Edit": false, "TaskStop": false, chip + "_x": false} {
			if matcher.MatchString(tool) != want {
				t.Errorf("%s: the matcher on %s is %v", name, tool, !want)
			}
		}
	}
}
