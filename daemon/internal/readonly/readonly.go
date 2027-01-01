// Package readonly holds the sessions that the event watcher opened to read, and
// whatever they start, to reading. It is the watcher's half (which sessions) and
// the hook's (which tool calls), so that the two can't disagree about the folders.
package readonly

import (
	"bufio"
	"bytes"
	"encoding/json"
	"errors"
	"io"
	"io/fs"
	"os"
	"path/filepath"
	"regexp"
	"slices"
	"strings"

	"github.com/alexherrero/agentm/daemon/internal/hookrt"
)

// Dir is the watcher's folder. In it:
//
//	held/<session>    a session held to reading until its user writes in it: nothing removes one
//	offers/<job>.md   what a new session's first prompt names, by which the hook knows to hold it
//	notes/<job>/      where it may write its notes
//	rooms/<job>/      an empty folder to work in; every session in one is held
type Dir string

var (
	jobForm     = regexp.MustCompile(`^[0-9a-f]{16}$`)
	sessionForm = regexp.MustCompile(`^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$`)
)

// IsSession says whether an id is one Claude Code gives a session.
func IsSession(id string) bool { return sessionForm.MatchString(id) }

func (d Dir) held(session string) string { return filepath.Join(string(d), "held", session) }
func (d Dir) offer(job string) string    { return filepath.Join(string(d), "offers", job+".md") }
func (d Dir) opening(job string) string {
	// With the answer in the prompt, a model can skip the file.
	return "Read the file " + d.offer(job) + " and answer only with the word it gives at its end."
}
func (d Dir) shown(job string) string  { return filepath.Join(string(d), "offers", job+".shown") }
func (d Dir) record(job string) string { return filepath.Join(string(d), "offers", job+".json") }

// Notes is where a job's session may write.
func (d Dir) Notes(job string) string { return filepath.Join(string(d), "notes", job) }

// Rooms holds the empty folders.
func (d Dir) Rooms() string { return filepath.Join(string(d), "rooms") }

// Offer makes ready for a session to be held, and gives the prompt to open it with.
// The hook holds the session when that prompt arrives, before a model has seen it.
// The prompt asks for one read, by which the hook shows that it judges the session's
// tool calls, too (see Taken).
//
// scripts are the programs the session may run besides, by their whole paths.
func (d Dir) Offer(job string, scripts []string) (prompt string, err error) {
	if !jobForm.MatchString(job) {
		return "", errors.New("a job's id is 16 hex digits")
	}
	notes := d.Notes(job)
	for _, dir := range []string{filepath.Join(string(d), "held"), filepath.Join(string(d), "offers"), notes} {
		if err := os.MkdirAll(dir, 0o700); err != nil {
			return "", err
		}
	}
	raw, err := json.Marshal(record{job, scripts})
	if err != nil {
		return "", err
	}
	if err := hookrt.ReplacePrivateFile(d.record(job), string(raw)+"\n"); err != nil {
		return "", err
	}
	run := ""
	for _, s := range scripts {
		run += "- Allowed: `bash " + s + "` or `python3 " + s + "`, whichever it is, with plain arguments, and `< FILE` for one of your notes.\n"
	}
	return d.opening(job), hookrt.ReplacePrivateFile(d.offer(job), "This session may only read, and code holds it and its sub-agents to that, until the user types a message in it in the Claude app.\n\n"+
		"- Allowed: reading and searching files, starting sub-agents, and one plain `gh` command at a time that only reads, such as `gh pr view 12` or `gh pr diff 12`.\n"+
		"- Notes: write them straight into `"+notes+"`, as .md, .txt or .json files. Nothing can be written anywhere else.\n"+run+
		"- Refused: everything else, so don't try to edit, run, push, comment, approve or merge.\n\n"+
		"The word to answer with: ready\n")
}

// Withdraw ends an offer, taken or not.
func (d Dir) Withdraw(job string) {
	_ = os.Remove(d.offer(job))
	_ = os.Remove(d.record(job))
	_ = os.Remove(d.shown(job))
}

