package guardhook

import (
	"path/filepath"
	"strings"
	"testing"

	"github.com/alexherrero/agentm/daemon/internal/hookgolden"
)

func TestTheGuardGoldens(t *testing.T) {
	hookgolden.Run(t, GuardHook, "vault-worktree-guard", hookgolden.Options{Cases: 34})
}

func TestTheVerifyGoldens(t *testing.T) {
	// The Python ran every project's check. The Go hook runs the listed ones', so
	// each case's projects are listed first; verify_test.go has the ones that are not.
	hookgolden.Run(t, VerifyHook, "verify-dispatch", hookgolden.Options{Cases: 17, Prepare: func(t *testing.T, root string) {
		var projects []string
		for rel := range hookgolden.FilesUnder(t, root) {
			if folder, ok := strings.CutSuffix(rel, "/.harness/verify.sh"); ok {
				projects = append(projects, filepath.Join(root, folder))
			}
		}
		list(t, filepath.Join(root, "home"), projects...)
	}})
}
