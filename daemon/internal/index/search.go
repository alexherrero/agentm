package index

import (
	"fmt"
	"math"
	"path/filepath"
	"regexp"
	"sort"
	"strings"
	"time"

	"github.com/alexherrero/agentm/daemon/internal/alwaysload"
	"github.com/alexherrero/agentm/daemon/internal/note"
	"github.com/alexherrero/agentm/daemon/internal/projectbind"
)

// Result is one ranked hit: the card's readable head, then its address and the
// evidence (agentm-vault § Surfaces).
//
// Field order is the card's own, which is the order the operator reads a note
// in, so a hit list reads like a list of notes rather than like a query result.
// `title` first because it is what tells you whether you want the rest.
//
// The body is never here — the surface reads it from the file — and neither is
// `why`, which is the reason the operator kept the note, written for them.
// Filled by `fillHeads` at serve time; see head.go for why not at index time.
type Result struct {
	// Title, Type-or-Kind, Summary, Importance, Status, Lifecycle, Project:
	// the head. `omitempty` throughout, so a note carrying none of them is a
	// row of the shape it always was, and a consumer reading only `path` and
	// `score` is untouched.
	Title string `json:"title,omitempty"`
	// Type is a memory's; Kind is a record's. Never both — the contract's own
	// rule, and carrying them separately is what lets a reader tell the two
	// apart without knowing either vocabulary.
	Type       string `json:"type,omitempty"`
	Kind       string `json:"kind,omitempty"`
	Summary    string `json:"summary,omitempty"`
	Importance int    `json:"importance,omitempty"`
	Status     string `json:"status,omitempty"`
	Lifecycle  string `json:"lifecycle,omitempty"`
	Project    string `json:"project,omitempty"`

	Path string `json:"path"`
	// Score is the penalized score, larger is better. SQLite's own bm25() is
	// negative-is-better, which reads as a bug to anyone comparing two tools side
	// by side, so it is negated here once.
	Score float64 `json:"score"`
	// RawScore is the score before the penalty, present so a demotion is visible
	// in the call log rather than inferred from a number moving.
	RawScore float64 `json:"raw_score"`
	// Penalty lists the classes the note carries, including the classified-but-
	// unpenalized `fragment-promoted`.
	Penalty  string `json:"penalty,omitempty"`
	Captured string `json:"captured,omitempty"`
	// Updated is the note's own stamp, and the decay anchor after a genuine
	// recall.
	Updated string `json:"updated,omitempty"`
	// Created is the anchor of last resort — see note.ElapsedDays.
	Created string `json:"created,omitempty"`
	// Decay is the multiplier age applied to this row, present for the same
	// reason RawScore is: a demotion should be visible in the call log rather
	// than inferred.
	Decay          float64 `json:"decay,omitempty"`
	CapturedSource string  `json:"captured_source,omitempty"`
	Snippet        string  `json:"snippet,omitempty"`

	// rowid keys the snippet pass back to this row. Unexported, so it stays out
	// of the JSON the driver sees — it is an index-internal handle, not a fact
	// about the note.
	rowid int64
	// project is the note's `project:`, carried for the adjustment a query naming
	// a project applies. Unexported for rowid's reason: the driver's JSON keeps
	// its shape.
	project string
}

// The search modes. ModeAnd is what the prompt-submit hook runs and what every
// measurement to date scores. ModeFusion is quarantined behind an explicit flag:
// on the gold set it nearly quadrupled R@5 and took correct rejection from 35% to
// zero, so it must never become the default by omission.
// ModeHybrid adds the dense-vector arm and fuses it with the lexical one by
// reciprocal rank. It requires a warm embedder; without one it degrades to
// ModeFusion rather than failing, because a hybrid search that errors when a
// model is loading would make this daemon less reliable than the lexical-only
// one it replaces.
const (
	ModeAnd    = "and"
	ModeFusion = "fusion"
	ModeHybrid = "hybrid"
)

// rrfK is the reciprocal-rank-fusion constant, at the value the method was
// published with.
//
// RRF is the default because it is calibration-free: it reads ranks, never
// scores, so it cannot be broken by two arms whose scores live on different
// scales. Score fusion was examined and its portability trap measured — AgentKV's
// sigmoid constants, fitted to a 120-note corpus, saturate on ours, mapping every
// match to ~1.0 and collapsing the lexical channel to a presence bit. A
// recalibrated score-fusion arm may run as a comparison; it never ships as the
// default on constants fitted elsewhere.
//
// Note this is a different question from the one the *lexical* arm settled. There,
// fusing fifteen two-term sub-queries by RRF diluted badly and max-score won,
// because a document appearing in many mediocre sub-rankings outranked one placing
// first in a single precise sub-query. Those sub-rankings are fifteen views of one
// channel; these are two genuinely independent channels, which is the case RRF is
// for.
const rrfK = 60

// Query is one search request.
type Query struct {
	Text string
	K    int
	// After and Before bound the capture date. Episodic questions are time
	// questions, and until now the driver had no way to express one — it is the
	// second-weakest stratum at 0.42–0.54 R@5.
	After  string
	Before string
	// Mode selects how the terms are combined. Empty means ModeAnd, so every
	// existing caller keeps the semantics it was measured under.
	Mode string
	// Lex3 widens ModeFusion's subset set from 2-term to 2- and 3-term (task 4,
	// column `+lex3`), and carries through to ModeHybrid's lexical arm, which is
	// searchFusion underneath. False is the byte-identical default every
	// existing caller keeps unset: `lexical-fusion` (task 1) and `+question`
	// (task 3.5) were both measured with it off, and neither column may move by
	// a single row for this one to ship.
	Lex3 bool
	// IncludeArchived is the contract's "explicit archive query": a memory
	// whose `lifecycle:` is `archived` has left everyday search, and only a
	// caller that asks for it by name gets it back — demoted like any other
	// penalized class, but present — and so does a superseded one, its
	// successor beside it. Off by default. See wallUnserved.
	IncludeArchived bool

	// Vector is the query's embedding, supplied by the caller. ModeHybrid needs
	// it; every other mode ignores it.
	//
	// The index does not embed anything itself. Keeping the model on the caller's
	// side is what lets this package stay a pure SQLite consumer with no notion of
	// a child process, and it is what makes the vector arm testable against
	// hand-written vectors instead of against whatever a 600MB model happens to
	// think today.
	Vector []float32
	// EmbedModel names the vectors to compare against. A query embedded by one
	// model and scored against another's rows is not a weak search, it is a
	// meaningless one, so the model is matched in SQL rather than assumed.
	EmbedModel string
	// Project is the session's vault project (agentm-vault § Projects and tasks).
	// When set, a note whose own `project:` names another one, or none, takes
	// note.ProjectMismatch: a modest lift for the session's own cards. Empty ranks
	// exactly as before.
	Project string
	// ExcludeProjects names the projects whose notes this search must not serve
	// (projectbind.Exclusions). Every arm walls them before the k are chosen, so
	// a walled row leaves its slot to a real hit, and nothing a caller sets lifts
	// it: the rule belongs to the session asking, not to the question.
	ExcludeProjects []string
	// Surface is who is asking, and it decides whether this search counts as a
	// genuine recall — `cli`, `mcp:<client>`, or `measure` for a pass that is
	// grading the ranker rather than reading memory. Empty means the CLI, the
	// only caller that can reach here without saying who it is. See
	// note.MovesClock.
	Surface string
}

