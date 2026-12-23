package planhook

import (
	"encoding/json"
	"fmt"
	"math"
	"os"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"time"

	"github.com/alexherrero/agentm/daemon/internal/hookrt"
	"github.com/alexherrero/agentm/daemon/internal/pytext"
)

// The one line about the night: the morning note's headline and its age, or how
// long there has been none. An install with no morning note gets the digest's
// line instead, and one that never ran either gets nothing. It is a line of its
// own because what the recall hook prints is large and collapsed unread.
//
// scripts/health/session_brief.py composes the same line for the notification
// job; scripts/test_morning_line_differential.py holds the two to one answer.

const (
	staleAfterDays = 2 // AGENTM_DIGEST_DEADMAN_DAYS overrides it
	quietHours     = 4 // AGENTM_SESSION_BRIEF_COOLDOWN_HOURS overrides it; 0 is none
	lineMost       = 1000
)

// nightLine is the line, and what it says without how long ago: the same again
// within quietHours is not printed.
type nightLine struct{ text, signature string }

// telemetry is where the scheduled jobs leave what they did on this machine.
func telemetry(env hookrt.Env) string {
	return hookrt.Under(env.Home(), ".cache", "agentm", "telemetry")
}

func morningLine(env hookrt.Env, memoryRoot string) nightLine {
	if memoryRoot == "" || env.Home() == "" {
		return nightLine{}
	}
	now := env.Now().UTC()
	stale := staleAfterDays
	if n, ok := pytext.Int(env.Get("AGENTM_DIGEST_DEADMAN_DAYS")); ok {
		stale = n
	}
	line := composeNight(env, memoryRoot, now, stale)
	line.text = pytext.Head(oneLine(line.text), lineMost)
	return line
}

func composeNight(env hookrt.Env, memoryRoot string, now time.Time, stale int) nightLine {
	note, hasNote := latestMorningNote(memoryRoot)
	digest, hasDigest := latestDigest(memoryRoot)
	computed := lastComputed(hookrt.Under(telemetry(env), "digest-history.jsonl"))
	runner := runnerState(env)
	refused, stopped := refusedManifests(runner), stoppedJobs(runner)

	if !hasNote && !hasDigest && computed.IsZero() {
		switch {
		case len(refused) > 0:
			return nightLine{fmt.Sprintf("[agentm] ⚠ Runner — refused %d manifest%s: %s; every other job still runs.",
				len(refused), plural(refused), firstThree(refused)), "refused|" + firstThree(refused)}
		case len(stopped) > 0:
			names := strings.Join(stopped[:min(len(stopped), 3)], ", ")
			return nightLine{fmt.Sprintf("[agentm] ⚠ Runner — %d job%s parked by the watchdog: %s; they do not run until resumed.",
				len(stopped), plural(stopped), names), "parked|" + names}
		}
		return nightLine{}
	}

	parked := parkedRuns(hookrt.Under(telemetry(env), "park"))
	also := ""
	if parked > 0 {
		also = fmt.Sprintf(" · %d run%s parked, awaiting resume", parked, pluralOf(parked))
	}
	if len(refused) > 0 {
		also += fmt.Sprintf(" · ⚠ runner refused %d manifest%s: %s (every other job still runs; see `agentm-runner.sh health`)",
			len(refused), plural(refused), firstThree(refused))
	}
	if len(stopped) > 0 {
		also += fmt.Sprintf(" · ⚠ %d job%s parked by the watchdog: %s (they do not run until resumed: agentm-runner.sh resume <job>)",
			len(stopped), plural(stopped), firstThree(stopped))
	}
	sig := fmt.Sprintf("|%d|refused=%d|parked=%d", parked, len(refused), len(stopped))

	if hasNote {
		last, days := isoDay(note.day), daysSince(now, note.day)
		if days < stale {
			return nightLine{fmt.Sprintf("[agentm] Morning — %s (written %s)%s.", note.headline, ago(now, note.written), also),
				"morning|" + last + sig}
		}
		return nightLine{fmt.Sprintf("[agentm] ⚠ Morning note — none in %d days (last: %s); the night has stopped finishing — see runner.%s", days, last, also),
			fmt.Sprintf("morning-deadman|%s|%d%s", last, days, sig)}
	}
	through := "-"
	if !computed.IsZero() {
		through = isoDay(computed)
	}
	if hasDigest {
		last, days := isoDay(digest.day), daysSince(now, digest.day)
		if days < stale {
			return nightLine{fmt.Sprintf("[agentm] Observability — %s (last cycle %s)%s.", digest.headline, ago(now, digest.written), also),
				"fresh|" + digest.slug + sig}
		}
		undelivered := ""
		if computed.After(digest.day) {
			undelivered = " Digests computed through " + through + " but not delivered — see runner."
		}
		return nightLine{fmt.Sprintf("[agentm] ⚠ Observability — no digest in %d days, ladder stalled (last: %s).%s%s", days, last, undelivered, also),
			fmt.Sprintf("deadman|%s|%d|%s%s", last, days, through, sig)}
	}
	return nightLine{fmt.Sprintf("[agentm] ⚠ Observability — no digest note delivered to _briefs/ "+
		"(ladder last computed %s, but no note reached the vault — see runner)%s.", through, also), "deadman-nonote|" + through + sig}
}

