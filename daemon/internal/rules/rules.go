// Package rules reads the filing contract — the one file that decides where a
// memory goes and what shape it takes.
//
// `standards/storage-rules.md` is authoritative for filing, and it is read at
// runtime rather than compiled in. That inverts the usual arrangement: the
// contract stops being something a design specifies and code implements, and
// becomes something the operator writes and the daemon obeys. Changing where a
// type routes, retiring a value, or moving a threshold is an edit to a markdown
// file. No recompile, no release; the rules take effect on the next capture.
//
// This package is the *only* parser of that file. Everything that needs the
// taxonomy — capture's type validation, the MCP tool schema, and the Python
// batch layer via `agentmd rules --json` — reads it from here. A second parser
// would be a second thing to drift, and the design's whole claim is that a type
// added to the rules exists everywhere at once.
//
// # Absence falls through; corruption halts
//
// A rules file that is not there is not an error: resolution moves to the next
// source, ending at the copy embedded in this binary. A rules file that *is*
// there and will not parse returns an error and never falls back. Falling back
// is exactly the failure the arrangement exists to prevent — a model handed a
// malformed rule does not stop, it improvises, and the filing that results looks
// fine and is wrong. So filing halts: notes wait as `unfiled`, the digest names
// the parse failure, and nothing files anywhere until the file parses again.
package rules

import (
	"crypto/sha256"
	_ "embed"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strings"

	"gopkg.in/yaml.v3"
)

//go:embed storage-rules.default.md
var packagedDefault string

// PackagedDefaultSource is what Rules.Source reads when the embedded copy won.
const PackagedDefaultSource = "<embedded default>"

// blockRe finds the fenced machine-readable block. The prose around it is what
// the enrichment prompt reads; this is what programs read. They are meant to
// agree, and when they disagree the block is what runs.
var blockRe = regexp.MustCompile("(?ms)^```storage-rules[ \t]*\r?\n(.*?)^```[ \t]*(?:\r?\n|\\z)")

var kebabRe = regexp.MustCompile(`^[a-z0-9-]+$`)

// vaultRelative is where the rules file sits inside a vault. Two probes, because
// the memory root and the vault root are not always the same directory: a split
// layout keeps memory under `<vault>/Agent/` and the rules under
// `<vault>/standards/`, so the sibling probe is what finds it from either.
var vaultRelative = []string{
	filepath.Join("standards", "storage-rules.md"),
	filepath.Join("..", "standards", "storage-rules.md"),
}

// Warrant is the evidence a new memory type carries.
//
// A type is added when a query class needs to rank by it, and not otherwise. The
// old taxonomy reached fifty-odd values because every addition was individually
// defensible and nothing ever asked whether the set still cohered. This is what
// asks: name the query class, name the nearest existing type, and say why that
// one does not fit.
type Warrant struct {
	QueryClass string `yaml:"query_class" json:"query_class"`
	Nearest    string `yaml:"nearest" json:"nearest"`
	WhyNot     string `yaml:"why_not" json:"why_not"`
}

