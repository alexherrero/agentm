// Package hookgolden holds a session hook to the cases recorded from the Python
// hook it replaced (scripts/fixtures/hook-goldens, task 214). Only tests use it.
package hookgolden

import (
	"bytes"
	"encoding/json"
	"io/fs"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"runtime"
	"slices"
	"strconv"
	"strings"
	"testing"
	"time"

	"github.com/alexherrero/agentm/daemon/internal/hookrt"
)

// A golden is never recorded again from Go: a difference is the Go hook's. The
// rules that keep two runs identical (the clock, the root's length, the dots)
// are in the header of scripts/capture_hook_goldens.py, which recorded them.

const (
	goldenNow     = 1781524800 // 2026-06-15T12:00:00Z
	goldenMTime   = goldenNow - 3*3600
	goldenRootLen = 120
	rootMark      = "{{ROOT}}"
	slugMark      = "{{ROOT-SLUG}}"
)

var (
	tookMS    = regexp.MustCompile(`\(engine: daemon, \d+ms`)
	elapsedMS = regexp.MustCompile(`"elapsed_ms": \d+`)
	longScore = regexp.MustCompile(`\b\d+\.\d{7,}\b`)
	feedback  = regexp.MustCompile(`(crickets-agy-feedback-)\d+(/.*-)\d+(\.msg)$`)
	// Absolute, because a case changes the folder it runs in.
	repoRoot, _ = filepath.Abs(filepath.Join("..", "..", ".."))
	goldenDir   = filepath.Join(repoRoot, "scripts", "fixtures", "hook-goldens")
	goldenSkip  = regexp.MustCompile(`(^|/)\.git(/|$)|^home/index\.db|^home/\.local/share/|^tmp/agentm-agy-hooks-|\.lock(/|$)`)
)

type goldenCase struct {
	Host      string           `json:"host"`
	Without   []string         `json:"without"`
	NoRelease bool             `json:"no_release"`
	Prelude   []map[string]any `json:"prelude"`
	Cwd       string           `json:"cwd"`
	Git       []string         `json:"git"`
}

// rootSlug names the root as Claude Code names a folder of transcripts.
func rootSlug(root string) string {
	return regexp.MustCompile(`[^A-Za-z0-9-]`).ReplaceAllString(root, "-")
}

func undot(rel string) string {
	parts := strings.Split(rel, "/")
	for i, p := range parts {
		if strings.HasPrefix(p, "dot-") {
			parts[i] = "." + p[4:]
		}
	}
	return strings.Join(parts, "/")
}

func mustRead(t *testing.T, path string) string {
	t.Helper()
	b, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	return string(b)
}

// FilesUnder is every regular file below dir, by its slash path.
func FilesUnder(t *testing.T, dir string) map[string]string {
	t.Helper()
	out := map[string]string{}
	err := filepath.WalkDir(dir, func(p string, d fs.DirEntry, err error) error {
		if err != nil {
			if os.IsNotExist(err) && p == dir {
				return nil
			}
			return err
		}
		if d.Type().IsRegular() {
			rel, _ := filepath.Rel(dir, p)
			out[filepath.ToSlash(rel)] = mustRead(t, p)
		}
		return nil
	})
	if err != nil {
		t.Fatal(err)
	}
	return out
}

func lay(t *testing.T, tree, root string) {
	t.Helper()
	for rel, body := range FilesUnder(t, tree) {
		dst := filepath.Join(root, strings.ReplaceAll(undot(rel), slugMark, rootSlug(root)))
		if err := os.MkdirAll(filepath.Dir(dst), 0o755); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(dst, []byte(strings.ReplaceAll(body, rootMark, root)), 0o644); err != nil {
			t.Fatal(err)
		}
	}
}

// state is every file a case can write, by its place under the root.
func state(t *testing.T, root string) map[string]string {
	out := map[string]string{}
	for rel, body := range FilesUnder(t, root) {
		if !goldenSkip.MatchString(rel) {
			out[feedback.ReplaceAllString(rel, "${1}{{UID}}${2}{{PID}}${3}")] = body
		}
	}
	return out
}

