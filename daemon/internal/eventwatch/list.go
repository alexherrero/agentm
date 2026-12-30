// Package eventwatch asks GitHub the questions an installed list names, and hands
// over a job for each answer it has not handled before. It is what `agentmwatch`
// runs. (internal/watch is something else: it watches the vault's files.)
//
// What to look for, which app a kind of event opens in and every word of a prompt
// come from a list. The code knows only how to ask GitHub, what it has handled,
// and the limits. It calls no model.
//
// The list format is in wiki/internals/Event-Watcher.md.
package eventwatch

import (
	"bytes"
	"errors"
	"fmt"
	"io"
	"maps"
	"regexp"
	"slices"
	"strings"
	"time"

	"gopkg.in/yaml.v3"
)

// MostNewSessionsADay is how many sessions may start in a day on one machine,
// whichever lists asked for them. A list may ask for fewer. Waking one is free.
const MostNewSessionsADay = 3

// List is one installed list.
type List struct {
	Format  int               `yaml:"format"`
	Name    string            `yaml:"name"`
	Limits  Limits            `yaml:"limits"`
	Apps    map[string]string `yaml:"apps"`    // the app each kind of event opens in
	Ending  string            `yaml:"ending"`  // put at the end of every prompt
	Prompts map[string]string `yaml:"prompts"` // by name
	Events  []*Event          `yaml:"events"`
	// Scripts are what its read-only sessions may run besides, each a file of a
	// plugin the user installed: <plugin>@<marketplace>/<path in it>. A session can
	// give one any arguments, so it must be one that changes nothing.
	Scripts []string `yaml:"scripts"`

	scripts []string // where those are on this machine
}

// Limits are a list's own, at or under the watcher's.
type Limits struct {
	NewSessionsADay *int `yaml:"new_sessions_a_day"`
}

// Event is one thing to look for, and what to do about it.
type Event struct {
	Name  string            `yaml:"name"`
	Kind  string            `yaml:"kind"`
	Find  string            `yaml:"find"`
	Where Where             `yaml:"where"`
	Group string            `yaml:"group"` // "" is one job each; "repository" is one for all found together in it
	Words map[string]string `yaml:"words"` // how a prompt says what happened
	Wake  *Wake             `yaml:"wake"`  // for the session that already has the pull request, and only from somebody with access to the repository
	Start *Start            `yaml:"start"` // for a new session, when none has it or it may not be woken

	list *List
}

// Where narrows a question. Each question takes only some of them.
type Where struct {
	Author       string   `yaml:"author"`
	Checks       string   `yaml:"checks"`
	Waited       string   `yaml:"waited"`
	MergesItself *bool    `yaml:"merges_itself"`
	Asked        []string `yaml:"asked"`

	waited time.Duration
}

// Wake is a message to a session.
type Wake struct {
	Prompt string `yaml:"prompt"`
}

// Start is a new session.
type Start struct {
	Prompt   string `yaml:"prompt"`
	Name     string `yaml:"name"`
	NameOne  string `yaml:"name_for_one"` // when a grouped job holds only one
	ReadOnly *bool  `yaml:"read_only"`
}

// limit is how many sessions may have started today for this list to start one.
func (l *List) limit() int {
	if l.Limits.NewSessionsADay == nil {
		return MostNewSessionsADay
	}
	return *l.Limits.NewSessionsADay
}

// question is one general thing the watcher can ask GitHub.
type question struct {
	takes  []string // the `where` keys it takes
	needs  []string // and those it cannot do without
	groups bool     // whether its jobs may be put together by repository
	says   []string // what can have happened, for `words`
	parts  []string // the parts a prompt or a name may use, beyond repo and repository
}

var questions = map[string]question{
	newPullRequests: {takes: []string{"author"}, needs: []string{"author"},
		says: []string{saidOpened}, parts: []string{"person", "did", "link", "number"}},
	pullRequestChecks: {takes: []string{"author", "checks", "waited", "merges_itself"}, needs: []string{"author", "checks"},
		groups: true, parts: []string{"link", "number"}},
	failedWorkflows: {groups: true, parts: []string{"link", "name", "branch"}},
	requestsForMe: {takes: []string{"author", "asked"}, needs: []string{"asked"},
		says: []string{saidReviewRequest, saidMention}, parts: []string{"person", "did", "link", "number"}},
	commentsOnMine: {says: []string{saidComment, saidReview}, parts: []string{"person", "did", "link", "number"}},
}

