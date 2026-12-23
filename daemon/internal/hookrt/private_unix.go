//go:build !windows

package hookrt

import (
	"os"
	"strconv"
	"syscall"
)

func uidLabel() string { return strconv.Itoa(os.Getuid()) }

// userPrivateDir makes dir (0700) and keeps it only when it is a real
// directory this user owns that nobody else can open, as the adapter checks.
func userPrivateDir(dir string) (string, bool) {
	_ = os.MkdirAll(dir, 0o700)
	fi, err := os.Lstat(dir)
	if err != nil || !fi.IsDir() || fi.Mode().Perm()&0o077 != 0 {
		return "", false
	}
	st, ok := fi.Sys().(*syscall.Stat_t)
	if !ok || int(st.Uid) != os.Getuid() {
		return "", false
	}
	return dir, true
}
