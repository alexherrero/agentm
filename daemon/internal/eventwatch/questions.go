package eventwatch

import (
	"cmp"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"net/url"
	"slices"
	"strconv"
	"strings"
	"time"
)

// found is one answer to an event's question.
type found struct {
	event *Event
	key   string    // GitHub's own id for it, which is how it is remembered
	run   int64     // a workflow run's number
	at    time.Time // when it happened, or since when it has been so

	repo   string
	number int64
	link   string
	branch string // cleaned
	name   string // a workflow's, cleaned
	person string
	said   string
	access bool // the person has access to the repository: only a comment or a review says so
	pr     *PullRequest
}

// over is a condition that has ended: the next time it is found is a new one.
type over struct {
	key string
	run int64 // only when what was handled is this run or an older one
}

// answers is what one event's question found.
type answers struct {
	found []found
	over  []over
}

// reader asks GitHub for one check. What two events need alike is asked once.
type reader struct {
	ask   Asker
	now   time.Time
	login string
	repos []repository
	open  map[string][]pullRequest
}

type repository struct {
	Name     string `json:"nameWithOwner"`
	Fork     bool   `json:"isFork"`
	Archived bool   `json:"isArchived"`
	Owner    user   `json:"owner"`
	Default  *struct {
		Name string `json:"name"`
	} `json:"defaultBranchRef"`
}

type user struct {
	Type  string `json:"__typename"`
	Login string `json:"login"`
}

type page struct {
	More bool   `json:"hasNextPage"`
	End  string `json:"endCursor"`
}

// mostPages is how much of one question a check reads. mostTalk is that for what was said
// on one pull request: anyone can add to it, and what they add must not hide what others
// said. The time a check may take runs out first.
const (
	mostPages = 50
	mostTalk  = 1000
)

// pages asks a query again until it has no more. each reads one page.
func (r *reader) pages(ctx context.Context, most int, query string, vars map[string]any, each func(json.RawMessage) (page, error)) error {
	for range most {
		data, err := r.ask.Query(ctx, query, vars)
		if err != nil {
			return err
		}
		p, err := each(data)
		if err != nil {
			return err
		}
		if !p.More {
			return nil
		}
		vars["after"] = p.End
	}
	return errors.New("GitHub had more to say than one check reads")
}

func read(data json.RawMessage, into any) error {
	if json.Unmarshal(data, into) != nil {
		return errors.New(oddAnswer)
	}
	return nil
}

// repositories is every one the account owns, asked for at every check, without
// forks and archived ones.
func (r *reader) repositories(ctx context.Context) error {
	const query = `query($after:String){viewer{login repositories(first:100,after:$after,ownerAffiliations:[OWNER],isFork:false,isArchived:false){` +
		`pageInfo{hasNextPage endCursor} nodes{nameWithOwner isFork isArchived owner{login} defaultBranchRef{name}}}}}`
	return r.pages(ctx, mostPages, query, map[string]any{}, func(data json.RawMessage) (page, error) {
		var a struct {
			Viewer struct {
				Login        string
				Repositories struct {
					PageInfo page
					Nodes    []*repository
				}
			}
		}
		if err := read(data, &a); err != nil {
			return page{}, err
		}
		if !loginForm.MatchString(a.Viewer.Login) {
			return page{}, errors.New(oddAnswer)
		}
		r.login = a.Viewer.Login
		for _, repo := range a.Viewer.Repositories.Nodes {
			if repo != nil && !repo.Fork && !repo.Archived && repo.Owner.Login == r.login && repoForm.MatchString(repo.Name) {
				r.repos = append(r.repos, *repo)
			}
		}
		return a.Viewer.Repositories.PageInfo, nil
	})
}

// person is true for a human other than the account's own: bots, and accounts
// named as one, are not people.
func (r *reader) person(u *user) bool {
	return u != nil && u.Type == "User" && !strings.EqualFold(u.Login, r.login) &&
		!strings.HasSuffix(strings.ToLower(u.Login), "-bot") && loginForm.MatchString(u.Login)
}

