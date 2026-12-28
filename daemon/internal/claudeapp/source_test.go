package claudeapp

import (
	"go/ast"
	"go/parser"
	"go/token"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"
)

// These are the only programs this package runs, each named where it is run, and no
// shell is one of them. Nothing here changes a setting of Claude Code or of the app.
func TestTheProgramsItRuns(t *testing.T) {
	files, err := filepath.Glob("*.go")
	if err != nil {
		t.Fatal(err)
	}
	var programs []string
	ways := 0
	for _, f := range files {
		if strings.HasSuffix(f, "_test.go") {
			continue
		}
		raw, err := os.ReadFile(f)
		if err != nil {
			t.Fatal(err)
		}
		for _, never := range []string{"crossSessionInbound", "asUser", "\"net", "os.StartProcess", "syscall"} {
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
			for _, arg := range call.Args { // no session is ever opened with a wider mode than its own
				if s, ok := arg.(*ast.BasicLit); ok && strings.Contains(s.Value, "skip-permissions") {
					t.Errorf("%s passes %s", f, s.Value)
				}
			}
			s, ok := call.Fun.(*ast.SelectorExpr)
			if !ok {
				return true
			}
			if x, ok := s.X.(*ast.Ident); ok && x.Name == "exec" && strings.HasPrefix(s.Sel.Name, "Command") {
				ways++
			}
			if x, ok := s.X.(*ast.Ident); ok && x.Name == "a" && s.Sel.Name == "run" {
				lit, ok := call.Args[2].(*ast.BasicLit)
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
	if got := strings.Join(slices.Compact(programs), " "); got != "claude gh open osascript ps" || ways != 1 {
		t.Errorf("runs %s, in %d ways", got, ways)
	}
}
