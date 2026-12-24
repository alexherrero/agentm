package alwaysload

import (
	"path/filepath"
	"regexp"
	"strings"
)

// TokenLike is a run shaped like a key. Python's \b knows letters past ASCII
// and Go's does not, so a run right after an accented letter is redacted here
// and was not there; the difference only ever hides more.
var TokenLike = regexp.MustCompile(`\b(?:ghp_|gho_|ghs_|github_pat_|glpat-|sk-|xox[a-z]-|AKIA|AIza)[A-Za-z0-9_\-]{8,}` +
	`|\b[A-Za-z0-9+/_\-]{32,}={0,2}`)

// keyLike is TokenLike without the long runs that hold a "/" or a "-", which are
// mostly paths and file names.
var keyLike = regexp.MustCompile(`\b(?:ghp_|gho_|ghs_|github_pat_|glpat-|sk-|xox[a-z]-|AKIA|AIza)[A-Za-z0-9_\-]{8,}` +
	`|\b[A-Za-z0-9+_]{32,}={0,2}`)

var afterSlash = regexp.MustCompile(`/?(?:` + TokenLike.String() + `)`)

// RedactKeys takes the keys out of a text that has to keep its paths. A long
// run with a "/" or a "-" goes only when it mixes capitals, small letters and
// digits, as a random key does, and no "/" comes before it, as one does before a
// path. It is a second guard: the note's own rule is that it holds no values.
func RedactKeys(s string) string {
	return afterSlash.ReplaceAllStringFunc(s, func(run string) string {
		if run[0] != '/' && strings.ContainsAny(run, "ABCDEFGHIJKLMNOPQRSTUVWXYZ") && strings.ContainsAny(run, "abcdefghijklmnopqrstuvwxyz") &&
			strings.ContainsAny(run, "0123456789") {
			return "[redacted]"
		}
		return keyLike.ReplaceAllLiteralString(run, "[redacted]")
	})
}

// IsSecurityNote is whether this is the note whose text goes through RedactKeys
// before a model sees it: it names where secrets are kept, so a stray one is
// likeliest there.
func IsSecurityNote(name string) bool { return slugOf(name) == DigestSlug }

func slugOf(name string) string { return strings.TrimSuffix(filepath.Base(name), ".md") }
