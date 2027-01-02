package note

import (
	"strings"
)

// The rank-penalty classifier.
//
// 3,413 of this vault's 8,700 notes are miner fragments: a truncated sentence
// clipped out of a session transcript, wrapped in frontmatter, and written as its
// own file. They carry the operator's vocabulary because they are quotations of
// it, which is exactly why they rank — they compete on every query and win on
// some. Demoting them is worth +3.75 points of R@5 at p = 0.0195, measured over
// six replicates per arm against a frozen corpus snapshot.
//
// Demote, never exclude. A note that cannot be returned at all cannot be
// returned when it is the only answer, and a filter that silently removed a
// class of results is the mechanism that left recall dead for four months.
// Everything here produces a multiplier; nothing here drops a row.
const (
	ClassFragment = "fragment"
	// ClassFragmentPromoted is a fragment-shaped note that filing already
	// promoted. It is classified so the demotion decision stays visible, and
	// carries no weight so the shape rule does not fire on it — see Weights.
	ClassFragmentPromoted = "fragment-promoted"
	ClassStatus           = "status"
	ClassStaging          = "staging"
	// ClassSpace is a note in a space the operator has asked to be dampened on
	// ordinary questions — today that is `Personal/`.
	//
	// This replaces a directory boundary, and the replacement is the point. Recall
	// used to restrict itself to the memory root, which cured a real leak by
	// amputation: 13% of top-5 results across 20 prompts fell outside `Agent/`,
	// and "what should I work on next" returned two Church notes. But an
	// invisible space is how this vault lost 9,786 notes once already, and a note
	// that cannot be returned at all cannot be returned when it is the only
	// answer.
	//
	// Dampening cures the same leak without the amputation. A strong distinctive
	// match still clears the multiplier; a weak cosine neighbour does not.
	ClassSpace = "space"
	// ClassDurable marks a note that never ages. Like ClassFragmentPromoted it
	// carries no weight — it is not a penalty, it is the record of a decision,
	// and decay reads it where the weights do not.
	//
	// Computed here rather than at search time for the same reason every other
	// class is: the four routes into it read frontmatter and the path, and
	// re-deriving them per row per query would put a substring scan on the hot
	// path to answer a question the index already knows. The cost is the same one
	// spaces pay — changing what is durable does nothing until the affected notes
	// are reindexed.
	ClassDurable = "durable"
	// ClassArtifact is a note that records a moment rather than stating
	// something durable — session exhaust, a distilled meeting, a one-off
	// observation. It is dampened on a general question and undampened when the
	// question asks for that shape.
	//
	// Set only when the note says `altitude: artifact` in so many words. The
	// design makes `artifact` the *default* so that `canonical` has to be earned,
	// and that default belongs in enrichment, which assigns the field — not here,
	// as a fallback for its absence. The difference matters right now: no note in
	// this corpus carries `altitude` yet, and a ranker that treated every one of
	// them as an artifact would apply a multiplier to every row. That is not the
	// no-op it looks like, because the negative-IDF clamp below only fires on rows
	// whose score went negative, so a uniform multiplier reorders exactly the
	// rows it should leave alone.
	ClassArtifact = "artifact"
	// ClassDormant, ClassArchived and ClassSuperseded are the lifecycle axis
	// read as a demotion — `lifecycle: dormant | archived | superseded` in so
	// many words (filing v2 part 6). The contract's fourth value, `pinned`,
	// earns ClassDurable instead (see isDurable): it is not a penalty, it is
	// the exemption. The fifth, `active`, is the default and carries nothing.
	//
	// `archived` is demoted here and *walled* in search: the contract says an
	// archived memory leaves everyday search while staying on disk and
	// answering an explicit archive query, and the wall is where that query
	// is honoured — see index.wallArchived for why the wall is not this
	// classifier's business.
	ClassDormant    = "lifecycle-dormant"
	ClassArchived   = "lifecycle-archived"
	ClassSuperseded = "lifecycle-superseded"
	// ClassIngestStaged is a unit the ingest sweep has fetched and not yet
	// promoted: raw external text sitting in the vault, waiting for a review
	// window to pass. It is not a memory and answering a question with one
	// would be answering with a web page somebody's link happened to point at.
	//
	// The Python recall path has never served it — `_UNSERVED_STATUSES` in
	// recall.py — and this is the Go arm agreeing. Two halves of one system
	// disagreeing about what is servable is the shape that produced the
	// four-month recall amputation, and the disagreement is worse when it is
	// the *permissive* half that is silent.
	ClassIngestStaged = "ingest-staged"
	// ClassArchiveClass is a note in a directory that means the work there is
	// finished: the memory archive, a project's `completed/` folder, a finished
	// project, the operator's own `_Archive`. Kept in the index and penalized
	// rather than walled, so a closed task's outcome is still findable and never
	// outranks a live one. Earned by where the note sits — see ArchiveSegments —
	// not by anything it says.
	ClassArchiveClass = "archive-class"
	// ClassLowImportance is a note whose `importance` sits at or below the
	// contract's `importance_dampen_at_or_below`. The contract's own rubric is
	// what this reads: importance only ranks, and the low end of it is residue
	// and moments that decide nothing.
	//
	// Set at index time like every other class here, which means changing the
	// threshold is a reindex rather than a restart — the same cost spaces pay.
	ClassLowImportance = "low-importance"
	// The project-activity bands. A record ranks with its project's activity as
	// a multiplier: 1.0 when the project was worked in the last thirty days
	// (no flag at all), 0.7 inside ninety, 0.5 inside a year, 0.3 beyond.
	//
	// Three classes rather than a number on the row, because a weight here is a
	// class and the classes are what the index stores. Which band a project is
	// in is the night's reading; how much each band costs is fixed here, like
	// every other weight.
	ClassProjectQuiet   = "project-quiet"
	ClassProjectQuieter = "project-quieter"
	ClassProjectCold    = "project-cold"
	// ClassConsolidated is a note whose `consolidated_into` names the lessons
	// the weekly crystallize phase wrote from it. The sources that taught a
	// lesson must not crowd the lesson out of recall (agentm-vault § Lifecycle
	// per space, "a lesson outranks what taught it"), so the stamp drops them
	// to the same 0.30 a demotion to `dormant` gives — but only in a candidate
	// list that also holds one of those lessons (task 182 step 3; the ranker
	// reads the lessons at query time, see index.penalizeRankAndDecay). Where
	// no lesson answers the query the card keeps its rank, so a query naming
	// the specific case still reaches it.
	ClassConsolidated = "consolidated"
	// ClassCompleted is the name this class went by before it covered the
	// archive family, when it meant a project's `completed/` folder alone. No
	// classifier writes it any more; it is still weighted because index rows
	// written before the rename carry it until the next reindex, and an unlisted
	// class multiplies by 1.0 — so dropping the entry would rank every
	// not-yet-reindexed completed record *up* for the length of the gap.
	ClassCompleted = "completed"
)

