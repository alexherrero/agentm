package hookrt

import (
	"crypto/rand"
	"os"
	"path/filepath"
	"time"
)

// ReplaceFile writes a file whole or not at all, as vault_lock.atomic_write
// does: a reader never sees half. The new file's name is one nobody can guess,
// and it must not exist yet: a link waiting under that name would be written
// through.
func ReplaceFile(path, body string) error { return replaceFile(path, body, 0o644) }

// ReplacePrivateFile is ReplaceFile for a file only its owner may read, which
// is so from the first byte.
func ReplacePrivateFile(path, body string) error { return replaceFile(path, body, 0o600) }

func replaceFile(path, body string, mode os.FileMode) error {
	if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
		return err
	}
	tmp := path + "." + rand.Text() + ".tmp"
	f, err := os.OpenFile(tmp, os.O_WRONLY|os.O_CREATE|os.O_EXCL, mode)
	if err != nil {
		return err
	}
	_, err = f.WriteString(body)
	if err == nil {
		err = flush(f)
	}
	if shut := f.Close(); err == nil {
		err = shut
	}
	if err == nil {
		err = os.Rename(tmp, path)
		for try := 0; inUse(err) && try < 20; try++ { // it clears in milliseconds
			time.Sleep(5 * time.Millisecond)
			err = os.Rename(tmp, path)
		}
	}
	if err != nil {
		os.Remove(tmp)
	}
	return err
}