func (r *reader) isAuthor(want string, u *user) bool {
	switch want {
	case "":
		return true
	case "people":
		return r.person(u)
	case "not-me":
		return u == nil || !strings.EqualFold(u.Login, r.login)
	}
	return u != nil && u.Type == "Bot" && strings.EqualFold("app/"+u.Login, want)
}

// answer asks an event's question. from is how far back something that happened
// may be. What was found is returned beside an error: one repository that can't be
// read does not hide the others.
func (r *reader) answer(ctx context.Context, e *Event, from time.Time) (answers, error) {
	switch e.Find {
	case newPullRequests, pullRequestChecks:
		return r.each(func(repo repository, a *answers) error {
			prs, err := r.pullRequests(ctx, repo.Name)
			for _, pr := range prs {
				r.judge(e, pr, from, a)
			}
			return err
		})
	case failedWorkflows:
		return r.each(func(repo repository, a *answers) error { return r.workflows(ctx, e, repo, a) })
	case requestsForMe:
		return r.requests(ctx, e, from)
	case commentsOnMine:
		return r.comments(ctx, e, from)
	}
	return answers{}, fmt.Errorf("no question is called %q", e.Find)
}

// each asks about every repository, and carries on past one that can't be read.
func (r *reader) each(ask func(repository, *answers) error) (a answers, err error) {
	var names, whys []string
	for _, repo := range r.repos {
		err := ask(repo, &a)
		var all Unreadable
		if errors.As(err, &all) {
			return a, err
		}
		if err != nil {
			names, whys = append(names, repo.Name), append(whys, err.Error())
		}
	}
	if names == nil {
		return a, nil
	}
	return a, fmt.Errorf("%s couldn't be read, %s: %s", counted(len(names), "repository", "repositories"), inWords(names), inWords(whys))
}

// ── pull requests in the account's repositories ──────────────────────────────

const (
	checksFailed = "failed"
	checksClear  = "clear" // nothing failed and nothing is running, no checks at all included
)

type pullRequest struct {
	ID         string
	Number     int64
	URL        string
	CreatedAt  time.Time
	InQueue    bool             `json:"isInMergeQueue"`
	AutoMerge  *json.RawMessage `json:"autoMergeRequest"`
	Branch     string           `json:"headRefName"`
	From       repository       `json:"headRepository"` // none if that fork is gone
	Author     *user
	Commits    struct{ Nodes []struct{ Commit commit } }
	repository string
}

type commit struct {
	CommittedDate time.Time
	Rollup        *struct{ Contexts contexts } `json:"statusCheckRollup"`
}

type contexts struct {
	PageInfo page
	Nodes    []aCheck
}

// aCheck is a check run, or an older commit status (Context, State, CreatedAt).
type aCheck struct {
	Name                   string
	Status, Conclusion     string
	StartedAt, CompletedAt *time.Time
	Suite                  *struct {
		App         *struct{ Slug string }
		WorkflowRun *struct {
			Event    string
			Workflow struct{ Name string }
		}
	} `json:"checkSuite"`

	Context, State string
	CreatedAt      *time.Time
}

const contextFields = `contexts(first:100,after:$checks){pageInfo{hasNextPage endCursor} nodes{` +
	`... on CheckRun{name status conclusion startedAt completedAt checkSuite{app{slug} workflowRun{event workflow{name}}}} ` +
	`... on StatusContext{context state createdAt}}}`

