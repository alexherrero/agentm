package antigravityapp

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"io/fs"
	"os"
	"path/filepath"
	"regexp"
	"runtime"
	"strings"
	"sync"
	"time"

	"github.com/alexherrero/agentm/daemon/internal/eventwatch"
	"github.com/alexherrero/agentm/daemon/internal/handoff"
	"github.com/alexherrero/agentm/daemon/internal/hookrt"
)

// saved is what one saved conversation shows.
type saved struct {
	isIts bool     // a command of its own opened the pull request, or pushed to its branch
	typed bool     // somebody wrote to it, as nobody does to a sub-agent's
	began []string // the sub-agents it started
}

var (
	errUnreadable = errors.New("some of the saved sessions can't be opened")
	errOther      = errors.New("they have another form than this version knows")
)

func (a *App) talks(id string, parts ...string) string {
	return filepath.Join(append([]string{a.gemini, "antigravity", "brain", id, ".system_generated"}, parts...)...)
}

// has says whether the app still has a session.
func (a *App) has(id string) bool {
	at := filepath.Join(a.gemini, "antigravity", "conversations", id)
	return hookrt.Exists(at+".db") || hookrt.Exists(at+".pb")
}

// SessionFor reads every saved session on this Mac. What counts is what a session
// did: what came back from its own commands, as Antigravity recorded it. A sub-agent's
// work is its session's.
func (a *App) SessionFor(ctx context.Context, pr eventwatch.PullRequest) (*eventwatch.Session, error) {
	if !a.installed() {
		return nil, nil // no session of it can be woken
	}
	entries, err := os.ReadDir(filepath.Join(a.gemini, "antigravity", "brain"))
	if errors.Is(err, fs.ErrNotExist) {
		return nil, nil
	}
	if err != nil {
		return nil, errUnreadable
	}
	all := map[string]saved{}
	var unread error
	there, none := 0, 0
	var mu sync.Mutex
	var work sync.WaitGroup
	next := make(chan string)
	for range min(runtime.NumCPU(), 8) {
		work.Go(func() {
			for id := range next {
				s, err := a.look(ctx, id, pr)
				mu.Lock()
				switch {
				case errors.Is(err, fs.ErrNotExist):
					none++ // a new one has nothing yet
				case err != nil:
					unread = err
				default:
					there++
				}
				all[id] = s
				mu.Unlock()
			}
		})
	}
	for _, e := range entries {
		if ctx.Err() == nil && e.IsDir() && uuid.MatchString(e.Name()) {
			next <- e.Name()
		}
	}
	close(next)
	work.Wait()
	if ctx.Err() != nil {
		return nil, ctx.Err()
	}
	if there == 0 && none > 0 && unread == nil {
		unread = errOther
	}
	parent := map[string]string{}
	for id, s := range all {
		for _, child := range s.began {
			parent[child] = id
		}
	}
	var last *eventwatch.Session
	for id, s := range all {
		if !s.isIts {
			continue
		}
		for hops := 0; parent[id] != "" && hops < 20; hops++ {
			id = parent[id]
		}
		if !all[id].typed || !a.has(id) {
			continue // a sub-agent nobody is known to have started, or one that was deleted
		}
		used, err := a.used(ctx, id)
		if err != nil {
			unread = errUnreadable
			continue
		}
		if last == nil || used.After(last.LastUsed) {
			last = &eventwatch.Session{ID: id, LastUsed: used}
		}
	}
	if last == nil {
		return nil, unread
	}
	return last, nil
}

// row is the part of a saved line that is read.
type row struct {
	Step    *int      `json:"step_index"`
	Type    string    `json:"type"`
	Source  string    `json:"source"`
	At      time.Time `json:"created_at"`
	Content string    `json:"content"`
	Calls   []struct {
		Name string `json:"name"`
		Args struct {
			Command *string `json:"CommandLine"`
		} `json:"args"`
	} `json:"tool_calls"`
}

var (
	// A sub-agent's id, in what came back from starting it.
	began = regexp.MustCompile(`"conversationId":\s*"([0-9a-f-]{36})"`)
	// Where a command that runs on in the background writes.
	onward = regexp.MustCompile(`(?m)^Tool is running as a background task with task id: ([0-9a-f-]{36})/(task-[0-9]+)\b`)
	// What git says of a branch that it pushed, with the spaces it begins with: a file's
	// name in a list has a tab there. One that was refused or deleted has another sign.
	pushedTo = regexp.MustCompile(`^ (?:\* \[new branch\]|[ +] [0-9a-f]+\.\.\.?[0-9a-f]+) +\S+ +-> +(\S+)(?: \(forced update\))?$`)
)

