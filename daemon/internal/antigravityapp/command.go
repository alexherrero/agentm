package antigravityapp

import (
	"regexp"
	"slices"
	"strings"
)

// gitQuietly are git's commands whose output can't pass for a push's, each with the
// options that keep it so. One that merges or checks out isn't here: it can print a
// file's name as it is, and a name can hold whole lines. Nor is an option that only
// tries a push, or that keeps one from saying where it went.
var gitQuietly = map[string]*regexp.Regexp{
	"add":       options(`A|u|f|N|-all|-update|-force|-intent-to-add`),
	"commit":    options(`m|a|am|q|s|n|F|-message(=.*)?|-all|-amend|-no-edit|-quiet|-no-verify|-signoff|-allow-empty|-file(=.*)?`),
	"fetch":     options(`p|q|t|-all|-prune|-quiet|-tags|-no-tags`),
	"push":      options(`u|f|v|d|uf|fu|-set-upstream|-force|-force-with-lease(=.*)?|-force-if-includes|-verbose|-delete|-all|-tags|-follow-tags|-no-verify|-atomic|-progress`),
	"rev-parse": options(`-verify|-short(=\d+)?|-abbrev-ref|q|-quiet|-show-toplevel`),
}

// options fits every word of a command that is one of these options, or no option.
func options(of string) *regexp.Regexp {
	return regexp.MustCompile(`(?s)^(?:-(?:` + of + `)?|--|[^-].*|)$`)
}

var (
	assigns  = regexp.MustCompile(`^[A-Za-z_][A-Za-z0-9_]*=`)
	howMany  = regexp.MustCompile(`^(?:-n ?[0-9]+|-[0-9]+)?$`)
	document = regexp.MustCompile(`\$\(cat <<-?[ \t]*['"]?([A-Za-z_]+)['"]?[ \t]*\n`)
)

// proves says whether a command pushed or opened a pull request, so that what came
// back can show which. It does only when nothing else in the command can print what
// other people wrote: a comment can hold a line that looks like git's own. Anything
// not known here makes it prove nothing, and then a new session starts.
//
// alone says that git did nothing but push. Another of its commands can fail, and then
// name a file while the push never ran.
func proves(command string) (pushes int, creates, alone bool) {
	alone = true
	parts, ok := split(command)
	if !ok {
		return 0, false, false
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
			said := strings.ReplaceAll(strings.Join(args, " "), "$?", "")
			if strings.Contains(said, "github.com") || strings.Contains(said, "$") { // what a name stands for isn't known
				return 0, false, false
			}
		case "head", "tail": // of what came before it, and of no file
			if !howMany.MatchString(strings.Join(args, " ")) {
				return 0, false, false
			}
		case "gh":
			if len(args) < 2 || args[0] != "pr" || args[1] != "create" || strings.Contains(strings.Join(args, " "), "--dry-run") {
				return 0, false, false
			}
			creates = true
		case "git":
			for len(args) > 0 && strings.HasPrefix(args[0], "-") {
				if args[0] == "-C" || args[0] == "-c" {
					args = args[1:]
				}
				args = args[min(1, len(args)):]
			}
			if len(args) == 0 || gitQuietly[args[0]] == nil || slices.ContainsFunc(args, func(s string) bool { return !gitQuietly[args[0]].MatchString(s) }) {
				return 0, false, false
			}
			if args[0] == "push" {
				pushes++
			} else {
				alone = false
			}
		default:
			return 0, false, false
		}
	}
	return pushes, creates, alone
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
		line = line[:at[0]] + "github.com" + text[end[1]:] // it can hold anything, so no echo may show it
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
