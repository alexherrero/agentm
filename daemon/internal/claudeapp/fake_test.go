package claudeapp

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"regexp"
	"slices"
	"strings"
	"testing"
	"time"

	"github.com/alexherrero/agentm/daemon/internal/eventwatch"
	"github.com/alexherrero/agentm/daemon/internal/hookrt"
	"github.com/alexherrero/agentm/daemon/internal/readonly"
)

const (
	repo = "ana-example/gadget"
	link = "https://github.com/ana-example/gadget/pull/12"
	idOf = "%s-0000-4000-8000-000000000000" // a session's id, from its short one
)

// mac stands in for one Mac: its folders are real, and the programs are not. It
// does what `claude` was seen to do by hand (2.1.358): a background session keeps its
// process until it is stopped, and is off `claude agents` before its daemon has let go
// of it. Resuming one that something still has makes a copy.
type mac struct {
	t *testing.T
	*App
	closed   bool // the Claude app
	distrust bool // folders under the watcher's are not trusted
	noHook   bool // the hook doesn't run in new sessions
	noTools  bool // the hook runs for prompts only
	first    string
	mute     bool  // claude prints nothing it can be known by
	fails    bool  // claude ends with an error
	crashed  bool  // the process that had a session open is gone, and left its note
	slow     int   // how often a new session is listed before it has a process
	copies   bool  // something else opens the session just before it is resumed
	late     int   // how many looks the daemon still has a session for, once it is off the list
	never    bool  // the daemon never lets go
	skips    int   // how many new sessions answer without opening their start file
	stuck    bool  // no session can be removed
	reused   bool  // every process that is asked about is another program by now
	noPS     error // what ps fails with when it is asked about one process
	lists    int   // how many looks the app needs to have a record of what it is asked to show, 0 for never

	made  int // new sessions so far
	list  []*agent
	calls []string            // every program run, with its arguments
	said  map[string][]string // the prompts each session got, by its short id
	at    map[string]string   // the folder each was started in
	on    func(call string)   // after each call
	going []string            // stopped, and not let go of yet
	dead  []string            // processes that are gone: 7 is the daemon's, 4242 a session's
	shows map[string]int      // the sessions the app was asked to show, and the looks left until it has them
}

// exits is a program that ended with an error, by its exit code.
type exits int

func (e exits) Error() string { return fmt.Sprintf("exit status %d", int(e)) }
func (e exits) ExitCode() int { return int(e) }

func newMac(t *testing.T) *mac {
	t.Helper()
	user := t.TempDir()
	env := hookrt.Env{Getenv: func(k string) string { return map[string]string{"HOME": user, "USERPROFILE": user}[k] }}
	m := &mac{t: t, App: New(env, filepath.Join(user, ".agentm", "watch")), first: "done", said: map[string][]string{}, at: map[string]string{}, shows: map[string]int{}}
	m.isMac, m.tick, m.run, m.look = true, time.Microsecond, m.program, m.passes
	m.put(filepath.Join(m.claude, "settings.json"), `{"hooks":{"PreToolUse":[{"hooks":[{"command":"agentmd hook read-only-sessions"}]}]}}`)
	m.has()
	return m
}

func (m *mac) put(path, text string) {
	m.t.Helper()
	if err := os.MkdirAll(filepath.Dir(path), 0o700); err != nil {
		m.t.Fatal(err)
	}
	if err := os.WriteFile(path, []byte(text), 0o600); err != nil {
		m.t.Fatal(err)
	}
}

// has writes the daemon's own list of the sessions it has.
func (m *mac) has(shorts ...string) {
	workers := map[string]any{}
	for _, s := range shorts {
		workers[s] = map[string]any{"pid": 4242, "sessionId": full(s)}
	}
	raw, _ := json.Marshal(map[string]any{"proto": 1, "supervisorPid": 7, "workers": workers})
	m.put(filepath.Join(m.claude, "daemon", "roster.json"), string(raw))
}

// keeps is the daemon's list after something changed: what runs, and what it was
// slow to let go of.
func (m *mac) keeps() {
	var all []string
	for _, g := range m.list {
		if g.PID != 0 || slices.Contains(m.going, g.ID) {
			all = append(all, g.ID)
		}
	}
	m.has(all...)
}