func (r *reader) pullRequests(ctx context.Context, repo string) ([]pullRequest, error) {
	if known, ok := r.open[repo]; ok {
		return known, nil
	}
	const query = `query($owner:String!,$name:String!,$after:String,$checks:String){repository(owner:$owner,name:$name){` +
		`pullRequests(states:OPEN,first:25,after:$after,orderBy:{field:CREATED_AT,direction:ASC}){pageInfo{hasNextPage endCursor} nodes{` +
		`id number url createdAt isInMergeQueue autoMergeRequest{enabledAt} headRefName headRepository{nameWithOwner} author{__typename login} ` +
		`commits(last:1){nodes{commit{committedDate statusCheckRollup{` + contextFields + `}}}}}}}}`
	owner, name, _ := strings.Cut(repo, "/")
	var all []pullRequest
	err := r.pages(ctx, mostPages, query, map[string]any{"owner": owner, "name": name}, func(data json.RawMessage) (page, error) {
		var a struct {
			Repository *struct {
				PullRequests struct {
					PageInfo page
					Nodes    []*pullRequest
				}
			}
		}
		if err := read(data, &a); err != nil {
			return page{}, err
		}
		if a.Repository == nil {
			return page{}, errors.New("GitHub didn't show it")
		}
		for _, pr := range a.Repository.PullRequests.Nodes {
			if pr == nil {
				continue
			}
			pr.repository = repo
			if err := r.moreChecks(ctx, pr); err != nil {
				return page{}, err
			}
			all = append(all, *pr)
		}
		return a.Repository.PullRequests.PageInfo, nil
	})
	if err != nil {
		return nil, err
	}
	if r.open == nil {
		r.open = map[string][]pullRequest{}
	}
	r.open[repo] = all
	return all, nil
}

// moreChecks reads the rest of a pull request's checks when there are over 100.
func (r *reader) moreChecks(ctx context.Context, pr *pullRequest) error {
	if len(pr.Commits.Nodes) == 0 || pr.Commits.Nodes[0].Commit.Rollup == nil {
		return nil
	}
	held := &pr.Commits.Nodes[0].Commit.Rollup.Contexts
	const query = `query($id:ID!,$checks:String){node(id:$id){... on PullRequest{commits(last:1){nodes{commit{committedDate statusCheckRollup{` +
		contextFields + `}}}}}}}`
	for page := 0; held.PageInfo.More; page++ {
		if page == mostPages {
			return errors.New("GitHub had more to say than one check reads")
		}
		data, err := r.ask.Query(ctx, query, map[string]any{"id": pr.ID, "checks": held.PageInfo.End})
		if err != nil {
			return err
		}
		var a struct{ Node *pullRequest }
		if err := read(data, &a); err != nil {
			return err
		}
		if a.Node == nil || len(a.Node.Commits.Nodes) == 0 || a.Node.Commits.Nodes[0].Commit.Rollup == nil {
			return errors.New(oddAnswer)
		}
		next := a.Node.Commits.Nodes[0].Commit.Rollup.Contexts
		held.Nodes, held.PageInfo = append(held.Nodes, next.Nodes...), next.PageInfo
	}
	return nil
}

// began is when a check started. A run that was skipped may give only its end, and
// a status only when it was set. One that has not started is the newest there is.
func (c aCheck) began() time.Time {
	for _, at := range []*time.Time{c.StartedAt, c.CompletedAt, c.CreatedAt} {
		if at != nil {
			return *at
		}
	}
	return time.Unix(1<<40, 0)
}

// tally is how a pull request's checks stand.
type tally struct {
	failed, running, passed int
	last                    time.Time // when the last of them finished
}

