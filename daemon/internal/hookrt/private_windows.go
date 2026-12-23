//go:build windows

package hookrt

import "os"

// Windows has no uid; the adapter names the folder "user" there and skips the
// ownership check, which the per-user temp folder stands in for.
func uidLabel() string { return "user" }

func userPrivateDir(dir string) (string, bool) {
	if err := os.MkdirAll(dir, 0o700); err != nil {
		return "", false
	}
	return dir, true
}
