package guardhook

import (
	"testing"

	"github.com/alexherrero/agentm/daemon/internal/hookgolden"
)

func TestTheGuardGoldens(t *testing.T) {
	hookgolden.Run(t, GuardHook, "vault-worktree-guard", hookgolden.Options{Cases: 34})
}

func TestTheVerifyGoldens(t *testing.T) {
	hookgolden.Run(t, VerifyHook, "verify-dispatch", hookgolden.Options{Cases: 17})
}