// passes is one look's worth of time.
func (m *mac) passes() {
	if m.late--; m.late <= 0 && !m.never && len(m.going) > 0 {
		m.going = nil
		m.keeps()
	}
	for short := range m.shows {
		if m.shows[short]--; m.shows[short] == 0 {
			m.appHas(short, "local_"+short, false, false, "OPEN")
		}
	}
}

func (m *mac) program(ctx context.Context, dir, program string, args ...string) (out string, err error) {
	if ctx.Err() != nil {
		return "", ctx.Err()
	}
	call := strings.Join(append([]string{program}, args...), " ")
	m.calls = append(m.calls, call)
	if m.on != nil {
		defer m.on(call)
	}
	switch {
	case program == "ps" && slices.Contains(args, "-p") && slices.Contains(m.dead, args[len(args)-1]):
		return "", exits(1)
	case program == "ps" && slices.Contains(args, "-p") && m.reused:
		return "/usr/sbin/cupsd\n", nil
	case program == "ps" && slices.Contains(args, "-p") && m.noPS != nil:
		return "", m.noPS
	case program == "ps" && slices.Contains(args, "-p") && args[len(args)-1] == "7":
		return "/somewhere/bin/claude\n", nil
	case program == "ps" && slices.Contains(args, "-p"):
		if m.crashed {
			return "", exits(1)
		}
		return "/somewhere/claude.app/Contents/MacOS/claude\n", nil
	case program == "ps" && m.closed:
		return "/sbin/launchd\n/Applications/Claude.app/Contents/Frameworks/Claude Helper.app/Contents/MacOS/Claude Helper\n", nil
	case program == "ps":
		return "/sbin/launchd\n/Applications/Claude.app/Contents/MacOS/Claude\n", nil
	case program == "open":
		m.shows[strings.TrimPrefix(args[1], "claude://resume?session=")[:8]] = m.lists
		return "", nil
	case program == "osascript":
		return "", nil
	case program == "gh":
		return "", os.MkdirAll(args[3], 0o700)
	case program != "claude":
		m.t.Fatalf("ran %s", call)
	case args[0] == "agents":
		list := slices.Clone(m.list)
		if n := len(list); n > 0 && m.slow > 0 {
			m.slow--
			list[n-1] = &agent{ID: list[n-1].ID, SessionID: list[n-1].SessionID, State: "working"}
		}
		raw, err := json.Marshal(list)
		return string(raw) + "\nWarning: this sign-in ends soon.\n", err
	case args[0] == "stop":
		if g := m.agent(args[1]); g.PID != 0 && (m.late > 0 || m.never) {
			m.going = append(m.going, g.ID)
		}
		m.agent(args[1]).PID = 0
		m.keeps()
		return "stopped", nil
	case args[0] == "rm" && m.stuck:
		return "", errors.New("exit status 1")
	case args[0] == "rm":
		m.list = slices.DeleteFunc(m.list, func(g *agent) bool { return g.ID == args[1] })
		return "removed", nil
	case args[0] != "--bg":
		m.t.Fatalf("ran %s", call)
	}
	if m.fails {
		return "API error", errors.New("exit status 1")
	}
	if m.distrust && strings.HasPrefix(dir, m.home) {
		return "Workspace not trusted. Run `claude` in it once", errors.New("exit status 1")
	}
	split := slices.Index(args, "--")
	prompt := args[split+1]
	if len(args) != split+2 {
		m.t.Errorf("the prompt isn't the one last argument: %q", args)
	}
	short := fmt.Sprintf("%08x", m.made+1)
	if i := slices.Index(args, "--resume"); i >= 0 {
		short = args[i+1][:8]
		isOpen := hookrt.Exists(filepath.Join(m.claude, "sessions", short+".json")) && !m.crashed
		if g := m.agent(short); m.copies || isOpen || g != nil && g.PID != 0 || slices.Contains(m.going, short) {
			short = "c0c0c0c0"
		} else if g != nil {
			m.list = slices.DeleteFunc(m.list, func(x *agent) bool { return x == g })
		}
	} else {
		m.made++
		m.hook(short, prompt)
	}
	m.list = append(m.list, &agent{PID: 4242, ID: short, SessionID: fmt.Sprintf(idOf, short), Kind: "background", Status: "idle", State: m.first})
	m.keeps()
	m.said[short], m.at[short] = append(m.said[short], prompt), dir
	if m.mute {
		return "", nil
	}
	return "backgrounded · " + short + " · a name\n", nil
}

