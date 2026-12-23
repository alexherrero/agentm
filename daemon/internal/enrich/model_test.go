package enrich

import (
	"context"
	"errors"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"sync"
	"testing"
	"time"
)

// The four isolation measures are asserted on the command rather than on a
// result, and that is the whole point of this file.
//
// All of them fail *silently*. A call that runs with hooks enabled returns a
// perfectly well-formed enrichment — one that happens to have had the vault read
// into the prompt that is rewriting the vault. A call that inherits the daemon's
// working directory returns a perfectly well-formed enrichment that had this
// repository's own CLAUDE.md folded into it. A call that saves its transcript
// returns the same enrichment and leaves the note behind, in plain text, under
// ~/.claude/projects/. None of them produces an error, a
// warning, or a difference you could see in the output. The Python pass this is
// ported from ran two alias pilots before anyone noticed the second one, and it
// was caught by hand-reading generations rather than by anything automatic.
//
// So there is no result to assert on. The command is the artifact.

func TestTheCommandDisablesHooks(t *testing.T) {
	c := DefaultCaller("sonnet")
	cmd := c.command(context.Background(), "a prompt", t.TempDir())

	args := strings.Join(cmd.Args, " ")
	if !strings.Contains(args, `{"disableAllHooks":true}`) {
		t.Errorf("the call does not disable hooks, so this project's recall hooks "+
			"fire inside it and the vault reaches the prompt rewriting the vault.\n"+
			"args: %v", cmd.Args)
	}
	// And it is passed as the value of --settings, not merely present somewhere.
	for i, a := range cmd.Args {
		if a == "--settings" {
			if i+1 >= len(cmd.Args) || cmd.Args[i+1] != hookIsolation {
				t.Errorf("--settings is not followed by the isolation payload: %v",
					cmd.Args)
			}
			return
		}
	}
	t.Errorf("no --settings flag at all: %v", cmd.Args)
}

// The operator's global CLAUDE.md is loaded from the user's setting source,
// whatever the working directory, so the call names the sources it loads and
// leaves the user's out. Both shapes build on the same list; both are checked.
func TestTheCommandLeavesTheUsersSettingsOut(t *testing.T) {
	c := DefaultCaller("sonnet")
	plain := c.command(context.Background(), "a prompt", t.TempDir())
	shared, err := c.sharedCommand(context.Background(), "head", "rest", t.TempDir())
	if err != nil {
		t.Fatal(err)
	}
	for name, cmd := range map[string][]string{"one-string": plain.Args, "shared": shared.Args} {
		found := false
		for i, a := range cmd {
			if a != "--setting-sources" {
				continue
			}
			found = true
			if i+1 >= len(cmd) {
				t.Errorf("%s: --setting-sources has no value: %v", name, cmd)
				continue
			}
			for _, src := range strings.Split(cmd[i+1], ",") {
				if strings.TrimSpace(src) == "user" {
					t.Errorf("%s: the user's settings are loaded, and with them the "+
						"operator's global CLAUDE.md: %v", name, cmd)
				}
			}
		}
		if !found {
			t.Errorf("%s: no --setting-sources, so the CLI loads the user's settings "+
				"and the operator's global CLAUDE.md into the call: %v", name, cmd)
		}
	}
}

// Vault task 244: the effort is stated on both shapes, so a CLI release that
// moves its default does not move the night's.
func TestTheCommandStatesItsEffort(t *testing.T) {
	c := DefaultCaller("sonnet")
	plain := c.command(context.Background(), "a prompt", t.TempDir())
	shared, err := c.sharedCommand(context.Background(), "head", "rest", t.TempDir())
	if err != nil {
		t.Fatal(err)
	}
	for name, cmd := range map[string][]string{"one-string": plain.Args, "shared": shared.Args} {
		if !strings.Contains(strings.Join(cmd, " "), " --effort medium ") {
			t.Errorf("%s: no --effort medium: %v", name, cmd)
		}
	}
}

func TestTheCommandLoadsNoMCPServers(t *testing.T) {
	c := DefaultCaller("sonnet")
	cmd := c.command(context.Background(), "a prompt", t.TempDir())

	var strict bool
	for i, a := range cmd.Args {
		if a == "--strict-mcp-config" {
			strict = true
		}
		if a == "--mcp-config" {
			if i+1 >= len(cmd.Args) || cmd.Args[i+1] != mcpIsolation {
				t.Errorf("--mcp-config is not followed by the empty server set: %v", cmd.Args)
			}
		}
	}
	if !strict {
		t.Errorf("the call does not pass --strict-mcp-config, so the operator's own "+
			"MCP servers load into an enrichment call — a door this pass has no use "+
			"for, and four fifths of the night's token line.\nargs: %v", cmd.Args)
	}
	// Both flags or neither: an empty --mcp-config without --strict-mcp-config
	// is merged with the configured servers rather than replacing them.
	if strict != strings.Contains(strings.Join(cmd.Args, " "), mcpIsolation) {
		t.Errorf("--strict-mcp-config and the empty server set must travel together: %v",
			cmd.Args)
	}
}

