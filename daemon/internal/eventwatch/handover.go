package eventwatch

import (
	"context"
	"encoding/json"
	"errors"
	"io/fs"
	"os"
	"path/filepath"
	"strings"
	"time"
)

// Job is one thing for a session to do.
type Job struct {
	ID         string       `json:"id"` // its own, never used twice
	List       string       `json:"list"`
	Event      string       `json:"event"`
	App        string       `json:"app"`  // where a new session opens
	Name       string       `json:"name"` // what the session is called
	Prompt     string       `json:"prompt"`
	ReadOnly   bool         `json:"read_only"`  // for Start. Wake never reads it
	Repository string       `json:"repository"` // owner/name: the folder it opens in is that repository's
	PR         *PullRequest `json:"pull_request,omitempty"`
	Scripts    []string     `json:"scripts,omitempty"` // what a read-only session may run besides
}

// PullRequest is enough to know a session's own pull request by.
type PullRequest struct {
	Repository string `json:"repository"`
	Number     int64  `json:"number"`
	Link       string `json:"link"`
	Branch     string `json:"branch"`           // to match a push by, and never for a prompt; empty if its name is odd
	Inside     bool   `json:"inside,omitempty"` // that branch is in the repository itself, and not in a fork
}

// Session is one an app has saved.
type Session struct {
	App      string
	ID       string
	LastUsed time.Time
	// Follows is true when the app itself already tells one of its sessions about the
	// pull request's comments, which it does for people who can push. No session is
	// then told again of what those with access to the repository said.
	Follows bool
}

// App is a desktop app a job can be handed to. Its methods are called one at a
// time, by the one check that holds the lock.
//
// Start and Wake say how it went with an error:
//
//   - nil: the session has the job.
//   - Unsure: the session may have it. It is not offered again.
//   - anything else: nothing was started or sent, because the app is closed, say.
//     The job waits, and is offered again at every check.
type App interface {
	// Start opens a new session with the job. A read-only one must be held to
	// reading for as long as the session exists; an app that can't do that refuses.
	Start(ctx context.Context, job Job) error
	// SessionFor is the session that opened a pull request or pushed to its branch,
	// the one used last, or nil. One that only mentions it is not one. An app whose
	// saved sessions can't prove that finds only those that the watcher started.
	SessionFor(ctx context.Context, pr PullRequest) (*Session, error)
	// Wake sends the job's prompt to a session, and changes nothing about what the
	// session may do: a read-only one stays read-only.
	Wake(ctx context.Context, s Session, job Job) error
	// Took says whether a job with this id was ever started or sent, after a check
	// was cut off in the middle of handing it over. No means it never will be, for
	// that check may only have slept. An error is "can't tell".
	Took(ctx context.Context, id string) (bool, error)
	// Tidy ends what earlier checks left: a new session that has finished its work is
	// put where the user finds it, say. Every check begins with it.
	Tidy(ctx context.Context) error
}

// Unlimited is an app that can't hold a session to reading, and CannotLimit says so. A
// read-only job that a list sets to it opens in another app instead.
type Unlimited interface{ CannotLimit() string }

// Optional is an app that the person may never have switched on. Where a list names
// another, its sessions count only if InUse says that it is.
type Optional interface {
	InUse(ctx context.Context) bool
}

// Unsure is a hand-over that may have worked.
type Unsure string

func (u Unsure) Error() string { return string(u) }

// Recorder stands in for an app: it writes each job to a file, and starts nothing.
type Recorder struct{ Path string }

func (r Recorder) Start(_ context.Context, job Job) error {
	line, err := json.Marshal(job)
	if err != nil {
		return err
	}
	if err := os.MkdirAll(filepath.Dir(r.Path), 0o700); err != nil {
		return err
	}
	f, err := os.OpenFile(r.Path, os.O_WRONLY|os.O_CREATE|os.O_APPEND, 0o600)
	if err != nil {
		return err
	}
	_, err = f.Write(append(line, '\n'))
	return errors.Join(err, f.Close())
}

// SessionFor finds none: no session is known to this one.
func (r Recorder) SessionFor(context.Context, PullRequest) (*Session, error) { return nil, nil }

func (r Recorder) Wake(ctx context.Context, _ Session, job Job) error { return r.Start(ctx, job) }

// Tidy has nothing to do.
func (r Recorder) Tidy(context.Context) error { return nil }

func (r Recorder) Took(_ context.Context, id string) (bool, error) {
	raw, err := os.ReadFile(r.Path)
	if errors.Is(err, fs.ErrNotExist) {
		return false, nil
	}
	return strings.Contains(string(raw), `"id":"`+id+`"`), err
}
