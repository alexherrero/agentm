// Package guardhook holds the two hooks that judge a tool call: the worktree
// guard, which refuses a git worktree in the vault before the call runs, and
// verify-dispatch, which runs a project's own check after a file is saved.
package guardhook

import (
	"context"
	"fmt"
	"os"
	"path/filepath"
	"regexp"
	"strings"

	"github.com/alexherrero/agentm/daemon/internal/config"
	"github.com/alexherrero/agentm/daemon/internal/hookrt"
)

// GuardHook is `agentmd hook vault-worktree-guard`: it refuses, with exit 2 and
// the reason on stderr, a tool call that would create a git worktree in the
// vault. That is a worktree of the vault's own repository, or one of any
// repository whose folder would sit under the vault root. Every other call
// passes, and so does every worktree anywhere else.
//
// Google Drive mirrors the vault folder, so it uploads a worktree there file by
// file (6,276 upload events on 2026-10-02), and the config key the desktop app
// leaves stops the daemon committing after its next restart (issue #859).
//
// It fails open, but for two cases. A payload it cannot read, a vault that does
// not resolve and git missing from PATH all mean "allow": it runs on every Bash
// call, and one that blocked them on its own error would cost more than the
// worktree it stops. A call that makes a worktree and cannot be judged within
// judgeTime is refused: nobody can say it is not the vault's. So is a command too
// long or too nested to read to its end, when it holds `git` and `worktree` and
// points at the vault.
// harness/hooks/vault-worktree-guard/hook.md has what it covers and what it
// cannot reach.
var GuardHook = hookrt.Hook{Name: "vault-worktree-guard", Event: hookrt.PreToolUse, Run: guard}

const why = "Google Drive mirrors the vault, so it would upload the worktree file by file. " +
	"Making one also sets `extensions.worktreeConfig` in the vault repository's config, " +
	"and the memory daemon stops committing on its next restart when that key is there " +
	"(agentm issue #859). The vault has no worktree opt-in, so a worktree there has no authority."

const inPlace = "Edit the vault in place: the daemon commits every change, and undo works from its history."

// vault is the folder the guard keeps worktrees out of.
type vault struct {
	root      string // resolved
	commonDir string // its repository's; "" when it is not one
}

func (v vault) refuses(what, where, instead string) hookrt.Result {
	return hookrt.Result{Code: 2, Stderr: fmt.Sprintf(
		"Refused by vault-worktree-guard: %s (%s), and that is in the vault (%s). %s %s\n",
		what, where, v.root, why, instead)}
}

// owns is true when the repository there is the vault's own.
func (v vault) owns(ctx context.Context, where, gitDir string) bool {
	if v.commonDir == "" {
		return false
	}
	found := commonDir(ctx, where, gitDir)
	return found != "" && sameDir(found, v.commonDir)
}

// findVault is asked only once a call makes a worktree. The guard is agentm's:
// with no agentm there is nothing to guard, and a wrong AGENTM_HOME is said.
func findVault(ctx context.Context, env hookrt.Env) (v vault, said string, ok bool) {
	engine, err := hookrt.Locate(env)
	if err != nil {
		return vault{}, err.Error() + "\n", false
	}
	root := hookrt.VaultRoot(env)
	if engine == "" || root == "" || config.LiveVault(root) {
		return vault{}, "", false
	}
	root = realPath(root)
	return vault{root: root, commonDir: commonDir(ctx, root, "")}, "", true
}

// guard asks the disk and git only about a call that makes a worktree, and gives
// them judgeTime for all of it.
func guard(c *hookrt.Context) hookrt.Result {
	if !makesWorktree(c) {
		return hookrt.Result{}
	}
	ctx, cancel := context.WithTimeout(context.Background(), judgeTime)
	defer cancel()
	var res hookrt.Result
	var broke any
	done := make(chan struct{})
	go func() {
		defer close(done)
		defer func() { broke = recover() }()
		res = judge(ctx, c)
	}()
	select {
	case <-done:
	case <-ctx.Done():
	}
	if ctx.Err() != nil { // an answer that came now may rest on a git that was stopped
		return hookrt.Result{Code: 2, Stderr: fmt.Sprintf(
			"Refused by vault-worktree-guard: this call makes a git worktree, and the guard could not tell within %v "+
				"whether it would be in the vault, where a worktree must not go. Nothing was run. Try again; if it is "+
				"refused again, find out why git or the disk is slow, or use a shorter command.\n", judgeTime)}
	}
	if broke != nil {
		panic(broke) // hookrt says it and allows the call
	}
	return res
}

// makesWorktree reads the call alone, not the disk.
func makesWorktree(c *hookrt.Context) bool {
	input := c.In.ToolInput()
	switch c.In.Str("tool_name") {
	case "Bash":
		command, _ := input["command"].(string)
		if !strings.Contains(command, "worktree") {
			return false
		}
		r := &reader{env: c.Env, blind: true}
		return len(r.spawns(command, "")) > 0 || r.unread && strings.Contains(command, "git")
	case "mcp__ccd_session__spawn_task", "EnterWorktree":
		return true
	case "Agent", "Task": // root-casing: Claude Code's subagent tool names, not a vault path
		return input["isolation"] == "worktree"
	}
	return false
}