// checks counts each check once, by its latest run: a check that was run again
// is still listed with its first result. A run that was skipped or cancelled says
// nothing, so the one before it stands.
func (pr pullRequest) checks() (t tally) {
	if len(pr.Commits.Nodes) == 0 || pr.Commits.Nodes[0].Commit.Rollup == nil {
		return t
	}
	latest := map[string]aCheck{}
	for _, c := range pr.Commits.Nodes[0].Commit.Rollup.Contexts.Nodes {
		if c.Conclusion == "SKIPPED" || c.Conclusion == "CANCELLED" {
			continue
		}
		key := "status " + c.Context
		if c.Context == "" {
			key = "check " + c.Name
			if c.Suite != nil && c.Suite.App != nil {
				key += "\x00" + c.Suite.App.Slug
			}
			if c.Suite != nil && c.Suite.WorkflowRun != nil {
				key += "\x00" + c.Suite.WorkflowRun.Workflow.Name + "\x00" + c.Suite.WorkflowRun.Event
			}
		}
		if held, ok := latest[key]; !ok || !c.began().Before(held.began()) {
			latest[key] = c
		}
	}
	for _, c := range latest {
		ended, how := c.CompletedAt, c.Conclusion
		if c.Context != "" {
			ended, how = c.CreatedAt, c.State
		} else if c.Status != "COMPLETED" {
			how = "PENDING"
		}
		switch how {
		case "FAILURE", "ERROR", "TIMED_OUT", "STARTUP_FAILURE":
			t.failed++
		case "PENDING", "EXPECTED":
			t.running++
		case "SUCCESS":
			t.passed++
		}
		if ended != nil && ended.After(t.last) {
			t.last = *ended
		}
	}
	return t
}

func (r *reader) judge(e *Event, pr pullRequest, from time.Time, a *answers) {
	if !r.isAuthor(e.Where.Author, pr.Author) {
		return
	}
	at, ok := link(pr.URL, pr.repository, "pull", pr.Number)
	if !ok {
		return
	}
	f := found{event: e, key: pr.ID, at: pr.CreatedAt, repo: pr.repository, number: pr.Number, link: at,
		pr: &PullRequest{Repository: pr.repository, Number: pr.Number, Link: at, Branch: safeBranch(pr.Branch), Inside: strings.EqualFold(pr.From.Name, pr.repository)}}
	if e.Find == newPullRequests {
		if !pr.CreatedAt.Before(from) && pr.Author != nil && loginForm.MatchString(pr.Author.Login) {
			f.person, f.said = pr.Author.Login, saidOpened
			a.found = append(a.found, f)
		}
		return
	}

	t := pr.checks()
	switch {
	case t.running > 0:
		return // not known yet, either way
	case e.Where.Checks == checksFailed && t.failed == 0:
		if t.passed > 0 {
			a.over = append(a.over, over{key: pr.ID})
		}
		return
	case e.Where.Checks == checksClear && t.failed > 0:
		a.over = append(a.over, over{key: pr.ID})
		return
	}
	if e.Where.MergesItself != nil && (pr.AutoMerge != nil || pr.InQueue) {
		return
	}
	if e.Where.Checks == checksClear && len(pr.Commits.Nodes) > 0 {
		for _, moved := range []time.Time{pr.Commits.Nodes[0].Commit.CommittedDate, t.last} {
			if moved.After(f.at) {
				f.at = moved
			}
		}
	}
	if r.now.Sub(f.at) >= e.Where.waited {
		a.found = append(a.found, f)
	}
}

// ── workflows on the default branch ──────────────────────────────────────────

type run struct {
	ID         int64     `json:"id"`
	Workflow   int64     `json:"workflow_id"`
	Number     int64     `json:"run_number"`
	Event      string    `json:"event"`
	Conclusion string    `json:"conclusion"`
	URL        string    `json:"html_url"`
	CreatedAt  time.Time `json:"created_at"`
	Head       *struct {
		Name string `json:"full_name"`
	} `json:"head_repository"`
}