// SearchOutcome carries the hits plus whatever the driver needs to know about how
// they were produced.
type SearchOutcome struct {
	Results []Result `json:"results"`
	// Note is advice for the driver, and is always set on an empty result set.
	// Silence would leave the agent guessing whether the corpus lacks the fact or
	// the query lacked a word.
	Note string `json:"note,omitempty"`
	// Matched is how many rows the over-fetch window saw before re-ranking.
	Matched int `json:"matched"`
	// ArchivedHidden is how many of those rows the archive wall removed —
	// notes whose `lifecycle:` is `archived`, absent unless the query set
	// IncludeArchived. Reported for the reason RawScore and Decay are: a row
	// that is not there should be visible in the call log, not inferred.
	ArchivedHidden int `json:"archived_hidden,omitempty"`
	// RecallWalled is how many rows the contract's `recall_exempt_areas` removed.
	// Unlike the three above it answers to no caller flag: an area named there is
	// never served to anything, and this count exists so the wall firing is
	// visible in a diagnostic rather than silent.
	RecallWalled int `json:"recall_walled,omitempty"`
	// AlwaysLoadHidden is how many rows were removed because the loader sends the
	// file whole to every session (SentWhole), so a hit on one would be a second
	// copy. Counted for the same reason: the fix for
	// the contract being injected twice should be visible as a number, not
	// inferred from a hit list that got shorter.
	//
	// No `omitempty`, unlike the counts above it, and that is load-bearing. The
	// prompt hook does the same drop for a binary too old to know the key, and
	// the only way it can tell a new daemon from an old one is that a new one
	// emits this field. With `omitempty` a zero would read as absence, and the
	// hook would spawn `agentmd rules --json` inside the interactive budget on
	// every prompt where nothing happened to be dropped — which is most of them.
	AlwaysLoadHidden int `json:"always_load_hidden"`
	// ExcludedHidden is how many rows the session's recall_excludes rule removed.
	ExcludedHidden int `json:"excluded_hidden,omitempty"`
	// StagedHidden is the same wall's count for `status: ingest_staged` — a
	// unit the ingest sweep fetched and has not promoted. Reported for the
	// same reason the other two are: an absence nobody can see is an absence
	// nobody can debug.
	StagedHidden int `json:"staged_hidden,omitempty"`
	// SupersededHidden is the same wall's count for `lifecycle: superseded`
	// (PLAN-superseded-vocabulary): a superseded memory has left everyday
	// search like an archived one and comes back, demoted, to the same
	// explicit query.
	SupersededHidden int `json:"superseded_hidden,omitempty"`

	// RerankMS and RerankPairs describe a cross-encoder pass, when one ran.
	// This package never sets them itself — reranking is a caller-side
	// concern for the same layering reason ModeHybrid's query vector is
	// computed by the caller (see the vector arm's own doc comment): this
	// package stays a pure SQLite consumer with no notion of a child
	// process. A caller that reranked fills these in before returning its
	// own SearchOutcome, so `agentmd search -mode rerank -json` can report
	// milliseconds per (query, chunk) pair without a second round trip.
	RerankMS    float64 `json:"rerank_ms,omitempty"`
	RerankPairs int     `json:"rerank_pairs,omitempty"`
}

var ftsTokenRe = regexp.MustCompile(`[A-Za-z0-9_]+`)

// Search dispatches on the query's mode, after the validation both paths share.
func (x *Index) Search(q Query) (SearchOutcome, error) {
	out := SearchOutcome{Results: []Result{}}

	text := strings.TrimSpace(q.Text)
	if text == "" {
		out.Note = "empty query"
		return out, nil
	}
	k := q.K
	if k <= 0 {
		k = 5
	}

	after, err := normalizeBound(q.After)
	if err != nil {
		return out, fmt.Errorf("after: %w", err)
	}
	before, err := normalizeBound(q.Before)
	if err != nil {
		return out, fmt.Errorf("before: %w", err)
	}

	switch q.Mode {
	case "", ModeAnd:
		out, err = x.searchAnd(text, k, after, before, q.IncludeArchived, q.Project, q.ExcludeProjects)
	case ModeFusion:
		out, err = x.searchFusion(text, k, after, before, q.Lex3, q.IncludeArchived, q.Project, q.ExcludeProjects)
	case ModeHybrid:
		out, err = x.searchHybrid(text, k, after, before, q)
	default:
		return out, fmt.Errorf("unknown search mode %q (want %q, %q or %q)",
			q.Mode, ModeAnd, ModeFusion, ModeHybrid)
	}
	if err != nil {
		return out, err
	}
	// The exact-name rule (task 179): a query naming an entity gets its page
	// first. Here, at the one funnel every mode returns through, and only for a
	// query with no date bound: a bounded search is a question about a time,
	// and a page outside the bound must not be served into it. A page added to
	// an empty answer replaces the advice that the answer was empty.
	if after == "" && before == "" {
		was := len(out.Results)
		out.Results = x.PutNamedEntityFirst(text, out.Results, k)
		// The named page comes from outside the ranking, so past every arm's wall.
		out.Results = WithoutExcluded(out.Results, q.ExcludeProjects)
		if was == 0 && len(out.Results) > 0 {
			out.Note = ""
		}
	}
	// Serving a hit is what moves its clock, so it is stamped here — at the one
	// funnel every mode returns through — rather than in each mode's own tail,
	// where the third one added would be the one that forgot.
	//
	// After the wall and the ranking, over what the caller is actually handed:
	// a row the archive wall removed was not served, and counting it would reset
	// the clock of a note nobody saw.
	// The head, the clock and the ledger row, in that order, over the rows the
	// caller is actually handed. All three are about what was *served*: a row
	// the archive wall removed was not, and filling or counting it would be
	// describing a note nobody saw.
	x.fillHeads(out.Results)
	redactRows(out.Results)
	x.recordAccess(q.Surface, out.Results)
	x.recordLedger(q.Surface, text, out.Results)
	return out, nil
}

