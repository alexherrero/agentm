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
			if name == "net" || strings.HasPrefix(name, "net/") && name != "net/url" || strings.Contains(name, "llm") {
				t.Errorf("%s imports %s", path, name)
			}
		}
		ast.Inspect(file, func(n ast.Node) bool {
			call, ok := n.(*ast.CallExpr)
			if !ok {
				return true
			}
			f, ok := call.Fun.(*ast.SelectorExpr)
			if !ok {
				return true
			}
			from, _ := f.X.(*ast.Ident)
			if from != nil && from.Name == "os" && f.Sel.Name == "StartProcess" {
				t.Errorf("%s starts a program", path)
			}
			if from == nil || from.Name != "exec" || !slices.Contains([]string{"Command", "CommandContext"}, f.Sel.Name) {
				return true
			}
			runs++
			program := call.Args[len(call.Args)-2]
			if lit, ok := program.(*ast.BasicLit); !ok || lit.Value != `"gh"` {
				t.Errorf("%s runs something other than gh", path)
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
