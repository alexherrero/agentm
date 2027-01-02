package capture

import (
	"strings"
	"testing"
)

// Every character some reader of a note takes as the end of a line, and the
// Windows pair.
var everyBreak = []string{"\n", "\r", "\r\n", "\v", "\f", "\x1c", "\x1d", "\x1e", "\u0085", "\u2028", "\u2029"}

// splitEveryBreak is a text's lines as Python's splitlines counts them.
func splitEveryBreak(s string) []string {
	for _, b := range everyBreak[3:] {
		s = strings.ReplaceAll(s, b, "\n")
	}
	s = strings.ReplaceAll(strings.ReplaceAll(s, "\r\n", "\n"), "\r", "\n")
	return strings.Split(s, "\n")
}

func headerOf(t *testing.T, note string) string {
	t.Helper()
	front, _, ok := strings.Cut(strings.TrimPrefix(note, "---\n"), "\n---\n")
	if !ok {
		t.Fatalf("no frontmatter:\n%q", note)
	}
	return front
}

// callerFields are the fields a caller can fill in with words of its own, and
// those checked against a fixed list, which refuse what they don't know.
var callerFields = map[string]struct {
	value string
	set   func(*Request, string)
}{
	"title":          {"alpha", func(r *Request, v string) { r.Title = v }},
	"summary":        {"alpha", func(r *Request, v string) { r.Summary = v }},
	"why":            {"alpha", func(r *Request, v string) { r.Why = v }},
	"project":        {"alpha", func(r *Request, v string) { r.Project = v }},
	"task":           {"alpha", func(r *Request, v string) { r.Task = v }},
	"instructions":   {"alpha", func(r *Request, v string) { r.Instructions = v }},
	"source":         {"alpha", func(r *Request, v string) { r.Source = v }},
	"source_id":      {"gmail:alpha", func(r *Request, v string) { r.SourceID = v }},
	"source_url":     {"https://example.com/alpha", func(r *Request, v string) { r.SourceURL = v }},
	"source_hash":    {"alpha", func(r *Request, v string) { r.SourceHash = v }},
	"source_version": {"alpha", func(r *Request, v string) { r.SourceVersion = v }},
	"tags":           {"alpha", func(r *Request, v string) { r.Tags = []string{v} }},
	"aliases":        {"alpha", func(r *Request, v string) { r.Aliases = []string{v} }},
	"related":        {"alpha", func(r *Request, v string) { r.Related = []string{v} }},
	"type":           {"fix", func(r *Request, v string) { r.Type = v }},
	"status":         {"unfiled", func(r *Request, v string) { r.Status = v }},
	"space":          {"memory", func(r *Request, v string) { r.Space = v }},
}

// checked are the fields held to a fixed list: only these may be refused.
var checked = map[string]bool{"type": true, "status": true, "space": true}

// foundBy are the fields an update finds its card by, so the first save carries
// them too. Every other field first appears on the update.
var foundBy = map[string]bool{"title": true, "source_id": true, "source_url": true}

// savedFront captures the request, then again when update is set, and returns
// the card's frontmatter, or false when a checked field is refused.
func savedFront(t *testing.T, field, value string, update bool) (string, bool) {
	t.Helper()
	cp := newHarness(t)
	req := Request{Text: "The first reading.", Title: "The page", Type: "fix", SourceURL: "https://example.com/p"}
	first := req
	if !update || foundBy[field] {
		callerFields[field].set(&first, value)
	}
	callerFields[field].set(&req, value)
	refused := func(err error) (string, bool) {
		t.Helper()
		if !checked[field] {
			t.Fatalf("%q was refused: %v", value, err)
		}
		return "", false
	}
	res, err := cp.Do(first)
	if err != nil {
		return refused(err)
	}
	if update {
		req.Text = "Read again."
		again, err := cp.Do(req)
		if err != nil {
			return refused(err)
		}
		if !again.Updated || again.Path != res.Path {
			t.Errorf("%q: the second save did not find the card: %+v", value, again)
		}
		res = again
	}
	return headerOf(t, readNote(t, cp, res.Path)), true
}

// One value holds every line break, so one save per field covers them all, and a
// single character that gets through adds a line.
func TestNoFieldACallerFillsInCanAddALineToACard(t *testing.T) {
	row := strings.Join(everyBreak, "")
	for field, f := range callerFields {
		t.Run(field, func(t *testing.T) {
			middle, plainMiddle := f.value, f.value
			for _, brk := range everyBreak {
				middle += brk + "planted: yes"
				plainMiddle += " planted: yes"
			}
			for where, c := range map[string]struct{ broken, clean string }{
				"in the middle":    {middle, plainMiddle},
				"at the end":       {f.value + row, f.value},
				"twice at the end": {f.value + row + row, f.value},
			} {
				for _, update := range []bool{false, true} {
					got, ok := savedFront(t, field, c.broken, update)
					if !ok {
						continue // a checked field refused it, and nothing was written
					}
					// A list checked field refuses the planted words, so its
					// plain value is the card to compare with.
					want, plain := savedFront(t, field, c.clean, update)
					if !plain {
						want, _ = savedFront(t, field, f.value, update)
					}
					if g, w := len(splitEveryBreak(got)), len(splitEveryBreak(want)); g != w {
						t.Errorf("%s, update %v: %d lines, want %d:\n%q", where, update, g, w, got)
					}
					for _, line := range append(strings.Split(got, "\n"), splitEveryBreak(got)...) {
						if strings.HasPrefix(line, "planted") {
							t.Errorf("%s, update %v: a planted field:\n%q", where, update, got)
							break
						}
					}
				}
			}
		})
	}
}

// A line break at a related link's end leaves no space inside the brackets.
func TestARelatedLinkKeepsNoSpaceFromALineBreak(t *testing.T) {
	got, ok := savedFront(t, "related", "alpha\u2028", false)
	if !ok || !strings.Contains(got, `related: ["[[alpha]]"]`) {
		t.Errorf("%v %q", ok, got)
	}
}