// look reads one saved conversation. The result of a row's first command is the row
// after it, that of the second the next one, and so on.
func (a *App) look(ctx context.Context, id string, pr eventwatch.PullRequest) (s saved, err error) {
	waits := map[int]string{} // the steps that hold a result to read, by what was run
	first := true
	var odd error
	err = handoff.EachLine(ctx, a.talks(id, "logs", "transcript_full.jsonl"), func(line []byte) {
		has := func(what string) bool { return bytes.Contains(line, []byte(what)) }
		runs := has(`"run_command"`) && (has("push") || has("create"))
		if len(line) == 0 || !first && len(waits) == 0 && !runs && !has(`"invoke_subagent"`) && !has(`"USER_INPUT"`) {
			return
		}
		var r row
		if json.Unmarshal(line, &r) != nil || r.Step == nil || r.Type == "" {
			if line[len(line)-1] == '\n' { // or it is being written now
				odd = errOther
			}
			return
		}
		first = false
		s.typed = s.typed || r.Type == "USER_INPUT"
		if what, ok := waits[*r.Step]; ok {
			delete(waits, *r.Step)
			if r.Type == "GENERIC" {
				a.came(&s, id, what, r.Content, pr)
			}
		}
		for i, c := range r.Calls {
			switch {
			case c.Name == "invoke_subagent":
				waits[*r.Step+i+1] = ""
			case c.Name != "run_command":
			case c.Args.Command == nil:
				odd = errOther
			default:
				if pushes, creates, _ := proves(*c.Args.Command); pushes > 0 || creates {
					waits[*r.Step+i+1] = *c.Args.Command
				}
			}
		}
	})
	if err != nil && !errors.Is(err, fs.ErrNotExist) {
		err = errUnreadable
	}
	return s, errors.Join(err, odd)
}

// came takes in what came back from a command, or with none from starting a sub-agent.
func (a *App) came(s *saved, id, command, text string, pr eventwatch.PullRequest) {
	if command == "" {
		for _, m := range began.FindAllStringSubmatch(text, -1) {
			s.began = append(s.began, m[1])
		}
		return
	}
	if m := onward.FindStringSubmatch(text); m != nil && m[1] == id {
		raw, _ := hookrt.ReadSmall(a.talks(id, "tasks", m[2]+".log"))
		text = string(raw)
	}
	lines := strings.FieldsFunc(text, func(r rune) bool { return r == '\n' || r == '\r' })
	pushes, creates, alone := proves(command)
	link, old, to, pushed, places := false, strings.Contains(text, "already exists"), "", false, 0
	for _, l := range lines {
		l = strings.TrimRight(l, " \t")
		link = link || strings.EqualFold(l, pr.Link)
		if at, ok := strings.CutPrefix(l, "To "); ok {
			if to = handoff.OnGitHub(at); to != "" { // one push can go to a mirror too
				places++
			}
			if !alone && !strings.Contains(at, "//") { // no file's name has that in it
				to = ""
			}
		} else if !strings.HasPrefix(l, " ") { // a push's lines come right after its place
			to = ""
		}
		if m := pushedTo.FindStringSubmatch(l); m != nil && pr.Branch != "" && m[1] == pr.Branch && strings.EqualFold(to, pr.Repository) {
			pushed = true
		}
	}
	// More places than pushes, and one may be made up. Git's warning about line ends
	// gives a file's name as it is, and that can hold whole lines.
	s.isIts = s.isIts || pushed && places <= pushes && !strings.Contains(text, "in the working copy of")
	// gh gives the link of one that was there before, too.
	s.isIts = s.isIts || link && !old && creates
}

// used is when a session was last written to, or wrote.
func (a *App) used(ctx context.Context, id string) (last time.Time, err error) {
	err = handoff.EachLine(ctx, a.talks(id, "logs", "transcript_full.jsonl"), func(line []byte) {
		var r row
		if json.Unmarshal(line, &r) == nil && (r.Type == "USER_INPUT" || r.Type == "PLANNER_RESPONSE") && r.At.After(last) {
			last = r.At
		}
	})
	return last, err
}
