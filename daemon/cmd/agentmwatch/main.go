// agentmwatch is the event watcher: it runs one check and exits. Inside the Antigravity
// app it is also the helper AgentM Watch, which runs until the app closes.
//
// A check asks GitHub, through the gh command, the questions that installed lists
// name, and hands over a job for each new answer: to a new session, or to the one that
// has the pull request. AgentM's background runner starts it
// (templates/jobs/agentmwatch.yaml, which ships switched off).
package main

import (
	"context"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"io"
	"os"
	"os/signal"
	"strings"
	"syscall"
	"time"

	"github.com/alexherrero/agentm/daemon/internal/antigravityapp"
	"github.com/alexherrero/agentm/daemon/internal/buildinfo"
	"github.com/alexherrero/agentm/daemon/internal/claudeapp"
	"github.com/alexherrero/agentm/daemon/internal/eventwatch"
	"github.com/alexherrero/agentm/daemon/internal/hookrt"
)

// version is stamped by scripts/daemon-ldflags.sh, as agentmd's is.
var version = "0.1.0-dev"

const usage = `agentmwatch — the agentm event watcher (one check, then exit)

  agentmwatch check     ask GitHub what the installed lists look for, and hand over what is new
                        -dry-run prints the jobs as JSON, hands nothing over and remembers nothing;
                        with it, -list FILE tries a list that isn't installed, and
                        -since 2026-01-31T00:00:00Z counts what happened from then on as new
  agentmwatch status    what the last check found and what is waiting; -json for a program to read
  agentmwatch sidecar   the helper AgentM Watch, which only the Antigravity app can start
  agentmwatch version

A check that can't read GitHub, or was stopped, exits 75, which asks the runner to try again at its next cycle.
`

// askAgain is the runner's "not ready, still due" (NOT_READY_EXIT, scripts/runner/cycle.py).
// A failure would count towards switching the job off, and being offline is not one.
const askAgain = 75

// apps are the ones a list may name.
var apps = []string{"claude", "antigravity"}

// desk is an app that can also tell the person what waits for it.
type desk interface {
	eventwatch.App
	Tell(ctx context.Context) error
}

// open gives an app by its name. A test puts something else here: the real one
// starts real sessions.
var open = func(_ string, env hookrt.Env, home string) desk { return claudeapp.New(env, home) }

// antigravity is the other one, which starts nothing by itself: its helper does.
var antigravity = func(env hookrt.Env, home string) desk { return antigravityapp.New(env, home) }

func main() {
	os.Exit(run(os.Args[1:], hookrt.OSEnv(), os.Stdout, os.Stderr))
}

func run(args []string, env hookrt.Env, out, errs io.Writer) int {
	if len(args) == 0 {
		fmt.Fprint(errs, usage)
		return 2
	}
	switch args[0] {
	case "check":
		return check(args[1:], env, out, errs)
	case "status":
		return status(args[1:], env, out, errs)
	case "sidecar":
		return sidecar(args[1:], env, errs)
	case "version", "-v", "--version":
		b := buildinfo.Read()
		fmt.Fprintf(out, "agentmwatch %s (%s, %s)\n", version, b.Short(), b.Stamp)
		return 0
	case "-h", "--help", "help":
		fmt.Fprint(out, usage)
		return 0
	}
	fmt.Fprintf(errs, "agentmwatch: unknown subcommand %q\n\n%s", args[0], usage)
	return 2
}

