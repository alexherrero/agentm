package recallhook

import (
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"time"

	"github.com/alexherrero/agentm/daemon/internal/hookrt"
	"github.com/alexherrero/agentm/daemon/internal/pytext"
)

// The pending-state briefing: one line when enough memories are waiting to be
// looked at, shown only when the number has changed since it was last shown
// and the cooldown has passed. Its settings note and its state file are
// auto_orchestration.py's, which the phase dispatch still reads and writes
// from Python, so both are kept in that module's format.

const (
	stateFileName  = "auto-orchestration-state.json"
	configFileName = "auto-orchestration-config.md"
	briefingChain  = "briefing"
	inboxSignal    = "inbox"
)

// briefingConfig is the three settings of the note this hook reads, at their
// defaults (auto_orchestration.DEFAULT_CONFIG).
type briefingConfig struct {
	enabled       bool
	threshold     int
	cooldownHours int
}

// space is Python's \s for text, spelled out: Go's is ASCII only.
const space = `[\s\v\x1c-\x1f\x{85}\p{Z}]`

var (
	fence   = regexp.MustCompile("(?s)```([^\n]*)\n(.*?)```")
	setting = regexp.MustCompile(`^` + space + `*([A-Za-z_][A-Za-z0-9_]*)` + space + `*[:=]` + space + `*(.+?)` + space + `*$`)
)

func readBriefingConfig(memoryRoot string) briefingConfig {
	cfg := briefingConfig{enabled: true, threshold: 10, cooldownHours: 8}
	var path string
	for _, v := range VaultRoots(memoryRoot) {
		if p := hookrt.Under(v, "projects", "agentm", "desk", configFileName); hookrt.Exists(p) {
			path = p
			break
		}
	}
	raw, err := os.ReadFile(path)
	if err != nil {
		return cfg
	}
	text := pytext.Newlines(strings.ToValidUTF8(string(raw), "�"))
	body := text
	blocks := fence.FindAllStringSubmatch(text, -1)
	if len(blocks) > 0 {
		body = blocks[0][2]
	}
	for _, b := range blocks {
		if strings.Contains(strings.ToLower(b[1]), "settings") {
			body = b[2]
			break
		}
	}
	for _, line := range pytext.SplitLines(body) {
		if strings.HasPrefix(pytext.Strip(line), "#") {
			continue
		}
		m := setting.FindStringSubmatch(line)
		if m == nil {
			continue
		}
		value, _, _ := strings.Cut(m[2], "#")
		value = pytext.Strip(value)
		n, isInt := pytext.Int(value)
		switch m[1] {
		case "enable_briefing":
			switch strings.ToLower(value) {
			case "1", "true", "yes", "on":
				cfg.enabled = true
			default:
				cfg.enabled = false
			}
		case "inbox_threshold":
			cfg.threshold = 10
			if isInt {
				cfg.threshold = n
			}
		case "briefing_cooldown_hours":
			cfg.cooldownHours = 8
			if isInt {
				cfg.cooldownHours = n
			}
		}
	}
	return cfg
}

// readState is the state file, or an empty one when it is missing or will not
// read: state is advice, and never stops a hook. Keys this hook does not know
// are kept, because the file is shared.
func readState(path string) (state, lastFire, lastShown map[string]any) {
	if raw, err := os.ReadFile(path); err == nil {
		if v, err := pytext.Loads(raw); err == nil {
			state, _ = v.(map[string]any)
		}
	}
	if state == nil {
		state = map[string]any{}
	}
	object := func(key string) map[string]any {
		m, ok := state[key].(map[string]any)
		if !ok {
			m = map[string]any{}
			state[key] = m
		}
		return m
	}
	return state, object("last_fire"), object("last_shown")
}

