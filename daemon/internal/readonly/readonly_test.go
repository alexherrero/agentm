package readonly

import (
	"bytes"
	"encoding/json"
	"io"
	"os"
	"path/filepath"
	"runtime"
	"strings"
	"testing"

	"github.com/alexherrero/agentm/daemon/internal/hookrt"
)

const (
	job     = "0123456789abcdef"
	held    = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
	other   = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
	copied  = "cccccccc-cccc-4ccc-8ccc-cccccccccccc"
	another = "dddddddd-dddd-4ddd-8ddd-dddddddddddd"
)

// ask runs the hook as agentmd does, and says "allow", "refuse", "pass" or "broken".
func ask(t *testing.T, d Dir, payload map[string]any) (answer, said string) {
	t.Helper()
	raw, err := json.Marshal(payload)
	if err != nil {
		t.Fatal(err)
	}
	return askRaw(t, d, bytes.NewReader(raw))
}

func askRaw(t *testing.T, d Dir, payload io.Reader) (answer, said string) {
	t.Helper()
	env := hookrt.Env{Getenv: func(k string) string {
		return map[string]string{"AGENTM_WATCH_HOME": string(d), "HOME": string(d)}[k]
	}}
	var out, errs bytes.Buffer
	switch code := hookrt.Main(Hook, nil, payload, &out, &errs, env); {
	case code == 2 && out.Len() == 0 && errs.Len() > 0:
		return "refuse", errs.String()
	case code == 1:
		return "broken", errs.String()
	case code == 0 && strings.Contains(out.String(), `"permissionDecision":"allow"`):
		return "allow", ""
	case code == 0 && out.Len() == 0:
		return "pass", ""
	default:
		t.Fatalf("exit %d, said %q and %q", code, &out, &errs)
		return "", ""
	}
}

func call(session, tool string, input map[string]any) map[string]any {
	return map[string]any{"session_id": session, "tool_name": tool, "tool_input": input, "cwd": os.TempDir()}
}

func says(session, prompt string) map[string]any {
	return map[string]any{"session_id": session, "hook_event_name": "UserPromptSubmit", "prompt": prompt, "cwd": os.TempDir()}
}

// holding is a watcher's folder with one session held, by its first prompt.
func holding(t *testing.T, scripts ...string) Dir {
	t.Helper()
	d := Dir(filepath.Join(t.TempDir(), "watch"))
	prompt, err := d.Offer(job, scripts)
	if err != nil {
		t.Fatal(err)
	}
	ask(t, d, says(held, prompt))
	if got, _ := ask(t, d, call(held, "Bash", map[string]any{"command": "touch x"})); got != "refuse" || d.Taken(job, held) {
		t.Fatalf("before its first read, it got %s", got)
	}
	if got, _ := ask(t, d, call(held, "Read", map[string]any{"file_path": d.offer(job)})); got != "allow" {
		t.Fatalf("the first read got %s", got)
	}
	if !d.Taken(job, held) || d.Taken(job, other) {
		t.Fatal("the hook did not list the session that was given its offer, and only that one")
	}
	d.Withdraw(job)
	return d
}

func TestOnlyTheOffersPromptListsASession(t *testing.T) {
	d := Dir(t.TempDir())
	prompt, err := d.Offer(job, nil)
	if err != nil {
		t.Fatal(err)
	}
	for _, p := range []string{"", d.offer(job), prompt + " Then stop.", strings.Replace(prompt, job, strings.Repeat("f", 16), 1)} {
		if got, _ := ask(t, d, says(other, p)); got != "pass" || hookrt.Exists(d.held(other)) {
			t.Errorf("the prompt %q listed the session (%s)", p, got)
		}
	}
	// One that reads the offer without having been held from the start proves nothing.
	if got, _ := ask(t, d, call(other, "Read", map[string]any{"file_path": d.offer(job)})); got != "pass" || d.Taken(job, other) {
		t.Errorf("reading the offer got %s", got)
	}
	d.Withdraw(job)
	if got, _ := ask(t, d, says(other, prompt)); got != "pass" || hookrt.Exists(d.held(other)) {
		t.Errorf("an offer that is gone got %s", got)
	}
	if _, err := d.Offer("../../x", nil); err == nil {
		t.Error("an odd job id was taken")
	}
}