// Weights are applied multiplicatively to the BM25 score.
//
// These values are not taste, and they are deliberately not configurable. A
// 125-point sweep over [0.02, 1.0] per class produced exactly four distinct
// outcomes, and every setting at or below 0.6 ranked identically — weight 0.6 and
// weight 0.02 are the same ranking. Strength is not a parameter; only whether a
// class is penalized at all. A config surface here would be a surface with
// nothing behind it.
//
// ClassFragmentPromoted is absent on purpose, and its absence is the status gate:
// an unlisted class multiplies by 1.0, so a fragment-shaped note that filing
// already promoted keeps its score. That spares 1,288 notes — including 229 of
// the 232 in personal/preferences/, which the promotion pipeline promoted
// verbatim and which therefore look mined but are filed — for a measured cost of
// 0.000 hit@5 and 0.001 MRR. Filing is the signal that overrides the miner's
// fingerprint.
var Weights = map[string]float64{
	ClassFragment: 0.30,
	ClassStatus:   0.60,
	ClassStaging:  0.30,
	// Same 0.30 as the other demoted classes, and for the reason the comment
	// above gives rather than by analogy: the sweep found every setting at or
	// below 0.6 ranks identically, so this number is not a tuning knob and there
	// is nothing to gain by picking a different one.
	ClassSpace: 0.30,
	// Reached only by a query that lifted the wall by name. Same 0.30 as every
	// other demoted class: a lifted row is present and last, not promoted by
	// having been asked for.
	ClassIngestStaged: 0.30,
	// Also 0.30, same reasoning. Note that this is the *dampened* case only — a
	// canonical note carries no flag and so multiplies by 1.0, which is how the
	// design's "canonical gets a flat lift" is expressed without any multiplier
	// above 1.0. Nothing here may exceed 1.0: the clamp below assumes a penalty
	// can only lower a score, and a genuine boost would make a negative-IDF row
	// rank higher for being penalized.
	ClassArtifact: 0.30,
	// The lifecycle axis, same 0.30 and the same finding: the sweep showed that
	// strength is not the knob, so the design's "demotion curve parameters" are
	// not a weight here. The knob is *which* states are penalized, and that
	// list is the contract's (`lifecycle:` in storage-rules); the schedule that
	// moves a note along the axis is the dreaming layer's, not the ranker's.
	// `superseded` gets the same treatment status `superseded` already has —
	// the successor answers, the predecessor is still findable.
	ClassDormant:    0.30,
	ClassSuperseded: 0.30,
	// An archived note is reached only by a caller who asked for archived notes,
	// since everyday search leaves it out (index.wallUnserved), so it takes the
	// one light demotion finished work takes and not the 0.30. At 0.30 an archived
	// note searched for by its own full title made the first five once in nineteen
	// (2027-01-01). The ranker charges it this alone: see penalizeRankAndDecay.
	ClassArchived: 0.95,
	// Finished work, by its path — the memory archive, a project's `completed/`,
	// the operator's own `_Archive`. 0.95, not the 0.30 the other demoted classes
	// share, and that is the one place this class differs: it is the one class
	// whose notes are routinely the right answer. A question about a finished
	// design is answered by the note under `completed/`, and at 0.30 that note
	// ranked 16th to 137th (R@5 0.015 on the v6 set); at 0.95 it ranks with the
	// live work (R@5 0.803) and still loses a close call to a live note. The sweep
	// of 2026-12-18 (task 236) is in the Vault design's amendment log. Kept equal
	// to `_ARCHIVE_DEMOTION` in recall.py by scripts/test_archive_demotion_parity.py.
	ClassArchiveClass: 0.95,
	// The retired spelling of the line above, weighted identically so index rows
	// written before the rename rank the same until the next reindex re-derives
	// their flags.
	ClassCompleted: 0.95,
	// A note the operator has marked as saying little — `importance` at or below
	// the contract's `importance_dampen_at_or_below`. The rubric calls 1 residue
	// and 2-3 the record of a moment that decides nothing, and this is where that
	// reading reaches the ranker.
	//
	// 0.80 rather than 0.30, and that is the whole claim: low importance is not a
	// wall. The note still answers a question that names it, a little lower than
	// its neighbours. A note carrying no `importance` at all earns no flag here —
	// absent is not the same claim as low, and the corpus is mostly absent.
	ClassLowImportance: 0.80,
	// The activity bands, and the one place in this table whose numbers are not
	// the sweep's 0.30: the design sets them, and they are a gradient rather
	// than a wall because a quiet project is still the operator's work.
	ClassProjectQuiet:   0.70,
	ClassProjectQuieter: 0.50,
	ClassProjectCold:    0.30,
	// A source whose lesson has been written, beside that lesson. The sweep's
	// 0.30, and the design asks for exactly that number: "the source ranks at
	// x0.30, the same demotion `dormant` gives".
	ClassConsolidated: 0.30,
}

