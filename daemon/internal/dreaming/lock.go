// Package dreaming is the second binary's engine: the dreaming pass that runs
// triggered-and-exits under a dual gate, takes a lock, journals every
// mutation before it makes it, and resumes from that journal after a crash.
//
// Filing v2 part 6 (task 3, the scaffold). The Python dreaming layer
// (harness/skills/memory/scripts/dream.py) keeps running beside this binary;
// the binary lands job by job, report-only by default, until recorded-output
// fixtures prove parity. Nothing here is a resident process: `Run` does one
// pass and returns.
package dreaming

import (
	"path/filepath"
	"time"

	"github.com/alexherrero/agentm/daemon/internal/vaultlock"
)

// ErrHeld is returned when the lock is held by a live holder.
type ErrHeld = vaultlock.ErrHeld

// SingletonLockDir is the pass's own lock, under the engine state dir: one
// dreaming pass per machine at a time.
func SingletonLockDir(engineStateDir string) string {
	return filepath.Join(engineStateDir, "dreaming", "lock")
}

// Acquire takes the pass's lock (see vaultlock.AcquireNamed).
func Acquire(dir string, stale, wait time.Duration) (*vaultlock.Lock, error) {
	return vaultlock.AcquireNamed(dir, stale, wait)
}
