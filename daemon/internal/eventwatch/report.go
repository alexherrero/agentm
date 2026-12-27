package eventwatch

import (
	"errors"
	"io/fs"
	"os"
	"path/filepath"
	"strings"
	"time"
	"unicode"
	"unicode/utf8"

	"github.com/alexherrero/agentm/daemon/internal/hookrt"
)

// Line is the check in plain English, on one line.
func (r Report) Line() string {
	var say []string
	switch {
	case r.CannotRead != "":
		say = append(say, sentence("GitHub couldn't be checked: "+r.CannotRead))
	case r.Lists == 0 && len(r.Refused) == 0 && len(r.Problems) == 0:
		say = append(say, "No list of events is installed, so there was nothing to check.")
	case r.Lists == 0, r.Repositories == 0 && len(r.Problems) > 0:
		say = append(say, "Nothing was checked.")
	case r.New == 0:
		say = append(say, "Checked "+counted(r.Repositories, "repository", "repositories")+" and found nothing new.")
	default:
		say = append(say, "Checked "+counted(r.Repositories, "repository", "repositories")+" and found "+counted(r.New, "new thing", "new things")+".")
	}
	list := func(names []string) string { return strings.Join(names, "; ") + "." }
	if n := len(r.Started); n > 0 {
		how := "Started " + counted(n, "session", "sessions") + ": "
		if r.onlyRecords {
			how = "Wrote down " + counted(n, "job", "jobs") + " and started nothing, because this version can't open sessions yet: "
		}
		say = append(say, how+list(r.Started))
	}
	if n := len(r.Woke); n > 0 {
		how := "Woke " + counted(n, "session", "sessions") + ": "
		if r.onlyRecords {
			how = "Wrote down " + counted(n, "message", "messages") + " and sent nothing: "
		}
		say = append(say, how+list(r.Woke))
	}
	if r.Followed > 0 {
		say = append(say, "Left "+counted(r.Followed, "pull request", "pull requests")+" to the app, which follows it already.")
	}
	var whys []string
	names := map[string][]string{}
	for _, w := range r.Waiting {
		if names[w.Why] == nil {
			whys = append(whys, w.Why)
		}
		names[w.Why] = append(names[w.Why], w.Name)
	}
	for _, why := range whys {
		say = append(say, counted(len(names[why]), "job is", "jobs are")+" waiting, because "+why+": "+list(names[why]))
	}
	for _, l := range r.Refused {
		say = append(say, sentence("The list from "+l.From+" isn't used: "+l.Why))
	}
	return oneLine(strings.Join(append(say, r.Problems...), " "), 2000)
}

// sentence starts with a capital and ends with a full stop.
func sentence(s string) string {
	r, n := utf8.DecodeRuneInString(s)
	s = string(unicode.ToUpper(r)) + s[n:]
	if !strings.HasSuffix(s, ".") {
		s += "."
	}
	return s
}

// LogFile is the watcher's log: one line a check.
const LogFile = "watch.log"

const longestLog = 1 << 20

// writeLog adds a line. A log past a megabyte loses its older half.
func writeLog(home string, now time.Time, line string) error {
	path := filepath.Join(home, LogFile)
	held, err := os.ReadFile(path)
	if err != nil && !errors.Is(err, fs.ErrNotExist) {
		return errors.New("the log can't be read")
	}
	text := string(held)
	if len(text) > longestLog {
		text = text[len(text)/2:]
		text = text[strings.IndexByte(text, '\n')+1:]
	}
	if hookrt.ReplacePrivateFile(path, text+now.Local().Format("2006-01-02 15:04")+"  "+line+"\n") != nil {
		return errors.New("the log can't be written")
	}
	return nil
}

// ReadStatus is what the last check left. It writes nothing.
func ReadStatus(home string) (Status, error) {
	s, err := readState(home)
	if err != nil {
		return Status{}, err
	}
	if s.Status.Lists == nil {
		s.Status.Lists = []string{}
	}
	return s.Status, nil
}