// block is the parsed YAML, before validation.
type block struct {
	Classes      map[string]string `yaml:"classes" json:"classes"`
	MemoryTypes  []string          `yaml:"memory_types" json:"memory_types"`
	DefaultType  string            `yaml:"default_type" json:"default_type"`
	Routing      map[string]string `yaml:"routing" json:"routing"`
	RecordKinds  []string          `yaml:"record_kinds" json:"record_kinds"`
	Deprecations map[string]string `yaml:"deprecations" json:"deprecations"`
	// DampenedSpaces are top-level directories demoted on ordinary questions.
	// Optional: a contract that names none dampens nothing, which is the old
	// behaviour and a legitimate choice rather than a broken file.
	DampenedSpaces []string `yaml:"dampened_spaces" json:"dampened_spaces"`
	// ModelExemptSpaces are top-level directories no background model pass may
	// read. A privacy boundary rather than a ranking one, and deliberately a
	// separate list from DampenedSpaces: a space can rank low and still be safe
	// to summarize, and a space can rank normally and still be nobody's business
	// to send anywhere.
	ModelExemptSpaces []string `yaml:"model_exempt_spaces" json:"model_exempt_spaces"`
	// ContractExemptSpaces are top-level directories whose files are documents
	// rather than memories. A missing `type` there is the expected state, not a
	// finding.
	ContractExemptSpaces []string `yaml:"contract_exempt_spaces" json:"contract_exempt_spaces"`
	// RecallExemptAreas are never indexed, never embedded and never served to
	// any surface. The one wall in the contract, and the only list here matched
	// as an area — a path from the vault root, that directory and everything
	// under it — because the folder it was written for sits two levels down.
	//
	// `omitempty`, like every field added after a corpus was already stamped:
	// contentHash marshals this struct, and a contract that names none of these
	// must hash exactly as it did before the field existed.
	RecallExemptAreas []string `yaml:"recall_exempt_areas" json:"recall_exempt_areas,omitempty"`
	// AlwaysLoadAreas are read by the loader at session start. The files in them
	// that it sends whole to every session are dropped by the ranked arms, which
	// would otherwise serve a second copy; the rest rank like any note. The
	// weakest of the four lists: not a wall, not a privacy line, just the absence
	// of a duplicate.
	//
	// `omitempty` for the same reason as the field above it: contentHash
	// marshals this struct, and a contract naming none of these must hash as it
	// did before the field existed.
	AlwaysLoadAreas []string `yaml:"always_load_areas" json:"always_load_areas,omitempty"`
	// FadeAreas are the areas where age lowers a note's rank. Nothing outside
	// them fades, so the list is the ruling of 2026-10-30 in the contract's own
	// words: age is for the notes with no other ending. A contract that names
	// none fades everything the exemptions leave, as it always did.
	//
	// `omitempty` for the same reason as the fields above: contentHash marshals
	// this struct, and a contract naming none must hash as it did.
	FadeAreas []string `yaml:"fade_areas" json:"fade_areas,omitempty"`
	// LifecycleOverrides is where a class ages on a different line from the one
	// `thresholds` sets — `episodic` today, whose traces run 90 · 365 · 1,095.
	// Keyed by class, then by the threshold's own name.
	LifecycleOverrides map[string]map[string]float64 `yaml:"lifecycle_overrides" json:"lifecycle_overrides,omitempty"`
	// Retention is how long the night keeps its own paper, in days, by the kind
	// of diagnostic. The one place besides the memory classes where a pass
	// deletes, and it deletes only what it wrote.
	Retention map[string]float64 `yaml:"retention" json:"retention,omitempty"`
	Warrants  map[string]Warrant `yaml:"warrants" json:"warrants"`
	// Thresholds are the numbers the operator sets and the machinery reads —
	// the decay bands both ranking arms run, the lifecycle lines, and the caps.
	Thresholds map[string]float64 `yaml:"thresholds" json:"thresholds"`
	// Lifecycles is the aging axis a memory carries in `lifecycle:` — the
	// graduated scale ranking reads as a demotion curve. Filing stamps
	// DefaultLifecycle; policy and the operator move a memory along the scale by
	// editing the field, never by moving the file. Optional while the v2
	// migration runs: a contract that names none has no lifecycle vocabulary,
	// which is the pre-v2 state, not a broken file. The shipped default carries
	// the five.
	// All four v2 fields carry `omitempty`, and that is load-bearing rather
	// than cosmetic: contentHash marshals this struct, and a pre-v2 block that
	// names none of these must hash exactly as it did before the fields
	// existed — a binary upgrade alone must never invalidate every judgment
	// in the corpus. (Caught by adversarial review before the v2 binary ever
	// shipped; the upgrade-boundary test in rules_test.go pins it now.)
	Lifecycles []string `yaml:"lifecycle" json:"lifecycle,omitempty"`
	// DefaultLifecycle is what a freshly filed memory carries. Required the
	// moment `lifecycle` names any values, for the same reason `default_type`
	// is required: a write path is never blocked on a caller getting an enum
	// right, so every stamp needs a value to land on.
	DefaultLifecycle string `yaml:"default_lifecycle" json:"default_lifecycle,omitempty"`
	// Sources is the closed transport vocabulary provenance stamps from —
	// `source:` in a memory's frontmatter — mapped to the trust tier filing
	// treats it as. Trust is a property of the transport, not the content: a
	// fetched page is untrusted however plausible it reads, because write-time
	// screening measurably cannot tell a well-written false claim from a true
	// one.
	Sources map[string]string `yaml:"sources" json:"sources,omitempty"`
	// Facets is the calendar's registry — the standing per-day surfaces the
	// daily register files under. A facet earns its place by recurrence, and
	// adding one is an edit here, never a mkdir: the registry is what keeps
	// "the agent decides what mattered" from quietly growing new categories.
	Facets []string `yaml:"facets" json:"facets,omitempty"`
	// StatusList is the contract's own list of the words `status:` may hold,
	// when it names one (task 204). Optional: a contract that names none uses
	// DefaultStatuses, and `omitempty` keeps the hash of such a contract as it
	// was, so adding the key to the code re-owes the corpus nothing.
	StatusList []string `yaml:"status" json:"status,omitempty"`
}

