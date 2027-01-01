package eventwatch

import (
	"go/ast"
	"go/parser"
	"go/token"
	"os"
	"path/filepath"
	"slices"
	"strconv"
	"strings"
	"testing"
)

// The watcher knows nothing of the project whose list it reads: no mention of it,
// its commands or its events is anywhere in this Go code, tests included. The words
// are in a file of their own so that this test doesn't hold them either.
func TestTheCodeNamesNoListsOwnProject(t *testing.T) {
	words := strings.Fields(strings.ReplaceAll(readFile(t, "testdata/never-in-the-code.txt"), " ", "\x00"))
	if len(words) < 10 {
		t.Fatalf("only %d words to look for", len(words))
	}
	for path, text := range sources(t, ".", "../../cmd/agentmwatch", "../claudeapp", "../antigravityapp", "../handoff", "../readonly") {
		for n, line := range strings.Split(text, "\n") {
			for _, w := range words {
				if w = strings.ToLower(strings.Trim(strings.ReplaceAll(w, "\x00", " "), " ")); strings.Contains(strings.ToLower(line), w) {
					t.Errorf("%s:%d says %q", path, n+1, w)
				}
			}
		}
	}
}

// all that the watcher's code may import. Of these only os/exec, os and syscall can
// start a program, and none can reach a network.
var imports = strings.Fields(`bytes cmp context crypto/sha256 encoding/json errors flag fmt io io/fs maps net/url os os/exec os/signal
	path/filepath regexp slices strconv strings syscall time unicode unicode/utf8 gopkg.in/yaml.v3
	github.com/alexherrero/agentm/daemon/internal/antigravityapp github.com/alexherrero/agentm/daemon/internal/buildinfo github.com/alexherrero/agentm/daemon/internal/claudeapp github.com/alexherrero/agentm/daemon/internal/eventwatch
	github.com/alexherrero/agentm/daemon/internal/hookrt github.com/alexherrero/agentm/daemon/internal/vaultlock`)

// The only program it runs is gh (the two apps' halves, claudeapp and antigravityapp, each have a test of their own), and nothing else here can reach a network, so no
// check can call a model.
func TestTheOnlyWayOutIsGh(t *testing.T) {
	named, runs := 0, 0
	for path, text := range sources(t, ".", "../../cmd/agentmwatch") {
		if strings.HasSuffix(path, "_test.go") {
			continue
		}
		file, err := parser.ParseFile(token.NewFileSet(), path, text, 0)
		if err != nil {
			t.Fatal(err)
		}
		for _, i := range file.Imports {
			name, _ := strconv.Unquote(i.Path.Value)
			if i.Name != nil || !slices.Contains(imports, name) {
				t.Errorf("%s imports %s", path, name)
			}
		}
		ast.Inspect(file, func(n ast.Node) bool {
			if f, ok := n.(*ast.SelectorExpr); ok {
				from, _ := f.X.(*ast.Ident)
				if from != nil && (from.Name == "os" && f.Sel.Name == "StartProcess" || from.Name == "syscall" && !strings.HasPrefix(f.Sel.Name, "SIG") || from.Name == "exec" && (f.Sel.Name == "Cmd" || f.Sel.Name == "Command")) {
					t.Errorf("%s starts a program with %s.%s", path, from.Name, f.Sel.Name)
				}
				if from != nil && from.Name == "exec" && f.Sel.Name == "CommandContext" {
					named++
				}
			}
			if call, ok := n.(*ast.CallExpr); ok {
				f, _ := call.Fun.(*ast.SelectorExpr)
				if f == nil || f.Sel.Name != "CommandContext" {
					return true
				}
				runs++
				if lit, ok := call.Args[1].(*ast.BasicLit); !ok || lit.Value != `"gh"` {
					t.Errorf("%s runs something other than gh", path)
				}
			}
			return true
		})
	}
	if runs != 1 || named != 1 {
		t.Errorf("found %d places that run a program, and %d that name the way to, want 1", runs, named)
	}
}

func sources(t *testing.T, dirs ...string) map[string]string {
	t.Helper()
	all := map[string]string{}
	for _, dir := range dirs {
		files, err := filepath.Glob(filepath.Join(dir, "*.go"))
		if err != nil || len(files) == 0 {
			t.Fatalf("no Go files in %s: %v", dir, err)
		}
		for _, f := range files {
			raw, err := os.ReadFile(f)
			if err != nil {
				t.Fatal(err)
			}
			all[filepath.ToSlash(f)] = string(raw)
		}
	}
	return all
}