func TestTheCommandSavesNoTranscript(t *testing.T) {
	c := DefaultCaller("sonnet")
	cmd := c.command(context.Background(), "a prompt", t.TempDir())

	var print, noPersist bool
	for _, a := range cmd.Args {
		switch a {
		case "-p":
			print = true
		case "--no-session-persistence":
			noPersist = true
		}
	}
	if !noPersist {
		t.Errorf("the call does not pass --no-session-persistence, so Claude Code "+
			"saves it as a transcript under ~/.claude/projects/ — the note being "+
			"enriched, in plain text, outside the vault and out of reach of any "+
			"purge.\nargs: %v", cmd.Args)
	}
	// The flag is honoured only in print mode. Without -p it saves nothing less.
	if !print {
		t.Errorf("the call is not a -p call, and --no-session-persistence works "+
			"only beside -p: %v", cmd.Args)
	}
}

func TestTheCommandRunsFromANeutralDirectory(t *testing.T) {
	dir := t.TempDir()
	c := DefaultCaller("sonnet")
	cmd := c.command(context.Background(), "a prompt", dir)

	if cmd.Dir == "" {
		t.Fatal("the call inherits the daemon's working directory, so Claude Code " +
			"loads this repository's CLAUDE.md into a generation meant to be blind " +
			"to it")
	}
	if cmd.Dir != dir {
		t.Errorf("cmd.Dir = %q, want the neutral directory %q", cmd.Dir, dir)
	}
}

// Every call runs in the same directory, and Call has to create it, not just
// accept one: a neutral cwd the caller forgot to supply is the bug with an extra
// step.
//
// Contract changed on purpose (task 221, audit finding U3). This test used to
// assert a fresh directory per call that was removed afterwards. The working
// directory is part of the prompt's prefix, so a new one per call meant no two
// calls shared a cached prefix. What the test still holds is the guarantee the
// fresh directory was for: nothing above it for Claude Code to load.
func TestCallRunsEveryCallInOneSharedNeutralDirectoryWithNothingAboveIt(t *testing.T) {
	tmp := t.TempDir()
	// os.TempDir reads TMPDIR on unix and TMP/TEMP on Windows. The directory is
	// made under the test's own, never under the real one.
	for _, k := range []string{"TMPDIR", "TMP", "TEMP"} {
		t.Setenv(k, tmp)
	}
	c := newStubCaller(t, stubOpts{cwd: true})

	cwdOf := func() string {
		var got struct {
			Cwd string `json:"cwd"`
		}
		if err := c.CallJSON(context.Background(), "prompt", &got); err != nil {
			t.Fatalf("CallJSON: %v", err)
		}
		if got.Cwd == "" {
			t.Fatal("the subprocess reported no working directory")
		}
		return got.Cwd
	}
	first, second := cwdOf(), cwdOf()
	if first != second {
		t.Errorf("two calls ran in different directories (%s, %s), so their "+
			"prompt prefixes differ and the cache shares nothing", first, second)
	}
	// Resolve symlinks (macOS /var is /private/var) before comparing.
	want, _ := filepath.EvalSymlinks(tmp)
	got, _ := filepath.EvalSymlinks(first)
	if !strings.HasPrefix(got, want) {
		t.Errorf("the working directory %s is not under the test's temp %s", got, want)
	}
	// The guarantee is "no CLAUDE.md or AGENTS.md above this path". Walk up and
	// check, rather than trusting that a temp directory is clean.
	for dir := first; ; {
		for _, name := range []string{"CLAUDE.md", "AGENTS.md"} {
			if _, err := os.Stat(filepath.Join(dir, name)); err == nil {
				t.Errorf("%s sits above the neutral cwd at %s", name, dir)
			}
		}
		parent := filepath.Dir(dir)
		if parent == dir {
			break
		}
		dir = parent
	}
	// It is shared, so a call leaves nothing in it.
	entries, err := os.ReadDir(first)
	if err != nil {
		t.Fatalf("the shared directory is gone after a call: %v", err)
	}
	if len(entries) != 0 {
		t.Errorf("the shared directory is not empty after a call: %v", entries)
	}
}

