//go:build !windows

package vaultlock

import "path/filepath"

func RealPath(p string) (string, error) { return filepath.EvalSymlinks(p) }
