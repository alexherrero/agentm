package projectbind

import (
	"fmt"
	"sort"
	"strings"
)

// KeptApart is the two recall rules (exclusion.go) as a scheduled job reads
// them (agentm-vault § Projects and tasks, amended 2026-12-22).
//
// A session is placed by its folder. A job has no session: it reads many
// projects' notes and writes into one project's, and what it writes can be
// recalled in any session its label does not hide it from. So a note of a
// project either rule keeps apart is shown to a job only while the job works on
// that same project. The Python side keeps the same rule in
// `recall_exclusion.kept_apart`, and both are tested against
// `testdata/kept_apart.json`.
type KeptApart struct {
	// owner maps each name a rule hides, lower case, to the project it names.
	// A project whose folder and slug differ is hidden under both names.
	owner map[string]string
	// named is every project either rule names, the ones that exclude others
	// included, under each of its names.
	named map[string]string
}

// ReadKeptApart reads both rules. An error means one of them could not be read,
// and the caller makes no model call rather than showing every note. A folder
// rule that cannot be trusted only hides its own project from a session; here it
// is an error like the other, because a job has nobody watching to be told.
func ReadKeptApart(vaultRoot string) (KeptApart, error) {
	names, err := EveryExclusion(vaultRoot)
	if err != nil {
		return KeptApart{}, err
	}
	k := KeptApart{owner: map[string]string{}, named: map[string]string{}}
	for _, name := range names {
		name = strings.ToLower(name)
		k.owner[name], k.named[name] = name, name
	}
	for _, r := range readRules(vaultRoot) {
		if r.cwdProblem != "" {
			return KeptApart{}, fmt.Errorf("the folder rule of project %q cannot be read: %s", r.slug, r.cwdProblem)
		}
		slug, folder := strings.ToLower(r.slug), strings.ToLower(r.folder)
		if k.owner[slug] != "" || k.owner[folder] != "" {
			k.owner[slug], k.owner[folder] = slug, slug
		}
		if k.owner[slug] != "" || len(r.excludes) > 0 {
			k.named[slug], k.named[folder] = slug, slug
		}
	}
	return k, nil
}

func cleanLabel(label string) string {
	return strings.ToLower(strings.Trim(strings.TrimSpace(label), `"'`))
}

// Named is the project a label names when either rule names it, "" otherwise:
// what is written for such a project always keeps its label.
func (k KeptApart) Named(label string) string { return k.named[cleanLabel(label)] }

// HiddenFrom is every project whose notes a job working on `project` must not
// be shown: all that a rule keeps apart, less the project itself. No project is
// held to every rule, because every session can be served what the job writes.
func (k KeptApart) HiddenFrom(project string) []string {
	own := k.owner[cleanLabel(project)]
	var out []string
	for name, slug := range k.owner {
		if slug != own {
			out = append(out, name)
		}
	}
	sort.Strings(out)
	return out
}

// Owners is the kept-apart projects a note belongs to, none when no rule keeps
// it apart. Notes may be shown together only when their owners are the same. A
// note in one such project's folder and labelled with another belongs to both.
func (k KeptApart) Owners(rel, label string) []string {
	seen := map[string]bool{}
	var out []string
	for name, slug := range k.owner {
		if !seen[slug] && NoteExcluded(rel, label, []string{name}) {
			seen[slug] = true
			out = append(out, slug)
		}
	}
	sort.Strings(out)
	return out
}