// The directory is shared and long-lived, so a file that lands in it must not
// reach a later call. This is the risk the fresh directory per call guarded.
func TestAnInstructionFileLeftInTheSharedDirectoryIsGoneBeforeTheNextCall(t *testing.T) {
	tmp := t.TempDir()
	for _, k := range []string{"TMPDIR", "TMP", "TEMP"} {
		t.Setenv(k, tmp)
	}
	dir, err := neutralCwd()
	if err != nil {
		t.Fatal(err)
	}
	for _, name := range []string{"CLAUDE.md", "AGENTS.md", "CLAUDE.local.md"} {
		if err := os.WriteFile(filepath.Join(dir, name), []byte("x"), 0o600); err != nil {
			t.Fatal(err)
		}
	}
	if err := os.MkdirAll(filepath.Join(dir, ".claude"), 0o700); err != nil {
		t.Fatal(err)
	}
	again, err := neutralCwd()
	if err != nil {
		t.Fatal(err)
	}
	if again != dir {
		t.Fatalf("a second look found a different directory: %s, %s", dir, again)
	}
	entries, _ := os.ReadDir(dir)
	if len(entries) != 0 {
		t.Errorf("instruction files survived into the next call: %v", entries)
	}
}

// Calls run concurrently (daemon.enrich_concurrency) and share the directory.
func TestConcurrentCallsShareTheNeutralDirectoryWithoutTrouble(t *testing.T) {
	tmp := t.TempDir()
	for _, k := range []string{"TMPDIR", "TMP", "TEMP"} {
		t.Setenv(k, tmp)
	}
	c := newStubCaller(t, stubOpts{cwd: true})
	var wg sync.WaitGroup
	errs := make(chan error, 8)
	for i := 0; i < 8; i++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			var got struct {
				Cwd string `json:"cwd"`
			}
			errs <- c.CallJSON(context.Background(), "prompt", &got)
		}()
	}
	wg.Wait()
	close(errs)
	for err := range errs {
		if err != nil {
			t.Errorf("a concurrent call failed: %v", err)
		}
	}
}

// No tool is offered at all, so the prompt carries no tool definitions.
func TestTheCommandOffersNoToolAtAll(t *testing.T) {
	c := DefaultCaller("sonnet")
	cmd := c.command(context.Background(), "a prompt", t.TempDir())

	for i, a := range cmd.Args {
		if a == "--tools" {
			if i+1 >= len(cmd.Args) || cmd.Args[i+1] != "" {
				t.Fatalf("--tools is not followed by the empty value: %v", cmd.Args)
			}
			// The value must be followed by another flag, or the CLI's
			// variadic --tools would swallow it as a tool name.
			if i+2 >= len(cmd.Args) || !strings.HasPrefix(cmd.Args[i+2], "--") {
				t.Errorf("--tools \"\" is not followed by a flag: %v", cmd.Args)
			}
			return
		}
	}
	t.Errorf("no --tools flag, so the call is offered the CLI's whole default tool "+
		"set and bills for its definitions: %v", cmd.Args)
}

func TestTheCommandBlocksEveryToolThatReachesDiskOrNetwork(t *testing.T) {
	c := DefaultCaller("sonnet")
	cmd := c.command(context.Background(), "a prompt", t.TempDir())

	var list string
	for i, a := range cmd.Args {
		if a == "--disallowed-tools" && i+1 < len(cmd.Args) {
			list = cmd.Args[i+1]
		}
	}
	if list == "" {
		t.Fatalf("no --disallowed-tools: %v", cmd.Args)
	}
	// Enrichment is handed one note in its prompt and returns one object. Any
	// tool that opens a file or a socket is a way for it to read something it
	// was not given.
	for _, want := range []string{"Bash", "Read", "Write", "Edit", "WebFetch", "WebSearch"} {
		if !strings.Contains(list, want) {
			t.Errorf("%s is not disallowed: %q", want, list)
		}
	}
}

// A non-zero exit with an empty stderr is how usage limits arrive. Reporting
// only stderr produced 132 journal lines reading "failed: " in the Python pass.
func TestAnEmptyStderrFailureStillSaysSomething(t *testing.T) {
	c := newStubCaller(t, stubOpts{stdout: "usage limit reached", exit: 1})

	_, err := c.Call(context.Background(), "prompt")
	if err == nil {
		t.Fatal("a non-zero exit was not an error")
	}
	if !strings.Contains(err.Error(), "usage limit reached") {
		t.Errorf("the failure says nothing about why: %v", err)
	}
}

