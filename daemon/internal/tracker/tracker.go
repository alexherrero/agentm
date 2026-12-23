// Package tracker reads a tracker: the small file beside a task's plan that
// says where the task stands. scripts/tracker.py owns the schema and is the only
// writer; this accepts and refuses exactly what its parse does, so one task is
// never open to one reader and closed to the other.
package tracker

import (
	"encoding/json"
	"errors"
	"fmt"
	"regexp"
	"slices"
	"strconv"
	"strings"

	"github.com/alexherrero/agentm/daemon/internal/hookrt"
	"github.com/alexherrero/agentm/daemon/internal/pytext"
)

// Tracker is a tracker's frontmatter and its four sections, by their names.
type Tracker struct {
	Fields   map[string]string
	Sections map[string]string
}

// Finished is true for a task that is done or dropped, which is for good.
func (t *Tracker) Finished() bool {
	return t.Fields["status"] == "done" || t.Fields["status"] == "dropped"
}

var (
	fieldNames = []string{"kind", "title", "project", "task", "status", "importance", "opened", "updated", "closed",
		"issue", "design", "sensitivity", "activity", "last_worked"}
	required     = []string{"kind", "title", "project", "status", "opened", "updated", "closed"}
	sectionNames = []string{"Objective", "State", "Next", "Outcome"}
)

const link = `\[\[[^\[\]|#^]+\|[^\[\]|]+\]\]`

var (
	keyLine       = regexp.MustCompile(`^([A-Za-z_][A-Za-z0-9_-]*):(.*)$`)
	heading       = regexp.MustCompile(`(?m)^## (.*?)[ \t]*$`)
	blankLine     = regexp.MustCompile(`\n[ \t]*\n`)
	linksLine     = regexp.MustCompile(`^` + link + `(?: · ` + link + `)*$`)
	artifactsLine = regexp.MustCompile(`^Artifacts: ` + link + `(?: · ` + link + `)*$`)
	wholeNumber   = regexp.MustCompile(`^-?\d+$`)
	number        = regexp.MustCompile(`(?i)^[+-]?(?:(?:\d(?:_?\d)*\.?(?:\d(?:_?\d)*)?|\.\d(?:_?\d)*)(?:e[+-]?\d(?:_?\d)*)?|inf|infinity|nan)$`)
)

// Read is the tracker in the file at path.
func Read(path string) (*Tracker, error) {
	text, err := hookrt.ReadText(path)
	if err != nil {
		return nil, err
	}
	return Parse(text)
}

// Parse is the tracker in text, or why it is not one.
func Parse(text string) (*Tracker, error) {
	rest, ok := strings.CutPrefix(text, "---")
	if !ok || !strings.HasPrefix(rest, "\n") {
		return nil, errors.New("no frontmatter block")
	}
	head, body, ok := strings.Cut(rest, "\n---\n")
	if !ok {
		return nil, errors.New("the frontmatter block is not closed")
	}
	t := &Tracker{Fields: map[string]string{}}
	for _, line := range strings.Split(head, "\n") {
		if pytext.Strip(line) == "" {
			continue
		}
		m := keyLine.FindStringSubmatch(line)
		if m == nil {
			return nil, fmt.Errorf("not `key: value`: %q", line)
		}
		if _, twice := t.Fields[m[1]]; twice || !slices.Contains(fieldNames, m[1]) {
			return nil, fmt.Errorf("`%s` is not a tracker field, or it is there twice", m[1])
		}
		v, err := scalar(m[2])
		if err != nil {
			return nil, fmt.Errorf("`%s` is not a readable quoted string: %w", m[1], err)
		}
		t.Fields[m[1]] = v
	}
	for _, k := range required {
		if _, ok := t.Fields[k]; !ok {
			return nil, fmt.Errorf("missing `%s`", k)
		}
	}
	if t.Fields["kind"] != "tracker" {
		return nil, fmt.Errorf("`kind: %s` is not `tracker`", t.Fields["kind"])
	}
	for _, k := range []string{"importance", "issue"} {
		if v := t.Fields[k]; v != "" && !wholeNumber.MatchString(v) {
			return nil, fmt.Errorf("`%s: %s` is not a whole number", k, v)
		}
	}
	if v := pytext.Strip(t.Fields["activity"]); v != "" && !number.MatchString(v) {
		return nil, fmt.Errorf("`activity: %s` is not a number", v)
	}
	var err error
	t.Sections, err = sections(body)
	return t, err
}

func scalar(raw string) (string, error) {
	v := pytext.Strip(raw)
	if len(v) < 2 || v[0] != v[len(v)-1] {
		return v, nil
	}
	switch v[0] {
	case '"':
		var s string
		err := json.Unmarshal([]byte(v), &s)
		return s, err
	case '\'':
		return strings.ReplaceAll(v[1:len(v)-1], "''", "'"), nil
	}
	return v, nil
}

func sections(body string) (map[string]string, error) {
	at := heading.FindAllStringSubmatchIndex(body, -1)
	var names []string
	for _, m := range at {
		names = append(names, body[m[2]:m[3]])
	}
	if !slices.Equal(names, sectionNames) {
		return nil, fmt.Errorf("the body's sections are %s, not %s", strconv.Quote(strings.Join(names, ", ")), strings.Join(sectionNames, ", "))
	}
	if before := pytext.Strip(body[:at[0][0]]); before != "" && !derived(before) {
		return nil, errors.New("the body has text before `## Objective` other than its links and artifacts lines")
	}
	out := map[string]string{}
	for i, m := range at {
		stop := len(body)
		if i+1 < len(at) {
			stop = at[i+1][0]
		}
		out[names[i]] = clean(body[m[1]:stop])
	}
	return out, nil
}

// derived is true for the two lines tracker.py computes and nothing else: the
// links, the artifacts, or both in that order.
func derived(before string) bool {
	var paras []string
	for _, p := range blankLine.Split(before, -1) {
		if p = pytext.Strip(p); p != "" {
			paras = append(paras, p)
		}
	}
	switch len(paras) {
	case 1:
		return linksLine.MatchString(paras[0]) || artifactsLine.MatchString(paras[0])
	case 2:
		return linksLine.MatchString(paras[0]) && artifactsLine.MatchString(paras[1])
	}
	return false
}

// clean is a section's text without the blank lines around it or the spaces its
// lines end in.
func clean(text string) string {
	lines := strings.Split(strings.Trim(text, "\n"), "\n")
	for i, l := range lines {
		lines[i] = strings.TrimRightFunc(l, pytext.IsSpace)
	}
	return strings.Trim(strings.Join(lines, "\n"), "\n")
}
