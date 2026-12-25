package main

import (
	"errors"
	"flag"
	"fmt"
	"io"

	"github.com/alexherrero/agentm/daemon/internal/guardhook"
	"github.com/alexherrero/agentm/daemon/internal/hookrt"
)

const saveCheckUsage = `usage: agentmd save-check <one of these>

  allow FOLDER    let the project at FOLDER run its .harness/verify.sh when a file in it is saved
  remove FOLDER   stop it
  list            print the allowed projects, one to a line

A project's check is a script of its own, so it runs only when the project is on
this machine's list. A worktree counts as its project, unless it was made with
git's --relative-paths: allow that one by itself. Read a script before you allow
it: it runs as you, on every save, and it is not asked about again when it
changes. The list is save-checks.json in $AGENTM_STATE_DIR, else ~/.local/state/agentm.
`

// cmdSaveCheck runs `agentmd save-check`. It exits 1 when `remove` finds nothing
// to remove, and 2 for a request that makes no sense.
func cmdSaveCheck(args []string, stdout io.Writer) error {
	fs := newFlagSet("save-check")
	fs.Usage = func() { fmt.Fprint(fs.Output(), saveCheckUsage) }
	if err := fs.Parse(args); errors.Is(err, flag.ErrHelp) {
		return nil
	} else if err != nil {
		return &exitError{code: 2, quiet: true, err: err} // the flag package has said it
	}
	env := hookrt.OSEnv()
	list := guardhook.SaveChecksIn(env)
	switch verb, rest := fs.Arg(0), fs.NArg()-1; {
	case verb == "allow" && rest == 1:
		project, added, err := list.Allow(env, fs.Arg(1))
		if err != nil {
			return err
		}
		if !added {
			fmt.Fprintf(stdout, "%s was allowed already\n", project)
			return nil
		}
		fmt.Fprintf(stdout, "allowed: %s runs its check when a file in it is saved, and so do its worktrees, except any made with --relative-paths\n", project)
	case verb == "remove" && rest == 1:
		gone, err := list.Remove(env, fs.Arg(1))
		if err != nil {
			return err
		}
		if len(gone) == 0 {
			return fmt.Errorf("%s is not on the list; `agentmd save-check list` prints it", fs.Arg(1))
		}
		for _, project := range gone {
			fmt.Fprintf(stdout, "removed: %s no longer runs its check\n", project)
		}
	case verb == "list" && rest == 0:
		projects, err := list.Projects()
		if err != nil {
			return err
		}
		for _, project := range projects {
			fmt.Fprintln(stdout, project)
		}
	default:
		fs.Usage()
		return &exitError{code: 2, quiet: true, err: errors.New("not a save-check request")}
	}
	return nil
}