// recordAccess stamps today against every note this search served, unless the
// surface says the search was a measurement.
//
// Best-effort, and deliberately after the answer is assembled: the clock is a
// ranking input, and a search that refused to answer because a cache could not
// be written would trade a small inaccuracy for no answer at all.
func (x *Index) recordAccess(surface string, rows []Result) {
	if len(rows) == 0 || !note.MovesClock(surface) {
		return
	}
	rels := make([]string, 0, len(rows))
	for _, r := range rows {
		rels = append(rels, r.Path)
	}
	x.accessLog().Record(rels, time.Now())
}

// searchAnd runs BM25 over FTS5, applies the measured rank penalty, and returns
// the top k.
//
// The penalty fetches Overfetch rows rather than k, multiplies each score by the
// weight its classes earn, re-sorts, and takes the top k. Rows are re-ordered and
// never dropped: a penalized note that is the best thing the corpus has still
// comes back first, because every other row was multiplied by 1.0 and it was
// multiplied by something greater than zero.
//
// The query goes to FTS5 as written. FTS5's bare MATCH is an implicit AND across
// terms, which is a real defect — 32 of 206 queries in the week-1 run returned
// zero results — and the OR rewrite that looked like the fix does not survive
// replication: +1.25 points at p = 0.46, against a loss of 18.8 points of correct
// rejection, because a query that never returns empty hands the agent five
// plausible notes and it names one. So the semantics stay as measured and the
// driver is *told* what happened instead, which costs nothing and preserves the
// one stratum that tests whether the system knows what it does not know.
//
// Snippets are fetched last, for the k rows that survive, and this ordering is
// the whole reason the search has two queries instead of one. `snippet()` scans
// the document it is called on, so computing it inside the ranking query prices
// every over-fetched candidate — and the penalty needs a 200-row window. On the
// operator's corpus that was 575x: a query matching 43 notes cost 3.1ms ranked
// and 1,784ms ranked-with-snippets, because the matched set included notes of
// 1.0–1.3 MB. Six of 206 benchmark queries cost four to six seconds each. Rank
// first and the scan is priced for the five rows anyone will read.
func (x *Index) searchAnd(text string, k int, after, before string, includeArchived bool, project string, exclude []string) (SearchOutcome, error) {
	out, wonBy, err := x.andRanked(text, k, after, before, includeArchived, project, exclude)
	if err != nil {
		return out, err
	}

	// The expression FTS5 actually ran, which is the sanitized one when the
	// original was not valid syntax. Snippets have to be produced by the same
	// expression that produced the rows, or they would highlight different
	// phrases than the ranking saw.
	if err := x.fillFusedSnippets(out.Results, wonBy); err != nil {
		return out, err
	}
	return out, nil
}

// andRanked is searchAnd's ranking half, without the snippet pass: it returns the
// penalized top k and the match expression that won each row.
//
// The split exists because a snippet is priced per document scanned, not per row
// returned, so it must never be computed for a row the caller will not see. See
// fusionRanked, which the same reasoning splits for the same reason.
func (x *Index) andRanked(text string, k int, after, before string, includeArchived bool, project string, exclude []string) (SearchOutcome, map[string]string, error) {
	out := SearchOutcome{Results: []Result{}}

	limit := note.Overfetch
	if k > limit {
		limit = k
	}

	rows, matchExpr, note1, err := x.match(text, after, before, limit)
	if err != nil {
		return out, nil, err
	}
	out.Note = note1
	out.Matched = len(rows)
	var w walled
	rows, w = x.wallUnserved(rows, includeArchived, exclude)
	out.ArchivedHidden, out.SupersededHidden, out.StagedHidden = w.archived, w.superseded, w.staged
	out.RecallWalled = w.recallExempt
	out.AlwaysLoadHidden = w.alwaysLoad
	out.ExcludedHidden = w.excluded

	decayLog, decayNow := x.decayClock()
	out.Results = penalizeRankAndDecay(rows, k, decayLog, decayNow,
		note.QueryWantsArtifact(text), project, x.lessonsOf)

	// One expression won every row here, unlike fusion's per-subset map, but the
	// shape is shared so both paths snippet through one function.
	wonBy := make(map[string]string, len(out.Results))
	for _, r := range out.Results {
		wonBy[r.Path] = matchExpr
	}

	if len(out.Results) == 0 && out.Note == "" {
		out.Note = "0 results. FTS5 requires every term to appear in the same note, " +
			"so a long phrasing often matches nothing — try two or three distinctive " +
			"words, then a different vocabulary for the same idea. Answer \"nothing " +
			"found\" only after distinct vocabularies have failed."
	}
	return out, wonBy, nil
}

// topByScore is the k rows this arm would return on its own scores, before any
// penalty: the list a lesson has to be in for its card to be demoted beside it.
// The fusion arm gathers up to Overfetch rows from every two-term subset, so
// "anywhere among the candidates" reached hundreds of rows deep: on the live
// index a lesson matching at rank 265 still demoted its card, beside nothing
// (task 182, the gold set's rc11).
func topByScore(rows []Result, k int) []Result {
	if k <= 0 || len(rows) <= k {
		return rows
	}
	top := append([]Result(nil), rows...)
	sort.SliceStable(top, func(i, j int) bool {
		if top[i].Score != top[j].Score {
			return top[i].Score > top[j].Score
		}
		return top[i].Path < top[j].Path
	})
	return top[:k]
}

