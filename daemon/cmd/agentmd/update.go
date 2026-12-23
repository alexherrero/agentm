package main

import (
	"errors"
	"flag"
	"fmt"
	"io"
	"path/filepath"

	"github.com/alexherrero/agentm/daemon/internal/hookrt"
	"github.com/alexherrero/agentm/daemon/internal/update"
)

const updateUsage = `usage: agentm-update [--version X | --rollback | --from FILE] [--memory-folder DIR]
       agentm-update --uninstall [--purge]

  agentm-update        install the latest release, never a prerelease
  --version X          release X, downloaded unless it is one of the three kept
  --rollback           the release before this one
  --from FILE          a downloaded agentm-X.tar.gz, with its SHA256SUMS.txt and
                       this machine's daemon archive beside it
  --memory-folder DIR  where the memory is kept, when nothing has set it yet
                       (~/agentm-memory otherwise)
  --uninstall          remove what an install put on this machine. The memory folder
                       stays, always, and so do AgentM's settings and state
  --purge              with --uninstall: remove the settings and state too

It exits 1 when it stopped before switching, and 3 when the new release is in but
something after that did not finish: run it again.
`

// cmdUpdate runs `agentmd update`, which is agentm-update. It says that name: it is
// the one the user typed.
func cmdUpdate(args []string, stdout, stderr io.Writer) error {
	var asked update.Asked
	fs := newFlagSet("update")
	fs.SetOutput(stderr)
	fs.Usage = func() { fmt.Fprint(stderr, updateUsage) }
	fs.StringVar(&asked.Version, "version", "", "")
	fs.BoolVar(&asked.Rollback, "rollback", false, "")
	fs.StringVar(&asked.From, "from", "", "")
	fs.StringVar(&asked.MemoryFolder, "memory-folder", "", "")
	uninstall := fs.Bool("uninstall", false, "")
	purge := fs.Bool("purge", false, "")
	wrong := func(why string) error {
		if why != "" {
			fmt.Fprintf(stderr, "%s\nagentm-update: %s\n", updateUsage, why)
		}
		return &exitError{code: 2, quiet: true, err: errors.New("usage")}
	}
	if err := fs.Parse(args); errors.Is(err, flag.ErrHelp) {
		return nil
	} else if err != nil {
		return wrong("") // the flag package has said it
	}
	switch {
	case fs.NArg() > 0:
		return wrong(fmt.Sprintf("what is %q?", fs.Arg(0)))
	case *uninstall && asked != (update.Asked{}):
		return wrong("--uninstall takes only --purge")
	case *purge && !*uninstall:
		return wrong("--purge goes with --uninstall")
	case asked.Rollback && (asked.Version != "" || asked.From != ""):
		return wrong("--rollback takes no release")
	case asked.Version != "" && !update.Version.MatchString(asked.Version):
		return wrong("--version is a plain X.Y.Z")
	}
	env := hookrt.OSEnv()
	stopped := func(err error) error {
		fmt.Fprintln(stderr, "agentm-update:", err)
		return &exitError{code: 1, quiet: true, err: err}
	}
	if asked.MemoryFolder != "" {
		whole, err := filepath.Abs(hookrt.CleanPath(env, asked.MemoryFolder))
		if err != nil {
			return stopped(err)
		}
		asked.MemoryFolder = whole
	}
	run := func() ([]string, error) { return update.Run(asked, env, stdout) }
	if *uninstall {
		run = func() ([]string, error) { return update.Uninstall(*purge, env, stdout) }
	}
	problems, err := run()
	if err != nil {
		return stopped(err)
	}
	for _, p := range problems {
		fmt.Fprintln(stderr, "agentm-update: not finished:", p)
	}
	if len(problems) > 0 {
		return &exitError{code: 3, quiet: true, err: errors.New("not finished")}
	}
	return nil
}