// ProjectMismatch is what a note earns when a query names the session's project
// and the note's own `project:` names another one, or none (agentm-vault §
// Projects and tasks: a modest boost for the session's own cards, "on the
// dampen mechanism the ranker already has"). The lift is spelled as a mild
// dampening of everything else because nothing in Weights may exceed 1.0 — the
// clamp in penalizeRankAndDecay assumes it — so a matching card ranks 1.25x an
// equal unmatched one. Mild on purpose: the sweep above found every weight at
// or below 0.6 ranks like a wall, and a project is not a wall.
const ProjectMismatch = 0.80

// ArchiveSegments are the directory names that mean "the work here is
// finished", in every space. One class for the three names, on the design's
// ruling: the memory archive holds what has been retired from use and a
// project's `completed/` holds finished work that is still true — two words for
// two meanings, one ranker rule for both.
//
// Matched at any depth, because the three names do not sit at one. The memory
// archive is `agent/archive/memory/<class>/`; a finished project is
// `projects/completed/<slug>/`; a project's own finished work is
// `projects/<slug>/completed/`; the operator's own is `personal/Home/_Archive/`.
// Surveyed against the live vault before the rule was written this way: nine
// directories carry one of these names and every one of them is archival.
//
// The Python arm holds the same three names and a parity test drives one table
// through both, because the alternative to duplicating a three-item list across
// two languages is a subprocess per note for a string comparison.
var ArchiveSegments = []string{"archive", "_archive", "completed"}

