package main

import (
	"fmt"
	"os"
	"path/filepath"
	"strings"

	"github.com/alexherrero/agentm/daemon/internal/buildinfo"
)

// describeBuild is the build line in `agentmd status` (#819): the commit the
// running daemon was built from, beside this binary's, with a line of its own
// for each way they disagree.
//
// The running process and the binary on disk are told apart because they come
// apart: a rebuild without a restart leaves the old process answering with full
// health, and the client that prints this is the new binary. Until task 211
// this also compared both with the primary clone's HEAD; nothing runs from a
// clone any more, so the release line below says what does.
func describeBuild(resident, local buildinfo.Info) []string {
	parts := []string{"running " + resident.Short()}
	if local.Commit != resident.Commit || local.Modified != resident.Modified {
		parts = append(parts, "this binary "+local.Short())
	}
	if resident.Stamp == buildinfo.StampGo {
		// Go's own stamp names the enclosing clone's HEAD for a worktree build,
		// so the commit may not be the code. Say so where it is printed.
		parts = append(parts, "(Go's stamp: a worktree build names the enclosing clone)")
	}
	lines := []string{strings.Join(parts, " · ")}

	if resident.Commit == "" {
		lines = append(lines, "! the running daemon recorded no commit — it predates build stamping, "+
			"or was built outside a clone; rebuild with scripts/deploy-daemon.sh")
		return lines
	}
	if local.Commit != "" && local.Commit != resident.Commit {
		lines = append(lines, "! the running daemon is not this binary — a rebuild without a restart; "+
			"restart it: launchctl kickstart -k gui/$(id -u)/com.agentm.daemon")
	}
	if resident.Modified {
		lines = append(lines, "! the running daemon was built with uncommitted daemon/ changes")
	}
	return lines
}

// describeRelease is the release line in `agentmd status` (task 211): the agentm
// tree every hook, skill and scheduled job runs, and the version its VERSION
// file names. The tree is AGENTM_HOME when set, else the installed release at
// ~/.local/share/agentm/current, the lookup the hooks use. It replaced the
// comparison with a primary clone's origin/main, which nothing runs any more.
func describeRelease(agentmHome, home string) string {
	tree, named := agentmHome, agentmHome != ""
	if !named {
		tree = filepath.Join(home, ".local", "share", "agentm", "current")
	}
	b, err := os.ReadFile(filepath.Join(tree, "VERSION"))
	switch {
	case err == nil:
		version, _, _ := strings.Cut(strings.TrimSpace(string(b)), "\n")
		return "  release  " + strings.TrimSpace(version) + " (" + tree + ")\n"
	case named:
		return "  release  a working copy named by AGENTM_HOME (" + tree + ")\n"
	default:
		return "  release  ! none installed at " + tree + " — run agentm-update\n"
	}
}

// renderBuild indents describeBuild's lines into the status grid.
func renderBuild(lines []string) string {
	var b strings.Builder
	for i, l := range lines {
		if i == 0 {
			fmt.Fprintf(&b, "  build    %s\n", l)
			continue
		}
		fmt.Fprintf(&b, "           %s\n", l)
	}
	return b.String()
}