// Taken says whether the hook held a session from its first prompt on, and has
// judged a call of its since.
func (d Dir) Taken(job, session string) bool {
	who, err := os.ReadFile(d.shown(job))
	return err == nil && string(who) == session && d.Holds(session)
}

// Holds says whether a session is listed as held.
func (d Dir) Holds(session string) bool { return hookrt.Exists(d.held(session)) }

// Offers says whether a path is the file that a job's first prompt names.
func (d Dir) Offers(job, path string) bool { return filepath.Clean(path) == d.offer(job) }

// record is what a session is held to.
type record struct {
	Job     string   `json:"job"`
	Scripts []string `json:"scripts,omitempty"`
}

// opens lists the session whose prompt is an offer's.
func (d Dir) opens(session, prompt string) error {
	if !strings.HasPrefix(strings.TrimSpace(prompt), "Read the file "+filepath.Join(string(d), "offers")) {
		return nil // no other prompt is ever stopped
	}
	offers, err := os.ReadDir(filepath.Join(string(d), "offers"))
	if errors.Is(err, fs.ErrNotExist) {
		return nil
	}
	for _, o := range offers {
		job, isOffer := strings.CutSuffix(o.Name(), ".md")
		if !isOffer || !jobForm.MatchString(job) || strings.TrimSpace(prompt) != d.opening(job) || !IsSession(session) {
			continue
		}
		raw, err := hookrt.ReadSmall(d.record(job))
		if err != nil {
			return err
		}
		return hookrt.ReplacePrivateFile(d.held(session), string(raw))
	}
	return err
}

// shows writes down that a held session's read of its offer was judged.
func (d Dir) shows(session, path string) error {
	job, isOffer := strings.CutSuffix(filepath.Base(path), ".md")
	if !isOffer || !jobForm.MatchString(job) || !d.Offers(job, path) || !hookrt.Exists(path) {
		return nil
	}
	var its record
	if raw, err := os.ReadFile(d.held(session)); err != nil || json.Unmarshal(raw, &its) != nil || its.Job != job {
		return nil // another session's read shows nothing about this one
	}
	return hookrt.ReplacePrivateFile(d.shown(job), session)
}

// limits are what a held session may do besides reading.
type limits struct {
	notes   string // the folder it may write in, "" for none
	scripts []string
}

// holds says whether a session is held, and to what. A copy has an id of its own,
// but its saved file names the session it was made from, and one opened in a room
// is held by its folder.
func (d Dir) holds(session, saved, cwd string) (may limits, held bool, err error) {
	ids := []string{session}
	from, err := madeFrom(saved)
	if err != nil {
		return may, false, err
	}
	for _, id := range append(ids, from...) {
		if !IsSession(id) {
			continue
		}
		raw, err := os.ReadFile(d.held(id))
		if errors.Is(err, fs.ErrNotExist) {
			continue
		}
		var r record
		if err == nil && json.Unmarshal(raw, &r) == nil && jobForm.MatchString(r.Job) {
			may = limits{d.Notes(r.Job), r.Scripts}
		}
		return may, true, nil
	}
	return may, inside(d.Rooms(), cwd), nil
}

// inApp is the name Claude Code gives the Claude desktop app.
const inApp = "claude-desktop"

// told says whether the user has written in a session themself, which ends its limit.
//
// Claude Code saves where each message came from, before the session's next tool call.
// The watcher's own prompts go in with the claude command, and are marked as a
// person's too, so only one from the app counts. Messages from other sessions, from
// plugins and notices carry other marks. A scheduled task carries this one, but its
// text, like a slash command's, begins with a tag.
//
// The prompt a session begins with never counts. Here it is the watcher's, and a
// session started from a held one can begin with an agent's words that carry the
// user's mark: those of a task the user clicked on.
//
// A held session can't write in the file, and what it reads is saved there as text
// inside a row, never as a row.
//
// For a sub-agent's call, the session must have started it after that message. One
// that ran before may be waiting, on a stranger's word, for the limit to end.
func told(saved, agent string) (bool, error) {
	if saved == "" {
		return false, nil
	}
	start := ""
	if agent != "" {
		if start = startOf(saved, agent); start == "" {
			return false, nil
		}
	}
	f, err := os.Open(saved)
	if errors.Is(err, fs.ErrNotExist) {
		return false, nil
	}
	if err != nil {
		return false, err
	}
	defer f.Close()
	lines := bufio.NewReader(f)
	for begun, free := false, false; ; {
		line, err := lines.ReadBytes('\n')
		if !begun {
			begun = prompts(line)
		} else if !free && bytes.Contains(line, []byte(`"`+inApp+`"`)) && bytes.Contains(line, []byte(`"human"`)) && typed(line) {
			if free = true; start == "" {
				return true, nil
			}
		}
		if start != "" && bytes.Contains(line, []byte(start)) && calls(line, start) {
			return free, nil // the first time counts, should the row be saved again
		}
		if errors.Is(err, io.EOF) {
			return false, nil
		}
		if err != nil {
			return false, err
		}
	}
}