// lessonStemsIn is the stems of the crystallized lessons among rows.
func lessonStemsIn(rows []Result) map[string]bool {
	out := map[string]bool{}
	for _, r := range rows {
		p := r.Path
		if !strings.Contains("/"+p, "/crystallized/") {
			continue
		}
		if i := strings.LastIndexByte(p, '/'); i >= 0 {
			p = p[i+1:]
		}
		out[strings.TrimSuffix(p, ".md")] = true
	}
	return out
}

func anyPresent(stems []string, present map[string]bool) bool {
	for _, s := range stems {
		if present[s] {
			return true
		}
	}
	return false
}

// penalizeAndRank applies the measured class penalty, orders by the adjusted
// score, and truncates to k. Both modes share it, so a note is demoted the same
// way whichever path surfaced it.
//
// Roughly twenty lines, worth +3.75 points of R@5 at p = 0.0195.
func penalizeAndRank(rows []Result, k int) []Result {
	return penalizeRankAndDecay(rows, k, nil, time.Time{}, false, "", nil)
}

// penalizeRankAndDecay is penalizeAndRank plus age.
//
// Decay was in Python until now, and that turned out to mean it almost never
// ran: `lifecycle.compute_decay_score` is applied only inside `recall.query`,
// the in-process engine the hook uses as a *fallback* for when this daemon is
// absent or slow. A design that says "a decay score governs rank" was true of a
// path that rarely executes, and scoring the curve against the gold set through
// this daemon would have reported exactly zero effect.
//
// A nil log or a zero `now` disables it, which is what every caller that has no
// vault to read an access record from passes.
//
// `lessons` reads the lessons a stamped card names. With it, the consolidated
// ×0.30 applies only when one of those lessons is in this arm's own top k (see
// topByScore) — the list it hands on — so a card cannot crowd out a lesson that
// answers, and keeps its rank when no lesson does (task 182 step 3, the
// operator's ruling of 2026-10-01). Nil keeps the old unconditional demotion,
// which only callers with no vault to read pass.
func penalizeRankAndDecay(rows []Result, k int, log *note.AccessLog, now time.Time,
	wantArtifact bool, project string, lessons func(rel string) []string) []Result {
	var present map[string]bool
	if lessons != nil {
		present = lessonStemsIn(topByScore(rows, k))
	}
	note.RefreshProjectActivity(time.Now())
	for i := range rows {
		flags := splitFlags(rows[i].Penalty)
		// A project's activity is read now, from the current reading, never
		// from a band an older index row was stamped with (task 182 step 4).
		flags = withoutFlag(withoutFlag(withoutFlag(flags,
			note.ClassProjectQuiet), note.ClassProjectQuieter), note.ClassProjectCold)
		if lessons != nil && hasFlag(flags, note.ClassConsolidated) &&
			!anyPresent(lessons(rows[i].Path), present) {
			flags = withoutFlag(flags, note.ClassConsolidated)
		}
		// A question that asks for the artifact shape gets the artifact dampening
		// lifted, which is the design's "boosted on a question that asks for it by
		// name" expressed as the removal of a penalty. See note.QueryWantsArtifact
		// for why it is removal and not a multiplier above 1.0.
		if wantArtifact {
			flags = withoutFlag(flags, note.ClassArtifact)
		}
		// An archived row is here only because the caller asked for archived notes
		// (wallUnserved drops it otherwise). Its folder is the same fact as its
		// state, and the lesson it taught is in everyday search already, so it
		// answers for being archived once and for neither of those.
		if hasFlag(flags, note.ClassArchived) {
			flags = withoutFlag(withoutFlag(flags, note.ClassArchiveClass), note.ClassConsolidated)
		}
		mult := note.Multiplier(flags) * note.ProjectActivityOf(rows[i].Path)
		// The session's project: a note it does not match is dampened, mildly, which
		// is the session's own cards' lift (note.ProjectMismatch). Below 1.0, so the
		// clamp that follows keeps it a demotion on a negative score too.
		if project != "" && !strings.EqualFold(rows[i].project, project) {
			mult *= note.ProjectMismatch
		}

		// Age, folded into the same multiplier. Multiplicative for the reason the
		// classes are: a note that is both stale and a fragment is demoted twice
		// and still ranked, and nothing here can zero a score out. Only the
		// contract's fade areas age at all (note.Fades).
		if !now.IsZero() && !note.IsDecayExempt(flags) && note.Fades(rows[i].Path) {
			// The row's path is the clock's key. The slug rides along for a
			// sidecar still on version 1, where the basename is the only key
			// there is.
			base := rows[i].Path
			if i := strings.LastIndexByte(base, '/'); i >= 0 {
				base = base[i+1:]
			}
			slug := strings.TrimSuffix(base, ".md")
			if days, ok := note.ElapsedDays(log, rows[i].Path, slug, rows[i].Updated,
				rows[i].Created, rows[i].Captured, rows[i].CapturedSource, now); ok {
				d := note.DecayScore(days)
				rows[i].Decay = d
				mult *= d
			}
		}

		raw := rows[i].Score
		adjusted := raw * mult
		// A multiplier below 1.0 must only ever demote. BM25 scores are normally
		// positive here, but a term common enough to appear in nearly every
		// matching document gets a negative IDF, and SQLite hands back a score
		// whose negation is negative — at which point multiplying by 0.3 moves it
		// *up* and the penalty silently becomes a promotion. The Python reference
		// has the same latent inversion; on an 8,700-note corpus a query term in
		// every document is effectively impossible, so it never fired there and
		// the measurement is unaffected. It fires immediately on a small corpus,
		// which is where this daemon's own tests live.
		if mult < 1 && adjusted > raw {
			adjusted = raw
		}
		rows[i].RawScore = raw
		rows[i].Score = adjusted
	}
	// Ties broken by path so the ordering is total and a re-run is identical.
	sort.SliceStable(rows, func(i, j int) bool {
		if rows[i].Score != rows[j].Score {
			return rows[i].Score > rows[j].Score
		}
		return rows[i].Path < rows[j].Path
	})
	if len(rows) > k {
		rows = rows[:k]
	}
	return rows
}

