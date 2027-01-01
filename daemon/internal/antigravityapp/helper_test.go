package antigravityapp

import (
	"context"
	"go/ast"
	"go/parser"
	"go/token"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"
	"time"

	"github.com/alexherrero/agentm/daemon/internal/hookrt"
)

type ctxt = context.Context

func withTimeout(d time.Duration) (context.Context, context.CancelFunc) {
	return context.WithTimeout(bg, d)
}

func TestTheHelperLeavesWhatIsNoOrder(t *testing.T) {
	m := newMac(t)
	good := `{"session":"` + id(3) + `","prompt":"x"}`
	for name, text := range map[string]string{
		"short.json": good, "ABCDEF0123456789.json": good, "--help0123456789.json": good,
		job(1).ID + ".json": "{", job(2).ID + ".json": `{"prompt":"x"}`, job(3).ID + ".json": `{"session":"--as-user","prompt":"x"}`,
		job(4).ID + ".json": `{"session":"` + id(3) + `"}`, job(5).ID + ".json": `{"project":"../x","title":"t","opening":"o","prompt":"x"}`,
		job(6).ID + ".json": `{"project":"` + id(1) + `","opening":"o","prompt":"x"}`, job(7).ID + ".json": `{"session":"` + id(3) + `","project":"` + id(1) + `","prompt":"x"}`,
	} {
		path := own(m.home, "orders", name)
		m.put(path, text)
		m.helper().take(bg, path)
	}
	if left, _ := os.ReadDir(filepath.Join(m.home, "fate")); len(m.asked) != 0 || len(left) != 0 {
		t.Errorf("asked %q, claimed %d", m.asked, len(left))
	}
}

func TestTheHelperOnlyRunsInsideTheApp(t *testing.T) {
	m := newMac(t)
	err := Help(bg, hookrt.Env{Getenv: func(string) string { return "" }}, m.home)
	if err == nil || !strings.Contains(err.Error(), "Automations page") || hookrt.Exists(own(m.home)) {
		t.Errorf("said %v", err)
	}
}

func TestACommandThatIsNotThereIsARefusal(t *testing.T) {
	m := newMac(t)
	m.put(own(m.home, "orders", job(1).ID+".json"), `{"session":"`+id(3)+`","prompt":"x"}`)
	ctx, cancel := withTimeout(20 * time.Second)
	defer cancel()
	go func() {
		for ctx.Err() == nil {
			if left, _ := filepath.Glob(filepath.Join(m.home, "fate", job(1).ID+".*")); len(left) > 0 {
				cancel()
			}
			time.Sleep(10 * time.Millisecond)
		}
	}()
	env := map[string]string{"ANTIGRAVITY_LS_ADDRESS": "x", "ANTIGRAVITY_AGENTAPI_EXE": filepath.Join(m.user, "gone", "language_server")}
	if err := Help(ctx, hookrt.Env{Getenv: func(k string) string { return env[k] }}, m.home); err != nil {
		t.Fatal(err)
	}
	if took, err := m.Took(bg, job(1).ID); took || err != nil {
		t.Errorf("Took says %v, %v", took, err)
	}
}

// The app starts it again after it ends, which is how it becomes a new version.
func TestTheHelperEndsWhenItIsOver(t *testing.T) {
	m := newMac(t)
	looks := 0
	if err := m.helper().work(bg, func() bool { looks++; return looks > 3 }); err != nil || looks != 4 || m.beats() {
		t.Errorf("%v after %d looks, alive %v", err, looks, m.beats())
	}
}

// These are the only programs this package runs, each named where it is run. The
// helper's is the one the app itself names to it. No shell is one of them, no setting
// is changed, and the token the app gives its helper is never touched.
func TestTheProgramsItRuns(t *testing.T) {
	files, _ := filepath.Glob("*.go")
	var programs []string
	ways := map[string]int{}
	for _, f := range files {
		if strings.HasSuffix(f, "_test.go") {
			continue
		}
		raw, err := os.ReadFile(f)
		if err != nil {
			t.Fatal(err)
		}
		// The app's settings are read in one place, and never written.
		raw = []byte(strings.Replace(string(raw), `hookrt.ReadSmall(filepath.Join(a.gemini, "config", "config.json"))`, "hookrt.ReadSmall()", 1))
		for _, never := range []string{"CSRF", "TOKEN", "config.json", "\"net\"", "net/http", "os.StartProcess", "syscall", "/bin/sh", "bash"} {
			if strings.Contains(string(raw), never) {
				t.Errorf("%s has %s", f, never)
			}
		}
		file, err := parser.ParseFile(token.NewFileSet(), f, raw, 0)
		if err != nil {
			t.Fatal(err)
		}
		ast.Inspect(file, func(n ast.Node) bool {
			call, ok := n.(*ast.CallExpr)
			if !ok {
				return true
			}
			s, ok := call.Fun.(*ast.SelectorExpr)
			if !ok {
				return true
			}
			x, ok := s.X.(*ast.Ident)
			if ok && x.Name == "exec" && strings.HasPrefix(s.Sel.Name, "Command") {
				ways[f]++
			}
			if ok && x.Name == "a" && s.Sel.Name == "run" {
				lit, ok := call.Args[1].(*ast.BasicLit)
				if !ok {
					t.Errorf("%s runs a program it doesn't name", f)
					return true
				}
				programs = append(programs, strings.Trim(lit.Value, `"`))
			}
			return true
		})
	}
	slices.Sort(programs)
	if got := strings.Join(slices.Compact(programs), " "); got != "gh git osascript ps" || len(ways) != 2 || ways["app.go"] != 1 || ways["helper.go"] != 1 {
		t.Errorf("runs %s, in %v", got, ways)
	}
}
