package buildinfo

import (
	"runtime/debug"
	"testing"
)

func TestFromSettingsReadsGoStamp(t *testing.T) {
	got := fromSettings([]debug.BuildSetting{
		{Key: "vcs", Value: "git"},
		{Key: "vcs.revision", Value: "abc123def4567890"},
		{Key: "vcs.modified", Value: "true"},
	})
	want := Info{Commit: "abc123def4567890", Modified: true, Stamp: StampGo}
	if got != want {
		t.Fatalf("got %+v, want %+v", got, want)
	}
	if got.Short() != "abc123de+modified" {
		t.Errorf("Short = %q", got.Short())
	}
}

func TestFromSettingsWithoutVCSIsNone(t *testing.T) {
	got := fromSettings([]debug.BuildSetting{{Key: "vcs.modified", Value: "true"}})
	if got != (Info{Stamp: StampNone}) {
		t.Fatalf("got %+v", got)
	}
	if got.Short() != "unknown" {
		t.Errorf("Short = %q", got.Short())
	}
}

func TestReadPrefersTheScriptStamp(t *testing.T) {
	commit, modified = "feedfacecafebeef", "false"
	defer func() { commit, modified = "", "" }()
	if got := Read(); got != (Info{Commit: "feedfacecafebeef", Stamp: StampScript}) {
		t.Fatalf("got %+v", got)
	}
}
