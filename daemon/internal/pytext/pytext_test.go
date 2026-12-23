package pytext

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
)

// Every expectation here is what Python 3 prints for the same call.

func TestText(t *testing.T) {
	if got := Fold(" a\t b\u00a0c\x1cd\n"); got != "a b c d" {
		t.Errorf("Fold: %q", got)
	}
	if got := Strip("\x1f a \u2003"); got != "a" {
		t.Errorf("Strip: %q", got)
	}
	if Len("é→😀") != 3 || Head("é→😀", 2) != "é→" || Head("ab", 9) != "ab" || Head("ab", 0) != "" || Head("ab", -1) != "" {
		t.Error("Len and Head count characters")
	}
	if got := strings.Join(SplitLines("a\r\nb\rc\x0bd\u2028e\u0085f\n"), "|"); got != "a|b|c|d|e|f" {
		t.Errorf("SplitLines: %q", got)
	}
	if got := len(SplitLines("")); got != 0 {
		t.Errorf("SplitLines of nothing: %d lines", got)
	}
	for in, want := range map[int]string{0: "0", 999: "999", 1000: "1,000", 1234567: "1,234,567", -1000: "-1,000", -999: "-999"} {
		if got := Comma(in); got != want {
			t.Errorf("Comma(%d) = %s, want %s", in, got, want)
		}
	}
}

func TestInt(t *testing.T) {
	for in, want := range map[string]int{"5": 5, " +5 ": 5, "-7": -7, "1_000": 1000, "007": 7} {
		if got, ok := Int(in); !ok || got != want {
			t.Errorf("Int(%q) = %d, %v", in, got, ok)
		}
	}
	for _, in := range []string{"", "5.0", "0x10", "_1", "1__0", "five", "1 2"} {
		if _, ok := Int(in); ok {
			t.Errorf("Int(%q) read a number", in)
		}
	}
}

func TestReadText(t *testing.T) {
	path := filepath.Join(t.TempDir(), "f")
	put := func(b string) {
		if err := os.WriteFile(path, []byte(b), 0o644); err != nil {
			t.Fatal(err)
		}
	}
	put("a\r\nb\rc")
	if got, err := ReadText(path); err != nil || got != "a\nb\nc" {
		t.Errorf("%q, %v", got, err)
	}
	put("\xff")
	if _, err := ReadText(path); err != ErrNotUTF8 {
		t.Errorf("bytes that are not text: %v", err)
	}
}

func TestDumps(t *testing.T) {
	v, err := Loads([]byte(`{"b": [1, 2.50, true, null], "a": {"\u00e9": "\u2028<&>/\ud83d\ude00\u007f\u0001"}, "c": {}, "d": [], "n": 1e400}`))
	if err != nil {
		t.Fatal(err)
	}
	line := `{"a": {"\u00e9": "\u2028<&>/\ud83d\ude00\u007f\u0001"}, "b": [1, 2.50, true, null], "c": {}, "d": [], "n": 1e400}`
	if got := Dumps(v, 0); got != line {
		t.Errorf("got  %s\nwant %s", got, line)
	}
	if got, want := Dumps(map[string]any{"x": []any{1, "q\"\\\n\t"}, "y": map[string]any{}}, 2),
		"{\n  \"x\": [\n    1,\n    \"q\\\"\\\\\\n\\t\"\n  ],\n  \"y\": {}\n}"; got != want {
		t.Errorf("got\n%s\nwant\n%s", got, want)
	}
	for f, want := range map[float64]string{1: "1.0", 0: "0.0", 0.1: "0.1", 1781524800.25: "1781524800.25",
		1e15: "1000000000000000.0", 1e16: "1e+16", 0.0001: "0.0001", 0.00001: "1e-05", -2.5: "-2.5"} {
		if got := Float(f); got != want {
			t.Errorf("Float: %s, want %s", got, want)
		}
	}
	for _, bad := range []string{"", "{} {}", "{", "[1] x"} {
		if _, err := Loads([]byte(bad)); err == nil {
			t.Errorf("Loads read %q", bad)
		}
	}
}

func TestLower(t *testing.T) {
	if got := Lower("ABC \u0130 \u00c9 \u212a"); got != "abc i\u0307 \u00e9 k" {
		t.Errorf("%q", got)
	}
}

// Each stand-in is what Python's \w, \d and \s take the character for.
func TestASCIIWords(t *testing.T) {
	for in, want := range map[string]string{
		"plain text-9_":               "plain text-9_",
		"a\nb\tc\x1fd":                "a b c d",
		"a\u00a0b\u3000c\u2028d":      "a b c d",
		"\u00e9\u4eca\u0130":          "___",
		"\u00bd\u00b2\u2167":          "___", // a half, a squared, a Roman eight
		"\uff12\u0663\u096f":          "239",
		string(rune(0x1d7ec)):         "0", // a mathematical zero, past the first plane
		"\u201cq\u201d \u2014 \u0301": "\u201cq\u201d \u2014 \u0301",
	} {
		if got := ASCIIWords(in); got != want {
			t.Errorf("%q: %q, want %q", in, got, want)
		}
	}
}
