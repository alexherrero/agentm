package eventwatch

import (
	"encoding/json"
	"errors"
	"fmt"
	"io/fs"
	"maps"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"time"

	"github.com/alexherrero/agentm/daemon/internal/hookrt"
)

// Home is the watcher's folder: what it has handled, and its log.
// $AGENTM_WATCH_HOME names another one.
func Home(env hookrt.Env) (string, error) {
	if home := hookrt.WatchHome(env); home != "" {
		return home, nil
	}
	return "", errors.New("there is no home folder to keep the watcher's records in")
}

func statePath(home string) string { return filepath.Join(home, "state.json") }

const (
	stateFormat = 1
	// farthestBack is how old something that happened may be when it is first
	// found: the Mac may have slept for weeks.
	farthestBack = 30 * 24 * time.Hour
	// overlap is how much of the time before the last check is asked about again:
	// GitHub's search can be late to show a change.
	overlap = 24 * time.Hour
	// remembered is how long something handled is kept after it was last seen. It is
	// longer than farthestBack, so nothing forgotten can be found again.
	remembered = 90 * 24 * time.Hour
)

// state is what the watcher knows from one check to the next.
type state struct {
	Format  int                `json:"format"`
	Writes  int                `json:"writes"` // counts up, so a check can tell another one wrote
	Events  map[string]*memory `json:"events"` // by "<list>/<event>"
	Day     string             `json:"day"`    // the local day Started counts
	Started int                `json:"started"`
	Handing *handing           `json:"handing,omitempty"`
	Status  Status             `json:"status"`
}

// memory is what is remembered of one event of a list.
type memory struct {
	Since   time.Time              `json:"since"`            // when it was first looked for: what happened before is not news
	Through time.Time              `json:"through,omitzero"` // the last check that read all of it
	Handled map[string]*handled    `json:"handled"`
	Waiting map[string]*waitedItem `json:"waiting,omitempty"`
}

type handled struct {
	Run  int64     `json:"run,omitempty"`
	Seen time.Time `json:"seen"`
}

type waitedItem struct {
	First  time.Time `json:"first"`            // when it was first found
	At     time.Time `json:"at"`               // when it happened
	Group  string    `json:"group,omitempty"`  // whose job it is part of
	Access bool      `json:"access,omitempty"` // who did it has access to the repository, as GitHub last said
	// That job's id and name, and why it could not be handed over, once it couldn't.
	Job  string `json:"job,omitempty"`
	Name string `json:"name,omitempty"`
	Why  string `json:"why,omitempty"`
}

// handing is a job on its way to an app, written down before it goes, so that a
// check cut off in the middle leaves word of it.
type handing struct {
	Job     Job              `json:"job"`
	Started bool             `json:"started"` // it was counted as a new session
	Items   map[string]int64 `json:"items"`   // "<list>/<event>\n<key>", and its run
}

// Status is what the last check left for other programs to read.
type Status struct {
	LastCheck    time.Time `json:"last_check,omitzero"`
	LastLine     string    `json:"last_line,omitempty"`
	Lists        []string  `json:"lists"`
	Refused      []Refused `json:"refused_lists,omitempty"`
	Waiting      []Waiting `json:"waiting,omitempty"`
	StartedToday int       `json:"started_today"`
	// Since when GitHub can't be read, or no session can be started or woken, and why.
	CannotRead  *Trouble `json:"cannot_read_github,omitempty"`
	CannotStart *Trouble `json:"cannot_start_sessions,omitempty"`
	// An app's saved sessions could not be read when something was looked for in them.
	// It stays for a day after it last happened, or until they can be read again.
	CannotReadSessions *Trouble `json:"cannot_read_sessions,omitempty"`
}

// Waiting is a job that has not been handed over yet.
type Waiting struct {
	Name  string    `json:"name"`
	Why   string    `json:"why"`
	Since time.Time `json:"since"`
}

// Trouble is something that has not worked since a time.
type Trouble struct {
	Since time.Time `json:"since"`
	Last  time.Time `json:"last,omitzero"`
	Why   string    `json:"why"`
}

// still is a trouble that goes on, from when it began.
func still(t *Trouble, now time.Time, why string) *Trouble {
	if t == nil {
		return &Trouble{now, now, why}
	}
	return &Trouble{t.Since, now, why}
}

// readState is what is remembered. One that can't be read is an error: taken for
// an empty one, everything handled would be handled again.
func readState(home string) (*state, error) {
	raw, err := os.ReadFile(statePath(home))
	if errors.Is(err, fs.ErrNotExist) {
		return &state{Format: stateFormat, Events: map[string]*memory{}}, nil
	}
	s := &state{}
	if err == nil {
		err = json.Unmarshal(raw, s)
	}
	if err != nil {
		return nil, errors.New("the record of what was handled can't be read, so nothing was started")
	}
	if s.Format != stateFormat {
		return nil, fmt.Errorf("the record of what was handled is in format %d, which this version doesn't read, so nothing was started", s.Format)
	}
	for _, m := range s.Events {
		if m == nil || slices.Contains(slices.Collect(maps.Values(m.Handled)), nil) || slices.Contains(slices.Collect(maps.Values(m.Waiting)), nil) {
			return nil, errors.New("the record of what was handled is damaged, so nothing was started")
		}
	}
	if s.Events == nil {
		s.Events = map[string]*memory{}
	}
	return s, nil
}

// write saves it, unless another check has written since this one read it: then
// that one has the work.
func (s *state) write(home string) error {
	held, err := readState(home)
	if err != nil {
		return err
	}
	if held.Writes != s.Writes {
		return errors.New("another check took over, so this one stopped")
	}
	s.Writes++
	raw, err := json.MarshalIndent(s, "", " ")
	if err == nil {
		err = hookrt.ReplacePrivateFile(statePath(home), string(raw)+"\n")
	}
	if err != nil {
		s.Writes--
		return errors.New("the record of what was handled can't be written, so nothing more was started")
	}
	return nil
}

// handled marks what a job was about.
func (s *state) handled(items map[string]int64, now time.Time) {
	for at, run := range items {
		event, key, _ := strings.Cut(at, "\n")
		if m := s.Events[event]; m != nil {
			if m.Handled == nil {
				m.Handled = map[string]*handled{}
			}
			m.Handled[key] = &handled{Run: run, Seen: now}
			delete(m.Waiting, key)
		}
	}
}

// event is what is remembered of one, which starts now if it is new.
func (s *state) event(e *Event, now time.Time) *memory {
	name := e.list.Name + "/" + e.Name
	m := s.Events[name]
	if m == nil {
		m = &memory{Since: now}
		s.Events[name] = m
	}
	if m.Handled == nil {
		m.Handled = map[string]*handled{}
	}
	if m.Waiting == nil {
		m.Waiting = map[string]*waitedItem{}
	}
	return m
}

// from is how far back to ask: to a day before the last whole check, or to the
// oldest thing still waiting, and never to before the event was first looked for.
func (m *memory) from(now time.Time) time.Time {
	at := m.Since
	if !m.Through.IsZero() {
		at = m.Through.Add(-overlap)
	}
	for _, w := range m.Waiting {
		if w.At.Before(at) {
			at = w.At
		}
	}
	for _, floor := range []time.Time{m.Since, now.Add(-farthestBack)} {
		if at.Before(floor) {
			at = floor
		}
	}
	return at
}

// forget drops what was handled long ago and has not been seen since.
func (s *state) forget(now time.Time) {
	for _, m := range s.Events {
		for key, h := range m.Handled {
			if now.Sub(h.Seen) > remembered {
				delete(m.Handled, key)
			}
		}
	}
}
