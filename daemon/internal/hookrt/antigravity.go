package hookrt

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"sort"
	"strings"
	"time"

	"github.com/alexherrero/agentm/daemon/internal/pytext"
)

// Antigravity's hook contract, ported from crickets' scripts/agy_hook_adapter.py
// so a Go hook answers agy itself instead of through a Python adapter. The
// feedback queue keeps the adapter's name and place, so a crickets hook still
// running through that adapter and an agentm hook running here share one
// queue and never hand a message over twice.

// FeedbackMaxChars bounds one queued PostToolUse message; a failing check
// prints its verdict last, so the tail is kept.
const FeedbackMaxChars = 8000

// NoOpinion is what a hook answers when it has nothing to say: nil (print
// nothing) for PreToolUse, where agy reads a bare {} as a deny, and {} for the
// rest.
func NoOpinion(event Event) map[string]any {
	if event == PreToolUse {
		return nil
	}
	return map[string]any{}
}

func jsonObject(s string) map[string]any {
	var v any
	if json.Unmarshal([]byte(s), &v) != nil {
		return nil
	}
	m, _ := v.(map[string]any)
	return m
}

// contextText is the text a Claude hook's stdout adds to the model's context:
// the plain text, or a JSON answer's additionalContext.
func contextText(stdout string) string {
	s := strings.TrimSpace(stdout)
	if s == "" {
		return ""
	}
	d := jsonObject(s)
	if d == nil {
		return s
	}
	hso, _ := d["hookSpecificOutput"].(map[string]any)
	for _, v := range []any{hso["additionalContext"], d["additionalContext"]} {
		if t, ok := v.(string); ok && strings.TrimSpace(t) != "" {
			return t
		}
	}
	return ""
}

func toolDecision(code int, stdout, stderr string) map[string]any {
	if code == 2 {
		reason := strings.TrimSpace(stderr)
		if reason == "" {
			reason = "blocked by a crickets hook"
		}
		return map[string]any{"decision": "deny", "reason": reason}
	}
	d := jsonObject(strings.TrimSpace(stdout))
	if len(d) == 0 {
		return nil
	}
	hso, _ := d["hookSpecificOutput"].(map[string]any)
	verdict, _ := hso["permissionDecision"].(string)
	if verdict == "" {
		switch d["decision"] {
		case "approve":
			verdict = "allow"
		case "block":
			verdict = "deny"
		}
	}
	switch verdict {
	case "allow", "deny", "ask":
		out := map[string]any{"decision": verdict}
		reason := hso["permissionDecisionReason"]
		if r, _ := reason.(string); r == "" {
			reason = d["reason"]
		}
		if r, _ := reason.(string); r != "" {
			out["reason"] = r
		}
		return out
	}
	return nil
}

// Translate turns a Claude-style answer (exit code, stdout, stderr) into agy's
// JSON answer, as the adapter's translate does. nil means print nothing.
func Translate(event Event, code int, stdout, stderr string) map[string]any {
	switch event {
	case PreToolUse:
		return toolDecision(code, stdout, stderr)
	case PostToolUse:
		return map[string]any{}
	case SessionStart:
		if code == 0 {
			if t := contextText(stdout); t != "" {
				return map[string]any{"injectSteps": []any{
					map[string]any{"systemMessage": map[string]any{"systemMessage": t}}}}
			}
		}
		return map[string]any{}
	case UserPromptSubmit:
		if code == 2 {
			msg := strings.TrimSpace(stderr)
			if msg == "" {
				msg = "This message was blocked by a crickets hook."
			}
			return map[string]any{
				"injectSteps":         []any{map[string]any{"errorMessage": map[string]any{"userMessage": msg}}},
				"terminationBehavior": "terminate",
			}
		}
		if code == 0 {
			if t := contextText(stdout); t != "" {
				return map[string]any{"injectSteps": []any{map[string]any{"ephemeralMessage": t}}}
			}
		}
		return map[string]any{}
	}
	return map[string]any{}
}

// AnswerJSON renders an answer the way the adapter's json.dumps does: one line,
// ", " and ": " separators, non-ASCII escaped. nil renders as nothing.
func AnswerJSON(v map[string]any) string {
	if v == nil {
		return ""
	}
	return pyDumps(v) + "\n"
}

// pyDumps is Python's json.dumps with its defaults, for the only values a hook
// answer holds: objects, arrays and strings. Keys come in the order the
// adapter's dict literals give them (answerKeyOrder).
func pyDumps(v any) string {
	var b strings.Builder
	writePy(&b, v)
	return b.String()
}

// answerKeyOrder fixes the key order the adapter's dict literals produce.
var answerKeyOrder = []string{"decision", "reason", "injectSteps", "terminationBehavior",
	"systemMessage", "ephemeralMessage", "errorMessage", "userMessage"}

func orderedKeys(m map[string]any) []string {
	rank := map[string]int{}
	for i, k := range answerKeyOrder {
		rank[k] = i
	}
	keys := make([]string, 0, len(m))
	for k := range m {
		keys = append(keys, k)
	}
	sort.SliceStable(keys, func(i, j int) bool {
		ri, iok := rank[keys[i]]
		rj, jok := rank[keys[j]]
		switch {
		case iok && jok:
			return ri < rj
		case iok != jok:
			return iok
		}
		return keys[i] < keys[j]
	})
	return keys
}