// searchFusion issues every two-term subset of the query — and, when lex3 is
// set, every three-term subset too — as its own AND search and keeps, for each
// document, the best score any single subset gave it.
//
// The motivation is measured rather than theoretical. For 45 of 53 gold-set
// misses some subset of the same extracted terms already reaches the top 5, so
// ANDing all six destroys information the query already carries — term selection,
// not vocabulary, is the dominant lexical defect.
//
// Max-score rather than RRF, also measured. RRF dilutes badly here (2-term 28%,
// 3-term 11%) because a document appearing in many mediocre sub-rankings outranks
// one placing first in a single precise sub-query. Keeping the best single piece
// of evidence recovers 23 of those 53 at both n=2 and n=3.
//
// What it costs is why it is not the default: on the same gold set it took
// correct rejection from 35% to 0%, because a query that can always find two
// co-occurring words never returns empty.
//
// lex3 (task 4, column `+lex3`) widens the subset set without touching the
// 2-term shape task 1 and task 3.5 were measured under: the inner triple loop
// below runs only when lex3 is true, so with it false this function issues the
// identical sequence of sub-queries it always has. A 3-term subset can surface a
// candidate the 2-term subsets structurally cannot: every document matching a
// triple also matches each of its three pairs, but `runMatch`'s over-fetch
// window is finite, and a document crowded past that window by stronger 2-term
// competitors can still be within it under the far more selective 3-term
// query — that gap, not a ranking preference, is the mechanism. A query under
// three terms has no triple regardless of lex3 and falls through unchanged: the
// bound `l := j + 1; l < len(terms)` is simply never satisfied.
func (x *Index) searchFusion(text string, k int, after, before string, lex3, includeArchived bool, project string, exclude []string) (SearchOutcome, error) {
	out, wonBy, err := x.fusionRanked(text, k, after, before, lex3, includeArchived, project, exclude)
	if err != nil {
		return out, err
	}
	if err := x.fillFusedSnippets(out.Results, wonBy); err != nil {
		return out, err
	}
	return out, nil
}

// fusionRanked is searchFusion's ranking half, without the snippet pass: it
// returns the penalized top k and the subset expression that won each row.
//
// The split is what keeps a hybrid search's cost proportional to what its caller
// asked for. `snippet()` scans the document it is called on looking for match
// positions, so the pass is priced per document snippeted and, within a
// document, by how often the query's terms occur in it — not by how many rows
// were returned, and not by note size. Measured on one 1 MB note with only the
// query changing: 223ms when its two terms occur 7,647 and 296 times, 10ms when
// they occur 3 and 296. searchHybrid reads this arm to rrfDepth (50) because RRF
// needs the ranks, but shows the caller k; snippeting all 50 there cost 6.4s
// against 26ms of ranking on the operator's corpus. Ranking is flat in k — the
// over-fetch window is note.Overfetch regardless — so every bit of that was
// decorative text for rows nobody would see.
func (x *Index) fusionRanked(text string, k int, after, before string, lex3, includeArchived bool, project string, exclude []string) (SearchOutcome, map[string]string, error) {
	terms := dedupeTerms(ftsTokenRe.FindAllString(text, -1))
	if len(terms) < 2 {
		// One term has no two-term subset, and the fused ranking for it is just
		// that term's own. Fall back rather than return nothing.
		return x.andRanked(text, k, after, before, includeArchived, project, exclude)
	}

	out := SearchOutcome{Results: []Result{}}
	limit := note.Overfetch
	if k > limit {
		limit = k
	}

	// Keyed by path: a document is one candidate however many subsets found it.
	// The winning subset rides along so its own expression can highlight the
	// snippet — the evidence that ranked the row is the evidence shown.
	type candidate struct {
		row  Result
		expr string
	}
	best := make(map[string]candidate)
	consider := func(expr string) {
		rows, err := x.runMatch(expr, after, before, limit)
		if err != nil {
			// One subset FTS5 will not accept is not a failed search; the
			// other subsets still carry the query.
			return
		}
		for _, r := range rows {
			if prev, seen := best[r.Path]; !seen || r.Score > prev.row.Score {
				best[r.Path] = candidate{row: r, expr: expr}
			}
		}
	}
	for i := 0; i < len(terms); i++ {
		for j := i + 1; j < len(terms); j++ {
			consider(quoteTerms(terms[i], terms[j]))
			if lex3 {
				for l := j + 1; l < len(terms); l++ {
					consider(quoteTerms(terms[i], terms[j], terms[l]))
				}
			}
		}
	}
	out.Matched = len(best)

	rows := make([]Result, 0, len(best))
	wonBy := make(map[string]string, len(best))
	for path, c := range best {
		rows = append(rows, c.row)
		wonBy[path] = c.expr
	}
	var w walled
	rows, w = x.wallUnserved(rows, includeArchived, exclude)
	out.ArchivedHidden, out.SupersededHidden, out.StagedHidden = w.archived, w.superseded, w.staged
	out.RecallWalled = w.recallExempt
	out.AlwaysLoadHidden = w.alwaysLoad
	out.ExcludedHidden = w.excluded
	// The penalty is a per-document constant, so applying it once after the max
	// gives the same ordering as applying it to every sub-query and maxing those.
	decayLog, decayNow := x.decayClock()
	out.Results = penalizeRankAndDecay(rows, k, decayLog, decayNow,
		note.QueryWantsArtifact(text), project, x.lessonsOf)

	if len(out.Results) == 0 {
		out.Note = "0 results. No two terms of this query appear together in any one note."
	}
	return out, wonBy, nil
}

// rrfDepth is how deep each arm is read before fusion.
//
// Fifty rather than the full over-fetch window because reciprocal rank decays: a
// document at rank 50 contributes 1/110 against rank 1's 1/61, so the rows below
// it cannot change an ordering, and reading them costs a cosine over the whole
// table for nothing. Fifty per arm still leaves up to a hundred distinct
// candidates, which is the pool the cross-encoder rerank draws its top twenty
// from at the next rung.
const rrfDepth = 50

