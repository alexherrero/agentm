package style

import (
	"strings"
	"testing"
)

// The built-in copy must hold the rules and the examples, not an empty file a
// bad copy left behind: every prompt test below checks for this text, and an
// empty string is contained in everything.
func TestThePlainEnglishTextIsTheWholeDefinition(t *testing.T) {
	got := PlainEnglish()
	for _, want := range []string{
		"Plain English, for every word written into a memory card",
		"The title says what is true or what to do",
		"Leave out conversation ids, commit hashes",
		"Examples, before and after:",
	} {
		if !strings.Contains(got, want) {
			t.Errorf("the built-in definition does not say %q", want)
		}
	}
}
