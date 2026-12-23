package recallhook

import (
	"fmt"
	"regexp"
	"strconv"
	"strings"
	"time"

	"github.com/alexherrero/agentm/daemon/internal/pytext"
)

// What a prompt asks for, read from its text alone. recall.py keeps the same
// rules for `/memory search`; scripts/fixtures/date-phrases.json holds both to
// one table of date phrases.

// machineTags open a prompt the host wrote. The hook fires on every record the
// host submits, and a third of them are the host talking to itself.
var machineTags = []string{"task-notification", "system-reminder", "local-command-stdout",
	"local-command-caveat", "command-name", "command-message", "command-args"}

const machineBanner = "[SYSTEM NOTIFICATION - NOT USER INPUT]"

// machineMarker names what shows that nobody typed this prompt, or "". Only the
// start counts: a person writing about these markers puts them mid-sentence.
func machineMarker(prompt string) string {
	head := strings.TrimLeftFunc(prompt, pytext.IsSpace)
	for _, tag := range machineTags {
		if strings.HasPrefix(head, "<"+tag+">") || strings.HasPrefix(head, "<"+tag+" ") {
			return "<" + tag + ">"
		}
	}
	if strings.HasPrefix(head, machineBanner) {
		return machineBanner
	}
	return ""
}

const (
	queryTermCap = 6
	minTermLen   = 3
)

var termShape = regexp.MustCompile(`[a-z0-9]+`)

// stopwords are function words and conversational filler. Verbs that look like
// filler and are not here (run, fix, add, update) are what this corpus is about.
var stopwords = func() map[string]bool {
	m := map[string]bool{}
	for _, w := range strings.Fields(`
a an the and or but if then than that this these those of to in on at by for
with from as is are was were be been being it its am
what which who whom whose when where why how do does did doing done
can could should would will shall may might must
i me my we us our you your he she they them their there here
about into over under again more most some any all no not
just really very please lets let tell show give got make made need want
know think say said now also still even only
last week today yesterday tomorrow`) {
		m[w] = true
	}
	return m
}()

// queryTerms is the content words the lexical arm searches for, in the order
// the prompt has them. The whole prompt is slower and ranks worse, because
// BM25 scores every note a common word is in.
func queryTerms(prompt string) string {
	var terms []string
	seen := map[string]bool{}
	for _, w := range termShape.FindAllString(pytext.Lower(prompt), -1) {
		if len(w) < minTermLen || stopwords[w] || seen[w] {
			continue
		}
		seen[w] = true
		if terms = append(terms, w); len(terms) == queryTermCap {
			break
		}
	}
	return strings.Join(terms, " ")
}

// dates is the capture dates a prompt asks about: after is included, before is
// not, and an empty before means from after onward.
type dates struct{ after, before string }

const monthNames = `january|february|march|april|may|june|july|august|september|october|november|december|` +
	`sept|jan|feb|mar|apr|jun|jul|aug|sep|oct|nov|dec`

var (
	relativePhrase = `(?:this|last)\s+(?:week|month|year)|yesterday|today`

	sinceDate     = regexp.MustCompile(`\bsince\s+(\d{4}-\d{2}-\d{2})\b`)
	sinceRelative = regexp.MustCompile(`\bsince\s+(` + relativePhrase + `)\b`)
	sinceMonth    = regexp.MustCompile(`\bsince\s+(` + monthNames + `)\b(?:\s+(\d{4})\b)?`)
	sinceYear     = regexp.MustCompile(`\bsince\s+(\d{4})\b`)
	bareRelative  = regexp.MustCompile(`\b(` + relativePhrase + `)\b`)
	pastSpan      = map[string]*regexp.Regexp{
		"day":   regexp.MustCompile(`\bpast\s+(\d{1,3})\s+days?\b`),
		"week":  regexp.MustCompile(`\bpast\s+(\d{1,3})\s+weeks?\b`),
		"month": regexp.MustCompile(`\bpast\s+(\d{1,3})\s+months?\b`),
	}
	inMonth = regexp.MustCompile(`\bin\s+(` + monthNames + `)\b(?:\s+(\d{4})\b)?`)
	inYear  = regexp.MustCompile(`\bin\s+(\d{4})\b`)
)

