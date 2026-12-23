//go:build !windows

package guardhook

import "golang.org/x/sys/unix"

// canRun is the shell's `-x`: this user may run the file.
func canRun(p string) bool { return unix.Access(p, unix.X_OK) == nil }