// begun says whether a session has had a prompt yet. The first never counts.
func begun(saved string) bool {
	f, err := os.Open(saved)
	if err != nil {
		return false
	}
	defer f.Close()
	for lines := bufio.NewReader(f); ; {
		line, err := lines.ReadBytes('\n')
		if prompts(line) {
			return true
		}
		if err != nil {
			return false
		}
	}
}

// prompts says whether a saved row is a prompt, whoever wrote it.
func prompts(line []byte) bool {
	var row struct {
		Type   string `json:"type"`
		Source string `json:"promptSource"`
	}
	return json.Unmarshal(line, &row) == nil && row.Type == "user" && row.Source != ""
}

var agentForm = regexp.MustCompile(`^[A-Za-z0-9_-]{1,80}$`)

// startOf is the id of the session's own call that a sub-agent comes from, through
// however many others. It is empty for one that can't be traced.
func startOf(saved, agent string) string {
	for range 10 {
		if !agentForm.MatchString(agent) {
			return ""
		}
		raw, err := hookrt.ReadSmall(filepath.Join(strings.TrimSuffix(saved, ".jsonl"), "subagents", "agent-"+agent+".meta.json"))
		var from struct {
			Call   string `json:"toolUseId"`
			Parent string `json:"parentAgentId"`
		}
		if err != nil || json.Unmarshal(raw, &from) != nil {
			return ""
		}
		if from.Parent == "" {
			return from.Call
		}
		agent = from.Parent
	}
	return ""
}

// block is a part of a saved message.
type block struct {
	Type string `json:"type"`
	Text string `json:"text"`
	ID   string `json:"id"`
}

// calls says whether a saved row is the session making the call with this id.
func calls(line []byte, id string) bool {
	var row struct {
		Type      string `json:"type"`
		Sidechain bool   `json:"isSidechain"`
		Message   struct {
			Content []block `json:"content"`
		} `json:"message"`
	}
	return json.Unmarshal(line, &row) == nil && row.Type == "assistant" && !row.Sidechain &&
		slices.ContainsFunc(row.Message.Content, func(b block) bool { return b.Type == "tool_use" && b.ID == id })
}

// tagged is text that begins with a tag, as what Claude Code and the app write does,
// or with a comment, by which an agent says that it wrote a prompt.
var tagged = regexp.MustCompile(`^<(!|[A-Za-z][A-Za-z0-9_-]*[\s/>])`)

// resumed is what the app itself says to set a session going again after an error, a
// sleep, a usage limit, a restart or a sign-in, or when the user presses a button for
// it. Some are sent on a timer, with nobody there, and are saved as the user's with
// nothing to tell them apart but the words. Those on a timer are in English whatever
// the app's language is.
var resumed = regexp.MustCompile(`(?i)^(` +
	`[^\n]{0,200}while you were working\b[^\n]{0,600}continue from where you left off` +
	`|try again[\s.!?]*$` +
	`|I signed in\. Please retry the step that needed it` +
	`|I connected it\. Please use it for this task` +
	`|\[The user (signed in|connected)` +
	`|A check-in that you had scheduled in this session didn't run)`)

// unsaid is what Claude Code saves with words it was told, or has reason to think,
// the user didn't type: an agent's suggestion that they clicked on, for one.
type unsaid struct {
	Text      bool `json:"textNotTyped"`
	Host      bool `json:"hostSaysNotTyped"`
	Maybe     bool `json:"mayNotBeTyped"`
	Connector bool `json:"fromConnector"`
}