// pathClassFlags returns the class `rel` earns from where it sits rather than
// from what it says. Directories only: a file that happens to carry a segment's
// name earns nothing, so `research/completed-work.md` is a note about finished
// work rather than a finished note.
//
// One flag at most. A path that is archival twice over —
// `projects/completed/blog/drafts/_archive/x.md` — is not twice as finished, and
// compounding 0.30 into 0.09 would put it below the floor of the decay curve for
// the sake of a folder name appearing twice.
func pathClassFlags(rel string) []string {
	parts := strings.Split(strings.ReplaceAll(rel, "\\", "/"), "/")
	if len(parts) < 2 {
		return nil
	}
	for _, seg := range parts[:len(parts)-1] {
		for _, want := range ArchiveSegments {
			if strings.EqualFold(seg, want) {
				return []string{ClassArchiveClass}
			}
		}
	}
	return nil
}

// Overfetch is how deep to look before re-ranking. A penalty can only promote a
// note the first fetch actually saw, so the window has to be wide enough that a
// real note buried under a wall of fragments can climb into the top five. 200 is
// ~2.3% of the corpus and costs under a millisecond; re-ranking k alone would
// make the penalty a no-op, since re-sorting five rows cannot introduce a sixth.
const Overfetch = 200

// fragmentOpeners are the miner's stock lead-ins. Catches 3,413 notes.
var fragmentOpeners = []string{
	"User stated:",
	"Fix observed:",
	"User corrected the agent:",
}

// penalizedStatuses mean "not filed yet" or "no longer true". The rescope design
// names `unfiled`; the current corpus predates that vocabulary and spells the
// same condition `inbox`, so both are listed.
var penalizedStatuses = map[string]bool{
	"unfiled": true, "inbox": true, "superseded": true, "expired": true,
}

// promotedStatuses mean a human or dreaming looked at this note and kept it.
var promotedStatuses = map[string]bool{
	"active": true, "filed": true, "final": true, "promoted": true,
	"done": true, "ratified": true, "rendered": true,
}

// fragmentSlugDirs are where a mid-word slug is evidence of a fragment. Both
// directories were filled by the same miner, and a note whose filename starts
// partway into a word ("rver-s-vault-hardwiring-can-t-1") was cut out of a
// longer sentence. This signal contributes 32 files — a rounding error,
// implemented for completeness rather than for effect.
var fragmentSlugDirs = map[string]bool{
	"personal/idea": true, "personal/fix": true,
}

var ellipsisOpeners = []string{"...", "…"}

