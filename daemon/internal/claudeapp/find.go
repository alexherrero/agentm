package claudeapp

import (
	"bufio"
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"io"
	"io/fs"
	"os"
	"path/filepath"
	"regexp"
	"runtime"
	"strings"
	"sync"
	"time"

	"github.com/alexherrero/agentm/daemon/internal/eventwatch"
	"github.com/alexherrero/agentm/daemon/internal/hookrt"
)

// evidence is what a session's saved file shows about a pull request.
type evidence struct {
	created bool // its own command opened it, and got the link back
	pushed  bool // it pushed to a branch of that name
	there   bool // that push says it went to the pull request's repository
	linked  bool // Claude Code itself tied the session to the pull request
}

func (e evidence) isIts() bool { return e.created || e.pushed && (e.there || e.linked) }

var errUnreadable = errors.New("some of the saved sessions can't be opened")

// SessionFor reads every saved session on this Mac. What counts is what a session
// did: the results of its own commands, as Claude Code recorded them.
func (a *App) SessionFor(ctx context.Context, pr eventwatch.PullRequest) (*eventwatch.Session, error) {
	followed, err := a.followed(pr.Link)
	if err != nil {
		return nil, err
	}
	if followed != "" {
		return &eventwatch.Session{ID: followed, Follows: true}, nil
	}
	files, err := a.saved()
	if err != nil {
		return nil, err
	}
	seen := map[string]evidence{} // by the session's own file: a sub-agent's work is its session's
	var unread error
	var mu sync.Mutex
	var all sync.WaitGroup
	next := make(chan [2]string)
	for range min(runtime.NumCPU(), 8) {
		all.Go(func() {
			for f := range next {
				e, err := look(ctx, f[0], pr)
				mu.Lock()
				was := seen[f[1]]
				seen[f[1]] = evidence{was.created || e.created, was.pushed || e.pushed, was.there || e.there, was.linked || e.linked}
				if err != nil && !errors.Is(err, fs.ErrNotExist) {
					unread = errUnreadable
				}
				mu.Unlock()
			}
		})
	}
	for _, f := range files {
		if ctx.Err() != nil {
			break
		}
		next <- f
	}
	close(next)
	all.Wait()
	if ctx.Err() != nil {
		return nil, ctx.Err()
	}
	var last *eventwatch.Session
	for path, e := range seen {
		if !e.isIts() {
			continue
		}
		s, err := about(path)
		if errors.Is(err, fs.ErrNotExist) {
			continue // it was deleted, and only its sub-agents' files are left
		}
		if err != nil {
			unread = errUnreadable
			continue
		}
		if s.dir == "" {
			continue // its folder is gone, and it can't be opened without
		}
		if last == nil || s.last.After(last.LastUsed) {
			last = &eventwatch.Session{ID: s.id, LastUsed: s.last}
		}
	}
	if last == nil {
		return nil, unread
	}
	return last, nil
}

// saved is every saved conversation, each with the file of the session it is part of.
func (a *App) saved() (files [][2]string, err error) {
	root := filepath.Join(a.claude, "projects")
	projects, err := os.ReadDir(root)
	if errors.Is(err, fs.ErrNotExist) {
		return nil, nil
	}
	if err != nil {
		return nil, errUnreadable
	}
	for _, p := range projects {
		dir := filepath.Join(root, p.Name())
		if !p.IsDir() {
			continue
		}
		err := filepath.WalkDir(dir, func(path string, d fs.DirEntry, err error) error {
			if errors.Is(err, fs.ErrNotExist) {
				return nil
			}
			if err != nil {
				return err
			}
			if d.IsDir() || filepath.Ext(path) != ".jsonl" {
				return nil
			}
			rel, err := filepath.Rel(dir, path)
			if err != nil {
				return err
			}
			first, _, isPart := strings.Cut(filepath.ToSlash(rel), "/")
			own := path
			if isPart {
				own = filepath.Join(dir, first+".jsonl")
			}
			files = append(files, [2]string{path, own})
			return nil
		})
		if err != nil {
			return nil, errUnreadable
		}
	}
	return files, nil
}