// DefaultStatuses is the short, fixed list of words a note's `status:` may
// hold when the contract names none (task 204, from the vault audit of
// 2026-11-13, which counted more than 60 in use). Ten, not the audit's eight:
//
//   - `unfiled` — captured, waiting for filing;
//   - `draft` — written, not yet finished;
//   - `queued`, `active`, `parked`, `done`, `dropped` — the tracker's five, and
//     the same words for any other note (`dropped` is a dismissed idea too);
//   - `superseded` — replaced; search stops serving it;
//   - `merged` — its content is in a lesson (`consolidated_into:`); still
//     findable, at a reduced weight, which is why it is not `superseded`;
//   - `archived` — moved out of everyday search.
//
// The last three, and `active` coming back out of them, follow the note's
// state in the same write that changes it (cardshape.SyncStatus).
var DefaultStatuses = []string{
	"unfiled", "draft", "queued", "active", "parked", "done", "dropped",
	"superseded", "merged", "archived",
}

// SourceTiers are the values `sources` may map a transport to. Two, on
// purpose: a finer trust ladder would be precision the write path cannot
// honestly deliver — the evidence says screening cannot grade plausible
// content, so the only defensible distinction is where it came from.
var SourceTiers = []string{"trusted", "untrusted"}

// Rules is one parsed filing contract, plus where it came from.
type Rules struct {
	block
	// Source is the path the rules were read from, or PackagedDefaultSource.
	Source string `json:"source"`
	// IsPackagedDefault says the embedded copy won — which means an edit to the
	// operator's own rules file is not taking effect, because there isn't one.
	IsPackagedDefault bool `json:"is_packaged_default"`
	// Hash identifies the whole contract: which contract a filing ran under.
	Hash string `json:"hash"`
	// JudgmentHash identifies the part of the contract an enrichment judgment
	// reads (judgment.go). It is the `rules_hash` an enriched memory carries in
	// its frontmatter and the contract half of the ledger's version, so an edit
	// to anything else re-judges nothing.
	JudgmentHash string `json:"judgment_hash"`
	// Statuses is the list `status:` may hold: the contract's own when it names
	// one, else DefaultStatuses. Outside the block, so it is never hashed.
	Statuses []string `json:"statuses"`
	// ImportanceRubric is the paragraph under `## Importance`: what the deep
	// pass proposes `importance_proposed` against. Prose rather than a key in
	// the block, on the operator's ruling (agentm-vault § Dreaming, Q8) — a
	// paragraph you can edit, read at call time. Outside the block, so editing
	// it leaves the rules hash alone and re-owes the corpus nothing; the next
	// deep pass simply proposes against the new words.
	ImportanceRubric string `json:"importance_rubric,omitempty"`
}

// ImportanceHeading opens the contract's rubric for `importance`.
const ImportanceHeading = "## Importance"

// proseSection returns the text under a heading, up to the next heading of
// level one or two or the next fence, trimmed. Empty when the heading is
// absent.
func proseSection(text, heading string) string {
	lines := strings.Split(strings.ReplaceAll(text, "\r\n", "\n"), "\n")
	start := -1
	for i, l := range lines {
		if strings.TrimRight(l, " \t") == heading {
			start = i + 1
			break
		}
	}
	if start < 0 {
		return ""
	}
	var out []string
	for _, l := range lines[start:] {
		if strings.HasPrefix(l, "# ") || strings.HasPrefix(l, "## ") ||
			strings.HasPrefix(l, "```") {
			break
		}
		out = append(out, l)
	}
	return strings.TrimSpace(strings.Join(out, "\n"))
}

// ObservationalClasses are the three classes filing may write into. The other
// three are derived and rebuildable, and the passes that build them are the only
// things that write there.
var ObservationalClasses = []string{"semantic", "procedural", "episodic"}

// DerivedClasses are rebuildable from the observational three.
var DerivedClasses = []string{"entities", "crystallized", "mocs"}