// opens has the app keep a process for a session, which only its own note shows.
func (m *mac) opens(short string) {
	m.t.Helper()
	m.put(filepath.Join(m.claude, "sessions", short+".json"), fmt.Sprintf(`{"pid":9,"sessionId":%q,"kind":"interactive","spare":true}`, full(short)))
}

func (m *mac) agent(short string) *agent {
	if i := slices.IndexFunc(m.list, func(g *agent) bool { return g.ID == short }); i >= 0 {
		return m.list[i]
	}
	return nil
}

// offered finds the start file that a first prompt names.
var offered = regexp.MustCompile(`^Read the file (.+\.md)[ ,]`)

// hook runs the real hook, as Claude Code does for a new session's prompt and for
// the one read that the prompt asks for, and saves the session as Claude Code does.
func (m *mac) hook(short, prompt string) {
	found := offered.FindStringSubmatch(prompt)
	if found == nil {
		return
	}
	skips := m.skips > 0
	m.skips--
	read := map[string]any{"file_path": found[1]}
	rows := []string{says(1, "", "dontAsk", prompt)}
	if !skips {
		rows = append(rows, line(1, "", "assistant", map[string]any{"message": map[string]any{"content": []any{map[string]any{"type": "tool_use", "name": "Read", "input": read}}}}))
	}
	m.saves(short, append(rows, line(1, "", "assistant", map[string]any{"message": map[string]any{"content": []any{map[string]any{"type": "text", "text": "ready"}}}}))...)
	if m.noHook {
		return
	}
	env := hookrt.Env{Getenv: func(k string) string { return map[string]string{"AGENTM_WATCH_HOME": m.home, "HOME": m.user}[k] }}
	run := func(payload map[string]any) {
		payload["session_id"] = full(short)
		raw, _ := json.Marshal(payload)
		hookrt.Main(readonly.Hook, nil, strings.NewReader(string(raw)), &strings.Builder{}, &strings.Builder{}, env)
	}
	run(map[string]any{"hook_event_name": "UserPromptSubmit", "prompt": prompt})
	if !m.noTools && !skips {
		run(map[string]any{"hook_event_name": "PreToolUse", "tool_name": "Read", "tool_input": read})
	}
}

// prompts is what every session together was asked, without the harmless first ones.
func (m *mac) prompts() (all []string) {
	for _, said := range m.said {
		for _, p := range said {
			if !strings.HasSuffix(p, "Answer only: ready.") && !offered.MatchString(p) {
				all = append(all, p)
			}
		}
	}
	return all
}

func (m *mac) ran(what string) (n int) {
	for _, c := range m.calls {
		if strings.HasPrefix(c, what) {
			n++
		}
	}
	return n
}

// trusts makes a repository's folder that Claude Code knows.
func (m *mac) trusts(at, url string, trusted bool) string {
	m.t.Helper()
	dir := filepath.Join(m.user, at)
	m.put(filepath.Join(dir, ".git", "config"), "[core]\n\tbare = false\n[remote \"origin\"]\n\turl = "+url+"\n[branch \"main\"]\n\tremote = origin\n")
	known := map[string]map[string]map[string]any{"projects": {}}
	if raw, err := os.ReadFile(m.trusted); err == nil {
		_ = json.Unmarshal(raw, &known)
	}
	known["projects"][dir] = map[string]any{"hasTrustDialogAccepted": trusted}
	raw, _ := json.Marshal(known)
	m.put(m.trusted, string(raw))
	return dir
}

func aJob(id string, readOnly bool) eventwatch.Job {
	return eventwatch.Job{ID: strings.Repeat(id, 16), Name: "gadget: 2 updates waiting", Prompt: "Look at " + link + ".", ReadOnly: readOnly, Repository: repo}
}

func isUnsure(err error) bool {
	var u eventwatch.Unsure
	return errors.As(err, &u)
}
