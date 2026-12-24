// Package alwaysload is what the session-start loader and the search both have to
// know about the always-load notes: how one is read, and which of them every
// session is sent whole. The loader (recallhook) imports the index, so what the
// two share sits below both.
package alwaysload

import (
	"strings"

	"github.com/alexherrero/agentm/daemon/internal/pytext"
)

const (
	WholeSlug   = "user-preferences"
	DigestSlug  = "security-and-secret-governance"
	PointerSlug = "storage-rules" // always a pointer: the daemon reads its routing table, a session doesn't

	SmallChars = 1_500
)

// WholeEverywhere is whether the loader sends a note whole on every host, room
// permitting: user-preferences, and any note of at most SmallChars characters.
// The security note is not one, because Claude Code gets a digest of it. body is
// the note without its frontmatter and its machine blocks.
func WholeEverywhere(slug, body string) bool {
	switch slug {
	case WholeSlug:
		return true
	case DigestSlug, PointerSlug:
		return false
	}
	return pytext.Len(pytext.Strip(body)) <= SmallChars
}

// FileWholeEverywhere is WholeEverywhere for the note at path. A file that does
// not read was not sent.
func FileWholeEverywhere(path string) bool {
	text, err := pytext.ReadText(path)
	if err != nil {
		return false
	}
	_, body := ParseFrontmatter(text)
	return WholeEverywhere(slugOf(path), StripMachineBlocks(body))
}

// ParseFrontmatter is recall.py's `_parse_frontmatter`: the fields as written,
// one per line holding a ":", and the body. It is a line reader and not the
// daemon's YAML one on purpose. The hook has always read a note this way, so a
// note whose YAML is broken still loads, and still meets the walls its lines
// name.
func ParseFrontmatter(content string) (map[string]string, string) {
	content = strings.ReplaceAll(content, "\r\n", "\n")
	if !strings.HasPrefix(content, "---\n") {
		return map[string]string{}, content
	}
	end := strings.Index(content[4:], "\n---\n")
	if end < 0 {
		return map[string]string{}, content
	}
	end += 4
	fm := map[string]string{}
	for _, line := range strings.Split(content[4:end], "\n") {
		key, value, ok := strings.Cut(line, ":")
		if !ok {
			continue
		}
		value = pytext.Strip(value)
		if n := len(value); n >= 2 && value[0] == value[n-1] && (value[0] == '"' || value[0] == '\'') {
			value = value[1 : n-1]
		}
		fm[pytext.Strip(key)] = value
	}
	return fm, content[end+5:]
}

// machineBlock is a fence the daemon reads out of the file; no session does.
const machineBlock = "storage-rules"

// StripMachineBlocks puts one line where each closed machine block was. A
// fence that never closes is left alone: guessing where it ended would cut
// prose out of what is sent.
func StripMachineBlocks(body string) string {
	lines := strings.Split(body, "\n")
	var out []string
	for i := 0; i < len(lines); i++ {
		info := pytext.Strip(lines[i])
		if !strings.HasPrefix(info, "```") || pytext.Strip(info[3:]) != machineBlock {
			out = append(out, lines[i])
			continue
		}
		end := -1
		for j := i + 1; j < len(lines); j++ {
			if pytext.Strip(lines[j]) == "```" {
				end = j
				break
			}
		}
		if end < 0 {
			out = append(out, lines[i:]...)
			break
		}
		out = append(out, "_The `"+machineBlock+"` block is read from this file by the daemon and is not injected._")
		i = end
	}
	return strings.Join(out, "\n")
}