// dateBound reads one calendar bound out of a prompt, or says there is none. A
// bound is a filter, so a wrong one is worse than none: only a phrase that
// supplies a date counts ("last week", "since March", "in June 2026"), never
// one that asks for a date ("when did I ..."), and a bound that starts in the
// future is refused.
//
// The order matters: "since last week" runs onward and "last week" does not,
// so every "since" is tried before the bare phrases.
func dateBound(prompt string, now time.Time) (dates, bool) {
	now = now.UTC()
	today := day(now.Year(), now.Month(), now.Day())
	text := pytext.ASCIIWords(pytext.Lower(prompt))

	from := func(after time.Time, ok bool) (dates, bool) {
		if !ok || after.After(today) {
			return dates{}, false
		}
		return dates{after: iso(after)}, true
	}
	between := func(after, before time.Time, ok bool) (dates, bool) {
		b, ok := from(after, ok)
		if ok {
			b.before = iso(before)
		}
		return b, ok
	}

	if m := sinceDate.FindStringSubmatch(text); m != nil {
		d, err := time.Parse(time.DateOnly, m[1])
		return from(d, err == nil && d.Year() > 0)
	}
	if m := sinceRelative.FindStringSubmatch(text); m != nil {
		after, _ := relative(m[1], today)
		return from(after, true)
	}
	if m := sinceMonth.FindStringSubmatch(text); m != nil {
		return from(monthOf(m[1], m[2], today))
	}
	if m := sinceYear.FindStringSubmatch(text); m != nil {
		return from(yearOf(m[1]))
	}
	if m := bareRelative.FindStringSubmatch(text); m != nil {
		after, before := relative(m[1], today)
		return between(after, before, true)
	}
	for _, unit := range []string{"day", "week", "month"} {
		m := pastSpan[unit].FindStringSubmatch(text)
		if m == nil {
			continue
		}
		n, _ := strconv.Atoi(m[1])
		switch unit {
		case "day":
			return from(today.AddDate(0, 0, -n), true)
		case "week":
			return from(today.AddDate(0, 0, -7*n), true)
		}
		return from(day(today.Year(), today.Month()-time.Month(n), 1), true)
	}
	if m := inMonth.FindStringSubmatch(text); m != nil {
		after, ok := monthOf(m[1], m[2], today)
		return between(after, after.AddDate(0, 1, 0), ok)
	}
	if m := inYear.FindStringSubmatch(text); m != nil {
		after, ok := yearOf(m[1])
		return between(after, after.AddDate(1, 0, 0), ok)
	}
	return dates{}, false
}

func day(y int, m time.Month, d int) time.Time { return time.Date(y, m, d, 0, 0, 0, 0, time.UTC) }

func iso(t time.Time) string {
	return fmt.Sprintf("%04d-%02d-%02d", t.Year(), int(t.Month()), t.Day())
}

// relative is the span a phrase such as "last week" names. Weeks start on Monday.
func relative(phrase string, today time.Time) (after, before time.Time) {
	which, unit, _ := strings.Cut(pytext.Fold(phrase), " ")
	back := 0
	if which == "last" || which == "yesterday" {
		back = 1
	}
	switch unit {
	case "week":
		monday := today.AddDate(0, 0, -(int(today.Weekday())+6)%7)
		after = monday.AddDate(0, 0, -7*back)
		return after, after.AddDate(0, 0, 7)
	case "month":
		after = day(today.Year(), today.Month()-time.Month(back), 1)
		return after, after.AddDate(0, 1, 0)
	case "year":
		after = day(today.Year()-back, time.January, 1)
		return after, after.AddDate(1, 0, 0)
	}
	after = today.AddDate(0, 0, -back)
	return after, after.AddDate(0, 0, 1)
}

// monthOf is the first of a named month. With no year it is the last one that
// has started, since no note was captured in the future.
func monthOf(name, year string, today time.Time) (time.Time, bool) {
	month := time.Month(1 + strings.Index("janfebmaraprmayjunjulaugsepoctnovdec", name[:3])/3)
	if year != "" {
		y, ok := yearOf(year)
		return day(y.Year(), month, 1), ok
	}
	y := today.Year()
	if month > today.Month() {
		y--
	}
	return day(y, month, 1), true
}

func yearOf(s string) (time.Time, bool) {
	y, _ := strconv.Atoi(s)
	return day(y, time.January, 1), y > 0
}