// searchHybrid runs the lexical and dense arms independently and fuses them by
// reciprocal rank.
//
// The two arms fail in different directions, which is the whole reason for
// running both. Lexical finds a note that shares a rare word and misses one that
// says the same thing differently; dense crosses the vocabulary gap and is
// indifferent to exactly the distinctive token a lexical query was built around.
// RRF asks each arm where a document placed rather than how confident it was, so
// neither arm's score scale can drown the other.
//
// Degrading rather than failing is deliberate. Without a query vector — no model
// installed, a child still loading, a crash-looping server — this returns the
// lexical arm and says so in the note. A caller that asked for hybrid and got
// hybrid-minus-one-arm has a worse search; a caller that got an error has none.
func (x *Index) searchHybrid(text string, k int, after, before string, q Query) (SearchOutcome, error) {
	project := q.Project
	// Ranked, not snippeted. This arm is read to rrfDepth for its ranks; the
	// snippet pass runs once at the end, over the k rows that actually survive
	// fusion — see fusionRanked for what snippeting all fifty costs.
	lexical, wonBy, err := x.fusionRanked(text, rrfDepth, after, before, q.Lex3, q.IncludeArchived, project, q.ExcludeProjects)
	if err != nil {
		return lexical, err
	}

	if len(q.Vector) == 0 {
		out := lexical
		if len(out.Results) > k {
			out.Results = out.Results[:k]
		}
		out.Note = joinNotes(out.Note,
			"hybrid was requested but no query vector was available; "+
				"this is the lexical arm alone (check `agentmd status` for the embedder)")
		if err := x.fillFusedSnippets(out.Results, wonBy); err != nil {
			return out, err
		}
		return out, nil
	}

	dense, err := x.VectorSearch(q.Vector, q.EmbedModel, math.MaxInt, after, before)
	if err != nil {
		return lexical, err
	}
	dense = denseWindow(dense, rrfDepth, q.IncludeArchived)
	// The rank penalty is applied inside each arm rather than after fusion. RRF
	// reads positions, so a demotion that lands after the ranks are taken would
	// have no effect at all — the penalized note would already have contributed
	// its rank-1 reciprocal.
	var denseWalls walled
	dense, denseWalls = x.wallUnserved(dense, q.IncludeArchived, q.ExcludeProjects)
	decayLog, decayNow := x.decayClock()
	dense = penalizeRankAndDecay(dense, rrfDepth, decayLog, decayNow,
		note.QueryWantsArtifact(text), project, x.lessonsOf)

	fused := fuseRRF(lexical.Results, dense)
	out := SearchOutcome{Results: fused, Matched: len(fused),
		ArchivedHidden:   lexical.ArchivedHidden + denseWalls.archived,
		SupersededHidden: lexical.SupersededHidden + denseWalls.superseded,
		StagedHidden:     lexical.StagedHidden + denseWalls.staged,
		RecallWalled:     lexical.RecallWalled + denseWalls.recallExempt,
		AlwaysLoadHidden: lexical.AlwaysLoadHidden + denseWalls.alwaysLoad,
		ExcludedHidden:   lexical.ExcludedHidden + denseWalls.excluded}
	if len(out.Results) > k {
		out.Results = out.Results[:k]
	}

	// Snippets come from the lexical arm's own expressions, and are computed here
	// rather than inside that arm so the scan is priced for the k rows the caller
	// receives instead of for all rrfDepth candidates. A note the dense arm found
	// and the lexical arm did not has no matching phrase to highlight — that is
	// what crossing a vocabulary gap means — so it comes back without a snippet
	// rather than with a misleading extract of its opening line.
	//
	// Eligibility is the lexical arm's own returned rows, not every candidate it
	// considered. fusionRanked's wonBy covers all of them — for a broad query that
	// is hundreds — so snippeting straight from it would hand a highlighted extract
	// to a row that matched lexically far below the fusion window and was promoted
	// here by the dense arm, where before this change it came back bare. That may
	// well be the better answer, but it is a change to what gets injected into a
	// prompt, and this is a latency fix; widening the coverage is its own change to
	// propose and score. Restricting to lexical.Results reproduces the previous
	// emitted content exactly.
	eligible := make(map[string]string, len(lexical.Results))
	for _, r := range lexical.Results {
		if expr, ok := wonBy[r.Path]; ok {
			eligible[r.Path] = expr
		}
	}
	if err := x.fillFusedSnippets(out.Results, eligible); err != nil {
		return out, err
	}

	if len(out.Results) == 0 {
		out.Note = "0 results. Neither the lexical nor the dense arm matched anything."
	}
	return out, nil
}

// denseWindow is the best k rows of the dense arm. An archived note takes no
// place in it unless the caller asked for archived notes: wallUnserved drops the
// row next, and a place spent on it is a live note everyday search never
// considers. Embedding the archive's first nineteen notes moved the everyday
// answer to 3 of 79 questions that way (2027-01-01). The archived rows stay in
// the list, so the wall still counts what it hid.
func denseWindow(rows []Result, k int, includeArchived bool) []Result {
	places := 0
	for i, r := range rows {
		if !includeArchived && hasFlag(splitFlags(r.Penalty), note.ClassArchived) {
			continue
		}
		if places == k {
			return rows[:i]
		}
		places++
	}
	return rows
}

// fuseRRF combines ranked lists by reciprocal rank fusion.
//
// Each list contributes 1/(k + rank) per document, ranks being 1-based. A
// document in both lists gets both terms, which is the entire mechanism: agreement
// between two independent retrievers is the signal, and neither list's scores are
// consulted.
//
// The returned rows carry the fused score in Score and the arm's own score in
// RawScore, so a call log shows both what ordered the result and what the
// evidence underneath it was.
func fuseRRF(lists ...[]Result) []Result {
	type acc struct {
		row   Result
		score float64
	}
	byPath := map[string]*acc{}
	order := []string{}
	for _, list := range lists {
		for i, r := range list {
			a, seen := byPath[r.Path]
			if !seen {
				a = &acc{row: r}
				byPath[r.Path] = a
				order = append(order, r.Path)
			}
			a.score += 1 / float64(rrfK+i+1)
		}
	}
	out := make([]Result, 0, len(order))
	for _, p := range order {
		a := byPath[p]
		a.row.RawScore = a.row.Score
		a.row.Score = a.score
		out = append(out, a.row)
	}
	// Ties broken by path so the ordering is total and a re-run is identical —
	// RRF produces exact ties routinely, since two documents at the same rank in
	// the same single list get the same score.
	sort.SliceStable(out, func(i, j int) bool {
		if out[i].Score != out[j].Score {
			return out[i].Score > out[j].Score
		}
		return out[i].Path < out[j].Path
	})
	return out
}

func joinNotes(a, b string) string {
	switch {
	case a == "":
		return b
	case b == "":
		return a
	}
	return a + "; " + b
}

