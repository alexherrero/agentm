package eventwatch

import (
	"slices"
	"strings"
	"testing"
)

// scripts/test_agentmwatch_plain.py runs the plain-English check on the same lines.
func TestEveryKindOfLogLine(t *testing.T) {
	const nightly = "gadget: Nightly build failed on main"
	checked := func(r Report) Report {
		r.Lists, r.Repositories = 1, 18
		return r
	}
	var got []string
	for _, r := range []Report{
		{},
		checked(Report{}),
		checked(Report{New: 3, Started: []string{"gadget: 2 updates waiting"}}),
		checked(Report{New: 1, Woke: []string{"engine: bo-example commented on a pull request"}}),
		checked(Report{New: 4, Started: []string{nightly}, Waiting: []Waiting{{Name: "engine: bo-example tagged me on a pull request", Why: "3 new sessions have started today, and no more may"}}}),
		checked(Report{New: 1, Waiting: []Waiting{{Name: "gadget: bo-example opened a pull request", Why: "Claude is closed"}}}),
		checked(Report{New: 1, Followed: 1}),
		checked(Report{New: 1, Waiting: []Waiting{{Name: nightly, Why: "the Claude app isn't open"}}}),
		{Lists: 1, CannotRead: signedOut.Error()},
		{Lists: 1, CannotRead: noAnswer.Error()},
		{Refused: []Refused{{"lights@harbour", "its format is 2, and this version reads format 1"}}},
		{Lists: 1, Problems: []string{"The record of what was handled can't be read, so nothing was started."}},
		checked(Report{Problems: []string{"An earlier check was cut off, so this may not have been handed over: " + nightly + "."}}),
	} {
		got = append(got, r.Line())
	}
	if want := strings.Split(strings.TrimSpace(readFile(t, "testdata/log-lines.txt")), "\n"); !slices.Equal(got, want) {
		t.Errorf("the lines are\n%s", strings.Join(got, "\n"))
	}
}
