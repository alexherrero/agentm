// Package pytext does to text and JSON what Python does, where the difference
// from Go's own reading shows: the session hooks moved here from Python (task
// 214) print the same characters and share their state files with the Python
// scripts that stay.
//
// The unit is the character, as in Python: Len, Head and the callers count
// runes, never bytes.
package pytext

import (
	"errors"
	"os"
	"regexp"
	"strconv"
	"strings"
	"unicode"
	"unicode/utf8"
)

// ErrNotUTF8 is a file ReadText will not read.
var ErrNotUTF8 = errors.New("not UTF-8 text")

// ReadText is Path.read_text(encoding="utf-8"): the file must be UTF-8, and
// every line ending is read as "\n".
func ReadText(path string) (string, error) {
	raw, err := os.ReadFile(path)
	if err != nil {
		return "", err
	}
	if !utf8.Valid(raw) {
		return "", ErrNotUTF8
	}
	return Newlines(string(raw)), nil
}

// Newlines reads "\r\n" and a lone "\r" as "\n", as Python's text mode does.
func Newlines(s string) string {
	return strings.ReplaceAll(strings.ReplaceAll(s, "\r\n", "\n"), "\r", "\n")
}

// IsSpace is str.isspace: Go's plus the four separator controls.
func IsSpace(r rune) bool { return unicode.IsSpace(r) || (r >= 0x1c && r <= 0x1f) }

// Strip is str.strip().
func Strip(s string) string { return strings.TrimFunc(s, IsSpace) }

// Fold is " ".join(s.split()): one line, one space between words.
func Fold(s string) string { return strings.Join(strings.FieldsFunc(s, IsSpace), " ") }

// Lower is s.lower(), in the one case where Go's differs: a dotted capital I
// becomes an i and a combining dot.
func Lower(s string) string { return strings.ToLower(strings.ReplaceAll(s, "\u0130", "i\u0307")) }

// ASCIIWords puts an ASCII stand-in where s has a letter, digit or space past
// ASCII, so that Go's \b, \d and \s find in it what Python's find in s. The
// letter's stand-in is "_", which no pattern here looks for.
func ASCIIWords(s string) string {
	return strings.Map(func(r rune) rune {
		switch {
		case r < 0x80 && !IsSpace(r):
			return r
		case IsSpace(r):
			return ' '
		case unicode.Is(unicode.Nd, r):
			return '0' + digit(r)
		case unicode.IsLetter(r) || unicode.IsNumber(r):
			return '_'
		}
		return r
	}, s)
}

// digit is a decimal digit's value. Unicode lists each script's ten in order.
func digit(r rune) rune {
	for _, t := range unicode.Nd.R16 {
		if lo := rune(t.Lo); r >= lo && r <= rune(t.Hi) {
			return (r - lo) % 10
		}
	}
	for _, t := range unicode.Nd.R32 {
		if lo := rune(t.Lo); r >= lo && r <= rune(t.Hi) {
			return (r - lo) % 10
		}
	}
	return 0
}

// Len is len(s).
func Len(s string) int { return utf8.RuneCountInString(s) }

// Head is s[:n].
func Head(s string, n int) string {
	if n <= 0 {
		return ""
	}
	for i := range s {
		if n == 0 {
			return s[:i]
		}
		n--
	}
	return s
}

// SplitLines is str.splitlines(): every line boundary Python knows, and no
// empty line after a final one.
func SplitLines(s string) []string {
	s = Newlines(s)
	var lines []string
	start := 0
	for i, r := range s {
		switch r {
		case '\n', '\v', '\f', 0x1c, 0x1d, 0x1e, 0x85, 0x2028, 0x2029:
			lines = append(lines, s[start:i])
			start = i + utf8.RuneLen(r)
		}
	}
	if start < len(s) {
		lines = append(lines, s[start:])
	}
	return lines
}

var intShape = regexp.MustCompile(`^[+-]?[0-9]+(_[0-9]+)*$`)

// Int is int(s) for a string of ASCII digits, and false for what int() refuses.
func Int(s string) (int, bool) {
	s = Strip(s)
	if !intShape.MatchString(s) {
		return 0, false
	}
	n, err := strconv.Atoi(strings.ReplaceAll(s, "_", ""))
	return n, err == nil
}

// Comma is f"{n:,}".
func Comma(n int) string {
	s := strconv.Itoa(n)
	sign := ""
	if s[0] == '-' {
		sign, s = "-", s[1:]
	}
	for i := len(s) - 3; i > 0; i -= 3 {
		s = s[:i] + "," + s[i:]
	}
	return sign + s
}
