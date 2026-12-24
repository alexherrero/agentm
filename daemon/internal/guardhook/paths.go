package guardhook

import (
	"context"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"time"

	"github.com/alexherrero/agentm/daemon/internal/hookrt"
	"github.com/alexherrero/agentm/daemon/internal/vaultlock"
)

// judgeTime is how long the guard has for one call, every path it resolves and
// every git it asks included. The host gives the hook 15 seconds, and reads one
// that runs past that as "allow".
var judgeTime = 10 * time.Second

// realPath is os.path.realpath: absolute, with links followed as far as the
// path exists, and a link to nowhere followed too.
func realPath(p string) string { return follow(p, 40) }

// joined is p as a process in dir reads it. On Windows a path can start at the
// top of the disk and name no drive: it is on dir's.
func joined(dir, p string) string {
	switch {
	case filepath.IsAbs(p):
		return p
	case p != "" && os.IsPathSeparator(p[0]):
		return filepath.VolumeName(dir) + p
	}
	return dir + string(filepath.Separator) + p // not cleaned: `link/..` is above where the link leads
}

func follow(p string, links int) string {
	sep := string(filepath.Separator)
	if !filepath.IsAbs(p) {
		cwd, err := os.Getwd()
		if err != nil {
			return filepath.Clean(p)
		}
		p = joined(cwd, p)
	}
	if real, err := vaultlock.RealPath(p); err == nil {
		return filepath.Clean(real)
	}
	p = strings.TrimRight(filepath.FromSlash(p), sep)
	dir, last := filepath.Split(p)
	if dir == "" || last == "" || dir == p {
		return filepath.Clean(p)
	}
	above := follow(dir, links)
	if last == "." {
		return above
	}
	if last == ".." {
		return filepath.Dir(above)
	}
	at := filepath.Join(above, last)
	if to, err := os.Readlink(at); err == nil && links > 0 {
		return follow(joined(above, to), links-1)
	}
	return at
}

// above is p and each folder over it, nearest first.
func above(p string) []string {
	out := []string{p}
	for up := filepath.Dir(p); up != p; up = filepath.Dir(p) {
		p = up
		out = append(out, p)
	}
	return out
}

// under is true when path is root or inside it, both resolved. The disk is
// asked too: macOS's ignores case, and `~/vault/x` is inside `~/Vault`.
func under(path, root string) bool {
	rootInfo, err := os.Stat(root)
	for _, p := range above(path) {
		if p == root {
			return true
		}
		if err == nil {
			if info, err := os.Stat(p); err == nil && os.SameFile(info, rootInfo) {
				return true
			}
		}
	}
	return false
}

func sameDir(a, b string) bool {
	if a == b {
		return true
	}
	ai, err := os.Stat(a)
	if err != nil {
		return false
	}
	bi, err := os.Stat(b)
	return err == nil && os.SameFile(ai, bi)
}

// existing is p, or the nearest folder over it that exists.
func existing(p string) string {
	if p == "" {
		return ""
	}
	for _, d := range above(p) {
		if hookrt.IsDir(d) {
			return d
		}
	}
	return ""
}

// commonDir is the resolved git common dir of the repository at where, or of
// gitDir: the same for a repository and every worktree of it. "" when there is
// none or git cannot say.
func commonDir(ctx context.Context, where, gitDir string) string {
	args := []string{"rev-parse", "--path-format=absolute", "--git-common-dir"}
	in := existing(where)
	if gitDir != "" {
		args = append([]string{"--git-dir=" + gitDir}, args...)
		in = existing(gitDir)
	}
	if in == "" {
		return ""
	}
	cmd := exec.CommandContext(ctx, "git", args...)
	cmd.Dir = in
	// A GIT_DIR the session holds would answer for that repository, not this one.
	for _, kv := range os.Environ() {
		switch name, _, _ := strings.Cut(kv, "="); name {
		case "GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE":
		default:
			cmd.Env = append(cmd.Env, kv)
		}
	}
	cmd.WaitDelay = 100 * time.Millisecond
	out, err := cmd.Output()
	dir := strings.TrimSpace(string(out))
	if err != nil || dir == "" {
		return ""
	}
	return realPath(joined(in, dir)) // relative from a git too old for --path-format
}
