// Package handoff is what the watcher's two apps, claudeapp and antigravityapp, share:
// who has the last word on a job, and which folder is a repository's own.
package handoff

import (
	"errors"
	"io/fs"
	"os"
	"path/filepath"
	"strings"
	"time"

	"github.com/alexherrero/agentm/daemon/internal/hookrt"
)

// Fates is a folder with a file for each job. A job's prompt goes out at most once,
// whoever wakes up late: just before it goes, the sender claims the job's fate as
// Sending, and whoever gives the job up claims it as Dropped. One file can be made
// only once, so only one of them can. How the sending went is then written beside it.
type Fates string

const (
	Sending = "sending"
	Dropped = "dropped"

	WentOut = ".done"
	Refused = ".failed"
)

func (f Fates) at(job string) string { return filepath.Join(string(f), job) }

// Claim is true for the one that decides a job's fate.
func (f Fates) Claim(job, fate string) (bool, error) {
	at := f.at(job)
	if err := os.MkdirAll(filepath.Dir(at), 0o700); err != nil {
		return false, err
	}
	// Written whole beside it first, so that nobody can find it empty.
	file, err := os.CreateTemp(filepath.Dir(at), ".claim-")
	if err != nil {
		return false, err
	}
	defer os.Remove(file.Name())
	_, err = file.WriteString(fate)
	if err = errors.Join(err, file.Close()); err != nil {
		return false, err
	}
	err = os.Link(file.Name(), at)
	if errors.Is(err, fs.ErrExist) {
		return false, nil
	}
	return err == nil, err
}

// Mark writes down how the sending went, and why.
func (f Fates) Mark(job, how, why string) error {
	return hookrt.ReplacePrivateFile(f.at(job+how), why)
}

// Why is what a mark says, "" if it isn't there.
func (f Fates) Why(job, how string) string {
	raw, _ := hookrt.ReadSmall(f.at(job + how))
	return string(raw)
}

// Of is what was decided about a job: "" for nothing yet.
func (f Fates) Of(job string) (string, error) {
	raw, err := os.ReadFile(f.at(job))
	if errors.Is(err, fs.ErrNotExist) {
		return "", nil
	}
	if err != nil {
		return "", err
	}
	for _, how := range []string{WentOut, Refused} {
		if hookrt.Exists(f.at(job + how)) {
			return how, nil
		}
	}
	if strings.TrimSpace(string(raw)) == Dropped {
		return Dropped, nil
	}
	return Sending, nil
}

// Took says whether a job went out, for eventwatch.App. It answers no only after it
// has claimed the job as dropped.
func (f Fates) Took(job string) (bool, error) {
	if _, err := f.Claim(job, Dropped); err != nil {
		return false, err
	}
	switch fate, err := f.Of(job); {
	case err != nil:
		return false, err
	case fate == WentOut:
		return true, nil
	case fate == Sending:
		return false, errors.New("it was being sent when the check was cut off")
	}
	return false, nil
}

// Forget removes the files of a folder that are older than 90 days. A job's id is
// never used twice.
func Forget(dir string) {
	entries, _ := os.ReadDir(dir)
	for _, e := range entries {
		if i, err := e.Info(); err == nil && time.Since(i.ModTime()) > 90*24*time.Hour {
			_ = os.Remove(filepath.Join(dir, e.Name()))
		}
	}
}
