package recallhook

import (
	"os"
	"sort"
	"strings"

	"github.com/alexherrero/agentm/daemon/internal/alwaysload"
	"github.com/alexherrero/agentm/daemon/internal/hookrt"
)

// The layout, as vault_layout.py resolves it for the Python that stays.

// VaultRoots is where the vault root may be for a memory root, the first the
// one in use: the folder above when that is an Obsidian vault or holds
// `standards/`, then the memory root itself (a flat vault is both).
func VaultRoots(memoryRoot string) []string {
	parent := hookrt.ParentOf(memoryRoot)
	if !hookrt.IsDir(hookrt.Under(memoryRoot, ".obsidian")) &&
		(hookrt.IsDir(hookrt.Under(parent, ".obsidian")) || hookrt.IsDir(hookrt.Under(parent, "standards"))) {
		return []string{parent, memoryRoot}
	}
	return []string{memoryRoot}
}

// AlwaysLoadFiles is every file the tier sends, in the order it is read:
// `standards/`, then the retired `memory/_always-load/` while it holds
// anything. Generated navigation (moc-*) is left out, and so is a pen copy of
// a note `standards/` has.
func AlwaysLoadFiles(memoryRoot string) []string {
	var dirs []string
	for _, v := range VaultRoots(memoryRoot) {
		if d := hookrt.Under(v, "standards"); hookrt.Exists(d) {
			dirs = append(dirs, d)
			break
		}
	}
	dirs = append(dirs, hookrt.Under(memoryRoot, "memory", "_always-load"))
	seen := map[string]bool{}
	var out []string
	for _, d := range dirs {
		for _, name := range markdownIn(d) {
			slug := stem(name)
			if strings.HasPrefix(slug, "moc-") || seen[slug] {
				continue
			}
			seen[slug] = true
			out = append(out, hookrt.Under(d, name))
		}
	}
	return out
}

// AlwaysLoadTokens is about how many tokens the tier is, as a session is sent it.
func AlwaysLoadTokens(memoryRoot string) (int, error) {
	total := 0
	for _, path := range AlwaysLoadFiles(memoryRoot) {
		text, err := hookrt.ReadText(path)
		if err != nil {
			return 0, err
		}
		_, body := alwaysload.ParseFrontmatter(text)
		total += estimateTokens(alwaysload.StripMachineBlocks(body))
	}
	return total, nil
}

// markdownIn is the names of a folder's `*.md` entries, sorted; none when the
// folder is missing or will not open.
func markdownIn(dir string) []string {
	entries, err := os.ReadDir(dir)
	if err != nil {
		return nil
	}
	var names []string
	for _, e := range entries {
		if strings.HasSuffix(e.Name(), ".md") {
			names = append(names, e.Name())
		}
	}
	sort.Strings(names)
	return names
}

func stem(name string) string {
	if s := strings.TrimSuffix(name, ".md"); s != "" {
		return s
	}
	return name
}