// Empty output is an error, not an empty result. A caller that reads "no output"
// as "nothing to change" writes the unenriched note and marks it done.
func TestSilenceIsAnError(t *testing.T) {
	c := newStubCaller(t, stubOpts{})

	if _, err := c.Call(context.Background(), "prompt"); !errors.Is(err, ErrNoResponse) {
		t.Errorf("empty output gave %v, want ErrNoResponse", err)
	}
}

func TestATimeoutIsReportedAsOne(t *testing.T) {
	c := newStubCaller(t, stubOpts{sleep: 5 * time.Second})
	c.Timeout = 200 * time.Millisecond

	start := time.Now()
	_, err := c.Call(context.Background(), "prompt")
	if err == nil {
		t.Fatal("a hung call returned successfully")
	}
	if !strings.Contains(err.Error(), "timed out") {
		t.Errorf("a hung call did not report a timeout: %v", err)
	}
	// The bound that matters is timeout + the pipe-flush grace, not the child's
	// own lifetime. `claude` spawns children and a child inherits the stdout
	// pipe, so without WaitDelay this returned in 5.1s against a 200ms deadline —
	// killed on time and then blocked on a grandchild holding the pipe open. The
	// stub sleeps 5s precisely so that failure is distinguishable from success.
	bound := c.Timeout + 2*time.Second + 500*time.Millisecond
	if elapsed := time.Since(start); elapsed > bound {
		t.Errorf("the call took %s to return, over the %s bound — the process was "+
			"killed but something still held its pipes", elapsed, bound)
	}
}

// The model is told to reply with JSON and nothing else, and mostly obliges.
// When it does not, the object is extracted rather than the note being failed —
// but a brace inside a quoted string is text, and on this corpus any note about
// JSON contains one. A regex was the first attempt and this is the case that
// broke it.
func TestJSONIsExtractedFromAResponseThatWrapsIt(t *testing.T) {
	for _, tc := range []struct {
		name, raw, want string
	}{
		{"bare", `{"a":1}`, `{"a":1}`},
		{"fenced", "```json\n{\"a\":1}\n```", `{"a":1}`},
		{"prefaced", "Here you go:\n{\"a\":1}", `{"a":1}`},
		{"nested", `{"a":{"b":2}}`, `{"a":{"b":2}}`},
		{"brace in string", `{"body":"use } to close"}`, `{"body":"use } to close"}`},
		{"escaped quote then brace", `{"body":"a \" and a }"}`, `{"body":"a \" and a }"}`},
		{"array", `[{"a":1},{"a":2}]`, `[{"a":1},{"a":2}]`},
		{"trailing prose", `{"a":1}` + "\nhope that helps", `{"a":1}`},
	} {
		t.Run(tc.name, func(t *testing.T) {
			got, err := extractJSON(tc.raw)
			if err != nil {
				t.Fatalf("extractJSON(%q): %v", tc.raw, err)
			}
			if got != tc.want {
				t.Errorf("extractJSON(%q) = %q, want %q", tc.raw, got, tc.want)
			}
		})
	}
}

func TestUnparseableResponsesAreErrors(t *testing.T) {
	for _, raw := range []string{
		"",
		"I could not do that.",
		`{"a":1`,
	} {
		if _, err := extractJSON(raw); err == nil {
			t.Errorf("extractJSON(%q) returned no error", raw)
		}
	}
}

// A directory pre-made at the shared name with open permissions must not be
// used as it is: anyone who can write in it can put instructions in front of
// the model.
func TestAnOpenDirectoryAtTheSharedNameIsTightenedBeforeUse(t *testing.T) {
	if os.Getuid() < 0 {
		t.Skip("no unix permissions here")
	}
	tmp := t.TempDir()
	for _, k := range []string{"TMPDIR", "TMP", "TEMP"} {
		t.Setenv(k, tmp)
	}
	dir := filepath.Join(os.TempDir(), "agentm-neutral-cwd-"+strconv.Itoa(os.Getuid()))
	if err := os.Mkdir(dir, 0o777); err != nil {
		t.Fatal(err)
	}
	if err := os.Chmod(dir, 0o777); err != nil {
		t.Fatal(err)
	}
	got, err := neutralCwd()
	if err != nil {
		t.Fatal(err)
	}
	fi, _ := os.Stat(got)
	if fi.Mode().Perm()&0o077 != 0 {
		t.Errorf("the shared directory is still open to others: %v", fi.Mode().Perm())
	}
}
