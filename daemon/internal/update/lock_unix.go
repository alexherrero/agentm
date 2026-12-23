//go:build !windows

package update

import (
	"errors"
	"os"
	"path/filepath"
	"syscall"
)

// lock is held until free is called or the process ends, so a killed run never
// leaves one behind. The Python updater takes the same one.
func (u *updater) lock() (free func(), err error) {
	if err := os.MkdirAll(u.share(), 0o755); err != nil {
		return nil, err
	}
	f, err := os.OpenFile(filepath.Join(u.share(), ".update.lock"), os.O_WRONLY|os.O_CREATE, 0o644)
	if err != nil {
		return nil, err
	}
	if err := syscall.Flock(int(f.Fd()), syscall.LOCK_EX|syscall.LOCK_NB); err != nil {
		f.Close()
		return nil, errors.New("another agentm-update is running")
	}
	return func() { f.Close() }, nil
}
