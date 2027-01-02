package antigravityapp

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"io/fs"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"strings"
	"time"

	"github.com/alexherrero/agentm/daemon/internal/handoff"
	"github.com/alexherrero/agentm/daemon/internal/hookrt"
)

// helper is AgentM Watch, the watcher's half inside the Antigravity app. The app runs
// it with the person's full access, so this is all it does: it takes an order once,
// and runs agentapi for it. It asks nobody else anything, and keeps only which session
// got a job.
type helper struct {
	home string
	api  func(ctx context.Context, project string, args ...string) (out string, err error)
	tick time.Duration
}

// Help runs until the app stops it. The app starts it again when it ends by itself,
// which it does once this program was replaced by a newer one.
func Help(ctx context.Context, env hookrt.Env, home string) error {
	if env.Get("ANTIGRAVITY_LS_ADDRESS") == "" {
		return errors.New("only the Antigravity app can start this: switch on AgentM Watch on its Automations page")
	}
	program, first := env.Get("ANTIGRAVITY_AGENTAPI_EXE"), []string{"agentapi"}
	if !filepath.IsAbs(program) {
		program, first = "agentapi", nil
	}
	h := helper{home: home, tick: 2 * time.Second, api: func(ctx context.Context, project string, args ...string) (string, error) {
		cmd := exec.CommandContext(ctx, program, append(first, args...)...)
		var out bytes.Buffer
		cmd.Stdout = &out
		cmd.WaitDelay = 5 * time.Second
		if project != "" {
			cmd.Env = append(os.Environ(), "ANTIGRAVITY_PROJECT_ID="+project)
		}
		err := cmd.Run()
		return out.String(), err
	}}
	self, err := os.Executable()
	if err != nil {
		return err
	}
	was, err := os.Stat(self)
	if err != nil {
		return err
	}
	parent := os.Getppid()
	return h.work(ctx, func() bool {
		now, err := os.Stat(self)
		return os.Getppid() != parent || err != nil || !os.SameFile(was, now)
	})
}

// work takes orders until it is told to stop, or is over.
func (h helper) work(ctx context.Context, over func() bool) error {
	alive := own(h.home, "alive")
	if err := os.MkdirAll(filepath.Dir(alive), 0o700); err != nil {
		return err
	}
	if err := hookrt.ReplacePrivateFile(alive, ""); err != nil {
		return err
	}
	beating, stop := context.WithCancel(ctx)
	ended := make(chan struct{})
	go func() { // on its own, since an order can take a minute
		defer close(ended)
		for {
			select {
			case <-beating.Done():
				return
			case <-time.After(2 * h.tick):
				_ = hookrt.ReplacePrivateFile(alive, "")
			}
		}
	}()
	defer func() {
		stop()
		<-ended
		// It stays, as the sign that the person has switched this on.
		_ = os.Chtimes(alive, time.Unix(0, 0), time.Unix(0, 0))
	}()
	for !over() {
		orders, _ := filepath.Glob(own(h.home, "orders", "*.json"))
		for _, path := range orders {
			if ctx.Err() == nil {
				h.take(ctx, path)
			}
		}
		select {
		case <-ctx.Done():
			return nil
		case <-time.After(h.tick):
		}
	}
	return nil
}

var jobForm = regexp.MustCompile(`^[0-9a-f]{16}$`)

// take does what an order says, if it is the first to claim its job. One it can't
// read is left: the watcher takes it back.
func (h helper) take(ctx context.Context, path string) {
	job := strings.TrimSuffix(filepath.Base(path), ".json")
	raw, err := hookrt.ReadSmall(path)
	var o order
	if err != nil || !jobForm.MatchString(job) || json.Unmarshal(raw, &o) != nil || !o.isWhole() {
		return
	}
	f := fates(h.home)
	if mine, err := f.Claim(job, handoff.Sending); err != nil || !mine {
		return
	}
	// From here on it isn't cut short: it either goes out or it doesn't.
	ctx, cancel := context.WithTimeout(context.WithoutCancel(ctx), 3*time.Minute)
	defer cancel()
	how, why := h.do(ctx, job, o)
	_ = f.Mark(job, how, why)
}