// fillFusedSnippets highlights each surviving row under the subset that won it,
// grouped so the cost is one query per distinct winning subset rather than one
// per row.
func (x *Index) fillFusedSnippets(rows []Result, wonBy map[string]string) error {
	byExpr := make(map[string][]Result)
	for _, r := range rows {
		expr := wonBy[r.Path]
		byExpr[expr] = append(byExpr[expr], r)
	}
	snippets := make(map[string]string, len(rows))
	for expr, group := range byExpr {
		if err := x.fillSnippets(expr, group); err != nil {
			return err
		}
		for _, r := range group {
			if r.Snippet != "" {
				snippets[r.Path] = r.Snippet
			}
		}
	}
	for i := range rows {
		rows[i].Snippet = snippets[rows[i].Path]
	}
	return nil
}

// quoteTerms quotes each term and joins with a space — FTS5's implicit AND —
// so a 2-term and a 3-term subset build their match expression the same way.
func quoteTerms(terms ...string) string {
	quoted := make([]string, len(terms))
	for i, t := range terms {
		quoted[i] = `"` + t + `"`
	}
	return strings.Join(quoted, " ")
}

// dedupeTerms drops repeats while keeping first-seen order, so a query saying the
// same word twice does not pay for a subset pairing it with itself.
func dedupeTerms(terms []string) []string {
	seen := make(map[string]bool, len(terms))
	out := make([]string, 0, len(terms))
	for _, t := range terms {
		key := strings.ToLower(t)
		if seen[key] {
			continue
		}
		seen[key] = true
		out = append(out, t)
	}
	return out
}

// match runs the query, retrying a syntax error with its terms quoted. It
// returns the rows, the match expression FTS5 accepted, and any note for the
// driver. The expression comes back because the snippet pass has to re-issue it.
func (x *Index) match(text, after, before string, limit int) ([]Result, string, string, error) {
	rows, err := x.runMatch(text, after, before, limit)
	if err == nil {
		return rows, text, "", nil
	}
	// A query carrying punctuation FTS5 reads as an operator is a syntax error,
	// not a miss. Re-issue it with every token quoted and the implicit AND
	// preserved — widening it to OR here would quietly reintroduce the rewrite
	// the measurement rejected, on exactly the queries hardest to reason about.
	sanitized := sanitizeQuery(text)
	if sanitized == "" {
		return nil, "", "query contained no searchable terms", nil
	}
	rows, retryErr := x.runMatch(sanitized, after, before, limit)
	if retryErr != nil {
		return nil, "", "", fmt.Errorf("search failed: %w", retryErr)
	}
	return rows, sanitized, fmt.Sprintf(
		"query was not valid FTS5 syntax; searched for its quoted terms instead (%s)",
		sanitized), nil
}

func (x *Index) runMatch(match, after, before string, limit int) ([]Result, error) {
	x.mu.Lock()
	defer x.mu.Unlock()

	// No snippet() here. It belongs to the k rows that survive the re-rank, not
	// to the whole over-fetch window — see Search.
	sql := fmt.Sprintf(`
		SELECT m.id, m.path,
		       bm25(docs, %v, %v, %v, %v) AS s,
		       m.flags, m.captured, m.captured_src, m.updated, m.created, m.project
		FROM docs JOIN docmeta m ON m.id = docs.rowid
		WHERE docs MATCH ?
		  AND (? = '' OR m.captured >= ?)
		  AND (? = '' OR m.captured <  ?)
		ORDER BY s
		LIMIT ?`,
		weightPath, weightTitle, weightMeta, weightBody)

	rows, err := x.db.Query(sql, match, after, after, before, before, limit)
	if err != nil {
		return nil, err
	}
	defer rows.Close()

	var out []Result
	for rows.Next() {
		var r Result
		var bm float64
		var flags, captured, capturedSrc, updated, created string
		if err := rows.Scan(&r.rowid, &r.Path, &bm, &flags, &captured, &capturedSrc,
			&updated, &created, &r.project); err != nil {
			return nil, err
		}
		r.Score = -bm
		r.Penalty = flags
		r.Captured = captured
		r.CapturedSource = capturedSrc
		r.Updated = updated
		r.Created = created
		out = append(out, r)
	}
	return out, rows.Err()
}

// fillSnippets computes the highlighted extract for exactly the rows handed to
// it, keyed by rowid, and writes it into them.
//
// The rowid list is what keeps this cheap: FTS5 seeks straight to those
// documents inside the doclist the match expression already defines, so the
// scan is priced for k documents rather than for the over-fetch window. The
// expression must be the one that produced the rows — snippet() highlights the
// phrases of the query it is run under.
//
// A row whose note was deleted or re-indexed between the two queries comes back
// without a snippet rather than failing the search. The window is microseconds
// wide, the field is decorative, and a note that just changed has no snippet
// worth insisting on.
func (x *Index) fillSnippets(match string, rows []Result) error {
	if match == "" || len(rows) == 0 {
		return nil
	}

	x.mu.Lock()
	defer x.mu.Unlock()

	args := make([]any, 0, len(rows)+1)
	args = append(args, match)
	holders := make([]string, len(rows))
	for i := range rows {
		holders[i] = "?"
		args = append(args, rows[i].rowid)
	}
	sql := fmt.Sprintf(
		`SELECT docs.rowid, snippet(docs, %d, '[', ']', ' … ', 24)
		 FROM docs WHERE docs MATCH ? AND docs.rowid IN (%s)`,
		bodyColumn, strings.Join(holders, ","))

	found, err := x.db.Query(sql, args...)
	if err != nil {
		return err
	}
	defer found.Close()

	byID := make(map[int64]string, len(rows))
	for found.Next() {
		var id int64
		var snippet string
		if err := found.Scan(&id, &snippet); err != nil {
			return err
		}
		byID[id] = snippet
	}
	if err := found.Err(); err != nil {
		return err
	}
	for i := range rows {
		rows[i].Snippet = strings.Join(strings.Fields(byID[rows[i].rowid]), " ")
	}
	x.snippetedDocs += int64(len(rows))
	return nil
}

// redactRows takes a stray key out of the security note's row, as the loader does
// before it sends the note. That row has no snippet: a snippet can cut a key in
// two, and half a key no longer looks like one.
func redactRows(rows []Result) {
	for i := range rows {
		if r := &rows[i]; alwaysload.IsSecurityNote(r.Path) {
			r.Title, r.Summary, r.Snippet = alwaysload.RedactKeys(r.Title), alwaysload.RedactKeys(r.Summary), ""
		}
	}
}