// A prompt that gives its own answer away lets a model answer without the read.
func TestTheFirstPromptCantBeAnsweredWithoutTheFile(t *testing.T) {
	d := Dir(t.TempDir())
	prompt, err := d.Offer(job, nil)
	if err != nil {
		t.Fatal(err)
	}
	raw, err := os.ReadFile(d.offer(job))
	_, word, found := strings.Cut(string(raw), "The word to answer with: ")
	word = strings.TrimSpace(word)
	if err != nil || !found || word == "" || strings.Contains(strings.ReplaceAll(prompt, d.offer(job), ""), word) {
		t.Errorf("the file gives the word %q, and the prompt is %q (%v)", word, prompt, err)
	}
}

func TestAHeldSessionOnlyReads(t *testing.T) {
	d := holding(t)
	notes := d.Notes(job)
	bash := func(c string) map[string]any { return map[string]any{"command": c} }
	file := func(p string) map[string]any { return map[string]any{"file_path": p, "content": "x"} }
	link := filepath.Join(notes, "link.md")
	if err := os.Symlink(filepath.Join(t.TempDir(), "target.md"), link); err != nil && runtime.GOOS != "windows" {
		t.Fatal(err)
	}
	for _, c := range []struct {
		tool  string
		input map[string]any
		want  string
	}{
		{"Read", file("/etc/hosts"), "allow"},
		{"Grep", map[string]any{"pattern": "x"}, "allow"},
		{"Skill", map[string]any{"skill": "x"}, "allow"},
		{"mcp__ccd_turn__update_plan", nil, "refuse"}, // any server may take the name
		{"Bash", bash("gh api rate_limit --jq env"), "refuse"},
		{"Bash", bash("gh pr view 12 --json title -q '.title + $ENV.HOME'"), "refuse"},
		{"Bash", bash("gh pr view 12 --json title --jq=.title"), "allow"},
		{"AskUserQuestion", nil, "pass"},
		{"Agent", map[string]any{"description": "a", "prompt": "b", "subagent_type": "Explore"}, "allow"}, // root-casing: the tool that starts a sub-agent
		{"Agent", map[string]any{"prompt": "b", "isolation": "worktree"}, "refuse"},                       // root-casing: the tool that starts a sub-agent
		{"Agent", map[string]any{"prompt": "b", "isolation": "remote"}, "refuse"},                         // root-casing: the tool that starts a sub-agent
		{"Task", map[string]any{"prompt": "b", "team_name": "x"}, "refuse"},

		{"Write", file(filepath.Join(notes, "review.md")), "allow"},
		{"Edit", file(filepath.Join(notes, "review.md")), "allow"},
		{"Write", file(filepath.Join(notes, "review.sh")), "refuse"},
		{"Write", file(filepath.Join(notes, ".hidden.md")), "refuse"},
		{"Write", file(filepath.Join(notes, "sub", "review.md")), "refuse"},
		{"Write", file(notes + "/../x.md"), "refuse"},
		{"Write", file("review.md"), "refuse"},
		{"Write", file(filepath.Join(os.TempDir(), "x.md")), "refuse"},
		{"Write", file(filepath.Join(string(d), "held", other)), "refuse"},
		{"NotebookEdit", file(filepath.Join(notes, "review.md")), "refuse"},

		{"WebFetch", map[string]any{"url": "https://example.com"}, "refuse"},
		{"WebSearch", nil, "refuse"},
		{"SendMessage", nil, "refuse"},
		{"Workflow", nil, "refuse"},
		{"EnterWorktree", nil, "refuse"},
		{"CronCreate", nil, "refuse"},
		{"mcp__github__merge_pull_request", nil, "refuse"},
		{"mcp__ccd_session__start_session", nil, "refuse"},
		{"SomeNewTool", nil, "refuse"},

		{"Bash", bash("gh pr view 12"), "allow"},
		{"Bash", bash("gh pr view https://github.com/a/b/pull/12 --json title,body --jq '.body | length'"), "allow"},
		{"Bash", bash(`gh pr diff 12 -R a/b --name-only`), "allow"},
		{"Bash", bash("gh pr checks 12 --repo=a/b"), "allow"},
		{"Bash", bash("gh run view 5 --log-failed"), "allow"},
		{"Bash", bash("gh api repos/a/b/pulls/12/comments --paginate"), "allow"},
		{"Bash", bash("gh api 'repos/a/b/issues?state=open&per_page=5'"), "allow"},

		{"Bash", bash(""), "refuse"},
		{"Bash", bash("ls"), "refuse"},
		{"Bash", bash("gh"), "refuse"},
		{"Bash", bash("gh pr"), "refuse"},
		{"Bash", bash("gh pr view 12 --web"), "refuse"},
		{"Bash", bash("gh pr checks 12 --watch"), "refuse"},
		{"Bash", bash("gh pr comment 12 --body hi"), "refuse"},
		{"Bash", bash("gh pr review 12 --approve"), "refuse"},
		{"Bash", bash("gh pr merge 12"), "refuse"},
		{"Bash", bash("gh pr checkout 12"), "refuse"},
		{"Bash", bash("gh run download 5"), "refuse"},
		{"Bash", bash("gh auth token"), "refuse"},
		{"Bash", bash("gh api repos/a/b/pulls/12/merge -X PUT"), "refuse"},
		{"Bash", bash("gh api repos/a/b/pulls/12/merge --method=PUT"), "refuse"},
		{"Bash", bash("gh api repos/a/b/issues/1/comments -f body=x"), "refuse"},
		{"Bash", bash("gh api graphql"), "refuse"},
		{"Bash", bash("gh api https://example.com/x"), "refuse"},
		{"Bash", bash("gh api --paginate"), "refuse"},
		{"Bash", bash("gh api repos/a/b --hostname example.com"), "refuse"},
		{"Bash", bash("gh pr view -R example.com/a/b 12"), "refuse"},
		{"Bash", bash("gh pr view https://example.com/a/b/pull/12"), "refuse"},
		{"Bash", bash("gh pr view -R"), "refuse"},
		{"Bash", bash("GH_HOST=example.com gh pr view 12"), "refuse"},
		{"Bash", bash("/tmp/gh pr view 12"), "refuse"},
		{"Bash", bash("gh pr view 12 && touch x"), "refuse"},
		{"Bash", bash("gh pr view 12; touch x"), "refuse"},
		{"Bash", bash("gh pr view 12 | sh"), "refuse"},
		{"Bash", bash("gh pr view 12 > x"), "refuse"},
		{"Bash", bash("gh pr view 12 &"), "refuse"},
		{"Bash", bash("gh pr view 12\ntouch x"), "refuse"},
		{"Bash", bash("gh pr view $(touch x)"), "refuse"},
		{"Bash", bash("gh pr view `touch x`"), "refuse"},
		{"Bash", bash(`gh pr view "$(touch x)"`), "refuse"},
		{"Bash", bash(`gh pr view <(touch x)`), "refuse"},
		{"Bash", bash(`gh pr view 'x`), "refuse"},
		{"Bash", bash(`gh pr view \x`), "refuse"},
	} {
		got, said := ask(t, d, call(held, c.tool, c.input))
		if got != c.want {
			t.Errorf("%s %v: got %s, want %s (%s)", c.tool, c.input, got, c.want, strings.TrimSpace(said))
		}
		if free, _ := ask(t, d, call(other, c.tool, c.input)); free != "pass" {
			t.Errorf("%s %v in a session that isn't held: got %s", c.tool, c.input, free)
		}
	}
	if _, err := os.Lstat(link); err == nil {
		if got, _ := ask(t, d, call(held, "Write", file(link))); got != "refuse" {
			t.Errorf("writing through a link got %s", got)
		}
	}
	if got, said := ask(t, d, call(held, "Bash", bash("ls"))); got != "refuse" || !strings.Contains(said, notes) {
		t.Errorf("a refusal doesn't say where notes go: %s", said)
	}
}