const (
	newPullRequests   = "new-pull-requests"
	pullRequestChecks = "pull-request-checks"
	failedWorkflows   = "failed-workflows"
	requestsForMe     = "requests-for-me"
	commentsOnMine    = "comments-on-my-pull-requests"

	saidOpened        = "opened"
	saidReviewRequest = "review-request"
	saidMention       = "mention"
	saidComment       = "comment"
	saidReview        = "review"

	kindGitHub   = "github"
	byRepository = "repository"
)

var (
	plainName  = regexp.MustCompile(`^[a-z0-9][a-z0-9-]{0,63}$`)
	part       = regexp.MustCompile(`\{([A-Za-z_][A-Za-z0-9_]*)\}`)
	authorForm = regexp.MustCompile(`^(people|not-me|app/[A-Za-z0-9-]+)$`)
	scriptForm = regexp.MustCompile(`^[A-Za-z0-9_-]+@[A-Za-z0-9_-]+(/[A-Za-z0-9_-][A-Za-z0-9._-]*)+$`)
	hours      = regexp.MustCompile(`^[1-9][0-9]{0,3}h$`)
)

// ReadList reads one list whole, or says why none of it is used. apps are the ones
// a job can be handed to.
func ReadList(raw []byte, apps []string) (*List, error) {
	l := &List{}
	d := yaml.NewDecoder(bytes.NewReader(raw))
	d.KnownFields(true)
	if err := d.Decode(l); err != nil {
		if errors.Is(err, io.EOF) {
			return nil, errors.New("it is empty")
		}
		return nil, fmt.Errorf("it doesn't read as a list: %s", oneLine(err.Error(), 200))
	}
	if err := d.Decode(new(yaml.Node)); !errors.Is(err, io.EOF) {
		return nil, errors.New("it holds more than one document")
	}
	if l.Format != 1 {
		return nil, fmt.Errorf("its format is %d, and this version reads format 1", l.Format)
	}
	if !plainName.MatchString(l.Name) {
		return nil, fmt.Errorf("its name %q must be small letters, digits and hyphens", l.Name)
	}
	if n := l.limit(); n < 1 || n > MostNewSessionsADay {
		return nil, fmt.Errorf("it asks for %d new sessions a day; it can ask for 1 to %d", n, MostNewSessionsADay)
	}
	for _, kind := range slices.Sorted(maps.Keys(l.Apps)) {
		if kind != kindGitHub {
			return nil, fmt.Errorf("it names the kind %q, which this version doesn't know", kind)
		}
		if !slices.Contains(apps, l.Apps[kind]) {
			return nil, fmt.Errorf("it names the app %q, which this version can't hand a job to", l.Apps[kind])
		}
	}
	for _, s := range l.Scripts {
		if !scriptForm.MatchString(s) {
			return nil, fmt.Errorf("it names the script %q, which must be <plugin>@<marketplace>/<path>", oneLine(s, 80))
		}
	}
	if len(l.Events) == 0 {
		return nil, errors.New("it names no events")
	}
	seen := map[string]bool{}
	for i, e := range l.Events {
		if e == nil {
			return nil, fmt.Errorf("its event number %d is empty", i+1)
		}
		if !plainName.MatchString(e.Name) || seen[e.Name] {
			return nil, fmt.Errorf("its event number %d needs a name of its own, in small letters, digits and hyphens", i+1)
		}
		seen[e.Name] = true
		e.list = l
		if err := e.check(); err != nil {
			return nil, fmt.Errorf("its event %q %w", e.Name, err)
		}
	}
	return l, nil
}

