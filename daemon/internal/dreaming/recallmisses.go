package dreaming

import (
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"time"
)

// What recall may have missed (task 215). `recall_misses.py`, at the end of the
// lesson compile, names the cards that were on file before a conversation
// worked the same thing out, and that recall never showed it. The compile runs
// before this pass in the same window, so the night's record is on disk.
//
// Only the missed cards are read. The record also holds the cards recall gave
// that went unused; the operator's check of ten found one right, so that list
// stays in the record and off the page.

// RecallMisses is the part of a night's record the page shows.
type RecallMisses struct {
	Night  string `json:"night"`
	Window struct {
		From string `json:"from"`
		To   string `json:"to"`
	} `json:"window"`
	Missed []MissedCard `json:"missed"`
}

// MissedCard is one card recall may have missed.
type MissedCard struct {
	Stem    string `json:"stem"`
	Title   string `json:"title,omitempty"`
	Project string `json:"project,omitempty"`
}

// ReadRecallMisses is the record of `now`'s night, or nil when there is none or
// it cannot be read: an older night's misses are not tonight's. The sorter
// names its nights by the local date, so this reads by it too. A record that
// cannot be read is the proof page's to report (`recall_row.py`).
func ReadRecallMisses(engineStateDir string, now time.Time) *RecallMisses {
	night := now.Local().Format("2006-01-02")
	raw, err := os.ReadFile(filepath.Join(engineStateDir, "recall-misses", night+".json"))
	if err != nil {
		return nil
	}
	var m RecallMisses
	if json.Unmarshal(raw, &m) != nil || m.Night != night {
		return nil
	}
	return &m
}

// renderRecallMisses is the page's section and how many cards it lists.
func renderRecallMisses(m *RecallMisses) (string, int) {
	if m == nil {
		return "", 0
	}
	var lines []string
	for _, c := range m.Missed {
		if c.Stem == "" {
			continue
		}
		line := "- [[" + c.Stem + "]]"
		if title := missedTitle(c.Title); title != "" {
			line += " — " + title
		}
		if c.Project != "" {
			line += " (" + c.Project + ")"
		}
		lines = append(lines, line)
	}
	if len(lines) == 0 {
		return "", 0
	}
	var b strings.Builder
	b.WriteString("## Recall may have missed\n\n")
	b.WriteString("Each card was on file before a conversation worked the same thing out, and recall didn't show it there. " +
		"These are possible misses: some cards only look like what the conversation needed. ")
	if m.Window.From != "" && m.Window.To != "" {
		b.WriteString("A card is listed once in seven days (" + m.Window.From + " to " + m.Window.To + ").")
	} else {
		b.WriteString("A card is listed once in seven days.")
	}
	b.WriteString("\n\n" + strings.Join(lines, "\n") + "\n\n")
	return b.String(), len(lines)
}

// missedTitle is a title as it reads. The sorter strips a quoted title's outer
// quotes and leaves the escapes inside it, and takes a closing `\"` for the
// outer one.
func missedTitle(title string) string {
	if strings.HasSuffix(title, `\`) {
		title += `"`
	}
	return strings.TrimSpace(strings.ReplaceAll(title, `\"`, `"`))
}