// eachLine gives a saved file's lines, which can be very long. They are only good
// until the next one.
func eachLine(ctx context.Context, path string, do func(line []byte)) error {
	f, err := os.Open(path)
	if err != nil {
		return err
	}
	defer f.Close()
	r := bufio.NewReaderSize(f, 1<<18)
	var long []byte
	for ctx.Err() == nil {
		part, err := r.ReadSlice('\n')
		if errors.Is(err, bufio.ErrBufferFull) {
			long = append(long, part...)
			continue
		}
		if len(long) > 0 {
			long = append(long, part...)
			part = long
		}
		do(part)
		long = long[:0]
		if errors.Is(err, io.EOF) {
			return nil
		}
		if err != nil {
			return err
		}
	}
	return ctx.Err()
}

// row is the part of a saved line that is read.
type row struct {
	Type           string    `json:"type"`
	CWD            string    `json:"cwd"`
	Timestamp      time.Time `json:"timestamp"`
	PermissionMode string    `json:"permissionMode"`
	PRURL          string    `json:"prUrl"`
	Message        struct {
		Content json.RawMessage `json:"content"`
	} `json:"message"`
	Result json.RawMessage `json:"toolUseResult"`
}

type block struct {
	Type    string `json:"type"`
	ID      string `json:"id"`
	Name    string `json:"name"`
	UseID   string `json:"tool_use_id"`
	IsError bool   `json:"is_error"`
	Input   struct {
		Command string `json:"command"`
		Path    string `json:"file_path"`
	} `json:"input"`
	Content json.RawMessage `json:"content"`
}

var creates = regexp.MustCompile(`\bgh\s+pr\s+create\b`)

func look(ctx context.Context, path string, pr eventwatch.PullRequest) (e evidence, err error) {
	link := []byte(pr.Link)
	if i := bytes.LastIndex(link, []byte("/pull/")); i >= 0 {
		link = link[i:] // the names before it can be written in any case
	}
	creating := map[string]bool{} // the session's commands that open a pull request
	err = eachLine(ctx, path, func(line []byte) {
		hasLink := bytes.Contains(line, link)
		did := bytes.Contains(line, []byte(`"gitOperation"`))
		opens := bytes.Contains(line, []byte("create")) && bytes.Contains(line, []byte(`"tool_use"`))
		if !hasLink && !did && !opens {
			return
		}
		var r row
		if json.Unmarshal(line, &r) != nil {
			return
		}
		if r.Type == "pr-link" && strings.EqualFold(r.PRURL, pr.Link) {
			e.linked = true
		}
		var blocks []block
		_ = json.Unmarshal(r.Message.Content, &blocks)
		switch r.Type {
		case "assistant":
			for _, b := range blocks {
				if b.Type == "tool_use" && b.Name == "Bash" && creates.MatchString(b.Input.Command) {
					creating[b.ID] = true
				}
			}
		case "user":
			for _, b := range blocks {
				if b.Type != "tool_result" || b.IsError || !creating[b.UseID] {
					continue
				}
				// gh gives the link of one that was there before, too.
				if text := textOf(b.Content); hasLine(text, pr.Link) && !strings.Contains(text, "already exists") {
					e.created = true
				}
			}
			e.did(r.Result, pr)
		}
	})
	return e, err
}

// did reads Claude Code's own note of what a command did with git.
func (e *evidence) did(result json.RawMessage, pr eventwatch.PullRequest) {
	var r struct {
		Out string `json:"stdout"`
		Err string `json:"stderr"`
		Git struct {
			Push struct {
				Branch string `json:"branch"`
			} `json:"push"`
			PR struct {
				URL    string `json:"url"`
				Action string `json:"action"`
			} `json:"pr"`
		} `json:"gitOperation"`
	}
	if json.Unmarshal(result, &r) != nil {
		return // a result that is only text
	}
	if r.Git.PR.Action == "created" && strings.EqualFold(r.Git.PR.URL, pr.Link) {
		e.created = true
	}
	if pr.Branch == "" || r.Git.Push.Branch != pr.Branch {
		return
	}
	_, name, _ := strings.Cut(pr.Repository, "/")
	said, could := false, false // where the push went, and that it could be the pull request's project or a fork
	for line := range strings.Lines(r.Out + "\n" + r.Err) {
		to, ok := strings.CutPrefix(strings.TrimSpace(line), "To ")
		if !ok || strings.Contains(to, " ") {
			continue
		}
		said = true
		m := origin.FindStringSubmatch(to)
		// A name without a dot is one the person gave GitHub in their ssh settings.
		isAlias := m == nil && !strings.Contains(to, "://") && !strings.Contains(strings.SplitN(to, ":", 2)[0], ".")
		its := to[strings.LastIndexAny(to, "/:")+1:]
		could = could || (m != nil || isAlias) && strings.EqualFold(strings.TrimSuffix(its, ".git"), name)
		e.there = e.there || m != nil && strings.EqualFold(m[1], pr.Repository)
	}
	e.pushed = e.pushed || could || !said
}