// workflows finds each workflow whose latest finished run on the default branch
// failed. A skipped or cancelled run says nothing either way, and is passed over.
// Only the branch's own runs count: see ownRuns. A fork's branch can have the same
// name.
func (r *reader) workflows(ctx context.Context, e *Event, repo repository, a *answers) error {
	if repo.Default == nil { // nothing has been pushed to it
		return nil
	}
	var all struct {
		Workflows []struct {
			ID    int64  `json:"id"`
			Name  string `json:"name"`
			State string `json:"state"`
		} `json:"workflows"`
	}
	base := "repos/" + repo.Name + "/actions/"
	if err := r.get(ctx, base+"workflows?per_page=100", &all); err != nil {
		return err
	}
	if len(all.Workflows) == 0 {
		return nil
	}
	finished := "runs?status=completed&per_page=100&branch=" + url.QueryEscape(repo.Default.Name)
	recent, err := r.runs(ctx, base+finished, repo.Name)
	if err != nil {
		return err
	}
	for _, w := range all.Workflows {
		if w.State != "active" {
			continue
		}
		its := slices.DeleteFunc(slices.Clone(recent), func(x run) bool { return x.Workflow != w.ID })
		if !slices.ContainsFunc(its, func(x run) bool { return !failed(x) }) { // its last pass, or all it did, is older than the newest hundred
			more, err := r.runs(ctx, fmt.Sprintf("%sworkflows/%d/%s", base, w.ID, finished), repo.Name)
			if err != nil {
				return err
			}
			its = append(its, more...)
		}
		if len(its) == 0 {
			continue
		}
		latest := slices.MaxFunc(its, func(a, b run) int { return cmp.Compare(a.Number, b.Number) })
		var passed int64
		for _, x := range its {
			if !failed(x) {
				passed = max(passed, x.Number)
			}
		}
		key := strconv.FormatInt(w.ID, 10)
		if passed > 0 {
			a.over = append(a.over, over{key: key, run: passed})
		}
		at, ok := link(latest.URL, repo.Name, "actions/runs", latest.ID)
		if !failed(latest) || !ok {
			continue
		}
		a.found = append(a.found, found{event: e, key: key, run: latest.Number, at: latest.CreatedAt, repo: repo.Name,
			link: at, name: cmp.Or(cleanName(w.Name), "without a name"), branch: cleanName(repo.Default.Name)})
	}
	return nil
}

func failed(x run) bool {
	return slices.Contains([]string{"failure", "timed_out", "startup_failure"}, x.Conclusion)
}

// ownRuns is what sets off a run that is the branch's own: a push, a schedule, or
// somebody who may write to the repository ("dynamic" is GitHub itself). A comment,
// an issue or a pull request can be anyone's, and so can a workflow_run after one.
var ownRuns = []string{"push", "schedule", "workflow_dispatch", "repository_dispatch", "merge_group", "release", "dynamic"}

// runs is the runs on one page that count: the branch's own, that passed or failed.
func (r *reader) runs(ctx context.Context, path, repo string) ([]run, error) {
	var a struct {
		Runs []run `json:"workflow_runs"`
	}
	if err := r.get(ctx, path, &a); err != nil {
		return nil, err
	}
	return slices.DeleteFunc(a.Runs, func(x run) bool {
		return !slices.Contains(ownRuns, x.Event) || x.Head == nil || !strings.EqualFold(x.Head.Name, repo) ||
			!failed(x) && x.Conclusion != "success" && x.Conclusion != "neutral"
	}), nil
}

func (r *reader) get(ctx context.Context, path string, into any) error {
	data, err := r.ask.Get(ctx, path)
	if err != nil {
		return err
	}
	return read(data, into)
}

// ── pull requests anywhere on GitHub ─────────────────────────────────────────

type post struct {
	ID          string
	CreatedAt   time.Time
	EditedAt    *time.Time `json:"lastEditedAt"`
	SubmittedAt *time.Time // a review's
	Author      *user
	Association string `json:"authorAssociation"`
	Body        string `json:"bodyHTML"`
	Comments    posts  // a review's
}

// posts is one page of them, and where the one before it ends.
type posts struct {
	PageInfo struct {
		More bool   `json:"hasPreviousPage"`
		End  string `json:"startCursor"`
	}
	Nodes []post
}

// when is when it was last put there: a tag can be added by an edit.
func (p post) when() time.Time {
	at := p.CreatedAt
	if p.SubmittedAt != nil {
		at = *p.SubmittedAt
	}
	if p.EditedAt != nil && p.EditedAt.After(at) {
		at = *p.EditedAt
	}
	return at
}

