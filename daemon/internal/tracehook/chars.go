package tracehook

import (
	"regexp"
	"strings"
	"unicode"
	"unicode/utf8"

	"github.com/alexherrero/agentm/daemon/internal/pytext"
)

// chars is a text as Python's re reads it: by the character, with the letters,
// digits and spaces of every script. Go's patterns know ASCII only, so they run
// over a stand-in that has one ASCII byte for each character, and a match's
// place in the stand-in is its place in the text.
type chars struct {
	r  []rune
	in string
}

func charsOf(s string) chars {
	r := []rune(s)
	b := make([]byte, len(r))
	for i, c := range r {
		b[i] = standIn(c)
	}
	return chars{r, string(b)}
}

// The characters past ASCII that a pattern here names.
const (
	apostrophe = 0x02 // ’
	dash       = 0x03 // —
	ellipsis   = 0x04 // …
	other      = 0x01 // whatever no pattern names
)

func standIn(c rune) byte {
	switch {
	case c == '\n' || c >= 0x20 && c < 0x7f:
		return byte(c)
	case pytext.IsSpace(c):
		return '\t' // what \s takes, and a plain space in a pattern does not
	case c == '’':
		return apostrophe
	case c == '—':
		return dash
	case c == '…':
		return ellipsis
	// Python ignoring case reads these four as i, s and k.
	case c == 0x130 || c == 0x131:
		return 'i'
	case c == 0x17f:
		return 's'
	case c == 0x212a:
		return 'k'
	case c >= 0x80 && (unicode.IsLetter(c) || unicode.IsNumber(c)):
		return '_' // part of a word, and named by no pattern
	}
	return other
}

func (t chars) len() int { return len(t.r) }

func (t chars) slice(lo, hi int) string { return string(t.r[lo:hi]) }

// blanked is the text with a space where each match was.
func (t chars) blanked(re *regexp.Regexp) chars {
	found := re.FindAllStringIndex(t.in, -1)
	if found == nil {
		return t
	}
	var r []rune
	var in strings.Builder
	at := 0
	for _, m := range found {
		r = append(append(r, t.r[at:m[0]]...), ' ')
		in.WriteString(t.in[at:m[0]] + " ")
		at = m[1]
	}
	return chars{append(r, t.r[at:]...), in.String() + t.in[at:]}
}

func (t chars) stripped() chars {
	lo, hi := 0, len(t.r)
	for lo < hi && pytext.IsSpace(t.r[lo]) {
		lo++
	}
	for hi > lo && pytext.IsSpace(t.r[hi-1]) {
		hi--
	}
	return chars{t.r[lo:hi], t.in[lo:hi]}
}

// at is s.find(sub), in characters.
func at(s, sub string) int {
	i := strings.Index(s, sub)
	if i < 0 {
		return -1
	}
	return utf8.RuneCountInString(s[:i])
}

// ci is a pattern that ignores case, over a stand-in.
func ci(p string) *regexp.Regexp { return regexp.MustCompile("(?i)" + p) }

func matches(re *regexp.Regexp, s string) bool { return re.MatchString(charsOf(s).in) }

// fold is a text's letters and digits in lower case, with one space for every
// other run: the same words however they are set out. The idea judge and the
// promote job read a trace by the same rule (reflect.fold).
func fold(s string) string {
	var b strings.Builder
	space := false
	for _, r := range pytext.Lower(s) {
		if unicode.IsLetter(r) || unicode.IsDigit(r) {
			b.WriteRune(r)
			space = false
		} else if !space && b.Len() > 0 {
			b.WriteByte(' ')
			space = true
		}
	}
	return pytext.Strip(b.String())
}
