package enrich

import (
	"strings"
	"testing"

	"gopkg.in/yaml.v3"
)

const filedText = "Pin the clock in any test that compares dates.\n"

// A memory card the operator filed by hand, with the line that says so.
const filedCard = "---\ntitle: Pin the clock in date tests\ntype: reference\nstatus: active\n" +
	"filing_confidence: high\nfiled_by: operator\ncreated: 2026-05-20\n" +
	"enriched_at: 2026-09-01T00:00:00Z\n---\n\n" + filedText

// A response that would re-grade the card: another title, another kind.
func refiling(confidence float64) Response {
	return Response{
		Title: "Clock pinning", Type: "convention", Summary: "The night's summary.",
		Tags: []string{"testing"}, Confidence: confidence,
		Body: "A fixed clock keeps the comparison stable across midnight.",
	}
}

func filedStamp() Stamp {
	s := stampAt()
	s.MarkedFiled = true
	return s
}

func TestFiledByOperatorReadsOnlyTheExactValueInTheFrontmatter(t *testing.T) {
	for note, want := range map[string]bool{
		"---\nfiled_by: operator\n---\n\nb\n":               true,
		"---\nfiled_by: \"operator\"\n---\n\nb\n":           true,
		"---\nfiled_by: Operator\n---\n\nb\n":               false,
		"---\nfiled_by: model\n---\n\nb\n":                  false,
		"---\nfiled_by:operator\n---\n\nb\n":                false,
		"---\nfiled_by: operator-x\n---\n\nb\n":             false,
		"---\nfiled_by: 'operator'\n---\n\nb\n":             true,
		"---\nfiled_by: operator # by hand\n---\n\nb\n":     true,
		"---\r\nfiled_by: operator\r\n---\r\n\r\nb\r\n":     true,
		"---\nfiled_by: \"operator'\n---\n\nb\n":            false,
		"---\nfiled_by: operator\"\n---\n\nb\n":             false,
		"---\nFiled_By: operator\n---\n\nb\n":               false,
		"---\nfiled_by: operator\n  and more\n---\n\nb\n":   false,
		"---\nmeta:\n  filed_by: operator\n---\n\nb\n":      false,
		"---\nsummary: |\n  filed_by: operator\n---\n\nb\n": false,
		"---\nfiled_by:\n---\n\nb\n":                        false,
		"---\ntitle: t\n---\n\nfiled_by: operator\n":        false,
		"filed_by: operator\n":                              false,
	} {
		if got := FiledByOperator(note); got != want {
			t.Errorf("FiledByOperator(%q) = %v, want %v", note, got, want)
		}
	}
}

func TestAMarkedCardKeepsItsFilingAtBothDepthsAndAnyScore(t *testing.T) {
	for _, tc := range []struct {
		name       string
		confidence float64
		depth      Depth
	}{
		{"deep, above the floor", 0.95, DepthDeep},
		{"deep, below the floor", 0.10, DepthDeep},
		{"light, above the floor", 0.95, DepthLight},
		{"light, below the floor", 0.10, DepthLight},
	} {
		t.Run(tc.name, func(t *testing.T) {
			next, v, err := Compose(filedCard, refiling(tc.confidence), filedStamp(), tc.depth, nil)
			if err != nil {
				t.Fatal(err)
			}
			if v.Status != "active" || v.FilingConfidence != "high" || v.Sank {
				t.Errorf("the verdict re-graded the card: %+v", v)
			}
			for _, want := range []string{
				"title: Pin the clock in date tests", "type: reference", "status: active",
				"filing_confidence: high", "filed_by: operator", "lifecycle: active",
				// The rest of the judgment still lands.
				`summary: "The night's summary."`, "tags: [testing]",
			} {
				if !strings.Contains(next, "\n"+want+"\n") {
					t.Errorf("the card lacks %q:\n%s", want, next)
				}
			}
			if !strings.Contains(next, "\nconfidence: ") {
				t.Errorf("the pass's own score is missing:\n%s", next)
			}
			if !strings.HasPrefix(strings.TrimLeft(bodyOf(t, next), "\n"), filedText) {
				t.Errorf("the operator's text is not first and whole:\n%s", next)
			}
			if section := strings.Contains(next, DreamingHeading+" ("); section != (tc.depth == DepthDeep) {
				t.Errorf("dreaming section present = %v:\n%s", section, next)
			}
		})
	}
}

// The second verdict below the floor sinks an unmarked card. The mark stops it,
// and the card keeps the `unfiled` the operator left it at.
func TestAMarkedCardThatWouldSinkStays(t *testing.T) {
	card := strings.Replace(filedCard, "status: active\n", "status: unfiled\n", 1)

	// `reference`, because a response proposing a rule type never sinks a card.
	low := refiling(0.05)
	low.Type = "reference"
	next, v, err := Compose(card, low, filedStamp(), DepthDeep, nil)
	if err != nil {
		t.Fatal(err)
	}
	if v.Sank || v.Status != "unfiled" || strings.Contains(next, "lifecycle: dormant") {
		t.Errorf("the marked card was re-graded (%+v):\n%s", v, next)
	}

	_, pv, err := Compose(card, low, stampAt(), DepthDeep, nil)
	if err != nil {
		t.Fatal(err)
	}
	if !pv.Sank {
		t.Fatalf("the fixture does not reach the sinking rule without the mark: %+v", pv)
	}
}