// briefing returns the block to print, or "", and records that it was shown.
// The block is two short lines whatever the count, so it needs no cut to stay
// inside the 1,000 characters it is allowed.
func briefing(env hookrt.Env, memoryRoot string, now time.Time) string {
	cfg := readBriefingConfig(memoryRoot)
	dir := hookrt.StateDir(env)
	if !cfg.enabled || dir == "" {
		return ""
	}
	path := filepath.Join(dir, stateFileName)
	state, lastFire, lastShown := readState(path)
	waiting := countWaiting(memoryRoot)
	if waiting < cfg.threshold {
		// Nothing to show. Say so in the record, so the same number later reads
		// as a change; no cooldown is spent.
		if len(lastShown) > 0 {
			state["last_shown"] = map[string]any{}
			_ = hookrt.ReplaceFile(path, pytext.Dumps(state, 2)+"\n")
		}
		return ""
	}
	if last, ok := pytext.ParseTime(lastFire[briefingChain]); ok && cfg.cooldownHours > 0 &&
		now.Sub(last).Hours() < float64(cfg.cooldownHours) {
		return ""
	}
	// Only this hook's own signal is compared: a retired one still named in an
	// old record is not a change. One never shown counts as 0.
	shown, was := 0.0, lastShown[inboxSignal]
	if n, ok := was.(json.Number); ok {
		shown, _ = n.Float64()
	} else if was != nil {
		shown = -1
	}
	if shown == float64(waiting) {
		return ""
	}
	lastFire[briefingChain] = pytext.FormatTime(now)
	state["last_shown"] = map[string]any{inboxSignal: waiting}
	if hookrt.ReplaceFile(path, pytext.Dumps(state, 2)+"\n") != nil {
		return "" // unrecorded, it would be shown again at every start
	}
	noun := "entries"
	if waiting == 1 {
		noun = "entry"
	}
	return fmt.Sprintf("# MemoryVault — pending\n- %d inbox %s to sort\n", waiting, noun)
}

// noteClasses are the class folders under memory/ (needs_review.CLASS_DIRS).
var noteClasses = []string{"semantic", "procedural", "episodic", "entities", "crystallized", "mocs"}

// countWaiting is how many notes wait for a judgment: `needs_review.collect`'s
// test, over each class folder's own notes.
func countWaiting(memoryRoot string) int {
	n := 0
	for _, class := range noteClasses {
		dir := hookrt.Under(memoryRoot, "memory", class)
		for _, name := range markdownIn(dir) {
			if name == "_index.md" || name == "needs-review.md" {
				continue
			}
			if text, err := pytext.ReadText(hookrt.Under(dir, name)); err == nil && isWaiting(text) {
				n++
			}
		}
	}
	return n
}

// isWaiting reads the note's fields as filing_engine._frontmatter does: the
// first of a repeated key counts, and an indented line is not a field.
func isWaiting(text string) bool {
	if !strings.HasPrefix(text, "---\n") {
		return false
	}
	fm := map[string]string{}
	closed := false
	for rest := text[4:]; !closed; {
		line, after, more := strings.Cut(rest, "\n")
		if pytext.Strip(line) == "---" {
			closed = true
			break
		}
		if line != "" && !strings.ContainsRune(" \t#-", rune(line[0])) {
			if key, value, ok := strings.Cut(line, ":"); ok {
				key = pytext.Strip(key)
				if _, dup := fm[key]; !dup {
					fm[key] = strings.Trim(strings.Trim(pytext.Strip(value), `"`), "'")
				}
			}
		}
		if !more {
			break
		}
		rest = after
	}
	if !closed || fm["lifecycle"] == "superseded" || fm["lifecycle"] == "archived" {
		return false
	}
	if fm["status"] == "unfiled" || fm["filing_confidence"] == "low" {
		return true
	}
	flags := pytext.Strip(fm["review_flags"])
	if strings.HasPrefix(flags, "[") && strings.HasSuffix(flags, "]") && len(flags) > 1 {
		flags = flags[1 : len(flags)-1]
	}
	for _, f := range strings.Split(flags, ",") {
		if f = strings.Trim(pytext.Strip(f), `'"`); f == "near-duplicate" || f == "update-candidate" {
			return true
		}
	}
	return false
}