// leftNote is a note the night left: its day, what it says, and when it was put there.
type leftNote struct {
	day      time.Time
	slug     string
	headline string
	written  time.Time
}

var (
	dayName    = regexp.MustCompile(`^\d{4}-\d{2}-\d{2}$`)
	noteField  = regexp.MustCompile(`^(date|headline):\s*(.*)$`)
	digestNote = regexp.MustCompile(`^(\d{4}\d{2}\d{2})-digest-([a-z0-9]+)$`)
	digestPage = regexp.MustCompile(`^latest_digest_([a-z0-9]+)$`)
	digestDate = regexp.MustCompile(`(?m)^digest_date:\s*(\d{4}-\d{2}-\d{2})\s*$`)
	spendLine  = regexp.MustCompile(`(?m)^- Spend:\s*\$([0-9][0-9.]*)`)
	eventsLine = regexp.MustCompile(`(?m)^- Events:\s*([0-9]+)`)
	monthTotal = regexp.MustCompile(`\*\*Total spend, last 30 days:\s*\$([0-9][0-9.]*)`)
	heading1   = regexp.MustCompile(`(?m)^#\s+(.+)$`)
)

// latestMorningNote is the note's fixed page, or the newest dated one.
func latestMorningNote(memoryRoot string) (n leftNote, ok bool) {
	dir := hookrt.Under(memoryRoot, "diagnostics", "morning")
	path := hookrt.Under(dir, "latest_morning_note.md")
	if !isFile(path) {
		path = ""
		for _, name := range names(dir) {
			if day, md := strings.CutSuffix(name, ".md"); md && dayName.MatchString(day) {
				path = hookrt.Under(dir, name)
			}
		}
	}
	text := loose(path)
	if !strings.HasPrefix(text, "---") {
		return n, false
	}
	head, _, _ := strings.Cut(text, "\n---")
	date := ""
	for i, line := range pytext.SplitLines(head) {
		m := noteField.FindStringSubmatch(line)
		switch {
		case i == 0 || m == nil:
		case m[1] == "date":
			date = pytext.Strip(m[2])
		default:
			n.headline = pytext.Strip(m[2])
		}
	}
	if strings.HasPrefix(n.headline, `"`) {
		var s string
		if json.Unmarshal([]byte(n.headline), &s) != nil {
			s = strings.Trim(n.headline, `"`)
		}
		n.headline = s
	}
	day, err := time.Parse(time.DateOnly, date)
	st, statErr := os.Stat(path)
	if err != nil || statErr != nil || n.headline == "" {
		return n, false
	}
	n.day, n.written = day, st.ModTime()
	return n, true
}