// realShortWords are short words that legitimately start a slug, so a real note
// is not read as a truncation just for beginning with one.
var realShortWords = func() map[string]bool {
	const list = `
a an and the of to in on at by for is it as or no not new old all one two six
add api cli fix log run see set use web why how who has had was are can may
day end few far git job key lab map max min net now off out own pdf per put
raw ref sdk sql ssh sum tag ten tip top ui url v1 v2 v3 v4 v5 v6 v7 v8 yes
also auto back base best both call case chat code copy core cost data date
docs done down draft drop each edit else even fail file find flag flow form
free from full gate give gold good half hand hard have head help here hold
hook host idea into join jump just keep kind know last left less line link
list live load lock long look loop main make many mark menu mode more most
move much must name need next node note only open over page part pass past
path plan play plus pull push read real repo rest role room root rule runs
safe same save scan seed seem self send sent ship show side sign site size
skip slow slug some sort spec stay step stop such sure sync take task team
tell term test text than that them then they this thus time tool turn type
unit upon used user very view wait walk want ways week well what when will
with word work wrap year your zero`
	m := map[string]bool{}
	for _, w := range strings.Fields(list) {
		m[w] = true
	}
	return m
}()

// looksTruncatedSlug reports whether a slug appears to start partway into a word.
//
// Deliberately conservative: it fires on a short leading segment that is not a
// real short word, which catches `mber-…`, `rver-…`, `ps-…` and leaves
// `read-multi-agent-collective-memory-vault` alone. It cannot catch every case
// without a dictionary and does not need to.
func looksTruncatedSlug(stem string) bool {
	first := stem
	if i := strings.Index(stem, "-"); i >= 0 {
		first = stem[:i]
	}
	first = strings.ToLower(first)
	if first == "" {
		return false
	}
	if isAllDigits(first) {
		return true
	}
	return len(first) <= 4 && !realShortWords[first]
}

func isAllDigits(s string) bool {
	for _, r := range s {
		if r < '0' || r > '9' {
			return false
		}
	}
	return len(s) > 0
}

