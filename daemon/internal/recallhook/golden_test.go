package recallhook_test

import (
	"testing"

	"github.com/alexherrero/agentm/daemon/internal/hookgolden"
	"github.com/alexherrero/agentm/daemon/internal/recallhook"
)

func TestTheSessionStartGoldens(t *testing.T) {
	hookgolden.Run(t, recallhook.SessionStartHook, "memory-recall-session-start", hookgolden.Options{Cases: 25})
}
