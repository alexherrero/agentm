package eventwatch

import (
	"go/ast"
	"go/parser"
	"go/token"
	"os"
	"path/filepath"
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
	for path, text := range sources(t) {
		for n, line := range strings.Split(text, "\n") {
			for _, w := range words {
				if w = strings.ReplaceAll(w, "\x00", " "); strings.Contains(strings.ToLower(line), w) {
					t.Errorf("%s:%d says %q", path, n+1, w)
				}
			}
		}
	}
}

// The only program it runs is gh, and nothing else here can reach a network, so no
// check can call a model.
func TestTheOnlyWayOutIsGh(t *testing.T) {
	runs := 0
	for path, text := range sources(t) {
		if strings.HasSuffix(path, "_test.go") {
			continue
		}
		file, err := parser.ParseFile(token.NewFileSet(), path, text, 0)
		if err != nil {
			t.Fatal(err)
		}
		for _, i := range file.Imports {
			name, _ := strconv.Unquote(i.Path.Value)
			if name == "net" || strings.HasPrefix(name, "net/") && name != "net/url" || strings.Contains(name, "llm") ||
				strings.HasPrefix(name, "golang.org/x/") || name == "os/exec" && i.Name != nil {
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
					runs++
				}
			}
			if call, ok := n.(*ast.CallExpr); ok {
				f, _ := call.Fun.(*ast.SelectorExpr)
				if f == nil || f.Sel.Name != "CommandContext" {
					return true
				}
				if lit, ok := call.Args[1].(*ast.BasicLit); !ok || lit.Value != `"gh"` {
					t.Errorf("%s runs something other than gh", path)
				}
			}
			return true
		})
	}
	if runs != 1 {
		t.Errorf("found %d places that run a program, want 1", runs)
	}
}

func sources(t *testing.T) map[string]string {
	t.Helper()
	all := map[string]string{}
	for _, dir := range []string{".", "../../cmd/agentmwatch"} {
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
