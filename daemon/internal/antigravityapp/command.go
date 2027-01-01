package antigravityapp

import (
	"regexp"
	"slices"
	"strings"
)

// gitQuietly are git's commands whose output can't pass for a push's: where they show
// a name or a message that somebody else chose, git puts words of its own before it.
var gitQuietly = strings.Fields("add checkout commit fetch init ls-remote merge pull push rebase rev-parse switch")

var (
	assigns  = regexp.MustCompile(`^[A-Za-z_][A-Za-z0-9_]*=`)
	onlyTry  = regexp.MustCompile(`^(?:--dry-run|-[a-zA-Z]*n[a-zA-Z]*)$`) // git shows the same lines, and pushes nothing
	howMany  = regexp.MustCompile(`^-?[a-z]?[0-9]*$`)
	document = regexp.MustCompile(`\$\(cat <<-?[ \t]*['"]?([A-Za-z_]+)['"]?[ \t]*\n`)
)

// proves says whether a command pushed or opened a pull request, so that what came
// back can show which. It does only when nothing else in the command can print what
// other people wrote: a comment can hold a line that looks like git's own. Anything
// not known here makes it prove nothing, and then a new session starts.
func proves(command string) (pushes, creates bool) {
	parts, ok := split(command)
	if !ok {
		return false, false
	}
	for _, words := range parts {
		for len(words) > 0 && assigns.MatchString(words[0]) {
			words = words[1:]
		}
		if len(words) == 0 {
			continue
		}
		switch args := words[1:]; words[0] {
		case "cd", "true", "set", "sleep":
		case "echo":
			if strings.Contains(strings.Join(args, " "), "github.com") {
				return false, false
			}
		case "head", "tail": // of what came before it, and of no file
			if slices.ContainsFunc(args, func(s string) bool { return !howMany.MatchString(s) }) {
				return false, false
			}
		case "gh":
			if len(args) < 2 || args[0] != "pr" || args[1] != "create" || slices.Contains(args, "--dry-run") {
				return false, false
			}
			creates = true
		case "git":
			for len(args) > 0 && strings.HasPrefix(args[0], "-") {
				if args[0] == "-C" || args[0] == "-c" {
					args = args[1:]
				}
				args = args[min(1, len(args)):]
			}
			if len(args) == 0 || !slices.Contains(gitQuietly, args[0]) || args[0] == "push" && slices.ContainsFunc(args, onlyTry.MatchString) {
				return false, false
			}
			pushes = pushes || args[0] == "push"
		default:
			return false, false
		}
	}
	return pushes, creates
}

// split takes a command line apart into its commands and their words. It knows the
// plain part of the shell's language, and says so when a line has more than that.
func split(line string) (parts [][]string, ok bool) {
	for { // the usual way to pass a long text: only its first line and its last one count
		at := document.FindStringSubmatchIndex(line)
		if at == nil {
			break
		}
		text := line[at[1]:]
		end := regexp.MustCompile(`(?m)^[ \t]*` + line[at[2]:at[3]] + `[ \t]*\n?[ \t]*\)`).FindStringIndex(text)
		if end == nil {
			return nil, false
		}
		line = line[:at[0]] + "text" + text[end[1]:]
	}
	var words []string
	var word strings.Builder
	in, started, skip := byte(0), false, false
	ends := func() {
		if started && !skip {
			words = append(words, word.String())
		}
		if started {
			skip = false
		}
		word.Reset()
		started = false
	}
	for i := 0; i < len(line); i++ {
		c, next := line[i], byte(0)
		if i+1 < len(line) {
			next = line[i+1]
		}
		switch {
		case in == '\'' && c != '\'':
			word.WriteByte(c)
		case c == '`', c == '$' && (next == '(' || next == '\'' || next == '"' && in == 0):
			return nil, false
		case c == '\\':
			if i++; next == 0 {
				return nil, false
			}
			if next != '\n' {
				word.WriteByte(next)
				started = true
			}
		case in != 0 && c == in:
			in = 0
		case in != 0:
			word.WriteByte(c)
		case c == '\'' || c == '"':
			in, started = c, true
		case c == ' ' || c == '\t':
			ends()
		case c == '>':
			if s := word.String(); s != "1" && s != "2" {
				ends()
			}
			word.Reset()
			started, skip = false, true // where the output goes is no word of the command
			if next == '>' || next == '&' {
				i++
			}
		case c == '&' && next == '>':
			ends()
		case strings.IndexByte("&|;\n", c) >= 0:
			ends()
			parts, words, skip = append(parts, words), nil, false
		case strings.IndexByte("<()#", c) >= 0:
			return nil, false
		default:
			word.WriteByte(c)
			started = true
		}
	}
	ends()
	return append(parts, words), in == 0
}