// classify returns the rank-penalty classes a note falls into. Classes are
// independent and a note can carry several.
//
//	fragment  — a miner artifact, detected three ways because no single signal
//	            covers the population: a stock lead-in in the body (3,413), a
//	            `mining_confidence` key in the frontmatter which only the miner
//	            writes (5,741), or a mid-word slug in a miner-filled directory
//	            (the remaining 32).
//	status    — frontmatter status is unfiled/inbox/superseded/expired.
//	staging   — a dream-staging proposal. It earns a class because each proposal
//	            quotes the full text of the two notes it is about, so it is a
//	            fragment counted twice.
//	lifecycle-dormant / -archived / -superseded
//	          — the contract's aging axis, `lifecycle:` read as a demotion.
//	            `pinned` lands in `durable` (never ages); `active` is silent.
//
// `body` must already have leading whitespace trimmed.
func classify(rel, head, body, status, lifecycle string, importance int, importanceSet bool) []string {
	var flags []string

	if inDampenedSpace(rel) {
		flags = append(flags, ClassSpace)
	}

	// Where the note sits: the archive family, in every space (ArchiveSegments).
	flags = append(flags, pathClassFlags(rel)...)

	// What the operator said it is worth. Absent earns nothing.
	if importanceSet && isLowImportance(importance) {
		flags = append(flags, ClassLowImportance)
	}

	// How much the project a record belongs to is being worked is not a class
	// any more (task 182 step 4). Stamped here, it froze the band the night read
	// when the note was last indexed: a project that came back to life kept its
	// records at ×0.5 until each one happened to be indexed again. The ranker
	// applies ProjectActivityOf at query time instead, from the current reading.

	if isDurable(rel, head) {
		flags = append(flags, ClassDurable)
	}

	// The lesson this note taught, once one has been written. Read from the
	// head because it is nothing the note parser has a field for: it is a
	// relation, like `superseded_by`, and the only thing the ranker needs to
	// know is whether it is there.
	if consolidatedRe.MatchString(head) {
		flags = append(flags, ClassConsolidated)
	}

	// The lifecycle axis. Read from the parsed value rather than the head so
	// the parser's one reading (quotes, case) is the reading everywhere.
	switch lifecycle {
	case "dormant":
		flags = append(flags, ClassDormant)
	case "archived":
		flags = append(flags, ClassArchived)
	case "superseded":
		flags = append(flags, ClassSuperseded)
	}

	if m := altitudeRe.FindStringSubmatch(head); altitudeDampening.Load() && m != nil {
		if strings.ToLower(strings.Trim(strings.TrimSpace(m[1]), `'"`)) == ClassArtifact {
			flags = append(flags, ClassArtifact)
		}
	}

	shaped := false
	for _, opener := range fragmentOpeners {
		if strings.HasPrefix(body, opener) {
			shaped = true
			break
		}
	}
	if !shaped && miningRe.MatchString(head) {
		shaped = true
	}
	if !shaped {
		dir, file := splitRel(rel)
		if fragmentSlugDirs[dir] {
			shaped = looksTruncatedSlug(strings.TrimSuffix(file, ".md"))
			if !shaped {
				for _, o := range ellipsisOpeners {
					if strings.HasPrefix(body, o) {
						shaped = true
						break
					}
				}
			}
		}
	}

	// The shape rule splits on whether filing has already passed judgement, and
	// both halves are recorded so a demotion is visible in the result rather
	// than inferred from a number moving.
	if shaped {
		if promotedStatuses[status] {
			flags = append(flags, ClassFragmentPromoted)
		} else {
			flags = append(flags, ClassFragment)
		}
	}

	if penalizedStatuses[status] {
		flags = append(flags, ClassStatus)
	}

	// The sweep's own status, read literally. It is not in penalizedStatuses
	// because a demotion is not what this needs: a staged unit is walled, and
	// a wall and a weight are different answers.
	if status == "ingest_staged" {
		flags = append(flags, ClassIngestStaged)
	}

	if strings.HasPrefix(rel, "_dream-staging/") &&
		(strings.HasSuffix(rel, ".proposal.md") || proposalRe.MatchString(body)) {
		flags = append(flags, ClassStaging)
	}

	return flags
}

// Signals reports which of the three fragment detectors fire for a note,
// independently of one another and of the status gate.
//
// It exists so the drift-check command can report per-signal counts against the
// figures in the measurement report — 3,413 lead-ins, 5,741 mining_confidence, 32
// slugs — without reimplementing the detection. The first version of that command
// counted with a substring search instead, and produced numbers that looked
// plausible and were wrong by thousands. Detection has exactly one implementation
// and this is how it is read.
type Signals struct {
	LeadIn           bool
	MiningConfidence bool
	TruncatedSlug    bool
}

// Any reports whether the note is fragment-shaped by any signal.
func (s Signals) Any() bool {
	return s.LeadIn || s.MiningConfidence || s.TruncatedSlug
}

// DetectSignals runs the three fragment detectors over a raw note.
func DetectSignals(rel, raw string) Signals {
	head, body := splitFrontmatter(raw)
	body = strings.TrimLeft(body, " \t\r\n")

	var s Signals
	for _, opener := range fragmentOpeners {
		if strings.HasPrefix(body, opener) {
			s.LeadIn = true
			break
		}
	}
	s.MiningConfidence = miningRe.MatchString(head)

	dir, file := splitRel(rel)
	if fragmentSlugDirs[dir] {
		if looksTruncatedSlug(strings.TrimSuffix(file, ".md")) {
			s.TruncatedSlug = true
		} else {
			for _, o := range ellipsisOpeners {
				if strings.HasPrefix(body, o) {
					s.TruncatedSlug = true
					break
				}
			}
		}
	}
	return s
}

func splitFrontmatter(raw string) (head, body string) {
	if m := frontmatterRe.FindStringSubmatchIndex(raw); m != nil {
		return raw[m[2]:m[3]], raw[m[1]:]
	}
	return "", raw
}

func splitRel(rel string) (dir, file string) {
	if i := strings.LastIndex(rel, "/"); i >= 0 {
		return rel[:i], rel[i+1:]
	}
	return "", rel
}

