package crystallize

import (
	"strings"
	"testing"
	"time"

	"github.com/alexherrero/agentm/daemon/internal/style"
)

// A weekly opinion and an arc's synthesis are written whole by the model, so
// both prompts carry the plain-English definition.
func TestBothOpinionPromptsAskForPlainEnglish(t *testing.T) {
	c := Cluster{Subject: "printer", Sources: []Source{
		{Rel: "a.md", Kind: "card", Text: "The printer drops jobs sent over Wi-Fi."},
		{Rel: "b.md", Kind: "card", Text: "Printing over a cable works every time."},
	}}
	if !strings.Contains(Prompt(c), style.PlainEnglish()) {
		t.Error("the recurrence prompt does not carry the plain-English definition")
	}
	c.Arc = "garden-shed"
	if !strings.Contains(arcPrompt(c, time.Date(2026, 1, 2, 0, 0, 0, 0, time.UTC)), style.PlainEnglish()) {
		t.Error("the arc prompt does not carry the plain-English definition")
	}
}
