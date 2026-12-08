package main

import (
	"testing"
	"time"

	"github.com/alexherrero/agentm/daemon/internal/config"
	"github.com/alexherrero/agentm/daemon/internal/health"
)

// The vault backup pages after three days, not twelve hours (task 212): it
// pushes by a private-network name, so it lands away from home, and a backup a
// day or two behind is not urgent.
func TestTheBackupAlertWaitsThreeDays(t *testing.T) {
	if got := thresholds(&config.Config{}).BackupStale; got != 72*time.Hour {
		t.Fatalf("BackupStale = %s, want 72h", got)
	}
}

// Two days behind, with the job not failing, is not a page; past three days is.
func TestABackupTwoDaysBehindIsNotAPage(t *testing.T) {
	now := time.Date(2026, 12, 8, 12, 0, 0, 0, time.UTC)
	in := func(behind time.Duration) health.Input {
		var in health.Input
		in.Now = now
		in.Thresholds = thresholds(&config.Config{})
		in.Backup.Remote, in.Backup.Configured, in.Backup.Tracked = "gitea", true, true
		in.Backup.Pending = 5
		in.Backup.OldestPending = now.Add(-behind)
		in.Backup.LastPush = now.Add(-behind - time.Hour)
		return in
	}
	if rep := health.Evaluate(in(48 * time.Hour)); rep.Backup.State != health.BackupCurrent || rep.Red() {
		t.Fatalf("two days behind: backup %+v, alerts %+v; want current, no page", rep.Backup, rep.Alerts)
	}
	if rep := health.Evaluate(in(73 * time.Hour)); rep.Backup.State != health.BackupStale {
		t.Fatalf("73 hours behind did not page: %+v", rep.Backup)
	}
}
