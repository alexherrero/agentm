//go:build windows

package hookrt

import (
	"errors"
	"os"

	"golang.org/x/sys/windows"
)

func flush(f *os.File) error { return f.Sync() }

// inUse is Windows refusing to rename onto a file that another program is
// replacing or has open. Python calls all three of these a PermissionError; Go
// only the first.
func inUse(err error) bool {
	return errors.Is(err, os.ErrPermission) || errors.Is(err, windows.ERROR_SHARING_VIOLATION) ||
		errors.Is(err, windows.ERROR_LOCK_VIOLATION)
}
