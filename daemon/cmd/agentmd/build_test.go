package main

import (
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/alexherrero/agentm/daemon/internal/buildinfo"
)

const (
	shaA = "aaaaaaaabcdefabcdefabcdefabcdefabcdefabc"
	shaB = "bbbbbbbbfedcbafedcbafedcbafedcbafedcbafe"
)

func stamped(sha string) buildinfo.Info {
	return buildinfo.Info{Commit: sha, Stamp: buildinfo.StampScript}
}

func TestDescribeBuildLevelIsOneQuietLine(t *testing.T) {
	got := describeBuild(stamped(shaA), stamped(shaA))
	want := []string{"running aaaaaaaa"}
	if strings.Join(got, "\n") != strings.Join(want, "\n") {
		t.Fatalf("got %q, want %q", got, want)
	}
}

func TestDescribeBuildRebuildWithoutRestartNamesBoth(t *testing.T) {
	got := strings.Join(describeBuild(stamped(shaA), stamped(shaB)), "\n")
	if !strings.Contains(got, "this binary bbbbbbbb") || !strings.Contains(got, "kickstart") {
		t.Fatalf("got %q", got)
	}
}

func TestDescribeBuildUnstampedDaemonIsReported(t *testing.T) {
	got := strings.Join(describeBuild(buildinfo.Info{Stamp: buildinfo.StampNone}, stamped(shaA)), "\n")
	if !strings.Contains(got, "running unknown") || !strings.Contains(got, "recorded no commit") {
		t.Fatalf("got %q", got)
	}
}

func TestDescribeBuildGoStampSaysWhatItMeans(t *testing.T) {
	got := describeBuild(buildinfo.Info{Commit: shaA, Stamp: buildinfo.StampGo},
		buildinfo.Info{Commit: shaA, Stamp: buildinfo.StampGo})
	if !strings.Contains(got[0], "worktree build names the enclosing clone") {
		t.Fatalf("got %q", got)
	}
}

// The release line names the tree the hooks run and the version it holds
// (task 211): AGENTM_HOME when set, else the installed release.
func TestDescribeReleaseReadsTheInstalledVersion(t *testing.T) {
	home := t.TempDir()
	current := filepath.Join(home, ".local", "share", "agentm", "current")
	if got := describeRelease("", home); !strings.Contains(got, "none installed at "+current) {
		t.Fatalf("no release: got %q", got)
	}
	if err := os.MkdirAll(current, 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(current, "VERSION"), []byte("10.12.0\n"+shaA+"\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	if got, want := describeRelease("", home), "  release  10.12.0 ("+current+")\n"; got != want {
		t.Fatalf("got %q, want %q", got, want)
	}

	named := t.TempDir()
	if got := describeRelease(named, home); !strings.Contains(got, "working copy named by AGENTM_HOME ("+named+")") {
		t.Fatalf("AGENTM_HOME without VERSION: got %q", got)
	}
	if err := os.WriteFile(filepath.Join(named, "VERSION"), []byte("10.13.0-rc1\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	if got := describeRelease(named, home); got != "  release  10.13.0-rc1 ("+named+")\n" {
		t.Fatalf("AGENTM_HOME with VERSION: got %q", got)
	}
}
