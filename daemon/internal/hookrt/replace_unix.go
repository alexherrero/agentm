//go:build !windows

package hookrt

import (
	"errors"
	"os"
	"syscall"
)

// flush is a plain fsync. On a Mac File.Sync empties the disk's own cache as
// well, which takes milliseconds and which vault_lock.py's writes never do.
func flush(f *os.File) error {
	for {
		if err := syscall.Fsync(int(f.Fd())); !errors.Is(err, syscall.EINTR) {
			return err
		}
	}
}

// inUse is a refusal only Windows gives.
func inUse(error) bool { return false }
