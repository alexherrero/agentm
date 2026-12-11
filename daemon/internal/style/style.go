// Package style holds the writing rules every model-written card follows.
//
// PlainEnglish is the one definition of plain English for memory cards. Its
// source is harness/skills/memory/plain-english.md, which ships in the release
// and which the Python writers read directly. The memory service ships without
// the repo's text files, so it carries this byte-identical copy, built in;
// scripts/check-vendored-parity.sh (mode plain-english) fails when the two
// differ. Edit the source, then copy it here.
//
// Enrichment folds this text into its prompt hash, so an edit to it re-owes
// every stamped card the deep pass, as any change to enrichment's wording does.
package style

import (
	_ "embed"
	"strings"
)

//go:embed plain-english.md
var plainEnglish string

// PlainEnglish is the definition, without its trailing newline.
func PlainEnglish() string { return strings.TrimSpace(plainEnglish) }
