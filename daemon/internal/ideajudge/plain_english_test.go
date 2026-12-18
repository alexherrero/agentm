package ideajudge

import (
	"strings"
	"testing"

	"github.com/alexherrero/agentm/daemon/internal/style"
)

// A new idea's title is the judge's own words, so its prompt carries the
// plain-English definition.
func TestTheJudgeAsksForAPlainEnglishTitle(t *testing.T) {
	p := Prompt(Remark{Remark: "One day, a bird feeder camera."}, nil)
	if !strings.Contains(p, style.PlainEnglish()) {
		t.Error("the judge's prompt does not carry the plain-English definition")
	}
}