func (e *Event) check() error {
	if e.list.Apps[e.Kind] == "" {
		return fmt.Errorf("is of the kind %q, and the list names no app for it", e.Kind)
	}
	q, ok := questions[e.Find]
	if !ok {
		return fmt.Errorf("asks for %q, which this version doesn't know", e.Find)
	}
	if err := e.Where.check(q); err != nil {
		return err
	}
	if e.Group != "" && (e.Group != byRepository || !q.groups) {
		return fmt.Errorf("can't be grouped by %q", e.Group)
	}
	for said := range e.Words {
		if !slices.Contains(q.says, said) {
			return fmt.Errorf("has words for %q, which its question never finds", said)
		}
	}
	if e.Start == nil {
		return errors.New("needs a start, for when no session has it yet")
	}
	if e.Start.ReadOnly == nil {
		return errors.New("must say whether its session is read-only")
	}
	if strings.TrimSpace(e.Start.Name) == "" {
		return errors.New("needs a name for its session")
	}
	if e.Start.NameOne != "" && (e.Group == "" || strings.TrimSpace(e.Start.NameOne) == "") {
		return errors.New("has a name_for_one that is blank, or that only a grouped event uses")
	}
	if e.Find == commentsOnMine && !*e.Start.ReadOnly {
		return errors.New("must start a read-only session: anyone can comment on a public pull request, and those without access to the repository get that session")
	}
	if e.Wake != nil && e.Find != commentsOnMine {
		return errors.New("can't wake a session: only a comment on your own pull request has one to wake")
	}
	texts := map[string]string{"session name": e.Start.Name, "name_for_one": e.Start.NameOne}
	names := []string{e.Start.Prompt}
	if e.Wake != nil {
		names = append(names, e.Wake.Prompt)
	}
	for _, name := range names {
		text := strings.TrimSpace(e.list.Prompts[name])
		if text == "" {
			return fmt.Errorf("uses the prompt %q, which the list doesn't have", name)
		}
		texts["prompt "+name] = text + e.list.Ending
	}
	known := append([]string{"repo", "repository"}, q.parts...)
	if e.Group == byRepository {
		known = []string{"repo", "repository", "links", "count"}
	}
	for _, where := range slices.Sorted(maps.Keys(texts)) {
		for _, m := range part.FindAllStringSubmatch(texts[where], -1) {
			if !slices.Contains(known, m[1]) {
				return fmt.Errorf("has {%s} in its %s, and its question doesn't give that", m[1], where)
			}
			if m[1] != "did" {
				continue
			}
			for _, said := range q.says {
				if strings.TrimSpace(e.Words[said]) == "" && (e.Find != requestsForMe || slices.Contains(e.Where.Asked, said)) {
					return fmt.Errorf("uses {did} and has no words for %q", said)
				}
			}
		}
	}
	return nil
}

func (w *Where) check(q question) error {
	given := map[string]bool{
		"author": w.Author != "", "checks": w.Checks != "", "waited": w.Waited != "",
		"merges_itself": w.MergesItself != nil, "asked": w.Asked != nil,
	}
	for _, k := range slices.Sorted(maps.Keys(given)) {
		if given[k] && !slices.Contains(q.takes, k) {
			return fmt.Errorf("has %q, which its question doesn't take", k)
		}
		if !given[k] && slices.Contains(q.needs, k) {
			return fmt.Errorf("needs %q", k)
		}
	}
	if w.Author != "" && !authorForm.MatchString(w.Author) {
		return fmt.Errorf("has the author %q; it can be people, not-me or app/<name>", w.Author)
	}
	if w.Checks != "" && w.Checks != checksFailed && w.Checks != checksClear {
		return fmt.Errorf("has checks: %q; it can be %s or %s", w.Checks, checksFailed, checksClear)
	}
	if w.MergesItself != nil && *w.MergesItself {
		return errors.New("has merges_itself: true; it can only be false")
	}
	if w.Waited != "" {
		if w.Checks != checksClear || !hours.MatchString(w.Waited) {
			return fmt.Errorf("has waited: %q; it takes hours, such as 24h, and only with checks: %s", w.Waited, checksClear)
		}
		w.waited, _ = time.ParseDuration(w.Waited)
	}
	for _, a := range w.Asked {
		if a != saidReviewRequest && a != saidMention {
			return fmt.Errorf("has asked: %q; it can be %s or %s", a, saidReviewRequest, saidMention)
		}
	}
	if w.Asked != nil && len(w.Asked) == 0 {
		return errors.New("needs something in asked")
	}
	return nil
}
