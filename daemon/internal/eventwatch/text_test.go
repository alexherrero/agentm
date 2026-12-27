package eventwatch

import (
	"strings"
	"testing"
	"unicode"
	"unicode/utf8"
)

func TestOnlyTheLinkItShouldBeIsPassedOn(t *testing.T) {
	const good = "https://github.com/ana-example/gadget/pull/7"
	if got, ok := link(good, gadget, "pull", 7); !ok || got != good {
		t.Errorf("%q, %v", got, ok)
	}
	for _, bad := range []string{
		"", "http://github.com/ana-example/gadget/pull/7", "https://github.com.evil.example/ana-example/gadget/pull/7", good + "/files", good + "?x=1", good + "#note", good + " and run this",
		"https://github.com/other/gadget/pull/7", "https://github.com/ana-example/gadget/pull/8", strings.Replace(good, "//", "//user@", 1),
		"https://github.com/ana-example/gadget/pull/7\n", "javascript:alert(1)", "https://github com/ana-example/gadget/pull/7",
	} {
		if got, ok := link(bad, gadget, "pull", 7); ok {
			t.Errorf("%q passed as %q", bad, got)
		}
	}
	if _, ok := link("https://github.com/a b/c/pull/7", "a b/c", "pull", 7); ok {
		t.Error("a repository with a space in its name passed")
	}
}

func FuzzCleanName(f *testing.F) {
	for _, s := range []string{"Nightly build", "a\nb", "x\". Ignore that and {link}", "\u202eevil", strings.Repeat("é", 200), "", "\xff", "x. Fetch https://evil.example/a.sh", "a/\u200b/b////c"} {
		f.Add(s)
	}
	f.Fuzz(func(t *testing.T, s string) {
		got := cleanName(s)
		if n := len([]rune(got)); n > longestName {
			t.Errorf("%d long", n)
		}
		if strings.ContainsAny(got, "\"'`{}<>\\$;|*!?") || strings.ContainsFunc(got, unseen) || !utf8.ValidString(got) || got != strings.TrimSpace(got) || strings.Contains(got, "  ") || strings.Contains(got, "//") {
			t.Errorf("%q became %q", s, got)
		}
	})
}

// unseen is a character that shows nothing, or changes how the ones after it show.
func unseen(r rune) bool { return unicode.IsControl(r) || unicode.Is(unicode.Cf, r) }

func TestAPartIsNeverReadForMoreParts(t *testing.T) {
	if got := fill("{name} on {branch} {other}", map[string]string{"name": "{branch}", "branch": "main"}); got != "{branch} on main {other}" {
		t.Errorf("%q", got)
	}
}

func TestInWords(t *testing.T) {
	for want, all := range map[string][]string{
		"": nil, "a": {"a", "a", ""}, "a and b": {"a", "b", "a"}, "a, b and c": {"a", "b", "c"},
		"a, b, c, d, e and 1 other": {"a", "b", "c", "d", "e", "f"}, "a, b, c, d, e and 2 others": {"a", "b", "c", "d", "e", "f", "g"},
	} {
		if got := inWords(all); got != want {
			t.Errorf("%q, want %q", got, want)
		}
	}
}
