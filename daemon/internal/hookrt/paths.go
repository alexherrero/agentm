package hookrt

import (
	"errors"
	"io"
	"os"
	"path/filepath"
	"strings"
	"unicode/utf8"

	"github.com/alexherrero/agentm/daemon/internal/pytext"
)

// Paths as the Python the hooks came from builds them: a printed path is the
// same characters, and a file both sides use is in the same place.

// CleanPath is str(Path(p).expanduser()): "." parts and doubled separators go,
// and ".." stays, since only a path's owner knows what it crosses.
func CleanPath(env Env, p string) string {
	if home := env.Home(); home != "" && (p == "~" || strings.HasPrefix(p, "~/") ||
		strings.HasPrefix(p, "~"+string(filepath.Separator))) {
		p = home + p[1:]
	}
	vol := filepath.VolumeName(p)
	rest := filepath.FromSlash(p[len(vol):])
	sep := string(filepath.Separator)
	lead := ""
	if strings.HasPrefix(rest, sep) {
		lead = sep
	}
	var parts []string
	for _, s := range strings.Split(rest, sep) {
		if s != "" && s != "." {
			parts = append(parts, s)
		}
	}
	if out := vol + lead + strings.Join(parts, sep); out != "" {
		return out
	}
	return "."
}

// Under is Path(dir, *parts) as a string: joined, never resolved.
func Under(dir string, parts ...string) string {
	sep := string(filepath.Separator)
	rest := strings.Join(parts, sep)
	if dir == "." {
		return rest
	}
	return strings.TrimSuffix(dir, sep) + sep + rest
}

// ParentOf is Path(p).parent for a cleaned path.
func ParentOf(p string) string {
	vol := filepath.VolumeName(p)
	rest := p[len(vol):]
	i := strings.LastIndexByte(rest, filepath.Separator)
	switch {
	case i < 0:
		return "."
	case i == 0:
		return vol + rest[:1]
	}
	return vol + rest[:i]
}

// Exists is true when something is at p, a link to nowhere excepted.
func Exists(p string) bool {
	_, err := os.Stat(p)
	return err == nil
}

// IsDir is true when p is a folder, or a link to one.
func IsDir(p string) bool {
	fi, err := os.Stat(p)
	return err == nil && fi.IsDir()
}

// StateDir is the engine's own state folder (engine_state.py): AGENTM_STATE_DIR,
// else ~/.local/state/agentm. "" when there is no home either.
func StateDir(env Env) string {
	if v := pytext.Strip(env.Get("AGENTM_STATE_DIR")); v != "" {
		return CleanPath(env, v)
	}
	if env.Home() == "" {
		return ""
	}
	return CleanPath(env, "~/.local/state/agentm")
}

// WatchHome is the event watcher's folder, "" when there is no home folder to keep
// it in. $AGENTM_WATCH_HOME names another one.
func WatchHome(env Env) string {
	if set := env.Get("AGENTM_WATCH_HOME"); set != "" {
		return CleanPath(env, set)
	}
	if env.Home() == "" {
		return ""
	}
	return filepath.Join(env.Home(), ".agentm", "watch")
}

// ErrNotSmall is a file that is not a plain one, or is far larger than anything
// a hook is meant to read.
var ErrNotSmall = errors.New("not a plain file of a readable size")

const small = 32 << 20

// ReadSmall is a whole file a repository or a vault holds. A repository is
// whatever was cloned: a link to a device never ends, and a pipe never answers.
func ReadSmall(path string) ([]byte, error) {
	st, err := os.Stat(path)
	if err != nil {
		return nil, err
	}
	if !st.Mode().IsRegular() {
		return nil, ErrNotSmall
	}
	f, err := os.Open(path)
	if err != nil {
		return nil, err
	}
	defer f.Close()
	raw, err := io.ReadAll(io.LimitReader(f, small+1))
	if err == nil && len(raw) > small {
		return nil, ErrNotSmall
	}
	return raw, err
}

// ReadText is ReadSmall as Python's read_text gives it (pytext.ReadText).
func ReadText(path string) (string, error) {
	raw, err := ReadSmall(path)
	if err != nil {
		return "", err
	}
	if !utf8.Valid(raw) {
		return "", pytext.ErrNotUTF8
	}
	return pytext.Newlines(string(raw)), nil
}
