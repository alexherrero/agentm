package eventwatch

import (
	"cmp"
	"context"
	"crypto/sha256"
	"errors"
	"fmt"
	"maps"
	"path/filepath"
	"slices"
	"strings"
	"time"

	"github.com/alexherrero/agentm/daemon/internal/vaultlock"
)

// ErrBusy is another check still running: this one asks and starts nothing.
var ErrBusy = errors.New("another check is running")

// ErrStopped is a check told to stop, or out of time, with work left to hand over.
// Nothing is lost: the next one finds it again.
var ErrStopped = errors.New("this check was stopped before it finished; the next one carries on")

// Options is one check.
type Options struct {
	Home    string // the watcher's folder
	Lists   []*List
	Refused []Refused
	Ask     Asker
	Apps    map[string]App
	Now     time.Time

	// DryRun works out the jobs and stops there: no app is asked anything and
	// nothing is remembered. Since is then how far back something new may be.
	DryRun bool
	Since  time.Time
}

// Planned is a job a dry run would hand over.
type Planned struct {
	Do  string `json:"do"`           // start or wake
	If  string `json:"if,omitempty"` // what decides between the two
	Job Job    `json:"job"`
}

// Report is what one check did.
type Report struct {
	Lists        int
	Repositories int
	New          int // things found for the first time
	Started      []string
	Woke         []string
	Followed     int // pull requests the app follows itself
	Planned      []Planned
	Waiting      []Waiting
	Refused      []Refused
	Problems     []string
	CannotRead   string // why GitHub could not be read, when it couldn't
}

type check struct {
	Options
	*state
	report Report
	login  string // the account that gh is signed in to
	failed string // why an app could not take a job
	unread string // whose saved sessions could not be read, and why
	read   bool   // whether an app's could
	cut    bool   // it was stopped, or out of time, with jobs left
}

// problem is told once a check, however many questions met it.
func (c *check) problem(what string) {
	if what = sentence(what); !slices.Contains(c.report.Problems, what) {
		c.report.Problems = append(c.report.Problems, what)
	}
}

// Check asks each list's questions once and hands over what is new. An error is a
// check that could not be done, or was stopped; the report says how far it came.
func Check(ctx context.Context, o Options) (Report, error) {
	c := &check{Options: o, report: Report{Lists: len(o.Lists), Refused: o.Refused}}
	if !o.DryRun {
		// The short wait is for Windows, which can call a lock taken this instant "denied".
		lock, err := vaultlock.AcquireNamed(filepath.Join(o.Home, "lock"), 30*time.Second, 200*time.Millisecond)
		var held *vaultlock.ErrHeld
		if errors.As(err, &held) {
			return c.report, ErrBusy
		}
		if err != nil {
			err = errors.New("the watcher's folder can't be written, so nothing was started")
			c.problem(err.Error())
			return c.report, err
		}
		defer lock.Release()
	}
	err := c.run(ctx)
	if err != nil {
		c.problem(err.Error())
	}
	if o.DryRun {
		return c.report, err
	}
	if c.state != nil && (err == nil || c.cut) {
		if ended := c.finish(c.report.Line()); ended != nil {
			c.problem(ended.Error())
			err = errors.Join(err, ended)
		}
	}
	return c.report, errors.Join(err, writeLog(o.Home, o.Now, c.report.Line()))
}

