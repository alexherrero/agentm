package antigravityapp

import (
	"context"
	"encoding/json"
	"errors"
	"os"
	"path/filepath"

	"github.com/alexherrero/agentm/daemon/internal/eventwatch"
	"github.com/alexherrero/agentm/daemon/internal/handoff"
	"github.com/alexherrero/agentm/daemon/internal/hookrt"
)

// order is what the helper is to do for one job: give a session the prompt, or open
// one in a project first.
type order struct {
	Session string `json:"session,omitempty"`
	Project string `json:"project,omitempty"`
	Title   string `json:"title,omitempty"`
	Opening string `json:"opening,omitempty"` // a new session's first message
	Prompt  string `json:"prompt"`
	// What the job is about. The helper keeps it with the session (given).
	Repository string `json:"repository,omitempty"`
	Number     int64  `json:"pull_request,omitempty"`
}

func (o order) isWhole() bool {
	if o.Prompt == "" {
		return false
	}
	if o.Session != "" {
		return uuid.MatchString(o.Session) && o.Project == ""
	}
	return uuid.MatchString(o.Project) && o.Title != "" && o.Opening != ""
}

// about is an order for a job, with nothing yet of what to do.
func about(job eventwatch.Job) order {
	o := order{Prompt: job.Prompt, Repository: job.Repository}
	if job.PR != nil {
		o.Number = job.PR.Number
	}
	return o
}

// unclear is a mark beside a job's fate: the helper can't tell whether it went out.
const unclear = ".unclear"

// give leaves an order, and waits for the helper to say how it went.
func (a *App) give(ctx context.Context, job string, o order) error {
	raw, err := json.Marshal(o)
	if err != nil {
		return err
	}
	at := own(a.home, "orders", job+".json")
	if err := os.MkdirAll(filepath.Dir(at), 0o700); err != nil {
		return err
	}
	if err := hookrt.ReplacePrivateFile(at, string(raw)+"\n"); err != nil {
		return err
	}
	defer os.Remove(at)
	f := fates(a.home)
	// A minute for the helper to take it, and then four for it to be done.
	for i := range 300 {
		if i == 60 {
			if mine, err := f.Claim(job, handoff.Dropped); err != nil {
				return eventwatch.Unsure("its order couldn't be taken back")
			} else if mine {
				a.stuck = errors.New("AgentM Watch is on in Antigravity, and didn't take it")
				return a.stuck
			}
		}
		switch fate, err := f.Of(job); {
		case err != nil:
			return eventwatch.Unsure("what became of its order can't be read")
		case fate == handoff.WentOut:
			return nil
		case fate == handoff.Dropped:
			return errors.New("another check gave this one up")
		case fate == handoff.Refused:
			return errors.New(f.Why(job, handoff.Refused))
		case fate == handoff.Sending:
			if why := f.Why(job, unclear); why != "" {
				return eventwatch.Unsure(why)
			}
		}
		if err := a.pause(ctx); err != nil {
			_, _ = f.Claim(job, handoff.Dropped) // the next check asks Took
			return err
		}
	}
	return eventwatch.Unsure("AgentM Watch took it and didn't say how it went")
}