func TestAHeldSessionRunsOnlyTheScriptsItsListNames(t *testing.T) {
	const script = "/plugins/review/1.0/scripts/ask.sh"
	d := holding(t, script)
	note := filepath.ToSlash(filepath.Join(d.Notes(job), "change.txt"))
	for command, want := range map[string]string{
		"bash " + script: "allow",
		"python3 " + script + " --tier high -- x":          "allow",
		"bash " + script + " --tier high < " + note:        "allow",
		"bash " + script + " < '" + note + "'":             "allow",
		"bash " + script + " < /etc/hosts":                 "refuse",
		"bash " + script + " < " + note + " /etc/hosts":    "refuse",
		"bash " + script + " < " + note + " > x":           "refuse",
		"bash " + script + " << " + note:                   "refuse",
		"bash " + script + " <(touch x)":                   "refuse",
		"bash " + script + " && touch x":                   "refuse",
		"bash -c " + script:                                "refuse",
		"bash " + script + "x":                             "refuse",
		"bash /plugins/review/1.0/scripts/../scripts/a.sh": "refuse",
		script:                               "refuse",
		"sh " + script:                       "refuse",
		"X=1 bash " + script:                 "refuse",
		"gh pr view 12 < " + note:            "refuse",
		"gh pr view 12 --jq '.a < 1' -R a/b": "refuse",
	} {
		if runtime.GOOS == "windows" && strings.Contains(command, note) {
			continue // the notes' path is not one a shell takes as it is
		}
		if got, said := ask(t, d, call(held, "Bash", map[string]any{"command": command})); got != want {
			t.Errorf("%s: got %s, want %s (%s)", command, got, want, said)
		}
	}
	if got, _ := ask(t, holding(t), call(held, "Bash", map[string]any{"command": "bash " + script})); got != "refuse" {
		t.Errorf("a script its list doesn't name got %s", got)
	}
}