func (c *check) run(ctx context.Context) (err error) {
	if c.state, err = readState(c.Home); err != nil {
		return err
	}
	if !c.DryRun {
		if err := c.settle(ctx); err != nil {
			return err
		}
		for _, name := range slices.Sorted(maps.Keys(c.Apps)) {
			if err := c.Apps[name].Tidy(ctx); err != nil && ctx.Err() == nil {
				c.problem(oneLine(err.Error(), 200))
			}
		}
	}
	if len(c.Lists) == 0 {
		return nil
	}
	r := &reader{ask: c.Ask, now: c.Now}
	if err := r.repositories(ctx); err != nil {
		c.report.CannotRead = err.Error()
		return nil
	}
	c.report.Repositories, c.login = len(r.repos), r.login

	var jobs []*group
	for _, l := range c.Lists {
		for _, e := range l.Events {
			news, err := c.news(ctx, r, e)
			jobs = gather(jobs, news)
			var all Unreadable
			if errors.As(err, &all) {
				c.report.CannotRead = err.Error()
				break
			}
			if err != nil {
				c.problem(err.Error())
			}
		}
		if c.report.CannotRead != "" {
			break
		}
	}
	c.first(jobs)
	for _, g := range jobs { // all of them, before any is handed over: the lists can have changed
		for _, f := range g.items {
			c.event(f.event, c.Now).Waiting[f.key].Group = g.key
		}
	}
	for i := 0; i < len(jobs); i++ {
		if ctx.Err() != nil {
			c.leave(jobs[i:])
			if c.report.CannotRead != "" { // it ran out of time asking, and that is what to say
				return nil
			}
			return ErrStopped
		}
		others, err := c.handOver(ctx, jobs[i])
		if err != nil {
			if errors.Is(err, ErrStopped) {
				left := jobs[i:]
				if c.Handing != nil { // on its way, and send said so
					left = left[1:]
				}
				if others != nil {
					left = append([]*group{others}, left...)
				}
				c.leave(left)
			}
			return err
		}
		if others != nil {
			jobs = append(jobs, others)
			c.first(jobs[i+1:]) // in a place of its own, by how long it has waited itself
		}
	}
	return nil
}

// leave says of the jobs a check didn't get to that they wait for the next one.
func (c *check) leave(jobs []*group) {
	c.cut = true
	for _, g := range jobs {
		c.waits(g, c.job(g, g.items[0].event.Start.Prompt), "the check was stopped first")
	}
}

// news is what an event's question found that has not been handled.
func (c *check) news(ctx context.Context, r *reader, e *Event) ([]found, error) {
	m := c.event(e, c.Now)
	from := m.from(c.Now)
	if c.DryRun && !c.Since.IsZero() { // as if nothing had been handled
		m.Handled, m.Waiting, from = map[string]*handled{}, map[string]*waitedItem{}, c.Since
	}
	a, err := r.answer(ctx, e, from)
	for _, o := range a.over {
		if h := m.Handled[o.key]; h != nil && (o.run == 0 || o.run >= h.Run) {
			delete(m.Handled, o.key)
		}
	}
	waited := m.Waiting
	if err == nil {
		m.Through = c.Now
		m.Waiting = map[string]*waitedItem{} // what is still so is found again below
	}
	var news []found
	for _, f := range a.found {
		if h := m.Handled[f.key]; h != nil {
			h.Seen, h.Run = c.Now, max(h.Run, f.run)
			continue
		}
		if slices.ContainsFunc(news, func(n found) bool { return n.key == f.key }) {
			continue
		}
		w := waited[f.key]
		if w == nil {
			w = &waitedItem{First: c.Now, At: f.at}
			c.report.New++
		}
		w.Access = f.access
		m.Waiting[f.key] = w // until it is handed over
		news = append(news, f)
	}
	return news, err
}

// group is what one job is about: one pull request or workflow, or all that one
// event found in a repository.
type group struct {
	key   string
	items []found
	// half is set on the part of one that those with access to the repository did, or
	// that the others did. Each part is then a job of its own.
	half   bool
	access bool
}

// part is what those with access to the repository did, or the others; nil if nothing.
func (g *group) part(access bool) *group {
	p := &group{key: g.key, half: true, access: access}
	for _, f := range g.items {
		if f.access == access {
			p.items = append(p.items, f)
		}
	}
	if p.items == nil {
		return nil
	}
	return p
}

// has says whether something that waits is part of it.
func (g *group) has(w *waitedItem) bool {
	return w.Group == g.key && (!g.half || w.Access == g.access)
}

func gather(groups []*group, news []found) []*group {
	for _, f := range news {
		e := f.event
		of := e.Name + "\n" + f.key
		switch {
		case e.Group == byRepository:
			of = e.Name + "\n" + f.repo
		case f.pr != nil:
			// Two events that would say the same to a new session about the same pull
			// request are one job: someone opened it and asked for a review at once.
			of = says(e) + "\n" + f.link
		}
		key := e.list.Name + "\n" + of
		i := slices.IndexFunc(groups, func(g *group) bool { return g.key == key })
		if i < 0 {
			i = len(groups)
			groups = append(groups, &group{key: key})
		}
		groups[i].items = append(groups[i].items, f)
	}
	return groups
}

// says is what an event says about a pull request, and how.
func says(e *Event) string {
	wake := ""
	if e.Wake != nil {
		wake = e.Wake.Prompt
	}
	return fmt.Sprintf("prompt %q %t %q", e.Start.Prompt, *e.Start.ReadOnly, wake)
}

