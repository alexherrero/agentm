package note

import (
	"os"
	"path/filepath"
)

// AppendRow adds one line to a log of rows, in one write. A last line with no
// newline is a write that was cut off, by a full disk or a kill: the new row
// starts below it, or neither could be read.
func AppendRow(path, row string) error {
	if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
		return err
	}
	f, err := os.OpenFile(path, os.O_APPEND|os.O_CREATE|os.O_RDWR, 0o644)
	if err != nil {
		return err
	}
	if fi, err := f.Stat(); err == nil && fi.Size() > 0 {
		last := make([]byte, 1)
		if _, err := f.ReadAt(last, fi.Size()-1); err == nil && last[0] != '\n' {
			row = "\n" + row
		}
	}
	_, err = f.WriteString(row + "\n")
	if shut := f.Close(); err == nil {
		err = shut
	}
	return err
}