type talkedAbout struct {
	post
	Number     int64
	URL        string
	Branch     string     `json:"headRefName"`
	From       repository `json:"headRepository"`
	Repository repository `json:"repository"`
	Timeline   struct {
		Nodes []struct {
			ID        string
			CreatedAt time.Time
			Actor     *user
			Reviewer  *user `json:"requestedReviewer"`
		}
	} `json:"timelineItems"`
	Reviews posts
}

const pullRequestFields = `id number url createdAt headRefName headRepository{nameWithOwner} author{__typename login} repository{nameWithOwner} `

// search reads every pull request a GitHub search finds.
func (r *reader) search(ctx context.Context, what, fields string, each func(*talkedAbout)) error {
	query := `query($q:String!,$after:String){search(query:$q,type:ISSUE,first:20,after:$after){pageInfo{hasNextPage endCursor} nodes{... on PullRequest{` +
		pullRequestFields + fields + `}}}}`
	return r.pages(ctx, mostPages, query, map[string]any{"q": "is:pr " + what}, func(data json.RawMessage) (page, error) {
		var a struct {
			Search struct {
				PageInfo page
				Nodes    []*talkedAbout
			}
		}
		if err := read(data, &a); err != nil {
			return page{}, err
		}
		for _, pr := range a.Search.Nodes {
			if pr != nil && pr.ID != "" {
				each(pr)
			}
		}
		return a.Search.PageInfo, nil
	})
}

// about is a found thing on a pull request, done by a person.
func (r *reader) about(e *Event, pr *talkedAbout, id string, at time.Time, who *user, said string) (found, bool) {
	page, ok := link(pr.URL, pr.Repository.Name, "pull", pr.Number)
	if !ok || !r.person(who) {
		return found{}, false
	}
	return found{event: e, key: id, at: at, repo: pr.Repository.Name, number: pr.Number, link: page, person: who.Login, said: said,
		pr: &PullRequest{Repository: pr.Repository.Name, Number: pr.Number, Link: page, Branch: safeBranch(pr.Branch), Inside: strings.EqualFold(pr.From.Name, pr.Repository.Name)}}, true
}

// requests finds who asked for the account's review, or tagged it, on an open
// pull request. Only here is anyone's text read, and only to look for the tag.
func (r *reader) requests(ctx context.Context, e *Event, from time.Time) (a answers, err error) {
	add := func(pr *talkedAbout, id string, at time.Time, who *user, said string) {
		if f, ok := r.about(e, pr, id, at, who, said); ok && !at.Before(from) && r.isAuthor(e.Where.Author, pr.Author) {
			a.found = append(a.found, f)
		}
	}
	if slices.Contains(e.Where.Asked, saidReviewRequest) {
		err = r.search(ctx, "is:open review-requested:"+r.login,
			`timelineItems(last:100,itemTypes:[REVIEW_REQUESTED_EVENT]){nodes{... on ReviewRequestedEvent{id createdAt actor{__typename login} requestedReviewer{__typename ... on User{login}}}}}`,
			func(pr *talkedAbout) {
				for _, t := range pr.Timeline.Nodes {
					if t.Reviewer != nil && strings.EqualFold(t.Reviewer.Login, r.login) {
						add(pr, t.ID, t.CreatedAt, t.Actor, saidReviewRequest)
					}
				}
			})
	}
	if err != nil || !slices.Contains(e.Where.Asked, saidMention) {
		return a, err
	}
	const text = `id createdAt lastEditedAt author{__typename login} bodyHTML`
	return a, r.search(ctx, "is:open mentions:"+r.login+" updated:>="+stamp(from),
		`lastEditedAt bodyHTML comments(last:100){nodes{`+text+`}} reviews(last:50){nodes{`+text+` submittedAt comments(first:50){nodes{`+text+`}}}}`,
		func(pr *talkedAbout) {
			tagged := func(p post, at time.Time) {
				if mentions(p.Body, r.login) {
					add(pr, p.ID, at, p.Author, saidMention)
				}
			}
			tagged(pr.post, pr.when())
			for _, c := range pr.Comments.Nodes {
				tagged(c, c.when())
			}
			for _, review := range pr.Reviews.Nodes {
				if review.SubmittedAt == nil {
					continue
				}
				tagged(review, review.when())
				for _, c := range review.Comments.Nodes {
					// Written before the review was sent, and seen only then.
					at := c.when()
					if review.SubmittedAt.After(at) {
						at = *review.SubmittedAt
					}
					tagged(c, at)
				}
			}
		})
}