// A day with a digest of more than one kind is told by the finest.
var finest = map[string]int{"daily": 0, "3day": 1, "weekly": 2, "monthly": 3}

// latestDigest is the newest digest by the day it is for: one page a kind, or
// from before those the dated notes.
func latestDigest(memoryRoot string) (n leftNote, ok bool) {
	dir := hookrt.Under(memoryRoot, "diagnostics", "digests")
	var path, kind string
	rank := func(kind string) int {
		if r, known := finest[kind]; known {
			return r
		}
		return 99
	}
	for _, name := range names(dir) {
		slug, md := strings.CutSuffix(name, ".md")
		file := hookrt.Under(dir, name)
		if !md || !isFile(file) {
			continue
		}
		var day time.Time
		var err error
		var k string
		if m := digestNote.FindStringSubmatch(slug); m != nil {
			k = m[2]
			day, err = time.Parse("20060102", m[1])
		} else if m := digestPage.FindStringSubmatch(slug); m != nil {
			k = m[1]
			head, _, _ := strings.Cut(loose(file), "\n---")
			d := digestDate.FindStringSubmatch(head)
			if d == nil {
				continue
			}
			day, err = time.Parse(time.DateOnly, d[1])
		} else {
			continue
		}
		if err != nil || ok && !day.After(n.day) && (day.Before(n.day) || rank(k) >= rank(kind)) {
			continue
		}
		n.day, n.slug, path, kind, ok = day, slug, file, k, true
	}
	if !ok {
		return n, false
	}
	if st, err := os.Stat(path); err == nil {
		n.written = st.ModTime()
	}
	n.headline = digestHeadline(kind, loose(path))
	return n, true
}

func digestHeadline(kind, body string) string {
	amount := func(re *regexp.Regexp) (string, bool) {
		m := re.FindStringSubmatch(body)
		if m == nil {
			return "", false
		}
		f, err := strconv.ParseFloat(m[1], 64)
		if err != nil {
			return "", false
		}
		s := strconv.FormatFloat(f, 'f', 2, 64)
		whole, cents, _ := strings.Cut(s, ".")
		if n, err := strconv.Atoi(whole); err == nil {
			whole = pytext.Comma(n)
		}
		return "$" + whole + "." + cents, true
	}
	if kind == "monthly" {
		if total, ok := amount(monthTotal); ok {
			return "monthly digest: " + total + " over 30 days"
		}
	} else if spent, ok := amount(spendLine); ok {
		if m := eventsLine.FindStringSubmatch(body); m != nil {
			if n, err := strconv.Atoi(m[1]); err == nil {
				return fmt.Sprintf("%s digest: %s, %d events", kind, spent, n)
			}
		}
		return kind + " digest: " + spent
	}
	if m := heading1.FindStringSubmatch(body); m != nil {
		return pytext.Strip(m[1])
	}
	return kind + " digest"
}

// lastComputed is the newest day in the digest's own ledger, which can be past
// the newest digest that reached the vault.
func lastComputed(path string) (newest time.Time) {
	for _, line := range pytext.SplitLines(loose(path)) {
		var row struct {
			Date string `json:"date"`
		}
		if json.Unmarshal([]byte(line), &row) != nil {
			continue
		}
		if day, err := time.Parse("2006-1-2", pytext.Head(pytext.Strip(row.Date), 10)); err == nil && day.After(newest) {
			newest = day
		}
	}
	return newest
}

func parkedRuns(dir string) (n int) {
	for _, name := range names(dir) {
		if strings.HasSuffix(name, "-park-state.json") && isFile(hookrt.Under(dir, name)) {
			n++
		}
	}
	return n
}

// runnerState is the folder the job runner keeps its state in, as
// scripts/runner/state.py finds it.
func runnerState(env hookrt.Env) string {
	if home := env.Get("AGENTM_RUNNER_HOME"); home != "" {
		return hookrt.Under(hookrt.CleanPath(env, home), "state")
	}
	return hookrt.Under(env.Home(), ".agentm", "runner", "state")
}