// Multiplier compounds the per-class weights a note's flags earn, and returns
// 1.0 when nothing applies.
//
// Multiplicative rather than additive so the classes compose without any one of
// them being able to zero a score out: a note that is both a fragment and
// unfiled is demoted twice and still ranked.
func Multiplier(flags []string) float64 {
	m := 1.0
	for _, f := range flags {
		if w, ok := Weights[f]; ok {
			m *= w
		}
	}
	return m
}

// durableKinds are the record kinds that never age.
//
// One value, because one is what the corpus actually distinguishes. The whole
// worth of a failure incident is being there on the one day, years later, when
// the same failure recurs — the case where a decay curve is exactly wrong.
var durableKinds = map[string]bool{"failure-incident": true}

// isDurable reports whether a note is exempt from ageing, by any of the five
// routes: the contract's own word for it, `lifecycle: pinned` (filing v2 part
// 6 — "pinned never decays"), and the four ported from
// `lifecycle.is_decay_exempt` and its caller.
//
// Two of them are proxies rather than direct statements, and deliberately so.
// There is no `kind: decision` in this corpus — the operator's ADRs retired into
// living-design amendment logs — so architecture decisions are recognised by the
// `decisions/` directory they have always lived in. And a space the filing
// contract does not govern is exempt wholesale: decay models a *memory* going
// cold because nobody has needed it, and those are documents. A 2016 lesson is
// not less true for being ten years old.
func isDurable(rel, head string) bool {
	if m := lifecycleRe.FindStringSubmatch(head); m != nil {
		if strings.ToLower(strings.Trim(m[1], `'"`)) == "pinned" {
			return true
		}
	}
	if m := lifecycleTierRe.FindStringSubmatch(head); m != nil {
		if strings.ToLower(strings.Trim(strings.TrimSpace(m[1]), `'"`)) == "durable" {
			return true
		}
	}
	if m := kindRe.FindStringSubmatch(head); m != nil {
		if durableKinds[strings.ToLower(strings.Trim(strings.TrimSpace(m[1]), `'"`))] {
			return true
		}
	}
	// Any `decisions/` segment, not just the first: these sit at
	// `desk/projects/<name>/decisions/`, well below the top level that defines a
	// space.
	norm := strings.ReplaceAll(rel, "\\", "/")
	for _, seg := range strings.Split(norm, "/") {
		if strings.EqualFold(seg, "decisions") {
			return true
		}
	}
	return inDecayExemptSpace(rel)
}

// artifactAsks are the words that make a question a request for the artifact
// shape rather than a general one.
//
// An explicit list rather than a learned signal, and short on purpose. There is
// nothing to tune it against: no note in this corpus carries `altitude` yet, so
// every candidate list scores identically and a longer one would only be a
// longer guess. It grows when enrichment has populated the field and a measured
// run says which words actually separate the two intents.
var artifactAsks = map[string]bool{
	"meeting":      true,
	"meetings":     true,
	"session":      true,
	"sessions":     true,
	"standup":      true,
	"transcript":   true,
	"transcripts":  true,
	"conversation": true,
	"discussed":    true,
	"discussion":   true,
	"exhaust":      true,
}

// QueryWantsArtifact reports whether a question asks for the artifact shape, in
// which case the artifact dampening is suppressed for that query.
//
// Suppressed rather than reversed into a boost. Every multiplier in this ranker
// is at or below 1.0, and the negative-IDF clamp in penalizeRankAndDecay depends
// on it: a multiplier above 1.0 applied to a row whose score went negative would
// move that row *up* for being boosted and *down* for being ordinary. Removing
// the penalty gets the same ordering as adding a lift, without the trapdoor.
func QueryWantsArtifact(text string) bool {
	for _, w := range strings.Fields(strings.ToLower(text)) {
		w = strings.Trim(w, ".,;:!?\"'()[]")
		if artifactAsks[w] {
			return true
		}
	}
	return false
}