func (h helper) do(ctx context.Context, job string, o order) (how, why string) {
	session, tries := o.Session, 1
	if session == "" {
		said, how, why := h.ask(ctx, o.Project, "new-conversation", "--model=pro", "--title="+o.Title, "--", o.Opening)
		if how != handoff.WentOut {
			return how, why
		}
		if session = said.Response.New.ID; !uuid.MatchString(session) {
			return unclear, "Antigravity didn't say which session it started"
		}
		tries = 5 // the session is there now, and is no use without its job
	}
	for {
		// --as-user makes it the person's own message. Nothing after -- is an option.
		_, how, why = h.ask(ctx, "", "send-message", "--as-user", "--", session, o.Prompt)
		if tries--; how != handoff.Refused || tries == 0 {
			break
		}
		time.Sleep(h.tick)
	}
	if how != handoff.Refused {
		h.keep(job, given{session, o.Repository, o.Number})
	}
	if how == handoff.Refused && o.Session == "" {
		return how, noJob
	}
	return how, why
}

// keep writes down which session got a job, to know it by later. Without it, the next
// job about the same pull request opens another.
func (h helper) keep(job string, g given) {
	at := own(h.home, "sessions", job+".json")
	raw, err := json.Marshal(g)
	if err == nil && os.MkdirAll(filepath.Dir(at), 0o700) == nil {
		_ = hookrt.ReplacePrivateFile(at, string(raw)+"\n")
	}
}

// noJob leaves an empty session in the app, so a start isn't tried again at once.
const noJob = "Antigravity opened a session and wouldn't give it its job"

// answer is what agentapi prints.
type answer struct {
	Response struct {
		New struct {
			ID string `json:"conversationId"`
		} `json:"newConversation"`
	} `json:"response"`
	Error string `json:"error"`
}

// ask runs one of Antigravity's commands. What it prints is never passed on, since it
// can hold anything: why is one of the sentences here.
func (h helper) ask(ctx context.Context, project string, args ...string) (said answer, how, why string) {
	ctx, cancel := context.WithTimeout(ctx, time.Minute)
	defer cancel()
	out, err := h.api(ctx, project, args...)
	var notFound *exec.Error
	var notRun *fs.PathError
	if errors.As(err, &notFound) || errors.As(err, &notRun) {
		return said, handoff.Refused, "Antigravity's own command for sessions isn't there"
	}
	if json.Unmarshal([]byte(out), &said) != nil || said.Error == "" && err != nil {
		return said, unclear, "Antigravity didn't say how it went"
	}
	if said.Error == "" {
		return said, handoff.WentOut, ""
	}
	for _, e := range surely {
		if strings.Contains(strings.ToLower(said.Error), e.has) {
			return said, handoff.Refused, e.why
		}
	}
	return said, unclear, "Antigravity met an error, and may have passed it on all the same"
}

// surely are the errors after which nothing was started or sent.
var surely = []struct{ has, why string }{
	{"code = notfound", "Antigravity doesn't have its session or its project"},
	{"code = resourceexhausted", "Antigravity has nothing left of its limit for now"},
	{"error while dialing", "AgentM Watch couldn't reach Antigravity"},
	{"antigravity_", "AgentM Watch couldn't reach Antigravity"},
	{"code = unauthenticated", "Antigravity isn't signed in, or refused AgentM Watch"},
	{"code = permissiondenied", "Antigravity refused it"},
	{"code = invalidargument", "Antigravity refused it"},
	{"code = unimplemented", "this version of Antigravity can't do it"},
	{"only be used by a sidecar", "Antigravity refused it"},
	{"failed to fetch available models", "AgentM Watch couldn't reach Antigravity"},
	{"usage:", "this version of Antigravity can't do it"},
}