// repository makes the one the capture made: one empty commit on main. git's own
// background upkeep is off, or its lock file comes and goes under the test.
func repository(t *testing.T, dir string) {
	t.Helper()
	for _, args := range [][]string{{"-c", "init.defaultBranch=main", "init", "-q"},
		{"-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "maintenance.auto=false", "commit", "-q", "--allow-empty", "-m", "start"}} {
		cmd := exec.Command("git", args...)
		cmd.Dir = dir
		if out, err := cmd.CombinedOutput(); err != nil {
			t.Fatalf("git %v: %v\n%s", args, err, out)
		}
	}
}

// Options is what one hook's cases need besides the case itself.
type Options struct {
	// Cases is how many were recorded, so a missing folder is a failure.
	Cases int
	// Prepare runs once the files are laid out and before the hook does.
	Prepare func(t *testing.T, root string)
	// Expect is what the Go hook should have left of a file Python wrote, or have
	// printed where Python printed something else ("stdout", "stderr"), where the two differ
	// on purpose; "" is no file. The recording is not changed.
	Expect func(t *testing.T, rel, recorded string) string
}

// Run holds a hook to every case recorded for it: what it printed, how it
// exited and each file it wrote.
func Run(t *testing.T, hook hookrt.Hook, folder string, o Options) {
	if runtime.GOOS == "windows" {
		t.Skip("the goldens hold POSIX paths; the other tests here run on Windows")
	}
	cases, _ := filepath.Glob(filepath.Join(goldenDir, folder, "*"))
	if len(cases) != o.Cases {
		t.Fatalf("%d cases, want the %d recorded", len(cases), o.Cases)
	}
	for _, dir := range cases {
		t.Run(filepath.Base(dir), func(t *testing.T) { run(t, hook, dir, o) })
	}
}

func run(t *testing.T, hook hookrt.Hook, dir string, o Options) {
	t.Helper()
	var c goldenCase
	if err := json.Unmarshal([]byte(mustRead(t, filepath.Join(dir, "case.json"))), &c); err != nil {
		t.Fatal(err)
	}
	base, err := filepath.EvalSymlinks(t.TempDir())
	if err != nil {
		t.Fatal(err)
	}
	pad := goldenRootLen - len(base) - 1
	if pad < 1 {
		// Some output is cut by length, and it names the root.
		if base, err = os.MkdirTemp("/tmp", "g"); err != nil {
			t.Fatal(err)
		}
		if base, err = filepath.EvalSymlinks(base); err != nil {
			t.Fatal(err)
		}
		t.Cleanup(func() { os.RemoveAll(base) })
		pad = goldenRootLen - len(base) - 1
	}
	root := filepath.Join(base, strings.Repeat("r", pad))
	for _, top := range []string{"home", "vault", "proj", "tmp"} {
		if err := os.MkdirAll(filepath.Join(root, top), 0o755); err != nil {
			t.Fatal(err)
		}
	}
	lay(t, filepath.Join(goldenDir, "_world"), root)
	for _, rel := range c.Without {
		if err := os.RemoveAll(filepath.Join(root, rel)); err != nil {
			t.Fatal(err)
		}
	}
	lay(t, filepath.Join(dir, "files"), root)
	if !c.NoRelease {
		share := filepath.Join(root, "home", ".local", "share", "agentm")
		if err := os.MkdirAll(share, 0o755); err != nil {
			t.Fatal(err)
		}
		if err := os.Symlink(repoRoot, filepath.Join(share, "current")); err != nil {
			t.Fatal(err)
		}
	}
	vars := map[string]string{"HOME": filepath.Join(root, "home"), "TMPDIR": filepath.Join(root, "tmp"),
		"RECALL_BUDGET_MS": "60000"}
	for _, line := range strings.Split(strings.TrimSpace(mustRead(t, filepath.Join(dir, "env"))), "\n") {
		if k, v, ok := strings.Cut(line, "="); ok {
			vars[k] = strings.ReplaceAll(v, rootMark, root)
		}
	}
	// What reads the process's own environment (the search does) sees the case's
	// and never the real home's.
	for _, kv := range os.Environ() {
		if k, _, _ := strings.Cut(kv, "="); regexp.MustCompile(`^(AGENTM|MEMORY_|RECALL_|XDG_)`).MatchString(k) {
			t.Setenv(k, "")
		}
	}
	for k, v := range vars {
		t.Setenv(k, v)
	}
	cwd := c.Cwd
	if cwd == "" {
		cwd = "proj"
	}
	t.Chdir(filepath.Join(root, cwd))
	t.Setenv("GIT_CONFIG_GLOBAL", os.DevNull)
	t.Setenv("GIT_CONFIG_NOSYSTEM", "1")
	for _, rel := range c.Git {
		repository(t, filepath.Join(root, rel))
	}
	for rel := range FilesUnder(t, root) {
		at := time.Unix(goldenMTime, 0)
		if err := os.Chtimes(filepath.Join(root, filepath.FromSlash(rel)), at, at); err != nil {
			t.Fatal(err)
		}
	}
	if o.Prepare != nil {
		o.Prepare(t, root)
	}
	var args []string
	if c.Host == "antigravity" {
		args = []string{"--host", "antigravity"}
	}
	fire := func(payload string) (string, string, int) {
		var out, errs bytes.Buffer
		code := hookrt.Main(hook, args, strings.NewReader(payload), &out, &errs,
			hookrt.Env{Getenv: func(k string) string { return vars[k] },
				Clock: func() time.Time { return time.Unix(goldenNow, 0).UTC() }}) // the capture ran in UTC
		return out.String(), errs.String(), code
	}
	for _, p := range c.Prelude {
		b, _ := json.Marshal(p)
		fire(strings.ReplaceAll(string(b), rootMark, root))
	}
	payloads, _ := filepath.Glob(filepath.Join(dir, "payload.*"))
	if len(payloads) != 1 {
		t.Fatalf("%d payloads", len(payloads))
	}
	before := state(t, root)
	out, errs, code := fire(strings.ReplaceAll(mustRead(t, payloads[0]), rootMark, root))
	after := state(t, root)

	scrub := func(s string) string {
		s = strings.ReplaceAll(strings.ReplaceAll(s, root, rootMark), rootSlug(root), slugMark)
		s = elapsedMS.ReplaceAllString(s, `"elapsed_ms": {{MS}}`)
		return tookMS.ReplaceAllString(s, "(engine: daemon, {{MS}}ms")
	}
	same := func(what, got, want string) {
		t.Helper()
		if got != want {
			t.Errorf("%s differs\n--- got\n%s\n--- want\n%s", what, got, want)
		}
	}
	wantOut, wantErrs := mustRead(t, filepath.Join(dir, "stdout")), mustRead(t, filepath.Join(dir, "stderr"))
	if o.Expect != nil {
		wantOut, wantErrs = o.Expect(t, "stdout", wantOut), o.Expect(t, "stderr", wantErrs)
	}
	same("stdout", scrub(out), wantOut)
	same("stderr", scrub(errs), wantErrs)
	if want := strings.TrimSpace(mustRead(t, filepath.Join(dir, "exit"))); want != string(rune('0'+code)) {
		t.Errorf("exit %d, want %s", code, want)
	}
	want := map[string]string{}
	for rel, body := range FilesUnder(t, filepath.Join(dir, "after")) {
		want[undot(rel)] = body
	}
	got := map[string]string{}
	var gone []string
	for rel, body := range after {
		if old, was := before[rel]; !was || old != body {
			// A score in a file keeps six decimals, as the capture kept them.
			got[rel] = longScore.ReplaceAllStringFunc(scrub(body), func(s string) string {
				f, _ := strconv.ParseFloat(s, 64)
				short := strings.TrimRight(strconv.FormatFloat(f, 'f', 6, 64), "0")
				if strings.HasSuffix(short, ".") {
					short += "0" // as Python writes a whole float
				}
				return short
			})
		}
	}
	for rel := range before {
		if _, is := after[rel]; !is {
			gone = append(gone, rel+"\n")
		}
	}
	if len(gone) > 0 {
		slices.Sort(gone)
		got["DELETED"] = strings.Join(gone, "")
	}
	if o.Expect != nil {
		for rel, body := range want {
			if want[rel] = o.Expect(t, rel, body); want[rel] == "" {
				delete(want, rel)
			}
		}
	}
	for rel := range want {
		if _, ok := got[rel]; !ok {
			t.Errorf("did not write %s", rel)
		}
	}
	for rel, body := range got {
		if _, ok := want[rel]; !ok {
			t.Errorf("wrote %s, which Python did not:\n%s", rel, body)
			continue
		}
		same(rel, body, want[rel])
	}
}

// NamesItsHost is a recorded file with what the delivery record has gained since
// (vault task 235): each row names the host the hook ran for.
func NamesItsHost(t *testing.T, rel, recorded string) string {
	if !strings.HasSuffix(rel, "/hook-delivery.jsonl") {
		return recorded
	}
	host := "claude-code"
	if OnAntigravity(t) {
		host = "antigravity"
	}
	return strings.ReplaceAll(recorded, `, "injected": `, `, "host": "`+host+`", "injected": `)
}

// OnAntigravity is whether the running case is one of Antigravity's, by its name.
func OnAntigravity(t *testing.T) bool {
	name := t.Name()[strings.LastIndex(t.Name(), "/")+1:]
	return strings.HasPrefix(name, "agy") || strings.HasPrefix(name, "gemini")
}