// first puts what has waited longest first, and the rest in the lists' own order,
// the oldest first within an event.
func (c *check) first(groups []*group) {
	since := func(g *group) time.Time { return c.since(g) }
	at := func(g *group) time.Time {
		return slices.MinFunc(g.items, func(a, b found) int { return a.at.Compare(b.at) }).at
	}
	order := map[*Event]int{}
	for _, l := range c.Lists {
		for _, e := range l.Events {
			order[e] = len(order)
		}
	}
	slices.SortStableFunc(groups, func(a, b *group) int {
		return cmp.Or(since(a).Compare(since(b)), cmp.Compare(order[a.items[0].event], order[b.items[0].event]), at(a).Compare(at(b)))
	})
	for _, g := range groups {
		slices.SortStableFunc(g.items, func(a, b found) int { return a.at.Compare(b.at) })
	}
}

// since is when the first of a group was first found.
func (c *check) since(g *group) time.Time {
	first := c.Now
	for _, f := range g.items {
		if w := c.event(f.event, c.Now).Waiting[f.key]; w != nil && w.First.Before(first) {
			first = w.First
		}
	}
	return first
}

// job fills in a prompt for a group.
func (c *check) job(g *group, prompt string) Job {
	f := g.items[0]
	e := f.event
	_, short, _ := strings.Cut(f.repo, "/")
	var links, people, did []string
	for _, i := range g.items {
		if !slices.Contains(links, i.link) {
			links = append(links, i.link)
		}
		people, did = append(people, i.person), append(did, i.event.Words[i.said])
	}
	parts := map[string]string{
		"repo": f.repo, "repository": short, "link": f.link, "number": fmt.Sprint(f.number), "name": f.name, "branch": f.branch,
		"links": strings.Join(links, ", "), "count": fmt.Sprint(len(links)), "person": inWords(people), "did": inWords(did),
	}
	name := e.Start.Name
	if len(links) == 1 && e.Start.NameOne != "" {
		name = e.Start.NameOne
	}
	pr := f.pr
	if len(links) > 1 {
		pr = nil // it has none of its own
	}
	text := strings.TrimSpace(e.list.Prompts[prompt])
	if ending := strings.TrimSpace(e.list.Ending); ending != "" {
		text += "\n\n" + ending
	}
	sum := sha256.Sum256(fmt.Appendf(nil, "%s\n%s\n%d", g.key, prompt, c.Writes)) // Writes is never the same twice
	var scripts []string
	if *e.Start.ReadOnly {
		scripts = e.list.scripts
	}
	return Job{Scripts: scripts, ID: fmt.Sprintf("%x", sum[:8]), List: e.list.Name, Event: e.Name, App: e.list.Apps[e.Kind],
		Name: oneLine(fill(name, parts), 100), Prompt: fill(text, parts), ReadOnly: *e.Start.ReadOnly, Repository: f.repo, PR: pr}
}

// starts is a job for a new session, in the app its list sets. One that must only read
// goes to another where that app can't see to it. So does one in a repository that
// isn't the account's own: its files would speak to a session that nothing limits.
func (c *check) starts(g *group) Job {
	job := c.job(g, g.items[0].event.Start.Prompt)
	set, cannot := c.Apps[job.App].(Unlimited)
	owner, _, _ := strings.Cut(job.Repository, "/")
	if !cannot || !job.ReadOnly && strings.EqualFold(owner, c.login) {
		return job
	}
	why := set.CannotLimit() + ", so what only reads"
	if !job.ReadOnly {
		why = "A job in somebody else's repository"
	}
	for _, name := range slices.Sorted(maps.Keys(c.Apps)) {
		if _, cannot := c.Apps[name].(Unlimited); !cannot {
			c.problem(why + " opens in " + strings.ToUpper(name[:1]) + name[1:] + " instead")
			job.App = name
			break
		}
	}
	return job // with no such app, its own refuses it, and it waits
}

// message is a job for a session that is there already, which stays as it is.
func (c *check) message(g *group) Job {
	job := c.job(g, g.items[0].event.Wake.Prompt)
	job.ReadOnly = false
	return job
}