// refusedManifests is the job files the runner's last cycle would not take.
func refusedManifests(state string) (files []string) {
	var cycle struct {
		Refused []any `json:"refused"`
	}
	if json.Unmarshal([]byte(loose(hookrt.Under(state, "last-cycle.json"))), &cycle) != nil {
		return nil
	}
	for _, r := range cycle.Refused {
		manifest, _ := r.(map[string]any)
		if f, _ := manifest["file"].(string); f != "" {
			files = append(files, f)
		}
	}
	return files
}

// stoppedJobs is the jobs the runner's watchdog stopped, which do not start
// again until someone says so.
func stoppedJobs(state string) (jobs []string) {
	for _, name := range names(state) {
		job, ok := strings.CutSuffix(name, ".watchdog.json")
		if !ok {
			continue
		}
		var health struct {
			Rung string `json:"rung"`
		}
		if json.Unmarshal([]byte(loose(hookrt.Under(state, name))), &health) == nil && health.Rung == "stop" {
			jobs = append(jobs, job)
		}
	}
	return jobs
}

// say is the line to print now, and records it. "" when there is none, or when
// the same was printed within the quiet hours.
func (l nightLine) say(env hookrt.Env) string {
	if l.text == "" {
		return ""
	}
	quiet := float64(quietHours)
	if h, err := strconv.ParseFloat(pytext.Strip(env.Get("AGENTM_SESSION_BRIEF_COOLDOWN_HOURS")), 64); err == nil && !math.IsNaN(h) && !math.IsInf(h, 0) {
		quiet = h
	}
	path, now := hookrt.Under(telemetry(env), "session-brief-state.json"), env.Now()
	var last map[string]any
	if json.Unmarshal([]byte(loose(path)), &last) == nil && last["signature"] == l.signature {
		if at, ok := pytext.ParseTime(last["shown_ts"]); ok && quiet > 0 && now.Sub(at).Hours() < quiet {
			return ""
		}
	}
	shown := pytext.Dumps(map[string]any{"signature": l.signature, "shown_ts": pytext.FormatTime(now)}, 0)
	if os.MkdirAll(filepath.Dir(path), 0o755) == nil {
		_ = hookrt.ReplaceFile(path, shown+"\n") // the worst of a failure is the line again
	}
	return l.text + "\n"
}

func daysSince(now, day time.Time) int {
	return max(0, int(now.Truncate(24*time.Hour).Sub(day).Hours()/24))
}

func isoDay(t time.Time) string { return t.Format(time.DateOnly) }

func ago(now, then time.Time) string {
	d := now.Sub(then)
	switch {
	case d < 90*time.Second:
		return "just now"
	case d < time.Hour:
		return fmt.Sprintf("%dm ago", int(d.Minutes()))
	case d < 24*time.Hour:
		return fmt.Sprintf("%dh ago", int(d.Hours()))
	}
	return fmt.Sprintf("%dd ago", int(d.Hours()/24))
}

func plural(of []string) string { return pluralOf(len(of)) }

func pluralOf(n int) string {
	if n == 1 {
		return ""
	}
	return "s"
}

func firstThree(list []string) string {
	if len(list) > 3 {
		return strings.Join(list[:3], ", ") + ", …"
	}
	return strings.Join(list, ", ")
}

// loose is a text file, whatever its bytes; "" when it will not open.
func loose(path string) string {
	raw, err := hookrt.ReadSmall(path)
	if err != nil {
		return ""
	}
	return pytext.Newlines(strings.ToValidUTF8(string(raw), "�"))
}

// names is what is in a folder, sorted; none when it will not open.
func names(dir string) (out []string) {
	list, _ := os.ReadDir(dir)
	for _, e := range list {
		out = append(out, e.Name())
	}
	return out
}
