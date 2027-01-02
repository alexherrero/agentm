package antigravityapp

import (
	"context"
	"encoding/json"
	"errors"
	"io/fs"
	"os"
	"path/filepath"
	"strings"
	"time"

	"github.com/alexherrero/agentm/daemon/internal/eventwatch"
	"github.com/alexherrero/agentm/daemon/internal/hookrt"
)

// given is what the helper writes down of each job that a session got: which session,
// and what the job was about.
type given struct {
	Session    string `json:"session"`
	Repository string `json:"repository"`
	Number     int64  `json:"pull_request,omitempty"`
}

// has says whether the app still has a session.
func (a *App) has(id string) bool {
	at := filepath.Join(a.gemini, "antigravity", "conversations", id)
	return hookrt.Exists(at+".db") || hookrt.Exists(at+".pb")
}

// SessionFor finds only sessions that the watcher itself started: one that got a job
// about the pull request, or that made it from the branch the watcher gave it. What
// other sessions did is not looked for. All that Antigravity saves of a command is what
// it printed, and that can hold anybody's words.
func (a *App) SessionFor(ctx context.Context, pr eventwatch.PullRequest) (last *eventwatch.Session, unread error) {
	if !a.installed() {
		return nil, nil // no session of it can be woken
	}
	files, err := os.ReadDir(own(a.home, "sessions"))
	if err != nil && !errors.Is(err, fs.ErrNotExist) {
		return nil, errors.New("the list of those it started can't be opened")
	}
	for _, f := range files {
		if ctx.Err() != nil {
			return nil, ctx.Err()
		}
		job, is := strings.CutSuffix(f.Name(), ".json")
		if !is || !jobForm.MatchString(job) {
			continue
		}
		var g given
		raw, err := hookrt.ReadSmall(own(a.home, "sessions", f.Name()))
		if err != nil || json.Unmarshal(raw, &g) != nil || !uuid.MatchString(g.Session) {
			unread = errors.New("a note of one that it started can't be read")
			continue
		}
		// Anybody can give a branch of a fork that name. In the repository itself, only
		// those with access can.
		_, branch := treeOf("", job)
		made := pr.Inside && pr.Branch == branch
		if !strings.EqualFold(g.Repository, pr.Repository) || g.Number != pr.Number && !made || !a.has(g.Session) {
			continue
		}
		if used := a.used(g.Session, f); last == nil || used.After(last.LastUsed) {
			last = &eventwatch.Session{ID: g.Session, LastUsed: used}
		}
	}
	if last != nil {
		return last, nil
	}
	return nil, unread
}

// used is when a session was last written to: by the app, or else with its job.
func (a *App) used(id string, job fs.DirEntry) (last time.Time) {
	if i, err := job.Info(); err == nil {
		last = i.ModTime()
	}
	if i, err := os.Stat(filepath.Join(a.gemini, "antigravity", "brain", id, ".system_generated", "logs", "transcript_full.jsonl")); err == nil && i.ModTime().After(last) {
		last = i.ModTime()
	}
	return last
}