func splitFlags(s string) []string {
	if s == "" {
		return nil
	}
	return strings.Split(s, ",")
}

// sanitizeQuery quotes every token so nothing in it can be read as an operator,
// and joins with spaces, which is FTS5's implicit AND. Same semantics, no syntax
// error.
func sanitizeQuery(q string) string {
	tokens := ftsTokenRe.FindAllString(q, -1)
	if len(tokens) == 0 {
		return ""
	}
	quoted := make([]string, len(tokens))
	for i, t := range tokens {
		quoted[i] = `"` + t + `"`
	}
	return strings.Join(quoted, " ")
}

var boundLayouts = []string{
	time.RFC3339,
	"2006-01-02T15:04:05",
	"2006-01-02 15:04:05",
	"2006-01-02T15:04",
	"2006-01-02",
}

// normalizeBound turns a caller's date into the stored format, so the comparison
// is a plain indexed string range. A bare date means midnight UTC: `after` is
// inclusive of that day, `before` is exclusive of it.
func normalizeBound(s string) (string, error) {
	s = strings.TrimSpace(s)
	if s == "" {
		return "", nil
	}
	for _, layout := range boundLayouts {
		if t, err := time.Parse(layout, s); err == nil {
			return t.UTC().Format(capturedFormat), nil
		}
	}
	return "", fmt.Errorf("%q is not a date I can read; use YYYY-MM-DD or RFC3339", s)
}

// withoutFlag returns flags with one class removed, leaving the input untouched.
// The row keeps its recorded Penalty either way, so a lifted note still reports
// what class it is — the lift changes its rank, not its identity.
// wallUnserved removes the rows whose note has left everyday search —
// `lifecycle: archived` and `lifecycle: superseded`, the contract's two
// visibility states — unless the caller asked for them by name. It runs on
// the over-fetch window, before the penalty, so the k rows that come back are
// the best *admissible* rows rather than a top k with holes in it.
//
// This is the one place in the ranking path that drops a row, and the reason
// it is allowed to is that it is not a classifier judgement. Every class above
// is the daemon's opinion about a note's shape, and an opinion may only demote
// — the amputation that left recall dead for four months was a filter acting
// on one. `archived` is the operator's own decision about one note, taken
// through the confirm lane; `superseded` is a writer's statement that a named
// successor exists (`superseded_by:`) — both reversible by editing the same
// field; the note stays on disk and in this index, cold rather than gone, and
// comes back to any query that sets IncludeArchived (the contract's "explicit
// archive query"). The counts of what was walled ride on the outcome so the
// absence is visible in the call log.
func (x *Index) wallUnserved(rows []Result, include bool, exclude []string) ([]Result, walled) {
	var w walled
	// The contract's `recall_exempt_areas`, first and unconditionally. Every
	// other wall here is a state a caller may lift by asking; this one is a
	// path rule the caller has no flag for, and `include` does not reach it.
	//
	// The index should hold no such row at all — the walk refuses them and the
	// reconcile drops the ones it finds. This is the second reader, for the gap
	// between the contract naming an area and the next reconcile removing what
	// it already indexed: on the night the wall lands, the rows are still there.
	//
	// A file the loader sends whole is dropped in the same pass and for a
	// different reason: not that the corpus may not hold it, but that the
	// session already has it, so a hit on it is a second copy of something in
	// the window. `include` does not reach this one either: an explicit archive
	// query is a request for cold notes, not a request to be told twice.
	// Unlike the wall above, the rows are *in* the index on purpose, so this is
	// the only reader that removes them.
	//
	// The session's recall_excludes rule is the same kind of wall as the first:
	// a rule the caller has no flag for, so `include` does not reach it either.
	kept := make([]Result, 0, len(rows))
	for _, r := range rows {
		if projectbind.NoteExcluded(r.Path, r.project, exclude) {
			w.excluded++
			continue
		}
		if note.InRecallExemptArea(r.Path) {
			w.recallExempt++
			continue
		}
		if SentWhole(x.vault, r.Path) {
			w.alwaysLoad++
			continue
		}
		kept = append(kept, r)
	}
	rows = kept
	if include {
		return rows, w
	}
	kept = make([]Result, 0, len(rows))
	for _, r := range rows {
		flags := splitFlags(r.Penalty)
		if hasFlag(flags, note.ClassArchived) {
			w.archived++
			continue
		}
		if hasFlag(flags, note.ClassSuperseded) {
			w.superseded++
			continue
		}
		if hasFlag(flags, note.ClassIngestStaged) {
			w.staged++
			continue
		}
		kept = append(kept, r)
	}
	return kept, w
}

// SentWhole is whether every session is already sent this file whole: it sits in
// one of the contract's `always_load_areas`, and the loader's own rule says it
// goes whole on every host. A search does not know its host, so a note that one
// host is sent only a part of stays findable on all of them.
func SentWhole(vault, rel string) bool {
	return note.InAlwaysLoadArea(rel) &&
		alwaysload.FileWholeEverywhere(filepath.Join(vault, filepath.FromSlash(rel)))
}

// walled counts what each wall removed from one over-fetch window, so an
// absence is visible in the call log rather than silent. It never leaves this
// package: nothing outside reads these, and a count of matches inside a walled
// area is not something to hand a model.
type walled struct {
	archived     int
	superseded   int
	staged       int
	recallExempt int
	alwaysLoad   int
	excluded     int
}

// WithoutExcluded drops the rows of the projects in `exclude`, for a row that
// reached the results without passing through wallUnserved: the named-entity
// page, and a CLI rerank that puts it back.
func WithoutExcluded(rows []Result, exclude []string) []Result {
	if len(exclude) == 0 {
		return rows
	}
	kept := make([]Result, 0, len(rows))
	for _, r := range rows {
		if !projectbind.NoteExcluded(r.Path, r.project, exclude) {
			kept = append(kept, r)
		}
	}
	return kept
}

func hasFlag(flags []string, want string) bool {
	for _, f := range flags {
		if f == want {
			return true
		}
	}
	return false
}

func withoutFlag(flags []string, drop string) []string {
	out := make([]string, 0, len(flags))
	for _, f := range flags {
		if f != drop {
			out = append(out, f)
		}
	}
	return out
}