// hasAccess says whether GitHub names a comment's author as somebody with access to
// the repository: its owner, a member of the organization that owns it, or an invited
// collaborator. Anything else, and no answer, is no access.
func (p post) hasAccess() bool {
	return slices.Contains([]string{"OWNER", "MEMBER", "COLLABORATOR"}, p.Association)
}

// What is asked about each comment and each review.
const (
	commentFields = `{pageInfo{hasPreviousPage startCursor} nodes{id createdAt author{__typename login} authorAssociation}}`
	reviewFields  = `{pageInfo{hasPreviousPage startCursor} nodes{id createdAt submittedAt author{__typename login} authorAssociation}}`
)

// comments finds what people said on the account's own pull requests, open or
// not. A reply under a review is a review of its own here. All that is new is read, the
// newest first, so that nobody can bury what another person said.
func (r *reader) comments(ctx context.Context, e *Event, from time.Time) (a answers, err error) {
	var prs []*talkedAbout
	err = r.search(ctx, "author:"+r.login+" updated:>="+stamp(from), "comments(last:100)"+commentFields+" reviews(last:100)"+reviewFields,
		func(pr *talkedAbout) { prs = append(prs, pr) })
	var away Unreadable // then nothing more is asked, and what was read still counts
	rest := func(pr *talkedAbout, kind, fields string, held *posts) {
		if errors.As(err, &away) {
			return
		}
		if failed := r.rest(ctx, pr, kind, fields, from, held); err == nil || errors.As(failed, &away) {
			err = failed
		}
	}
	for _, pr := range prs {
		rest(pr, "comments", commentFields, &pr.Comments)
		rest(pr, "reviews", reviewFields, &pr.Reviews)
		add := func(p post, said string) {
			if f, ok := r.about(e, pr, p.ID, p.when(), p.Author, said); ok && !f.at.Before(from) {
				f.access = p.hasAccess()
				a.found = append(a.found, f)
			}
		}
		for _, c := range pr.Comments.Nodes {
			add(c, saidComment)
		}
		for _, v := range pr.Reviews.Nodes {
			if v.SubmittedAt != nil {
				add(v, saidReview)
			}
		}
	}
	return a, err
}

// longestDraft is how long before it is sent a review may have been started. GitHub
// lists it by when that was.
const longestDraft = 30 * 24 * time.Hour

// rest reads the comments or reviews of a pull request before the newest hundred, back
// to the ones that are too old to be news.
func (r *reader) rest(ctx context.Context, pr *talkedAbout, kind, fields string, from time.Time, held *posts) error {
	next := func(p posts) page {
		old := slices.ContainsFunc(p.Nodes, func(x post) bool { return x.CreatedAt.Before(from.Add(-longestDraft)) })
		return page{More: p.PageInfo.More && !old, End: p.PageInfo.End}
	}
	first := next(*held)
	if !first.More {
		return nil
	}
	query := `query($id:ID!,$after:String){node(id:$id){... on PullRequest{` + kind + `(last:100,before:$after)` + fields + `}}}`
	return r.pages(ctx, mostTalk, query, map[string]any{"id": pr.ID, "after": first.End}, func(data json.RawMessage) (page, error) {
		var a struct{ Node map[string]posts }
		if err := read(data, &a); err != nil {
			return page{}, err
		}
		more, ok := a.Node[kind]
		if !ok {
			return page{}, errors.New(oddAnswer)
		}
		held.Nodes = append(held.Nodes, more.Nodes...)
		return next(more), nil
	})
}

func stamp(t time.Time) string { return t.UTC().Format("2006-01-02T15:04:05Z") }
