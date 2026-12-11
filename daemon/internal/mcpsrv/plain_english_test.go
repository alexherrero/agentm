package mcpsrv

import (
	"strings"
	"testing"

	"github.com/alexherrero/agentm/daemon/internal/style"
)

// An agent saving a card mid-conversation writes every word of it, so the
// capture tool's own description carries the plain-English definition.
func TestTheCaptureToolAsksForPlainEnglish(t *testing.T) {
	for _, spec := range toolSpecs(nil) {
		if spec["name"] != "memory_capture" {
			continue
		}
		d, _ := spec["description"].(string)
		if !strings.Contains(d, style.PlainEnglish()) {
			t.Error("memory_capture's description does not carry the plain-English definition")
		}
		return
	}
	t.Fatal("memory_capture is not in the tool list")
}