func writePy(b *strings.Builder, v any) {
	switch t := v.(type) {
	case string:
		b.WriteString(pytext.Quote(t))
	case []any:
		b.WriteByte('[')
		for i, e := range t {
			if i > 0 {
				b.WriteString(", ")
			}
			writePy(b, e)
		}
		b.WriteByte(']')
	case map[string]any:
		b.WriteByte('{')
		for i, k := range orderedKeys(t) {
			if i > 0 {
				b.WriteString(", ")
			}
			b.WriteString(pytext.Quote(k))
			b.WriteString(": ")
			writePy(b, t[k])
		}
		b.WriteByte('}')
	}
}

func shortKey(s string) string {
	h := sha256.Sum256([]byte(s))
	return hex.EncodeToString(h[:])[:16]
}

// HookID names one registered hook the way the adapter's hook_id does: its
// plugin and the command it runs.
func HookID(plugin string, command []string) string {
	return plugin + "\x00" + strings.Join(command, " ")
}

// AlreadySeenPrompt is true when this user message has already been handed to
// this hook in this conversation. agy runs a UserPromptSubmit hook on
// PreInvocation, before every model call, so the first call per message
// answers and the rest say nothing.
func AlreadySeenPrompt(p map[string]any, hookID string) bool {
	text := str(p, "lastUserInput")
	h := sha256.Sum256([]byte(text))
	digest := hex.EncodeToString(h[:])
	conv := str(p, "conversationId")
	if conv == "" {
		conv = "no-conversation"
	}
	// A folder only this user can open, unlike the adapter's shared
	// crickets-agy-hooks: in a shared /tmp another user could plant the record
	// as a link to one of this user's files. Nothing needs the adapter's
	// folder, because the key names the hook and no two hooks share a record.
	// With nowhere safe, every call answers.
	dir, ok := userPrivateDir(filepath.Join(os.TempDir(), "agentm-agy-hooks-"+uidLabel()))
	if !ok {
		return false
	}
	f := filepath.Join(dir, shortKey(conv+"\x00"+hookID)+".last-prompt")
	if b, err := os.ReadFile(f); err == nil && string(b) == digest {
		return true
	}
	// Written under another name and renamed: a rename replaces a link
	// rather than writing through it.
	tmp := fmt.Sprintf("%s.%d.tmp", f, os.Getpid())
	if os.WriteFile(tmp, []byte(digest), 0o600) == nil {
		_ = os.Rename(tmp, f)
	}
	return false
}

// feedbackDir is this conversation's queue, or "" when there is nowhere safe:
// the text ends up in the model's context, so a directory another user could
// write to is not used.
func feedbackDir(conversationID string) string {
	if conversationID == "" {
		return ""
	}
	base, ok := userPrivateDir(filepath.Join(os.TempDir(), "crickets-agy-feedback-"+uidLabel()))
	if !ok {
		return ""
	}
	return filepath.Join(base, shortKey(conversationID))
}

// QueueFeedback keeps a PostToolUse hook's message for the conversation's next
// model call: agy reads nothing a PostToolUse hook prints.
func QueueFeedback(p map[string]any, text string, now time.Time) {
	d := feedbackDir(str(p, "conversationId"))
	if d == "" || text == "" {
		return
	}
	if len([]rune(text)) > FeedbackMaxChars {
		r := []rune(text)
		text = "[earlier output cut]\n" + string(r[len(r)-FeedbackMaxChars:])
	}
	if err := os.MkdirAll(d, 0o700); err != nil {
		return
	}
	name := fmt.Sprintf("%d-%d", now.UnixNano(), os.Getpid())
	tmp := filepath.Join(d, name+".tmp")
	if os.WriteFile(tmp, []byte(text), 0o600) != nil {
		return
	}
	_ = os.Rename(tmp, filepath.Join(d, name+".msg"))
}

// TakeFeedback hands over the queued messages, oldest first, each once.
func TakeFeedback(p map[string]any) string {
	d := feedbackDir(str(p, "conversationId"))
	if d == "" {
		return ""
	}
	names, _ := filepath.Glob(filepath.Join(d, "*.msg"))
	sort.Strings(names)
	var texts []string
	for _, f := range names {
		b, err := os.ReadFile(f)
		if err != nil || os.Remove(f) != nil {
			continue // first reader wins
		}
		texts = append(texts, string(b))
	}
	return strings.Join(texts, "\n")
}

// FeedbackText is what a PostToolUse hook said; a silent failure still says
// that it failed.
func FeedbackText(code int, stdout, stderr string) string {
	var parts []string
	for _, s := range []string{stdout, stderr} {
		if t := strings.TrimSpace(s); t != "" {
			parts = append(parts, t)
		}
	}
	if len(parts) == 0 && code != 0 {
		parts = []string{fmt.Sprintf("hook exited with status %d", code)}
	}
	return strings.Join(parts, "\n")
}