// handOver gives a group's job to the session that has it, or to a new one. An
// error stops the check: what was handled could not be written down.
//
// Only those with access to the repository can wake a session, which may change code
// and push. What anyone else did goes to a new one, which only reads. When a session
// got the first, others is the second, still to be handed over.
func (c *check) handOver(ctx context.Context, g *group) (others *group, err error) {
	e := g.items[0].event
	if c.DryRun {
		c.plan(g)
		return nil, nil
	}
	if e.Wake != nil {
		inside, others := g.part(true), g.part(false)
		if inside == nil {
			g = others
		} else {
			s := c.session(ctx, *g.items[0].pr, e.list.Apps[e.Kind])
			if ctx.Err() != nil {
				return nil, ErrStopped // one may have it that was not found
			}
			if s != nil {
				return others, c.tell(ctx, inside, *s)
			}
		}
	}
	start := c.starts(g)
	return nil, c.send(ctx, g, start, true, func(a App) error { return a.Start(ctx, start) })
}

// tell gives a group's job to the session that has its pull request. Where the app
// follows the pull request itself, that session knows already.
func (c *check) tell(ctx context.Context, g *group, s Session) error {
	if s.Follows {
		c.report.Followed++
		c.handled(c.items(g), c.Now)
		return c.write(c.Home)
	}
	job := c.message(g)
	job.App = s.App
	return c.send(ctx, g, job, false, func(a App) error { return a.Wake(ctx, s, job) })
}

// plan is what handOver would do. No app is asked, so it holds both what happens if a
// session has the pull request and what happens if none has.
func (c *check) plan(g *group) {
	const has, none = "a session has this pull request", "no session has this pull request"
	e := g.items[0].event
	start := func(g *group, when string) {
		c.report.Planned = append(c.report.Planned, Planned{Do: "start", If: when, Job: c.starts(g)})
	}
	inside, others := g.part(true), g.part(false)
	if e.Wake == nil || inside == nil {
		start(g, "")
	} else {
		c.report.Planned = append(c.report.Planned, Planned{Do: "wake", If: has, Job: c.message(inside)})
		if others != nil {
			start(others, has)
		}
		start(g, none)
	}
}

// session is the one that has a pull request, the last used if several do. One
// whose app follows the pull request itself comes before any other: whoever else
// has it, the comments are being answered. An app whose sessions can't be read is
// named, and the others still count.
func (c *check) session(ctx context.Context, pr PullRequest, set string) (last *Session) {
	for _, name := range slices.Sorted(maps.Keys(c.Apps)) {
		if app, is := c.Apps[name].(Optional); is && name != set && !app.InUse(ctx) {
			continue
		}
		s, err := c.Apps[name].SessionFor(ctx, pr)
		if ctx.Err() != nil {
			return nil
		}
		if err != nil {
			why := sentence(name + "'s saved sessions can't be read: " + oneLine(err.Error(), 200))
			c.problem(why)
			if !strings.Contains(c.unread, why) {
				c.unread = strings.TrimSpace(c.unread + " " + why)
			}
			continue
		}
		c.read = true
		if s != nil && (last == nil || s.Follows && !last.Follows || s.Follows == last.Follows && s.LastUsed.After(last.LastUsed)) {
			last = &Session{App: name, ID: s.ID, LastUsed: s.LastUsed, Follows: s.Follows}
		}
	}
	return last
}

// send writes down that a job is on its way, hands it over, and writes down how
// that went.
func (c *check) send(ctx context.Context, g *group, job Job, isNew bool, give func(App) error) error {
	items := c.items(g)
	c.Handing = &handing{Job: job, Items: items}
	if err := c.write(c.Home); err != nil {
		return err
	}
	err := errors.New("no app is called " + job.App)
	if app := c.Apps[job.App]; app != nil {
		err = give(app)
	}
	var unsure Unsure
	if err != nil && !errors.As(err, &unsure) && ctx.Err() != nil {
		// It stays written down as on its way, and the next check asks the app about it.
		c.waits(g, job, "the check was stopped while handing it over")
		return ErrStopped
	}
	c.Handing = nil
	switch {
	case err == nil, errors.As(err, &unsure):
		c.handled(items, c.Now)
		if err != nil {
			c.problem(job.Name + " may not have been handed over: " + oneLine(err.Error(), 200))
		} else if isNew {
			c.report.Started = append(c.report.Started, job.Name)
		} else {
			c.report.Woke = append(c.report.Woke, job.Name)
		}
	default:
		c.failed = oneLine(err.Error(), 200)
		c.waits(g, job, c.failed)
	}
	return c.write(c.Home)
}