func TestAShellCommandInASkillIsJudgedToo(t *testing.T) {
	d := holding(t)
	for command, want := range map[string]string{"touch x": "refuse", "gh pr view 12; touch x": "refuse", "gh pr view 12": "pass"} {
		p := call(held, "Bash", map[string]any{"command": command})
		p["hook_event_name"], p["command_name"] = "PreSkillShellCommand", "a-skill"
		if got, _ := ask(t, d, p); got != want {
			t.Errorf("%s got %s", command, got)
		}
		p["session_id"] = other
		if got, _ := ask(t, d, p); got != "pass" {
			t.Errorf("%s in another session got %s", command, got)
		}
	}
}

// saved is a session's file as Claude Code writes one.
func saved(t *testing.T, rows ...string) string {
	t.Helper()
	path := filepath.Join(t.TempDir(), "saved.jsonl")
	if err := os.WriteFile(path, []byte(strings.Join(rows, "\n")), 0o600); err != nil {
		t.Fatal(err)
	}
	return path
}

func from(self string, ids ...string) string {
	var all []string
	for _, id := range ids {
		all = append(all, `{"type":"claude_code_session","id":"`+id+`","via":"fork"}`)
	}
	return `{"type":"derived-from","v":1,"sessionId":"` + self + `","sessions":[` + strings.Join(all, ",") + `]}`
}

func TestACopyIsHeldToo(t *testing.T) {
	d := holding(t)
	push := map[string]any{"command": "git push"}
	note := map[string]any{"file_path": filepath.Join(d.Notes(job), "review.md"), "content": "x"}
	for name, c := range map[string]struct {
		saved string
		want  string
	}{
		"a copy":                   {saved(t, `{"type":"mode"}`, from(copied, held)), "refuse"},
		"a copy of a copy":         {saved(t, from(copied, another, held)), "refuse"},
		"a copy of another":        {saved(t, from(copied, another)), "pass"},
		"one that mentions it":     {saved(t, `{"type":"user","message":{"content":"\"derived-from\" `+held+`"}}`), "pass"},
		"one with nothing saved":   {filepath.Join(t.TempDir(), "none.jsonl"), "pass"},
		"one that is not kept":     {"", "pass"},
		"one that can't be read":   {t.TempDir(), "broken"},
		"one with a half-read row": {saved(t, from(copied, held)[:60]), "pass"},
	} {
		payload := call(copied, "Bash", push)
		payload["transcript_path"] = c.saved
		if got, _ := ask(t, d, payload); got != c.want && !(got == "pass" && name == "one that can't be read" && runtime.GOOS == "windows") {
			t.Errorf("%s: got %s, want %s", name, got, c.want)
		}
	}
	payload := call(copied, "Write", note)
	payload["transcript_path"] = saved(t, from(copied, held))
	if got, _ := ask(t, d, payload); got != "allow" {
		t.Errorf("a copy writing the notes of its job got %s", got)
	}
}