// Load resolves the rules and parses them.
//
// Resolution order, first source that exists winning: $AGENTM_STORAGE_RULES,
// then the vault's own `standards/storage-rules.md` (both layouts probed), then
// the copy embedded in this binary.
func Load(vaultPath string) (*Rules, error) {
	var probed []string

	if explicit := strings.TrimSpace(os.Getenv("AGENTM_STORAGE_RULES")); explicit != "" {
		probed = append(probed, explicit)
		if text, err := os.ReadFile(explicit); err == nil {
			return parse(string(text), explicit, false)
		} else if !errors.Is(err, os.ErrNotExist) {
			return nil, fmt.Errorf("%s: cannot be read: %w", explicit, err)
		}
	}

	if vaultPath != "" {
		for _, rel := range vaultRelative {
			candidate := filepath.Clean(filepath.Join(vaultPath, rel))
			probed = append(probed, candidate)
			text, err := os.ReadFile(candidate)
			if err == nil {
				return parse(string(text), candidate, false)
			}
			if !errors.Is(err, os.ErrNotExist) {
				return nil, fmt.Errorf("%s: cannot be read: %w", candidate, err)
			}
		}
	}

	return parse(packagedDefault, PackagedDefaultSource, true)
}

// LoadFile parses one specific rules file. Used by the gate and by tests.
func LoadFile(path string) (*Rules, error) {
	text, err := os.ReadFile(path)
	if err != nil {
		return nil, fmt.Errorf("%s: %w", path, err)
	}
	return parse(string(text), path, false)
}

// Default returns the copy embedded in this binary — what `rules --init` seeds a
// vault from.
func Default() string { return packagedDefault }

func parse(text, source string, embedded bool) (*Rules, error) {
	m := blockRe.FindStringSubmatch(text)
	if m == nil {
		return nil, fmt.Errorf("%s: no ```storage-rules fenced block found — the "+
			"machine-readable core is what every consumer reads; prose alone is not a "+
			"rules file", source)
	}

	var b block
	if err := yaml.Unmarshal([]byte(m[1]), &b); err != nil {
		return nil, fmt.Errorf("%s: the rules block is not valid YAML: %w", source, err)
	}
	if err := b.validate(source); err != nil {
		return nil, err
	}

	r := &Rules{block: b, Source: source, IsPackagedDefault: embedded}
	r.Hash = b.contentHash()
	r.JudgmentHash = b.judgmentHash()
	r.ImportanceRubric = proseSection(text, ImportanceHeading)
	r.Statuses = append([]string(nil), DefaultStatuses...)
	if len(b.StatusList) > 0 {
		r.Statuses = append([]string(nil), b.StatusList...)
	}
	return r, nil
}

// contentHash is over the block's parsed content, canonically serialized — not
// over its raw text. Rewording the prose or reflowing the YAML must not
// invalidate every judgment in the corpus; changing what the block *says* must.
func (b block) contentHash() string {
	canonical, err := json.Marshal(b)
	if err != nil {
		// A struct of strings and maps cannot fail to marshal. If it somehow
		// does, a hash nothing matches is safer than a hash everything matches:
		// it marks every memory stale rather than every memory current.
		return "unhashable"
	}
	sum := sha256.Sum256(canonical)
	return hex.EncodeToString(sum[:])[:16]
}