// typed says whether a saved row is words the user typed in the app.
func typed(line []byte) bool {
	type origin struct {
		Kind string `json:"kind"`
	}
	var row struct {
		Type       string `json:"type"`
		Entrypoint string `json:"entrypoint"`
		Source     string `json:"promptSource"`
		Meta       bool   `json:"isMeta"`
		Sidechain  bool   `json:"isSidechain"`
		Origin     origin `json:"origin"`
		unsaid
		Message struct {
			Content json.RawMessage `json:"content"`
		} `json:"message"`
		Queued struct { // a message typed while the session was at work
			Type   string          `json:"type"`
			Mode   string          `json:"commandMode"`
			Meta   bool            `json:"isMeta"`
			Origin origin          `json:"origin"`
			Prompt json.RawMessage `json:"prompt"`
			unsaid
		} `json:"attachment"`
	}
	if json.Unmarshal(line, &row) != nil || row.Entrypoint != inApp || row.Meta || row.Sidechain ||
		row.unsaid != (unsaid{}) || row.Queued.unsaid != (unsaid{}) {
		return false
	}
	content := row.Message.Content
	switch q := row.Queued; {
	case row.Type == "user" && row.Source == "sdk" && row.Origin.Kind == "human":
	case row.Type == "attachment" && q.Type == "queued_command" && q.Mode == "prompt" && q.Origin.Kind == "human" && !q.Meta:
		content = q.Prompt
	default:
		return false
	}
	var text string
	if json.Unmarshal(content, &text) != nil {
		var blocks []block
		if json.Unmarshal(content, &blocks) != nil {
			return false
		}
		for _, b := range blocks {
			switch b.Type {
			case "text":
				text += b.Text + "\n"
			case "tool_result": // the answer to a call, whatever comes with it
				return false
			}
		}
	}
	// The app puts its own reminders before the user's words.
	const end = "</system-reminder>"
	for text = strings.TrimSpace(text); strings.HasPrefix(text, "<system-reminder>"); {
		_, rest, _ := strings.Cut(text, end)
		if text = strings.TrimSpace(rest); strings.Contains(text, end) && !strings.HasPrefix(text, "<system-reminder>") {
			return false // a reminder that quotes its own end: where it stops can't be told
		}
	}
	return text != "" && !tagged.MatchString(text) && !resumed.MatchString(text)
}

// inside says whether a path is a folder or in it, by name or once links are followed.
func inside(folder, path string) bool {
	if path == "" {
		return false
	}
	for _, resolve := range []func(string) string{filepath.Clean, resolved} {
		rel, err := filepath.Rel(resolve(folder), resolve(path))
		if err == nil && rel != ".." && !strings.HasPrefix(rel, ".."+string(filepath.Separator)) {
			return true
		}
	}
	return false
}

func resolved(path string) string {
	if r, err := filepath.EvalSymlinks(path); err == nil {
		return r
	}
	return filepath.Clean(path)
}

// header is how much of a saved session is read for what it was made from. Claude
// Code writes that before the conversation.
const header = 1 << 20

// madeFrom is every session a saved one was copied or started from, however many
// times over. A session that has saved nothing yet was made from none.
func madeFrom(saved string) (ids []string, err error) {
	if saved == "" {
		return nil, nil
	}
	f, err := os.Open(saved)
	if errors.Is(err, fs.ErrNotExist) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	defer f.Close()
	lines := bufio.NewReader(io.LimitReader(f, header))
	for {
		line, err := lines.ReadString('\n')
		if strings.Contains(line, `"derived-from"`) {
			var row struct {
				Type     string `json:"type"`
				Sessions []struct {
					ID string `json:"id"`
				} `json:"sessions"`
			}
			if json.Unmarshal([]byte(line), &row) == nil && row.Type == "derived-from" {
				for _, s := range row.Sessions {
					ids = append(ids, s.ID)
				}
			}
		}
		if errors.Is(err, io.EOF) {
			return ids, nil
		}
		if err != nil {
			return nil, err
		}
	}
}
