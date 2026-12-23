package planhook

import (
	"testing"
	"time"

	"github.com/alexherrero/agentm/daemon/internal/hookgolden"
)

// A limit no machine misses, so a slow one does not change an answer.
const unhurried = time.Minute

func TestTheContextGoldens(t *testing.T) {
	hookgolden.Run(t, ContextHook(unhurried), "harness-context-session-start", hookgolden.Options{Cases: 22})
}

func TestTheBriefGoldens(t *testing.T) {
	hookgolden.Run(t, BriefHook(unhurried), "project-brief-session-start", hookgolden.Options{Cases: 17})
}

func TestTheCompactionMarkerGoldens(t *testing.T) {
	hookgolden.Run(t, MarkerHook(unhurried), "compaction-marker", hookgolden.Options{Cases: 11})
}

func TestTheCompactionReanchorGoldens(t *testing.T) {
	hookgolden.Run(t, ReanchorHook(unhurried), "compaction-reanchor", hookgolden.Options{Cases: 9})
}