// validate checks shape and vocabulary, not just parseability.
//
// A block that is valid YAML but names a class that does not exist, or routes a
// type nowhere, is a malformed rule the model would otherwise be handed to
// interpret. Shape validation is as load-bearing as the parse.
func (b block) validate(source string) error {
	fail := func(format string, args ...any) error {
		return fmt.Errorf("%s: "+format, append([]any{source}, args...)...)
	}

	if len(b.Classes) == 0 {
		return fail("the rules block is missing required key `classes`")
	}
	if len(b.MemoryTypes) == 0 {
		return fail("the rules block is missing required key `memory_types`")
	}
	if b.Routing == nil {
		return fail("the rules block is missing required key `routing`")
	}
	if b.RecordKinds == nil {
		return fail("the rules block is missing required key `record_kinds`")
	}
	if b.Deprecations == nil {
		return fail("the rules block is missing required key `deprecations`")
	}
	if b.Thresholds == nil {
		return fail("the rules block is missing required key `thresholds`")
	}

	want := map[string]bool{}
	for _, c := range ObservationalClasses {
		want[c] = true
	}
	for _, c := range DerivedClasses {
		want[c] = true
	}
	var missing, unknown []string
	for c := range want {
		if _, ok := b.Classes[c]; !ok {
			missing = append(missing, c)
		}
	}
	for c := range b.Classes {
		if !want[c] {
			unknown = append(unknown, c)
		}
	}
	if len(missing) > 0 || len(unknown) > 0 {
		sort.Strings(missing)
		sort.Strings(unknown)
		var detail []string
		if len(missing) > 0 {
			detail = append(detail, "missing "+strings.Join(missing, ", "))
		}
		if len(unknown) > 0 {
			detail = append(detail, "unknown "+strings.Join(unknown, ", "))
		}
		return fail("`classes` must name exactly the six retrieval classes (%s). A "+
			"class is a directory, and a directory is close to permanent — adding one "+
			"is a design change, not a rules edit", strings.Join(detail, "; "))
	}

	types := map[string]bool{}
	for _, t := range b.MemoryTypes {
		if !kebabRe.MatchString(t) {
			return fail("`memory_types` entry %q is not kebab-case", t)
		}
		if types[t] {
			return fail("`memory_types` contains %q twice", t)
		}
		types[t] = true
	}
	kinds := map[string]bool{}
	for _, k := range b.RecordKinds {
		if !kebabRe.MatchString(k) {
			return fail("`record_kinds` entry %q is not kebab-case", k)
		}
		if kinds[k] {
			return fail("`record_kinds` contains %q twice", k)
		}
		if types[k] {
			return fail("%q appears in both `memory_types` and `record_kinds`. A value "+
				"is a memory type or a record kind, never both — the two registers are "+
				"what keep `type` and `kind` from meaning the same thing", k)
		}
		kinds[k] = true
	}

	if b.DefaultType == "" {
		return fail("the rules block is missing required key `default_type` — capture " +
			"is never blocked on a caller getting the taxonomy right, so an unlabelled " +
			"capture has to land somewhere")
	}
	if !types[b.DefaultType] {
		return fail("`default_type` is %q, which is not a memory type", b.DefaultType)
	}

	var unrouted []string
	for t := range types {
		if _, ok := b.Routing[t]; !ok {
			unrouted = append(unrouted, t)
		}
	}
	if len(unrouted) > 0 {
		sort.Strings(unrouted)
		return fail("memory type(s) %s have no `routing` entry. A type with nowhere to "+
			"go files nowhere", strings.Join(unrouted, ", "))
	}
	var stray []string
	for t := range b.Routing {
		if !types[t] {
			stray = append(stray, t)
		}
	}
	if len(stray) > 0 {
		sort.Strings(stray)
		return fail("`routing` names %s, which is not a memory type", strings.Join(stray, ", "))
	}
	derived := map[string]bool{}
	for _, c := range DerivedClasses {
		derived["memory/"+c] = true
	}
	for t, dest := range b.Routing {
		if derived[dest] {
			return fail("`routing` sends %q to %q, a derived class. Filing may only ever "+
				"write into the three observational classes; the derived three are "+
				"rebuilt from them", t, dest)
		}
	}

	for from, to := range b.Deprecations {
		if !types[to] && !kinds[to] {
			return fail("`deprecations` maps %q to %q, which no register carries. A "+
				"collapse map that points at an unknown value is not mechanical", from, to)
		}
		if types[from] || kinds[from] {
			return fail("%q is listed in `deprecations` and is also still registered. A "+
				"value is retired or current, not both", from)
		}
	}

	lifecycles := map[string]bool{}
	for _, v := range b.Lifecycles {
		if !kebabRe.MatchString(v) {
			return fail("`lifecycle` entry %q is not kebab-case", v)
		}
		if lifecycles[v] {
			return fail("`lifecycle` contains %q twice", v)
		}
		lifecycles[v] = true
	}
	if len(b.Lifecycles) > 0 && b.DefaultLifecycle == "" {
		return fail("`lifecycle` names values but `default_lifecycle` is missing — a " +
			"write path is never blocked on a caller getting an enum right, so every " +
			"stamp needs a value to land on")
	}
	if b.DefaultLifecycle != "" && !lifecycles[b.DefaultLifecycle] {
		return fail("`default_lifecycle` is %q, which `lifecycle` does not name", b.DefaultLifecycle)
	}

	// `status: []` would make every note's status wrong; a contract that wants
	// the default leaves the key out.
	if b.StatusList != nil && len(b.StatusList) == 0 {
		return fail("`status` is an empty list — leave the key out to use the built-in list")
	}
	statuses := map[string]bool{}
	for _, v := range b.StatusList {
		if !kebabRe.MatchString(v) {
			return fail("`status` entry %q is not kebab-case", v)
		}
		if statuses[v] {
			return fail("`status` contains %q twice", v)
		}
		statuses[v] = true
	}
	// The words the machinery writes from a note's state must be on the list,
	// or every archive and merge would write a status the lint then flags.
	if len(b.StatusList) > 0 {
		for _, need := range []string{"unfiled", "active", "superseded", "merged", "archived", "dropped"} {
			if !statuses[need] {
				return fail("`status` must include %q: the machinery writes it", need)
			}
		}
	}

	tiers := map[string]bool{}
	for _, tier := range SourceTiers {
		tiers[tier] = true
	}
	for name, tier := range b.Sources {
		if !kebabRe.MatchString(name) {
			return fail("`sources` entry %q is not kebab-case", name)
		}
		if !tiers[tier] {
			return fail("`sources` maps %q to tier %q; a tier is one of %s — trust is a "+
				"property of the transport, and two tiers is all the write path can "+
				"honestly distinguish", name, tier, strings.Join(SourceTiers, ", "))
		}
	}

	facets := map[string]bool{}
	for _, f := range b.Facets {
		if !kebabRe.MatchString(f) {
			return fail("`facets` entry %q is not kebab-case", f)
		}
		if facets[f] {
			return fail("`facets` contains %q twice", f)
		}
		facets[f] = true
	}

	// `lifecycle_overrides` may only bend the three lines, and only for a class
	// the machinery is allowed to move at all. A typo here would be a class that
	// silently keeps the shared threshold, which is the quiet kind of wrong: the
	// note ages on a schedule nobody chose and nothing reports the mismatch.
	overridable := map[string]bool{
		"dormant_after_days": true,
		"archive_after_days": true,
		"forget_after_days":  true,
	}
	observational := map[string]bool{}
	for _, c := range ObservationalClasses {
		observational[c] = true
	}
	for class, over := range b.LifecycleOverrides {
		if !observational[class] {
			return fail("`lifecycle_overrides` names %q, which is not one of the three "+
				"observational classes (%s) — the machinery moves a note's state only "+
				"there, so an override anywhere else would be a line nothing reads",
				class, strings.Join(ObservationalClasses, ", "))
		}
		for name, v := range over {
			if !overridable[name] {
				return fail("`lifecycle_overrides.%s` names %q; a class may override "+
					"dormant_after_days, archive_after_days or forget_after_days and "+
					"nothing else", class, name)
			}
			if v < 0 {
				return fail("`lifecycle_overrides.%s.%s` is %v; days are never negative",
					class, name, v)
			}
		}
	}

	for name, v := range b.Retention {
		if !strings.HasSuffix(name, "_days") {
			return fail("`retention` entry %q does not end in `_days`; every line here "+
				"is a number of days a file is kept, and a line that is not says the "+
				"job reading it is about to delete on a unit nobody named", name)
		}
		if v < 1 {
			return fail("`retention.%s` is %v; a retention line deletes files, so zero "+
				"or negative is refused rather than read as `delete everything`", name, v)
		}
	}

	for _, a := range b.RecallExemptAreas {
		if strings.TrimSpace(a) == "" {
			return fail("`recall_exempt_areas` names an empty area; an empty path would " +
				"match the whole vault and wall the corpus from itself")
		}
		if strings.HasPrefix(strings.TrimSpace(a), "/") {
			return fail("`recall_exempt_areas` entry %q is absolute; an area is a path "+
				"from the vault root", a)
		}
	}

	for _, a := range b.AlwaysLoadAreas {
		if strings.TrimSpace(a) == "" {
			return fail("`always_load_areas` names an empty area; an empty path would " +
				"match the whole vault and drop every hit from every ranked arm")
		}
		if strings.HasPrefix(strings.TrimSpace(a), "/") {
			return fail("`always_load_areas` entry %q is absolute; an area is a path "+
				"from the vault root", a)
		}
	}

	for name, w := range b.Warrants {
		if strings.TrimSpace(w.QueryClass) == "" {
			return fail("warrant for %q is missing `query_class`", name)
		}
		if strings.TrimSpace(w.Nearest) == "" {
			return fail("warrant for %q is missing `nearest`", name)
		}
		if strings.TrimSpace(w.WhyNot) == "" {
			return fail("warrant for %q is missing `why_not`", name)
		}
	}

	return nil
}