func hasLine(text, line string) bool {
	for l := range strings.Lines(text) {
		if strings.EqualFold(strings.TrimSpace(l), line) {
			return true
		}
	}
	return false
}

// textOf is a result's text, which is saved whole or in blocks.
func textOf(raw json.RawMessage) string {
	var whole string
	if json.Unmarshal(raw, &whole) == nil {
		return whole
	}
	var parts []struct {
		Text string `json:"text"`
	}
	_ = json.Unmarshal(raw, &parts)
	all := ""
	for _, p := range parts {
		all += p.Text + "\n"
	}
	return all
}

// kept is what a session's own file says of it.
type kept struct {
	id   string
	dir  string // where it was started, "" once that is gone
	mode string // the permission mode it was last in
	last time.Time
}

func about(path string) (kept, error) {
	k := kept{id: strings.TrimSuffix(filepath.Base(path), ".jsonl")}
	first := ""
	err := eachLine(context.Background(), path, func(line []byte) {
		var r row
		if json.Unmarshal(line, &r) != nil {
			return
		}
		// A change of mode has a row of its own, and may come after the last prompt.
		if (r.Type == "user" || r.Type == "permission-mode") && r.PermissionMode != "" {
			k.mode = r.PermissionMode
		}
		if r.Type != "user" && r.Type != "assistant" {
			return
		}
		if first == "" {
			first = r.CWD
		}
		if r.Timestamp.After(k.last) {
			k.last = r.Timestamp
		}
	})
	if first != "" && hookrt.IsDir(first) {
		k.dir = first
	}
	return k, err
}

// record is the app's own note of a session.
type record struct {
	App      string `json:"sessionId"`    // the app's id for it
	Session  string `json:"cliSessionId"` // Claude Code's
	Archived bool   `json:"isArchived"`
	PRs      []struct {
		URL     string `json:"url"`
		State   string `json:"state"`
		AutoFix bool   `json:"autoFix"`
	} `json:"prs"`
}

func (a *App) eachRecord(do func(record)) error {
	return filepath.WalkDir(a.records, func(path string, d fs.DirEntry, err error) error {
		if errors.Is(err, fs.ErrNotExist) {
			return nil
		}
		if err != nil {
			return errUnreadable
		}
		if d.IsDir() || !strings.HasPrefix(d.Name(), "local_") || filepath.Ext(path) != ".json" {
			return nil
		}
		raw, err := hookrt.ReadSmall(path)
		if errors.Is(err, fs.ErrNotExist) {
			return nil
		}
		if err != nil {
			return errUnreadable
		}
		var r record
		if json.Unmarshal(raw, &r) == nil { // one that is being written is read next time
			do(r)
		}
		return nil
	})
}

// followed is a session for which the app follows the pull request by itself
// (Auto-fix), "" for none.
func (a *App) followed(link string) (session string, err error) {
	err = a.eachRecord(func(r record) {
		for _, pr := range r.PRs {
			if !r.Archived && pr.AutoFix && strings.EqualFold(pr.State, "open") && strings.EqualFold(pr.URL, link) {
				session = r.Session
			}
		}
	})
	return session, err
}

// recordOf is the app's record of a session, nil when it has none.
func (a *App) recordOf(session string) (found *record, err error) {
	err = a.eachRecord(func(r record) {
		if r.Session == session && (found == nil || found.Archived) {
			found = &r
		}
	})
	return found, err
}