// items is what a group's job is about, as the record names it. A job about one
// pull request also settles what an event that can't be read now had found of it,
// or that event would start a second session later.
func (c *check) items(g *group) map[string]int64 {
	items := map[string]int64{}
	if first := g.items[0].event; g.items[0].pr != nil && first.Group == "" {
		for _, e := range first.list.Events {
			event := first.list.Name + "/" + e.Name
			m := c.Events[event]
			if m == nil || e.Group != "" || says(e) != says(first) {
				continue // by the list as it is now, that is another job
			}
			for key, w := range m.Waiting {
				if g.has(w) {
					items[event+"\n"+key] = 0
				}
			}
		}
	}
	for _, f := range g.items {
		items[f.event.list.Name+"/"+f.event.Name+"\n"+f.key] = f.run
	}
	return items
}

func (c *check) waits(g *group, job Job, why string) {
	c.report.Waiting = append(c.report.Waiting, Waiting{Name: job.Name, Why: why, Since: c.since(g)})
	for _, m := range c.Events { // what an event that was not read this time left of it, too
		for _, w := range m.Waiting {
			if g.has(w) {
				w.Job, w.Name, w.Why = job.ID, job.Name, why
			}
		}
	}
}

// waiting is every job of these lists that could not be handed over yet, the
// longest-waiting first. One whose event was not read this time is there still.
func (c *check) waiting() (all []Waiting) {
	type one struct{ group, job string } // the two parts of a group are a job each
	jobs := map[one]Waiting{}
	for _, l := range c.Lists {
		for _, e := range l.Events {
			m := c.Events[l.Name+"/"+e.Name]
			if m == nil {
				continue
			}
			for _, w := range m.Waiting {
				j := one{w.Group, w.Job}
				if held, ok := jobs[j]; w.Name != "" && (!ok || w.First.Before(held.Since)) {
					jobs[j] = Waiting{Name: w.Name, Why: w.Why, Since: w.First}
				}
			}
		}
	}
	return slices.SortedFunc(maps.Values(jobs), func(a, b Waiting) int {
		return cmp.Or(a.Since.Compare(b.Since), cmp.Compare(a.Name, b.Name))
	})
}

// settle ends a hand-over that an earlier check was cut off in: the app says
// whether it got the job. When it can't say, the job counts as handed over, since
// a second session is worse than a missed one that the log names.
func (c *check) settle(ctx context.Context) error {
	h := c.Handing
	if h == nil {
		return nil
	}
	took, err := false, errors.New("no such app")
	if app := c.Apps[h.Job.App]; app != nil {
		took, err = app.Took(ctx, h.Job.ID)
	}
	if err != nil && ctx.Err() != nil {
		return ErrStopped // the next check asks again
	}
	switch {
	case err != nil:
		took = true
		c.problem("an earlier check was cut off, so this may not have been handed over: " + h.Job.Name)
	case took:
		c.problem("an earlier check was cut off just after it handed this over: " + h.Job.Name)
	}
	if took {
		c.handled(h.Items, c.Now)
	}
	c.Handing = nil
	return c.write(c.Home)
}

// finish leaves the status for other programs, and saves what is remembered.
func (c *check) finish(line string) error {
	was := c.Status
	c.Status = Status{LastCheck: c.Now, LastLine: line, Lists: []string{}, Refused: c.report.Refused, Waiting: c.waiting()}
	for _, l := range c.Lists {
		c.Status.Lists = append(c.Status.Lists, l.Name)
	}
	if c.report.CannotRead != "" {
		c.Status.CannotRead = still(was.CannotRead, c.Now, c.report.CannotRead)
	}
	if (c.report.CannotRead != "" || c.cut) && len(c.report.Started)+len(c.report.Woke) == 0 {
		c.Status.CannotStart = was.CannotStart
	}
	if c.failed != "" {
		c.Status.CannotStart = still(was.CannotStart, c.Now, c.failed)
	}
	switch t := was.CannotReadSessions; {
	case c.unread != "":
		c.Status.CannotReadSessions = still(t, c.Now, c.unread)
	case t != nil && !c.read && c.Now.Sub(t.Last) < 24*time.Hour:
		c.Status.CannotReadSessions = t
	}
	c.forget(c.Now)
	return c.write(c.Home)
}