// IsMemoryType reports whether v is one of the values a memory carries in `type`.
func (r *Rules) IsMemoryType(v string) bool {
	for _, t := range r.MemoryTypes {
		if t == v {
			return true
		}
	}
	return false
}

// IsRecordKind reports whether v is one of the shapes a record carries in `kind`.
func (r *Rules) IsRecordKind(v string) bool {
	for _, k := range r.RecordKinds {
		if k == v {
			return true
		}
	}
	return false
}

// Known reports whether either register carries v.
func (r *Rules) Known(v string) bool { return r.IsMemoryType(v) || r.IsRecordKind(v) }

// IsStatus reports whether v is a word `status:` may hold.
func (r *Rules) IsStatus(v string) bool {
	for _, s := range r.Statuses {
		if s == v {
			return true
		}
	}
	return false
}

// IsLifecycle reports whether v is a value the `lifecycle:` axis carries.
func (r *Rules) IsLifecycle(v string) bool {
	for _, l := range r.Lifecycles {
		if l == v {
			return true
		}
	}
	return false
}

// SourceTier returns the trust tier for a provenance transport, and whether the
// vocabulary names it at all. An unnamed transport is not a tier — the caller
// decides whether that halts a stamp or falls back, and it must not guess here.
func (r *Rules) SourceTier(v string) (string, bool) {
	tier, ok := r.Sources[strings.TrimSpace(v)]
	return tier, ok
}

