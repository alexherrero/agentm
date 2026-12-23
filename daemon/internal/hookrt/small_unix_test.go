//go:build !windows

package hookrt

import (
	"errors"
	"os"
	"path/filepath"
	"syscall"
	"testing"
)

func TestReadSmallReadsOnlyAPlainFile(t *testing.T) {
	dir := t.TempDir()
	at := func(name string) string { return filepath.Join(dir, name) }
	pipe, endless, large, plain := at("pipe"), at("endless"), at("large"), at("plain")
	for _, err := range []error{syscall.Mkfifo(pipe, 0o600), os.Symlink("/dev/zero", endless),
		os.WriteFile(plain, []byte("a\r\nb"), 0o600), os.WriteFile(large, nil, 0o600), os.Truncate(large, small+1)} {
		if err != nil {
			t.Fatal(err)
		}
	}
	for _, path := range []string{pipe, endless, large, dir} {
		if _, err := ReadSmall(path); !errors.Is(err, ErrNotSmall) {
			t.Errorf("%s: %v", path, err)
		}
	}
	if _, err := ReadSmall(at("gone")); !os.IsNotExist(err) {
		t.Errorf("a missing file: %v", err)
	}
	if got, err := ReadText(plain); got != "a\nb" || err != nil {
		t.Errorf("%q, %v", got, err)
	}
}