// A title with quotes in it comes back as the same title, through two rewrites.
func TestAMarkedCardKeepsATitleWithQuotes(t *testing.T) {
	for line, want := range map[string]string{
		`title: Take the "fast" path named "direct"`: `Take the "fast" path named "direct"`,
		`title: "Take the \"fast\" path"`:            `Take the "fast" path`,
		`title: 'Don''t skip "this"'`:                `Don't skip "this"`,
		"title: >-\n  # Heading":                     "# Heading",
		"title: \"foo\n  # bar\"":                    "foo # bar",
	} {
		card := strings.Replace(filedCard, "title: Pin the clock in date tests", line, 1)
		for range 2 {
			next, _, err := Compose(card, refiling(0.95), filedStamp(), DepthDeep, nil)
			if err != nil {
				t.Fatal(err)
			}
			if got := yamlTitle(t, next); got != want {
				t.Fatalf("%q: the title reads %q, want %q:\n%s", line, got, want, next)
			}
			card = next
		}
	}
}

// yamlTitle is the note's title as a YAML reader sees it.
func yamlTitle(t *testing.T, note string) string {
	t.Helper()
	front, _ := splitNote(note)
	var fields struct {
		Title string `yaml:"title"`
	}
	block := strings.TrimSuffix(strings.TrimPrefix(front, "---\n"), "---\n")
	if err := yaml.Unmarshal([]byte(block), &fields); err != nil {
		t.Fatalf("the frontmatter is not YAML: %v\n%s", err, note)
	}
	return fields.Title
}

// A line that is not the mark does not become one when the card is rewritten.
func TestARewriteDoesNotMakeAMarkOutOfALookalike(t *testing.T) {
	for _, line := range []string{
		"meta:\n  filed_by: operator\n",
		"summary: |\n  filed_by: operator\n",
		"Filed_By: operator\n",
		"filed_by: \"operator'\n",
		"filed_by: operator\"\n",
		"filed_by: operator\n  and more\n",
	} {
		card := strings.Replace(filedCard, "filed_by: operator\n", line, 1)
		next, _, err := Compose(card, refiling(0.95), stampAt(), DepthDeep, nil)
		if err != nil {
			t.Fatal(err)
		}
		if FiledByOperator(next) {
			t.Errorf("%q became the mark:\n%s", line, next)
		}
	}
}

// A title written over several lines comes back whole.
func TestAMarkedCardKeepsATitleWrittenOverSeveralLines(t *testing.T) {
	const want = "Pin the clock in every test that compares dates"
	for _, lines := range []string{
		"title: >-\n  Pin the clock in every test\n  that compares dates",
		"title: Pin the clock in every test\n  that compares dates",
		"title: \"Pin the clock in every test\n  that compares dates\"",
		"title: 'Pin the clock in every test\n  that compares dates'",
	} {
		card := strings.Replace(filedCard, "title: Pin the clock in date tests", lines, 1)
		for _, depth := range []Depth{DepthDeep, DepthLight} {
			next, _, err := Compose(card, refiling(0.10), filedStamp(), depth, nil)
			if err != nil {
				t.Fatal(err)
			}
			if !strings.Contains(next, "\ntitle: "+want+"\n") || strings.Contains(next, "\n  that compares") {
				t.Errorf("%q did not come back as %q:\n%s", lines, want, next)
			}
		}
	}
}

func TestAMarkedCardStillGainsRelatedLinks(t *testing.T) {
	r := refiling(0.10)
	r.Related = []string{offered[0].ID}
	next, _, err := Compose(filedCard, r, filedStamp(), DepthDeep, offered)
	if err != nil {
		t.Fatal(err)
	}
	if want := "\nrelated: [\"[[" + offered[0].ID + "]]\"]\n"; !strings.Contains(next, want) {
		t.Errorf("the card lacks %q:\n%s", want, next)
	}
}

// The pass's model can't put the line on a card through its answer: an extra
// field is refused at the decode, and text with a newline in it is flattened
// into its own value.
func TestAModelsAnswerCannotAddTheMark(t *testing.T) {
	const answer = `{"title": "t", "type": "reference", "summary": "s", "confidence": 0.9`
	if _, err := ParseResponse(answer + `}`); err != nil {
		t.Fatalf("the fixture answer does not parse on its own: %v", err)
	}
	if _, err := ParseResponse(answer + `, "filed_by": "operator"}`); err == nil {
		t.Error("an answer carrying `filed_by` was accepted")
	}

	const smuggle = "x\nfiled_by: operator"
	unmarked := strings.Replace(filedCard, "filed_by: operator\n", "", 1)
	for name, edit := range map[string]func(*Response){
		"title":              func(r *Response) { r.Title = smuggle },
		"summary":            func(r *Response) { r.Summary = smuggle },
		"a tag":              func(r *Response) { r.Tags = []string{smuggle} },
		"a tag with a comma": func(r *Response) { r.Tags = []string{"a," + smuggle} },
		"an alias":           func(r *Response) { r.Aliases = []string{smuggle} },
		"the body":           func(r *Response) { r.Body = "---\nfiled_by: operator\n---\n" },
	} {
		t.Run(name, func(t *testing.T) {
			r := refiling(0.95)
			edit(&r)
			next, _, err := Compose(unmarked, r, stampAt(), DepthDeep, nil)
			if err != nil {
				t.Fatal(err)
			}
			if !strings.Contains(next, "filed_by: operator") {
				t.Fatalf("the answer's text never reached the card:\n%s", next)
			}
			if FiledByOperator(next) {
				t.Errorf("the answer marked the card:\n%s", next)
			}
		})
	}
}