// IsFacet reports whether v is a standing calendar facet.
// Threshold reads one of the contract's `thresholds`. The second return says
// whether the contract named it, so a caller can tell "the contract says 0"
// from "the contract does not say" — those are different states and only one
// of them is a number anybody chose.
func (r *Rules) Threshold(name string) (float64, bool) {
	if r == nil || r.Thresholds == nil {
		return 0, false
	}
	v, ok := r.Thresholds[name]
	return v, ok
}

func (r *Rules) IsFacet(v string) bool {
	for _, f := range r.Facets {
		if f == v {
			return true
		}
	}
	return false
}

// ReplacementFor returns the value that replaces a retired one, and whether it
// was retired at all.
func (r *Rules) ReplacementFor(v string) (string, bool) {
	to, ok := r.Deprecations[v]
	return to, ok
}

// TypesSorted is the enum a schema constrains against — sorted, because a JSON
// Schema enum is an ordered array and a stable order keeps a prompt's cache key
// stable.
func (r *Rules) TypesSorted() []string {
	out := append([]string(nil), r.MemoryTypes...)
	sort.Strings(out)
	return out
}

// InSpace reports whether a vault-relative path sits in one of `spaces`.
//
// Matched on the first path segment, case-insensitively. A space is a top-level
// directory: matching deeper would let a folder named `personal` anywhere in the
// tree inherit a rule written about the operator's own, and macOS treats
// `Personal/` and `personal/` as one directory, so a case-sensitive rule would
// be a hazard rather than a precision.
func InSpace(rel string, spaces []string) bool {
	if len(spaces) == 0 {
		return false
	}
	rel = strings.TrimPrefix(strings.ReplaceAll(rel, "\\", "/"), "./")
	first := rel
	if i := strings.IndexByte(rel, '/'); i >= 0 {
		first = rel[:i]
	}
	first = strings.ToLower(first)
	for _, s := range spaces {
		if first == strings.ToLower(strings.Trim(strings.TrimSpace(s), "/")) {
			return true
		}
	}
	return false
}

// InArea reports whether a vault-relative path sits inside one of `areas`.
//
// An area is a path from the vault root — `personal`, or `personal/Home/
// Important Docs` — and it matches that directory and everything under it,
// segment by segment and without case. Segment-wise rather than by string
// prefix so `personal/Homework` is not read as being inside `personal/Home`,
// which is the kind of near-miss a wall must not have. A segment of `*` matches
// any one segment, for a folder that sits in every project.
//
// InSpace stays as it is for the two lists that genuinely name spaces: a
// top-level directory, matched on the first segment alone.
func InArea(rel string, areas []string) bool {
	if len(areas) == 0 {
		return false
	}
	parts := areaSegments(rel)
	if len(parts) == 0 {
		return false
	}
	for _, a := range areas {
		want := areaSegments(a)
		if len(want) == 0 || len(want) > len(parts) {
			continue
		}
		match := true
		for i, seg := range want {
			if seg != "*" && !strings.EqualFold(parts[i], seg) {
				match = false
				break
			}
		}
		if match {
			return true
		}
	}
	return false
}

