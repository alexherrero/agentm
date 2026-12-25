package hookrt

import (
	"errors"
	"io/fs"
	"os"
	"path/filepath"
)

// FirstTime is true the first time a session is to be told something, for what
// is worth saying once and not on every call. With no session to know it by, or
// nowhere safe to keep the record, it is true each time: twice beats never.
func FirstTime(session, what string) bool {
	if session == "" {
		return true
	}
	dir, ok := userPrivateDir(filepath.Join(os.TempDir(), "agentm-told-"+uidLabel()))
	if !ok {
		return true
	}
	f, err := os.OpenFile(filepath.Join(dir, shortKey(session+"\x00"+what)), os.O_CREATE|os.O_EXCL|os.O_WRONLY, 0o600)
	if err != nil {
		return !errors.Is(err, fs.ErrExist)
	}
	f.Close()
	return true
}
