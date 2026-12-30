package claudeapp

import (
	"context"
	"encoding/json"
	"fmt"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/alexherrero/agentm/daemon/internal/eventwatch"
)

// oneComment stands in for GitHub: one repository, and one comment on our pull
// request, by somebody who stands to the repository as it says.
type oneComment string

func (stands oneComment) Query(_ context.Context, query string, _ map[string]any) (json.RawMessage, error) {
	const last = `"pageInfo":{"hasNextPage":false}`
	if strings.Contains(query, "{viewer{") {
		return json.RawMessage(`{"viewer":{"login":"ana-example","repositories":{` + last + `,"nodes":[]}}}`), nil
	}
	return json.RawMessage(fmt.Sprintf(`{"search":{%s,"nodes":[{"id":"PR_12","number":12,"url":%q,"headRefName":%q,"author":{"__typename":"User","login":"ana-example"},
		"repository":{"nameWithOwner":%q},"comments":{"nodes":[{"id":"IC_1","createdAt":"2026-03-10T17:59:00Z","author":{"__typename":"User","login":"bo-example"},"authorAssociation":%q}]},
		"reviews":{"nodes":[]}}]}}`, last, link, ours.Branch, repo, string(stands))), nil
}

func (oneComment) Get(context.Context, string) (json.RawMessage, error) {
	return json.RawMessage(`{}`), nil
}

// The watcher and this app together, with real saved sessions: whatever state the
// pull request's session is in, a comment from somebody without access to the
// repository doesn't reach it, and one that only reads gets it.
func TestWhoReachesTheSessionThatHasThePullRequest(t *testing.T) {
	const text = `{format: 1, name: one, apps: {github: claude}, prompts: {wake: "Answer {link}.", read: "Read {link}."}, events: [
		{name: said, kind: github, find: comments-on-my-pull-requests, wake: {prompt: wake}, start: {prompt: read, name: "On {number}", read_only: true}}]}`
	for _, session := range []string{"closed", "open", "on Auto-fix", "absent"} {
		for stands, access := range map[string]bool{"OWNER": true, "MEMBER": true, "COLLABORATOR": true, "CONTRIBUTOR": false,
			"FIRST_TIME_CONTRIBUTOR": false, "FIRST_TIMER": false, "MANNEQUIN": false, "NONE": false, "": false, "SOMETHING_NEW": false} {
			m := newMac(t)
			if session != "absent" {
				m.saves("aaaaaaaa", says(1, t.TempDir(), "default", "hi"), runs(2, t.TempDir(), "a", "gh pr create --fill", link+"\n", nil))
			}
			if session == "open" {
				m.opens("aaaaaaaa")
			}
			if session == "on Auto-fix" {
				m.appHas("aaaaaaaa", "local_1", false, true, "OPEN")
			}
			inside := m.takes(wentOut)
			l, err := eventwatch.ReadList([]byte(text), []string{"claude"})
			if err != nil {
				t.Fatal(err)
			}
			at := time.Date(2026, 3, 10, 17, 30, 0, 0, time.UTC)
			for range 3 { // the first only begins to look, and the last finds nothing new
				if _, err := eventwatch.Check(bg, eventwatch.Options{Home: m.home, Lists: []*eventwatch.List{l}, Ask: oneComment(stands),
					Apps: map[string]eventwatch.App{"claude": m}, Now: at}); err != nil {
					t.Fatal(err)
				}
				at = at.Add(30 * time.Minute)
			}
			reached := len(*inside) + m.ran("claude --bg --resume "+full("aaaaaaaa"))
			var read, held int
			for _, p := range m.prompts() {
				if strings.HasPrefix(p, "Read "+link) {
					read++
				}
			}
			if files, _ := filepath.Glob(filepath.Join(m.home, "held", "*")); files != nil {
				held = len(files)
			}
			wantReached, wantRead := 0, 1
			if access && session != "absent" {
				wantReached, wantRead = 1, 0
				if session == "on Auto-fix" {
					wantReached = 0
				}
			}
			if reached != wantReached || read != wantRead || held != wantRead {
				t.Errorf("%q, and the session is %s: reached it %d times and started %d, %d of them held to reading; want %d and %d; ran %q", stands, session, reached, read, held, wantReached, wantRead, m.calls)
			}
		}
	}
}
