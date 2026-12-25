package main

import (
	"errors"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

// One command allows a project, one stops it and one shows the list.
func TestSaveCheckAllowsRemovesAndLists(t *testing.T) {
	root, err := filepath.EvalSymlinks(t.TempDir())
	if err != nil {
		t.Fatal(err)
	}
	t.Setenv("AGENTM_STATE_DIR", filepath.Join(root, "state"))
	proj := filepath.Join(root, "proj")
	if err := os.MkdirAll(filepath.Join(proj, ".harness"), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(proj, ".harness", "verify.sh"), []byte("echo ran\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	for i, c := range []struct {
		args string
		says string
		code int // 1 is a refusal, 2 a request that makes no sense
	}{
		{"list", "", 0},
		{"remove PROJ", "", 1},
		{"allow PROJ", "allowed: PROJ ", 0},
		{"allow PROJ", "PROJ was allowed already", 0},
		{"list", "PROJ\n", 0},
		{"allow PROJ/none", "", 1},
		{"remove PROJ", "removed: PROJ ", 0},
		{"list", "", 0},
		{"", "", 2}, {"allow", "", 2}, {"allow PROJ PROJ", "", 2}, {"list PROJ", "", 2}, {"add PROJ", "", 2},
	} {
		var out strings.Builder
		var args []string
		for _, a := range strings.Fields(c.args) {
			args = append(args, strings.ReplaceAll(a, "PROJ", proj))
		}
		err := cmdSaveCheck(args, &out)
		code := 0
		if err != nil {
			code = 1
			if exit := (*exitError)(nil); errors.As(err, &exit) {
				code = exit.code
			}
		}
		want := strings.ReplaceAll(c.says, "PROJ", proj)
		if code != c.code || !strings.HasPrefix(out.String(), want) || want == "" && out.String() != "" {
			t.Errorf("%d: %q: exit %d (%v), %q; want %d, %q", i, c.args, code, err, out.String(), c.code, want)
		}
	}
}
