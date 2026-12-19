package enrich

import (
	"context"
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

// The prompt's shared head is sent as a cache point of its own (task: the
// nightly calls wrote their shared prompt to the cache and never read it
// back). Sent as one string, the only cache point the CLI set fell after the
// card, so no two calls shared one: every night from 10.16.0 read 0 tokens
// from the cache. These tests hold the two things the fix depends on: the
// head is the same for every card, and it reaches the CLI as its own block
// with a cache point after it.

// sentMessage is the user message a stub call received on stdin.
type sentMessage struct {
	Type    string `json:"type"`
	Message struct {
		Role    string `json:"role"`
		Content []struct {
			Type         string `json:"type"`
			Text         string `json:"text"`
			CacheControl *struct {
				Type string `json:"type"`
				TTL  string `json:"ttl"`
			} `json:"cache_control"`
		} `json:"content"`
	} `json:"message"`
}

// captureStdin points the stub's stdin record at a file and returns a reader
// for it.
func captureStdin(t *testing.T) func() sentMessage {
	t.Helper()
	f := filepath.Join(t.TempDir(), "stdin.json")
	t.Setenv("ENRICH_STUB_STDIN_FILE", f)
	return func() sentMessage {
		t.Helper()
		b, err := os.ReadFile(f)
		if err != nil {
			t.Fatalf("the call sent nothing on stdin: %v", err)
		}
		var m sentMessage
		if err := json.Unmarshal(b, &m); err != nil {
			t.Fatalf("stdin is not one stream-json message: %v: %q", err, b)
		}
		return m
	}
}

func twoRequests() (Request, Request) {
	a := Request{Rel: "memory/a.md", Raw: "---\ntitle: a\n---\nThe first card.", Depth: DepthDeep,
		Neighbours: []Neighbour{{ID: "n1", Title: "One", Summary: "first"}}}
	b := Request{Rel: "memory/b.md", Raw: "---\ntitle: b\n---\nA different card altogether.", Depth: DepthLight}
	return a, b
}

// The cut changes nothing the model reads: shared + rest is the prompt, byte
// for byte, so the pass version and every card's key stay where they are.
func TestThePromptsTwoPartsAreThePromptCutInTwo(t *testing.T) {
	types := []string{"decision", "reference"}
	a, b := twoRequests()
	for _, req := range []Request{a, b} {
		shared, rest := BuildPromptParts(req, types, "Ten is a standing rule.")
		if shared+rest != BuildPrompt(req, types, "Ten is a standing rule.") {
			t.Fatalf("shared + rest is not the prompt for %s", req.Rel)
		}
		if strings.Contains(shared, req.Raw) || !strings.Contains(rest, req.Raw) {
			t.Errorf("the card is in the shared head for %s; it must come after the cut", req.Rel)
		}
		if !strings.HasPrefix(rest, "Neighbours") {
			t.Errorf("the rest begins %q; the cut belongs at the first per-card line", rest[:20])
		}
	}
}

// One head for every card of a night, or the cache point buys nothing.
func TestTheSharedHeadIsTheSameForEveryCard(t *testing.T) {
	types := []string{"decision", "reference"}
	a, b := twoRequests()
	sa, ra := BuildPromptParts(a, types, "rubric")
	sb, rb := BuildPromptParts(b, types, "rubric")
	if sa != sb {
		t.Error("two cards produced different shared heads; the second could not read the first's from the cache")
	}
	if ra == rb {
		t.Error("two different cards produced the same rest")
	}
}

// The head reaches the CLI as the first block of one user message, marked as
// a cache point, and the card as a second block after it.
func TestCallSharedSendsTheHeadAsACachePoint(t *testing.T) {
	c := newStubCaller(t, stubOpts{stdout: "answer", inTokens: 10, cacheReadTokens: 7887})
	read := captureStdin(t)

	got, u, err := c.CallSharedUsage(context.Background(), "the shared head\n\n", "the card")
	if err != nil {
		t.Fatalf("CallShared: %v", err)
	}
	if got != "answer" {
		t.Errorf("the answer came back as %q, want the result event's text", got)
	}
	if u.Calls != 1 || u.CacheReadTokens != 7887 {
		t.Errorf("usage %+v; the result event's usage was not read", u)
	}
	m := read()
	if m.Type != "user" || m.Message.Role != "user" || len(m.Message.Content) != 2 {
		t.Fatalf("sent %+v, want one user message of two blocks", m)
	}
	head, card := m.Message.Content[0], m.Message.Content[1]
	if head.Text != "the shared head\n\n" || card.Text != "the card" {
		t.Errorf("blocks %q / %q; they must hold shared and rest exactly", head.Text, card.Text)
	}
	if head.CacheControl == nil || head.CacheControl.Type != "ephemeral" || head.CacheControl.TTL != "1h" {
		t.Errorf("the head carries cache_control %+v, want ephemeral with a one-hour ttl", head.CacheControl)
	}
	if card.CacheControl != nil {
		t.Error("the card carries a cache point; the CLI sets its own after the message")
	}
}

// The shared shape keeps every isolation measure the one-string shape has, and
// the prompt is not left on the command line beside the message.
func TestTheSharedCommandKeepsEveryIsolationMeasure(t *testing.T) {
	c := DefaultCaller("opus")
	shared, err := c.sharedCommand(context.Background(), "HEAD-TEXT", "CARD-TEXT", t.TempDir())
	if err != nil {
		t.Fatal(err)
	}
	plain := c.command(context.Background(), "p", t.TempDir())
	args := strings.Join(shared.Args[1:], " ")
	for _, want := range []string{"-p " + transcriptIsolation, "--settings " + hookIsolation,
		"--strict-mcp-config", "--mcp-config " + mcpIsolation, "--tools  ",
		"--disallowed-tools", "--input-format stream-json", "--output-format stream-json"} {
		if !strings.Contains(args, want) {
			t.Errorf("the shared command lacks %q: %s", want, args)
		}
	}
	if strings.Contains(args, "HEAD-TEXT") || strings.Contains(args, "CARD-TEXT") {
		t.Error("the prompt is on the command line; it goes in on stdin")
	}
	// Everything between the prompt and the output format is the same list.
	if len(shared.Args) < 2 || len(plain.Args) < 3 {
		t.Fatal("unexpected argument lists")
	}
	common := strings.Join(plain.Args[3:len(plain.Args)-2], " ")
	if !strings.Contains(args, common) {
		t.Errorf("the shared command dropped part of the common invocation:\n%s\nnot in\n%s", common, args)
	}
}

// A cache point the API refuses costs the cache, never the call: the call is
// made again as one string.
func TestARefusedCachePointFallsBackToOneString(t *testing.T) {
	c := newStubCaller(t, stubOpts{stdout: "answer", inTokens: 10})
	m := NewMeter()
	c.Meter = m
	t.Setenv("ENRICH_STUB_REFUSE_SHARED", "1")

	got, err := c.CallShared(context.Background(), "head ", "card")
	if err != nil {
		t.Fatalf("the call failed instead of falling back: %v", err)
	}
	if got != "answer" {
		t.Errorf("got %q from the fallback", got)
	}
	if u := m.Tier(TierStrong); u.Calls != 2 {
		t.Errorf("metered %d calls; the refused attempt and the fallback are two", u.Calls)
	}
}

// Any other failure is the call's own, and is not paid for twice.
func TestAnOrdinaryFailureIsNotRetriedAsOneString(t *testing.T) {
	c := newStubCaller(t, stubOpts{stdout: "usage limit reached", exit: 1})
	m := NewMeter()
	c.Meter = m
	if _, err := c.CallShared(context.Background(), "head ", "card"); err == nil {
		t.Fatal("a failed call succeeded")
	}
	if u := m.Tier(TierStrong); u.Calls != 1 {
		t.Errorf("metered %d calls for one failure", u.Calls)
	}
}

// The pass sends its prompt's head as the cache point, and the two blocks are
// the prompt it would have sent as one string.
func TestThePassSendsItsSharedHeadAsACachePoint(t *testing.T) {
	c := newStubCaller(t, stubOpts{stdout: `{"title":"t"}`})
	read := captureStdin(t)
	p := NewPass(c, 1)
	p.SetTypes(func() []string { return []string{"decision"} })
	p.SetRubric(func() string { return "rubric" })
	req, _ := twoRequests()

	if _, err := p.call(context.Background(), req); err != nil {
		t.Fatalf("call: %v", err)
	}
	m := read()
	shared, rest := BuildPromptParts(req, []string{"decision"}, "rubric")
	if len(m.Message.Content) != 2 || m.Message.Content[0].Text != shared ||
		m.Message.Content[1].Text != rest {
		t.Error("the pass did not send BuildPromptParts' head and rest as the two blocks")
	}
}

// The judge's question has a head of its own, and sends it the same way.
func TestTheJudgeSendsItsQuestionsHeadAsACachePoint(t *testing.T) {
	c := newStubCaller(t, stubOpts{stdout: `{"grounded": true}`})
	read := captureStdin(t)
	req, _ := twoRequests()
	q := faithfulnessQuestion(req, Response{Title: "A title", Summary: "A summary."})
	if !strings.HasPrefix(q, faithfulnessShared) {
		t.Fatal("the question does not begin with its shared head")
	}

	if _, err := NewJudge(c).Judge(context.Background(), q); err != nil {
		t.Fatalf("Judge: %v", err)
	}
	m := read()
	if len(m.Message.Content) != 2 || m.Message.Content[0].Text != faithfulnessShared ||
		m.Message.Content[0].Text+m.Message.Content[1].Text != q {
		t.Error("the judge did not send its head and the rest of its question as the two blocks")
	}
}