// areaSegments splits a vault-relative path into its non-empty segments,
// normalizing separators and a leading `./`.
func areaSegments(rel string) []string {
	rel = strings.TrimPrefix(strings.ReplaceAll(rel, "\\", "/"), "./")
	var out []string
	for _, p := range strings.Split(rel, "/") {
		if p = strings.TrimSpace(p); p != "" && p != "." {
			out = append(out, p)
		}
	}
	return out
}

// IsRecallExempt reports whether a path is walled from recall entirely.
//
// The strongest rule the contract carries. Unlike MayReadWithModel, which bars
// unattended model reads, this one also covers what the operator's own session
// can be served: the folder it was written for holds certificates and recovery
// codes, and a query that happens to match them must not be able to put them in
// front of any model, including one the operator is talking to.
func (r *Rules) IsRecallExempt(rel string) bool {
	if r == nil {
		return false
	}
	return InArea(rel, r.RecallExemptAreas)
}

// LifecycleThreshold reads a threshold for one class — the class's own
// override when `lifecycle_overrides` names it, else the shared `thresholds`
// value. The second return says whether either named it.
func (r *Rules) LifecycleThreshold(class, name string) (float64, bool) {
	if r == nil {
		return 0, false
	}
	if over, ok := r.LifecycleOverrides[class]; ok {
		if v, ok := over[name]; ok {
			return v, true
		}
	}
	return r.Threshold(name)
}

// RetentionDays reads one of the contract's `retention` lines. The second
// return distinguishes "the contract says keep it zero days" from "the contract
// does not say", because only one of those is a number anybody chose — and the
// job that reads it deletes files.
func (r *Rules) RetentionDays(name string) (float64, bool) {
	if r == nil || r.Retention == nil {
		return 0, false
	}
	v, ok := r.Retention[name]
	return v, ok
}

// MayReadWithModel is the eligibility gate's path rule.
//
// The design states this one in the strongest terms it uses anywhere: background
// model passes never read an exempt space. Enrichment skips it, dreaming never
// sends it to a model, no batch call includes it — "enforced as a path rule in
// the eligibility gate rather than as a convention."
//
// So it is a function that refuses, and it exists before the pass that would
// violate it. This repo has already shipped a criterion whose reader never
// arrived; a privacy boundary written after the thing it bounds is the same bet
// with a worse loss.
//
// Foreground recall is deliberately not covered here. The operator reading their
// own notes in their own session is the operator reading their own notes; what
// this bars is the machinery that runs unattended.
func (r *Rules) MayReadWithModel(rel string) bool {
	return !InSpace(rel, r.ModelExemptSpaces)
}

// ClassFor names the class a note of this type is filed into.
//
// Derived from `routing` rather than from the note's path, because the path does
// not say yet: filing is what creates the class folders and most of the corpus
// has not been filed. A note with no type, or a type the contract does not know,
// has no class — which is a fact about the corpus rather than a gap to fill in
// with a guess.
//
// The second return distinguishes "no class" from a class literally named the
// empty string, so a caller can label the difference instead of drawing both the
// same way.
func (r *Rules) ClassFor(noteType string) (string, bool) {
	dest, ok := r.Routing[strings.TrimSpace(noteType)]
	if !ok {
		return "", false
	}
	// Routing destinations are vault-relative paths — `memory/semantic` for the
	// observational classes, and other spaces such as `desk` for types that are
	// not memories at all. Only the first kind names a class.
	const prefix = "memory/"
	if !strings.HasPrefix(dest, prefix) {
		return "", false
	}
	class := strings.Trim(strings.TrimPrefix(dest, prefix), "/")
	if class == "" || strings.Contains(class, "/") {
		return "", false
	}
	return class, true
}

// IsContractExempt reports whether a path's files are documents rather than
// memories, so a missing `type` or `status` there is the expected state.
func (r *Rules) IsContractExempt(rel string) bool {
	return InSpace(rel, r.ContractExemptSpaces)
}