func check(args []string, env hookrt.Env, out, errs io.Writer) int {
	fs := flag.NewFlagSet("agentmwatch check", flag.ContinueOnError)
	fs.SetOutput(errs)
	dry := fs.Bool("dry-run", false, "print the jobs as JSON; hand nothing over and remember nothing")
	file := fs.String("list", "", "with -dry-run: a list's file to try instead of the installed ones")
	since := fs.String("since", "", "with -dry-run: count what happened from this time on as new")
	if err := fs.Parse(args); err != nil {
		return 2
	}
	fail := func(code int, err error) int {
		fmt.Fprintln(errs, "agentmwatch:", err)
		return code
	}
	if fs.NArg() > 0 || !*dry && (*file != "" || *since != "") {
		return fail(2, errors.New("check takes no argument, and -list and -since only with -dry-run"))
	}
	home, err := eventwatch.Home(env)
	if err != nil {
		return fail(1, err)
	}
	o := eventwatch.Options{Home: home, Ask: eventwatch.GH{Dir: os.TempDir()}, Apps: map[string]eventwatch.App{}, Now: env.Now(), DryRun: *dry}
	var desks []desk
	for _, name := range apps {
		var d desk
		switch name {
		case "antigravity":
			d = antigravity(env, home)
		default:
			d = open(name, env, home)
		}
		desks, o.Apps[name] = append(desks, d), d
	}
	if *since != "" {
		if o.Since, err = time.Parse(time.RFC3339, *since); err != nil {
			return fail(2, errors.New("-since takes a time such as 2026-01-31T00:00:00Z"))
		}
	}
	if *file == "" {
		o.Lists, o.Refused = eventwatch.Installed(env, apps)
	} else {
		raw, err := hookrt.ReadSmall(*file)
		if err != nil {
			return fail(2, err)
		}
		l, err := eventwatch.ReadList(raw, apps)
		if err != nil {
			return fail(2, fmt.Errorf("%s can't be used: %w", *file, err))
		}
		o.Lists = []*eventwatch.List{l}
	}
	// One check, however slow GitHub is: the runner's other jobs wait for it.
	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Minute)
	defer cancel()
	ctx, stop := signal.NotifyContext(ctx, os.Interrupt, syscall.SIGTERM)
	defer stop()

	report, err := eventwatch.Check(ctx, o)
	if errors.Is(err, eventwatch.ErrBusy) {
		fmt.Fprintln(out, "Another check is running, so this one did nothing.")
		return 0
	}
	if !*dry {
		for _, d := range desks {
			if err := d.Tell(ctx); err != nil {
				fmt.Fprintln(errs, "agentmwatch:", err)
			}
		}
	}
	if *dry {
		e := json.NewEncoder(out)
		e.SetEscapeHTML(false)
		e.SetIndent("", "  ")
		jobs := report.Planned
		if jobs == nil {
			jobs = []eventwatch.Planned{}
		}
		if err := e.Encode(map[string]any{"line": report.Line(), "jobs": jobs}); err != nil {
			return fail(1, err)
		}
	} else {
		fmt.Fprintln(out, report.Line())
	}
	switch {
	case errors.Is(err, eventwatch.ErrStopped):
		return fail(askAgain, err)
	case err != nil:
		return fail(1, err)
	case report.CannotRead != "":
		return askAgain
	}
	return 0
}

// sidecar is the helper. The app shows what it says in the helper's log.
func sidecar(args []string, env hookrt.Env, errs io.Writer) int {
	if len(args) > 0 {
		fmt.Fprintln(errs, "agentmwatch: sidecar takes no argument")
		return 2
	}
	home, err := eventwatch.Home(env)
	if err == nil {
		ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
		defer stop()
		err = antigravityapp.Help(ctx, env, home)
	}
	if err != nil {
		fmt.Fprintln(errs, "agentmwatch:", err)
		return 1
	}
	return 0
}

func status(args []string, env hookrt.Env, out, errs io.Writer) int {
	fs := flag.NewFlagSet("agentmwatch status", flag.ContinueOnError)
	fs.SetOutput(errs)
	asJSON := fs.Bool("json", false, "print it as JSON")
	if err := fs.Parse(args); err != nil || fs.NArg() > 0 {
		return 2
	}
	home, err := eventwatch.Home(env)
	var s eventwatch.Status
	if err == nil {
		s, err = eventwatch.ReadStatus(home)
	}
	if err != nil {
		fmt.Fprintln(errs, "agentmwatch:", err)
		return 1
	}
	if *asJSON {
		raw, err := json.MarshalIndent(s, "", "  ")
		if err != nil {
			fmt.Fprintln(errs, "agentmwatch:", err)
			return 1
		}
		fmt.Fprintln(out, string(raw))
		return 0
	}
	if s.LastCheck.IsZero() {
		fmt.Fprintln(out, "No check has run yet.")
		return 0
	}
	day := func(t time.Time) string { return t.Local().Format("2006-01-02 15:04") }
	fmt.Fprintf(out, "Last check: %s\n%s\n", day(s.LastCheck), s.LastLine)
	if s.CannotRead != nil {
		fmt.Fprintf(out, "GitHub hasn't been readable since %s: %s.\n", day(s.CannotRead.Since), s.CannotRead.Why)
	}
	if s.CannotStart != nil {
		fmt.Fprintf(out, "No session could be reached since %s: %s.\n", day(s.CannotStart.Since), s.CannotStart.Why)
	}
	if t := s.CannotReadSessions; t != nil {
		fmt.Fprintf(out, "Since %s, %s.\n", day(t.Since), strings.TrimSuffix(t.Why, "."))
	}
	for _, w := range s.Waiting {
		fmt.Fprintf(out, "Waiting: %s, because %s.\n", w.Name, w.Why)
	}
	return 0
}