func judge(ctx context.Context, c *hookrt.Context) hookrt.Result {
	r := &reader{env: c.Env}
	input := c.In.ToolInput()
	text := func(k string) string { s, _ := input[k].(string); return s }
	cwd := c.In.Str("cwd")
	if cwd == "" {
		cwd, _ = os.Getwd()
	}
	if cwd != "" {
		cwd = realPath(cwd)
	}
	// at is the path a call names, or the session's folder when it names none.
	at := func(k string) string {
		if p := text(k); p != "" {
			return r.resolve(cwd, p)
		}
		return cwd
	}

	var target, what, instead string
	switch c.In.Str("tool_name") {
	case "Bash":
		return r.guardCommand(ctx, text("command"), cwd)
	case "mcp__ccd_session__spawn_task":
		// Clicking a chip starts a session in a fresh worktree under its cwd, and
		// the app makes that worktree where no hook sees it.
		target = at("cwd")
		what = "this chip would start its session in a new git worktree under"
		instead = "Pass `cwd` with the code repository the work belongs to, outside the vault, or do the work in this session."
	case "EnterWorktree":
		target = at("path")
		what = "EnterWorktree would put this session in a git worktree of the repository at"
		instead = inPlace + " If you meant a code repository, change to it first."
	case "Agent", "Task": // root-casing: Claude Code's subagent tool names, not a vault path
		target = cwd
		what = `a subagent with isolation "worktree" would get a git worktree of the repository at`
		instead = "Dispatch it without isolation, or from the code repository it should work in."
	}
	if target == "" {
		return hookrt.Result{}
	}
	v, said, ok := findVault(ctx, c.Env)
	if !ok {
		return hookrt.Result{Stderr: said}
	}
	if under(target, v.root) || v.owns(ctx, target, "") {
		return v.refuses(what, target, instead)
	}
	return hookrt.Result{}
}

func (r *reader) guardCommand(ctx context.Context, command, cwd string) hookrt.Result {
	found := r.spawns(command, cwd)
	v, said, ok := findVault(ctx, r.env)
	if !ok {
		return hookrt.Result{Stderr: said}
	}
	for _, s := range found {
		if s.dest != "" && under(s.dest, v.root) {
			return v.refuses("this command adds a git worktree at a path", s.dest,
				"Add it outside the vault, from the code repository it belongs to.")
		}
		if v.owns(ctx, s.cwd, s.gitDir) {
			where := s.gitDir
			if where == "" {
				where = s.cwd
			}
			return v.refuses("this command adds a git worktree to the repository at", where, inPlace)
		}
	}
	if r.unread && strings.Contains(command, "git") && strings.Contains(command, "worktree") &&
		(cwd != "" && under(cwd, v.root) || v.namedIn(command, r.env) || v.owns(ctx, cwd, "")) {
		return hookrt.Result{Code: 2, Stderr: fmt.Sprintf(
			"Refused by vault-worktree-guard: this command holds the words git and worktree and points at the vault (%s), "+
				"and the guard cannot read it to its end: it is over %d characters, or runs more than %d shells, or a long "+
				"`env -S`, inside one another. So nobody can say it adds no git worktree there. %s Nothing was run. Split it into shorter commands "+
				"with fewer shells inside one another, and put long text in a file with the Write tool.\n",
			v.root, maxCommand, maxDepth, why)}
	}
	return hookrt.Result{}
}

// namedIn is true when the command names the vault's folder or its repository's,
// in any of the ways a path is written: from `~` or $HOME, quoted, or in another
// case, which macOS and Windows ignore. `<vault>-copy` is another folder.
func (v vault) namedIn(command string, env hookrt.Env) bool {
	plain := func(s string) string { // `C:\\a`, as another shell's text has it, is `C:\a`
		return strings.ToLower(slashes.ReplaceAllString(filepath.ToSlash(s), "/"))
	}
	// A backslash is part of a path on Windows, and a quote elsewhere.
	bare := unquote.Replace(command)
	texts := []string{plain(command), plain(bare), plain(strings.ReplaceAll(bare, `\`, ""))}
	for _, folder := range []string{v.root, hookrt.VaultRoot(env), v.commonDir} {
		if folder == "" {
			continue
		}
		names := []string{plain(folder)}
		if below, ok := strings.CutPrefix(names[0], plain(env.Home())+"/"); ok && env.Home() != "" {
			names = append(names, "~/"+below, "$home/"+below, "${home}/"+below)
		}
		for _, text := range texts {
			for _, name := range names {
				if holdsPath(text, name) {
					return true
				}
			}
		}
	}
	return false
}

var slashes = regexp.MustCompile(`//+`)

var unquote = strings.NewReplacer(`"`, "", `'`, "")

// holdsPath is true when the text names the path itself, or something in it.
func holdsPath(text, path string) bool {
	for {
		at := strings.Index(text, path)
		if at < 0 {
			return false
		}
		text = text[at+len(path):]
		if text == "" || !inName.MatchString(text) {
			return true
		}
	}
}

// inName is what a longer file name goes on with.
var inName = regexp.MustCompile(`^[\pL\pN_-]|^\.[\pL\pN_-]`)
