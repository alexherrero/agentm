package tracehook

import (
	"testing"

	"github.com/alexherrero/agentm/daemon/internal/hookgolden"
)

func TestTheStopGoldens(t *testing.T) {
	hookgolden.Run(t, StopHook, "memory-reflect-stop", hookgolden.Options{Cases: 13})
}

func TestTheNoteGoldens(t *testing.T) {
	hookgolden.Run(t, NoteHook, "memory-automemory-note", hookgolden.Options{Cases: 10})
}