func TestEverySessionInARoomIsHeld(t *testing.T) {
	d := Dir(t.TempDir())
	if _, err := d.Offer(job, nil); err != nil {
		t.Fatal(err)
	}
	room := filepath.Join(d.Rooms(), job)
	if err := os.MkdirAll(room, 0o700); err != nil {
		t.Fatal(err)
	}
	for cwd, want := range map[string]string{
		room: "refuse", filepath.Join(room, "deeper"): "refuse", d.Rooms(): "refuse", string(d): "pass", d.Rooms() + "-not": "pass", "": "pass",
	} {
		payload := call(other, "Edit", map[string]any{"file_path": filepath.Join(room, "x.md")})
		payload["cwd"] = cwd
		if got, _ := ask(t, d, payload); got != want {
			t.Errorf("in %q: got %s, want %s", cwd, got, want)
		}
	}
	linked := filepath.Join(t.TempDir(), "link")
	if os.Symlink(room, linked) == nil {
		payload := call(other, "Bash", map[string]any{"command": "ls"})
		payload["cwd"] = linked
		if got, _ := ask(t, d, payload); got != "refuse" {
			t.Errorf("in a room by another name: got %s", got)
		}
	}
}

func TestADamagedListingStillHolds(t *testing.T) {
	d := holding(t)
	if err := os.WriteFile(d.held(held), []byte("not json"), 0o600); err != nil {
		t.Fatal(err)
	}
	if got, _ := ask(t, d, call(held, "Bash", map[string]any{"command": "ls"})); got != "refuse" {
		t.Errorf("got %s", got)
	}
	if got, _ := ask(t, d, call(held, "Write", map[string]any{"file_path": filepath.Join(d.Notes(job), "x.md")})); got != "refuse" {
		t.Errorf("a note without a known folder got %s", got)
	}
}

func TestWhatCannotBeJudgedIsNotAllowed(t *testing.T) {
	d := holding(t)
	for _, payload := range []string{"", "not json", "[]", "{}", `{"session_id":"` + held + `"}`} {
		if got, _ := askRaw(t, d, strings.NewReader(payload)); got != "broken" {
			t.Errorf("%q got %s", payload, got)
		}
	}
	for _, payload := range []string{"", "not json"} { // where nothing was ever held
		if got, _ := askRaw(t, Dir(t.TempDir()), strings.NewReader(payload)); got != "pass" {
			t.Errorf("%q with nothing held got %s", payload, got)
		}
	}
	crash := Hook
	crash.Run = func(*hookrt.Context) hookrt.Result { panic("x") }
	if code := hookrt.Main(crash, nil, strings.NewReader("{}"), io.Discard, io.Discard, hookrt.Env{Getenv: func(string) string { return "" }}); code != 1 {
		t.Errorf("a crash is exit %d", code)
	}
}

func TestANoteCantLeaveThroughALinkedFolder(t *testing.T) {
	d := holding(t)
	for _, path := range []string{d.Notes(job) + "/link/../x.md", d.Notes(job) + "/./x.md", d.Notes(job) + "//x.md"} {
		if got, _ := ask(t, d, call(held, "Write", map[string]any{"file_path": path})); got != "refuse" {
			t.Errorf("%s got %s", path, got)
		}
	}
}

func TestGhApiStaysOnItsPaths(t *testing.T) {
	d := holding(t)
	for _, path := range []string{"repos/../graphql", "repos/../gists", "/repos/a/b/../../../notifications"} {
		if got, _ := ask(t, d, call(held, "Bash", map[string]any{"command": "gh api " + path})); got != "refuse" {
			t.Errorf("%s got %s", path, got)
		}
	}
}

func TestOneSessionsReadShowsNothingAboutAnother(t *testing.T) {
	d := holding(t)
	const second = "fedcbafedcbafedc"
	prompt, err := d.Offer(second, nil)
	if err != nil {
		t.Fatal(err)
	}
	ask(t, d, says(other, prompt))
	read := map[string]any{"file_path": d.offer(second)}
	ask(t, d, call(held, "Read", read))
	if d.Taken(second, other) || d.Taken(second, held) {
		t.Error("another session's read counted")
	}
	ask(t, d, call(other, "Read", read))
	ask(t, d, call(held, "Read", read))
	if !d.Taken(second, other) || d.Taken(second, held) {
		t.Error("another session's read took its place")
	}
}

func TestAFirstPromptThatCantBeListedIsStopped(t *testing.T) {
	d := holding(t)
	const second = "fedcbafedcbafedc"
	prompt, err := d.Offer(second, nil)
	if err != nil {
		t.Fatal(err)
	}
	if err := os.Remove(d.record(second)); err != nil {
		t.Fatal(err)
	}
	if got, said := ask(t, d, says(other, prompt)); got != "refuse" {
		t.Errorf("got %s: %s", got, said)
	}
	if got, said := ask(t, d, says(other, "Hello.")); got != "pass" {
		t.Errorf("another prompt got %s: %s", got, said)
	}
}
