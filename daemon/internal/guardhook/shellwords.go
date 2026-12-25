package guardhook

import (
	"bytes"
	"crypto/rand"
	"errors"
	"os"
	"os/user"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"unicode/utf8"

	"github.com/alexherrero/agentm/daemon/internal/hookrt"
)

// Reading a command line the way bash would, far enough to find each `git
// worktree add` in it and where it runs: through `cd` and `pushd` (undone at
// the end of a subshell or `$(…)`), `-C`, `--git-dir`, `GIT_DIR=` and `export`,
// line continuations, `bash -c` and `-lc`, `env -S` and `-C`, `eval`, `"$(…)"`, and
// a here-document or here-string fed to a shell. A path built from a variable the
// hook cannot see, quoting it cannot follow, or a script file that runs git itself
// gets past it.

// maxCommand: past this many characters the command is not read (reader.unread).
const maxCommand = 100_000

// maxDepth is how many shells or evals inside one another are read, and what is
// deeper is not (reader.unread).
const maxDepth = 3

const (
	punctuation = "();<>|&\n"
	quotedMark  = "\x01"
)

// docMark and a number stand for a here-document in the text. It is new for each
// run, so no command can name another's body, or have one read again and again.
var docMark = "__heredoc_" + rand.Text() + "_"

// subMark is the same for a `$(…)` in double quotes: the text keeps `$(`, the mark,
// a number and `)`, which no path can be made of either.
var subMark = "__command_" + rand.Text() + "_"

func set(words ...string) map[string]bool {
	m := map[string]bool{}
	for _, w := range words {
		m[w] = true
	}
	return m
}

var (
	// git's global options that take their value as the next word.
	gitOptsWithValue = set("-C", "-c", "--git-dir", "--work-tree", "--namespace", "--super-prefix", "--config-env", "--attr-source")
	// The add verb's.
	addOptsWithValue = set("-b", "-B", "--reason")
	// Words that run the command after them, each with its options that take a
	// value: `env GIT_DIR=x git …`, `command git …`.
	prefixCommands = map[string]map[string]bool{
		"env":     nil, // envOption reads them
		"command": nil,
		"exec":    nil,
		"nohup":   nil,
		"builtin": nil,
		"sudo":    set("-u", "-g", "-C", "-D", "-h", "-p", "-U"),
		"nice":    set("-n"),
		"xargs":   set("-n", "-I", "-L", "-P", "-d", "-s", "-E", "-a"),
		"timeout": set("-s", "-k"),
	}
	// Shell words that come before a command without being one.
	keywords = set("{", "}", "!", "if", "then", "elif", "else", "while", "until", "do", "time")
	shells   = set("bash", "sh", "zsh", "dash", "ksh")
	// The shells where `-oerrexit` is one option, and not `-o` and a word after it.
	gluedNames = set("zsh", "ksh")
	cdOpts     = set("-L", "-P", "-e", "-@", "--")

	assignment = regexp.MustCompile(`^[A-Za-z_][A-Za-z0-9_]*=`)
	heredoc    = regexp.MustCompile(`^<<(-)?[ \t]*`)
	bracket    = regexp.MustCompile(`^[<>]?\(`)
	bareWord   = regexp.MustCompile(`^[A-Za-z0-9_.-]`)
	docMarkRE  = regexp.MustCompile(`^` + docMark + `(\d+)$`)
	subMarkRE  = regexp.MustCompile(`\$\(` + subMark + `(\d+)\)`)
	ansiEscape = regexp.MustCompile("[\\\\\"$`]")
	variable   = regexp.MustCompile(`\$(?:[A-Za-z0-9_]+|\{[^}]*\})`)
)

// spawn is one `worktree add` found in a command line. "" is not known.
type spawn struct {
	cwd    string // where git runs, after `cd` and `-C`
	gitDir string // from `--git-dir` or `GIT_DIR=`
	dest   string // the new worktree's path
}

// shellText is the command as the shell's parser sees it. The word splitter then
// reads it as bash does:
//
//   - A backslash before a newline, outside single quotes, goes with the newline.
//   - `$'…'` becomes an ordinary double-quoted word.
//   - A `#` starts a comment only at the start of a word and outside quotes, and
//     an escaped blank before it is part of the word.
//   - A quoted word made only of shell punctuation, such as `'&&'`, gets a marker
//     inside its quotes, or it would read as the operator.
//   - A here-document's body goes to r.bodies, with a marker in place of its
//     delimiter. A body is text, not commands, unless it is fed to a shell.
//   - What a `$(…)` in double quotes runs goes there too, with a marker in its place.
func (r *reader) shellText(command string) string {
	kept := len(r.bodies)
	l := &lexer{reader: r, command: command, inQuotes: true}
	text, _ := l.text(0, nil)
	if l.open { // no `)` found for a `$(` in quotes: the quotes are read as plain text
		r.bodies = r.bodies[:kept]
		text, _ = (&lexer{reader: r, command: command}).text(0, nil)
	}
	return text
}

// lexer makes shellText's text of one command.
type lexer struct {
	*reader
	command  string
	inQuotes bool // read a `$(…)` in double quotes
	open     bool // one of them has no end

	closing map[int]int // where the parentheses close that arithmetic has looked at
	looked  int         // how far it has
}

// What is open around a character of a command.
const (
	commands   = '(' // a subshell, or `$(…)`
	arithmetic = '1' // `((…))`, where `<<` is a shift
	expansion  = '{' // `${…}`
	caseArms   = 'c' // from `case` to `esac`, where a lone `)` ends a pattern
)

// text reads from start: to the end, with nothing open, or to the `)` of the `$(`
// that is open. It says where it stopped.
func (l *lexer) text(start int, open []byte) (string, int) {
	type doc struct {
		word  string
		dash  bool
		index int
	}
	var out []byte
	var pending []doc
	var quote byte
	opened := 0 // where the open quote's text starts in out
	arm := 0    // where the last pattern of a `case` ends in out
	prev := byte('\n')
	closeQuote := func() {
		quote = 0
		if inner := string(out[opened : len(out)-1]); isPunctuation(inner) {
			out = append(out[:opened], quotedMark+inner+string(out[len(out)-1])...)
		}
	}
	inside := len(open) > 0
	in := func(kind byte) bool { return len(open) > 0 && open[len(open)-1] == kind }
	command, n := l.command, len(l.command)
	i := start
	for i < n {
		ch := command[i]
		rest := command[i:]
		switch {
		case quote == '\'':
			out = append(out, ch)
			if ch == '\'' {
				closeQuote()
			}
			prev, i = ch, i+1
		case ch == '\\' && i+1 < n:
			if command[i+1] == '\n' {
				i += 2 // a line continuation
				continue
			}
			out = append(out, command[i:i+2]...)
			prev, i = '\\', i+2 // whatever is escaped, a word goes on after it
		case quote == '"' && strings.HasPrefix(rest, "$$"): // the shell's number, whatever follows
			out = append(out, "$$"...)
			prev, i = '$', i+2
		case quote == '"' && l.inQuotes && strings.HasPrefix(rest, "$("):
			kind := byte(commands)
			if l.arithmetic(i + 1) {
				kind = arithmetic
			}
			run, end := l.text(i+2, []byte{kind})
			out = append(out, "$("+subMark+strconv.Itoa(len(l.bodies))+")"...)
			l.bodies = append(l.bodies, run)
			prev, i = ')', end
		case quote == '"':
			out = append(out, ch)
			if ch == '"' {
				closeQuote()
			}
			prev, i = ch, i+1
		case strings.HasPrefix(rest, "$'"):
			var text []byte
			j := i + 2
			for ; j < n && command[j] != '\''; j++ {
				if command[j] == '\\' && j+1 < n {
					j++
				}
				text = append(text, command[j])
			}
			out = append(out, `"`+ansiEscape.ReplaceAllString(string(text), `\$0`)+`"`...)
			prev, i = '"', j+1
		case ch == '\'' || ch == '"':
			quote = ch
			out = append(out, ch)
			opened = len(out)
			prev, i = ch, i+1
		case ch == '#' && !in(arithmetic) && !in(expansion) && parted(prev):
			if j := strings.IndexByte(rest, '\n'); j >= 0 {
				i += j
			} else {
				i = n
			}
		case ch == '\n' && len(pending) > 0:
			out = append(out, '\n')
			i++
			for _, d := range pending {
				var lines []string
				for i < n {
					line := command[i:]
					if j := strings.IndexByte(line, '\n'); j >= 0 {
						line = line[:j]
						i += j + 1
					} else {
						i = n
					}
					last := line
					if d.dash {
						last = strings.TrimLeft(line, "\t")
					}
					if last == d.word {
						break
					}
					lines = append(lines, line)
				}
				l.bodies[d.index] = strings.Join(lines, "\n")
			}
			pending = nil
			prev = '\n'
		case strings.HasPrefix(rest, "<<<"): // a here-string: its text is the next word
			out = append(out, "<<<"...)
			prev, i = '<', i+3
		case strings.HasPrefix(rest, "<<") && !in(arithmetic) && !in(expansion):
			m := heredoc.FindStringSubmatch(rest)
			word, size := endWord(rest[len(m[0]):])
			if size == 0 {
				out = append(out, ch)
				prev, i = ch, i+1
				continue
			}
			pending = append(pending, doc{word: word, dash: m[1] != "", index: len(l.bodies)})
			out = append(out, "<< "+docMark+strconv.Itoa(len(l.bodies))...)
			l.bodies = append(l.bodies, "")
			i += len(m[0]) + size
			prev = command[i-1]
		case strings.HasPrefix(rest, "${"):
			open = append(open, expansion)
			out = append(out, "${"...)
			prev, i = '{', i+2
		default:
			switch {
			case ch == '}' && in(expansion):
				open = open[:len(open)-1]
			case ch == '(' && in(arithmetic) && prev != '$' || ch == '(' && l.arithmetic(i):
				open = append(open, arithmetic)
			case ch == '(' && (prev == '$' || !in(expansion)):
				open = append(open, commands)
			case ch == ')' && in(caseArms):
				arm = len(out) + 1
			case ch == ')' && (in(commands) || in(arithmetic)):
				open = open[:len(open)-1]
				if inside && len(open) == 0 {
					return string(out), i + 1
				}
			case ch == 'c' && parted(prev) && !in(arithmetic) && !in(expansion) && startsWord(rest, "case") && startsCommand(out, arm):
				open = append(open, caseArms)
			case ch == 'e' && parted(prev) && in(caseArms) && startsWord(rest, "esac") && (startsCommand(out, arm) || lastWord(out) == "in"):
				open = open[:len(open)-1]
			}
			out = append(out, ch)
			prev, i = ch, i+1
		}
	}
	l.open = l.open || inside
	return string(out), n
}

// arithmetic is true when the parenthesis at i opens `((…))`. As bash tells them
// apart, one that does not close with `))` is a subshell in another.
func (l *lexer) arithmetic(i int) bool {
	if !strings.HasPrefix(l.command[i:], "((") {
		return false
	}
	if i >= l.looked { // each part of the command is looked at once
		l.match(i)
	}
	inner, ok := l.closing[i+1]
	return ok && l.closing[i] == inner+1
}

// match finds where the parentheses from i on close, until the one at i has.
func (l *lexer) match(i int) {
	if l.closing == nil {
		l.closing = map[int]int{}
	}
	const quotes = -1
	var open []int
	for ; i < len(l.command); i++ {
		c := l.command[i]
		quoted := len(open) > 0 && open[len(open)-1] == quotes
		switch {
		case c == '\\':
			i++
		case c == '"' && quoted:
			open = open[:len(open)-1]
		case c == '"':
			open = append(open, quotes)
		case c == '(' && (!quoted || l.command[i-1] == '$'):
			open = append(open, i)
		case quoted:
		case c == '\'':
			end := strings.IndexByte(l.command[i+1:], '\'')
			if end < 0 {
				l.looked = len(l.command)
				return
			}
			i += end + 1
		case c == ')' && len(open) > 0:
			l.closing[open[len(open)-1]] = i
			if open = open[:len(open)-1]; len(open) == 0 {
				l.looked = i
				return
			}
		}
	}
	l.looked = len(l.command)
}

// parted is true when a new word starts after this character.
func parted(c byte) bool { return strings.IndexByte(" \t\n;&|()", c) >= 0 }

// startsWord is true when the text starts with this word and it ends there.
func startsWord(text, word string) bool {
	after, ok := strings.CutPrefix(text, word)
	return ok && (after == "" || strings.IndexByte(" \t\r\\"+punctuation, after[0]) >= 0)
}

// startsCommand is true when the word after this text is a command's first. One
// after a `)` is not, unless that ends the pattern of a `case`, at arm.
func startsCommand(before []byte, arm int) bool {
	for keyword := false; ; keyword = true {
		before = bytes.TrimRight(before, " \t")
		n := len(before)
		if n == 0 || strings.IndexByte(";&|(\n", before[n-1]) >= 0 {
			return true
		}
		if before[n-1] == ')' {
			return keyword || n == arm
		}
		word := lastWord(before)
		if !keywords[word] {
			return false
		}
		before = before[:n-len(word)]
	}
}

func lastWord(text []byte) string {
	text = bytes.TrimRight(text, " \t")
	return string(text[bytes.LastIndexAny(text, " \t\r"+punctuation)+1:])
}

// endWord is the word that ends a here-document, its quotes taken off as bash
// does (`E'O'F` is EOF), and how much of the text it takes. 0 is no here-document:
// with nothing quoted the word has to start as a name does, and one with a `$`
// that bash might expand elsewhere is none. `$[1<<"$n"]` shifts a number, and
// reading on to a line that says `$n` would skip the commands between.
func endWord(text string) (string, int) {
	var word []byte
	quoted := false
	var quote byte
	i := 0
scan:
	for ; i < len(text); i++ {
		c := text[i]
		switch {
		case c == '\\' && quote != '\'' && i+1 < len(text) && (quote == 0 || strings.IndexByte("\\\"$`\n", text[i+1]) >= 0):
			i++
			if text[i] != '\n' { // a line continuation goes
				word, quoted = append(word, text[i]), true
			}
		case quote != 0 && c == '\n':
			return "", 0
		case (c == '$' || c == '`') && quote != '\'':
			return "", 0
		case c == quote:
			quote = 0
		case quote != 0:
			word = append(word, c)
		case c == '\'' || c == '"':
			quote, quoted = c, true
		case strings.IndexByte(" \t\r"+punctuation, c) >= 0:
			break scan
		default:
			word = append(word, c)
		}
	}
	if quote != 0 || !quoted && !bareWord.Match(word) {
		return "", 0
	}
	return string(word), i
}

func isPunctuation(word string) bool {
	return word != "" && strings.Trim(word, punctuation) == ""
}

var errQuoting = errors.New("quoting the hook cannot follow")

// shellWords splits the text into words and runs of punctuation: quotes are taken
// off, and a newline is an operator.
func shellWords(text string) ([]string, error) { return splitWords(text, punctuation, false) }

// splitWords is shellWords with other operators, or none, and for env its own
// escapes: `\n`, `\t` and the like, `\_` for a space, which outside quotes parts two
// words, `\'` inside single quotes, and `\c` or a `#` to end the text.
func splitWords(text, operators string, env bool) ([]string, error) {
	const none, word, operator = ' ', 'a', 'c' // the other states are a quote and a backslash
	var words []string
	var token []byte
	quoted := false
	state, before := byte(none), byte(word)
	emit := func() {
		if len(token) > 0 || quoted {
			words = append(words, string(token))
		}
		token, quoted, state = nil, false, none
	}
	for i := 0; i < len(text); i++ {
		c := text[i]
		if env && (c == '#' && state == none || c == '\\' && state != '\'' && strings.HasPrefix(text[i+1:], "c")) {
			break // a comment, or `\c`: env reads no further
		}
		if env && c == '\\' && i+1 < len(text) {
			next, bare := text[i+1], state == none || state == word
			switch at := strings.IndexByte("_fnrtv", next); {
			case next == '_' && bare:
				i, c = i+1, ' '
			case state != '\'' || next == '\'' || next == '\\':
				if i++; at >= 0 {
					next = " \f\n\r\t\v"[at]
				}
				if token = append(token, next); bare {
					state = word
				}
				continue
			}
		}
		operates := strings.IndexByte(operators, c) >= 0
		blank := c == ' ' || c == '\t' || c == '\r' || c == '\n' && !operates
		if state == operator && !operates {
			emit()
			if blank {
				continue
			}
		}
		if state == word && (blank || operates) {
			emit()
		}
		switch state {
		case none:
			switch {
			case blank:
			case c == '\\':
				before, state = word, c
			case c == '\'' || c == '"':
				quoted, state = true, c
			case operates:
				token, state = append(token, c), operator
			default:
				token, state = append(token, c), word
			}
		case '\'', '"':
			switch {
			case c == state:
				state = word
			case c == '\\' && state == '"':
				before, state = '"', c
			default:
				token = append(token, c)
			}
		case '\\':
			// In double quotes a backslash escapes these alone.
			if before == '"' && strings.IndexByte("\\\"$`", c) < 0 {
				token = append(token, '\\')
			}
			token, state = append(token, c), before
		case word:
			switch c {
			case '\'', '"':
				quoted, state = true, c
			case '\\':
				before, state = word, c
			default:
				token = append(token, c)
			}
		case operator:
			token = append(token, c)
		}
	}
	if state == '\'' || state == '"' || state == '\\' {
		return nil, errQuoting
	}
	emit()
	return words, nil
}

// step is one thing a command line does: open or close a subshell, or run a
// simple command, with the here-documents and here-strings fed to it. The shell
// runs its quoted `$(…)` first.
type step struct {
	open, shut bool
	words      []string
	docs       []int
	texts      []string
	subs       []int
}

// steps groups the words. A `cd` inside a subshell, a command substitution or a
// process substitution does not move the commands after it.
func steps(words []string) []step {
	var out []step
	var cur step
	flush := func() {
		if len(cur.words) > 0 || len(cur.subs) > 0 {
			out = append(out, cur)
		}
		cur = step{}
	}
	findSubs := func(w string) {
		for _, m := range subMarkRE.FindAllStringSubmatch(w, -1) {
			if index, err := strconv.Atoi(m[1]); err == nil {
				cur.subs = append(cur.subs, index)
			}
		}
	}
	for i := 0; i < len(words); i++ {
		w := words[i]
		switch {
		case !isPunctuation(w):
			findSubs(w)
			cur.words = append(cur.words, w)
		case strings.ContainsAny(w, "()"):
			flush()
			for _, c := range w {
				switch c {
				case '(':
					out = append(out, step{open: true})
				case ')':
					out = append(out, step{shut: true})
				}
			}
		case strings.ContainsAny(w, "<>"):
			// A redirection: its target goes, and a file descriptor number
			// written just before it (`2>&1`).
			input := true
			if n := len(cur.words); n > 0 && isNumber(cur.words[n-1]) {
				input = cur.words[n-1] == "0"
				cur.words = cur.words[:n-1]
			}
			if i+1 == len(words) || bracket.MatchString(words[i+1]) {
				break // `< <(…)`, or a shift by `(…)`: what is in the brackets is read
			}
			i++
			findSubs(words[i])
			if strings.HasSuffix(w, "<<<") && input {
				cur.texts = append(cur.texts, words[i])
			} else if strings.HasPrefix(w, "<<") {
				if m := docMarkRE.FindStringSubmatch(words[i]); m != nil {
					if index, err := strconv.Atoi(m[1]); err == nil {
						cur.docs = append(cur.docs, index)
					}
				}
			}
		default:
			flush()
		}
	}
	flush()
	return out
}

func isNumber(w string) bool { return w != "" && strings.Trim(w, "0123456789") == "" }

// baseName is what follows a command's last slash.
func baseName(w string) string {
	cut := "/"
	if filepath.Separator == '\\' {
		cut = `/\`
	}
	return w[strings.LastIndexAny(w, cut)+1:]
}

// reader reads command lines for one hook run.
type reader struct {
	env hookrt.Env
	// blind reads the words and leaves the disk alone: every path is "", and
	// what the command runs is still found.
	blind bool
	// unread is true once some of a command was not read: it is over maxCommand,
	// or its shells go deeper than maxDepth, or its `env -S` texts, one inside
	// another, come to more than maxCommand.
	unread bool
	// bodies is what shellText took out of the commands: here-documents, and what
	// a quoted `$(…)` runs.
	bodies []string
}

// take gives a body once, so that no text is read again and again.
func (r *reader) take(index int) string {
	if index >= len(r.bodies) {
		return ""
	}
	body := r.bodies[index]
	r.bodies[index] = ""
	return body
}

// resolve is a path as the command wrote it, from base, with links followed; ""
// when it holds something the hook cannot see.
func (r *reader) resolve(base, raw string) string {
	if raw == "" || r.blind {
		return ""
	}
	p := expandVars(r.expandUser(raw))
	if strings.ContainsAny(p, "$`") {
		return ""
	}
	if base == "" && !filepath.IsAbs(p) {
		return ""
	}
	return realPath(joined(base, p))
}

func (r *reader) expandUser(p string) string {
	if !strings.HasPrefix(p, "~") {
		return p
	}
	end := strings.IndexAny(p, "/"+string(filepath.Separator))
	if end < 0 {
		end = len(p)
	}
	home := r.env.Home()
	if end > 1 { // `~name`
		u, err := user.Lookup(p[1:end])
		if err != nil {
			return p
		}
		home = u.HomeDir
	}
	if home == "" {
		return p
	}
	if out := strings.TrimRight(home, "/") + p[end:]; out != "" {
		return out
	}
	return "/"
}

// expandVars leaves a variable that is not set as it was written. It asks the
// process, whose environment the hook's is, because Env cannot tell unset from empty.
func expandVars(p string) string {
	return variable.ReplaceAllStringFunc(p, func(ref string) string {
		name := ref[1:]
		if strings.HasPrefix(name, "{") {
			name = name[1 : len(name)-1]
		}
		if v, ok := os.LookupEnv(name); ok {
			return v
		}
		return ref
	})
}

// setGitDir keeps the one assignment the guard reads. A command can carry
// thousands of others, and every step after them would copy them all.
func setGitDir(env map[string]string, assigned string) {
	if name, value, _ := strings.Cut(assigned, "="); name == "GIT_DIR" {
		env[name] = value
	}
}

// stripPrefix takes off keywords, assignments and the words that run another
// command, and gives GIT_DIR when it was assigned, the folder the command runs in
// and what is left.
func (r *reader) stripPrefix(words []string, cwd string) (map[string]string, string, []string) {
	env := map[string]string{}
	i, split := 0, 0
	for i < len(words) {
		w := words[i]
		if keywords[w] {
			i++
			continue
		}
		if assignment.MatchString(w) {
			setGitDir(env, w)
			i++
			continue
		}
		base := baseName(w)
		takesValue, ok := prefixCommands[base]
		if !ok {
			break
		}
		i++
		folder, moved := "", false
		for i < len(words) && strings.HasPrefix(words[i], "-") && words[i] != "-" {
			if base != "env" {
				if takesValue[words[i]] {
					i++
				}
				i++
				continue
			}
			option, value, used := envOption(words[i:])
			if option == 'C' { // the last one counts
				folder, moved = value, true
			}
			var text []string
			err := errQuoting
			if option == 'S' {
				text, err = splitWords(value, "", true)
			}
			if err == nil {
				// `-S-S-S…` is one text in another thousands deep, and splitting
				// each would take longer than a host waits.
				if split += len(strings.Join(words[i:i+used], "")); split > maxCommand {
					r.unread = true
					return env, cwd, nil
				}
				// The text's words take the option's place, and env reads on from them.
				if i += used; len(text) <= i {
					i -= len(text)
					copy(words[i:], text)
				} else {
					words, i = append(text, words[i:]...), 0
				}
				continue
			}
			i += used
		}
		if moved {
			cwd = r.resolve(cwd, folder)
		}
		if base == "timeout" {
			i++ // the duration
		}
	}
	return env, cwd, words[min(i, len(words)):]
}

// envOption is the option of env the words start with, its value and how many
// words they are: C is the folder to run in, and S a text to split. No shell reads
// that text: `&&` in it is a word like any other. 0 is an option with no value.
func envOption(words []string) (option byte, value string, used int) {
	given := false
	if long, ok := strings.CutPrefix(words[0], "--"); ok {
		var name string
		name, value, given = strings.Cut(long, "=")
		option = map[string]byte{"chdir": 'C', "split-string": 'S', "unset": 'u'}[name]
	} else if at := strings.IndexAny(words[0], "CPSu"); at > 0 { // `-iC folder`, `-Cfolder`
		option, value = words[0][at], words[0][at+1:]
		given = value != ""
	}
	if option == 0 || given || len(words) == 1 {
		return option, value, 1
	}
	return option, words[1], 2
}

func (r *reader) cd(cwd string, args []string) string {
	for _, a := range args {
		switch {
		case cdOpts[a]:
		case a == "-":
			return ""
		default:
			return r.resolve(cwd, a)
		}
	}
	return r.resolve("", "~")
}

// dashC is the script a shell is told to run with `-c`: the first word after its
// options, whichever of them holds the c (`-lc`, `-co errexit`, `-c --`). With no
// `-c`, stdin is true when the shell reads its script there.
func dashC(words []string) (script string, ok, stdin bool) {
	glued := gluedNames[baseName(words[0])]
	given, dashS, dashN := false, false, false
	i := 1
options:
	for ; i < len(words); i++ {
		w := words[i]
		switch {
		case w == "--" || w == "-":
			i++
			break options
		case strings.HasPrefix(w, "--"):
			if w == "--rcfile" || w == "--init-file" {
				i++
			}
			continue
		case !strings.HasPrefix(w, "-") && !strings.HasPrefix(w, "+"):
			break options
		}
		for at, letter := range w[1:] {
			if letter == 'c' {
				given = true
			}
			if letter == 's' {
				dashS = true
			}
			if letter == 'n' { // it checks the script and runs nothing
				dashN = true
			}
			if letter == 'o' || letter == 'O' { // the option's name is a word of its own
				if glued && at+2 < len(w) {
					break
				}
				i++
			}
		}
	}
	if given && i < len(words) {
		return words[i], true, false
	}
	// Any other word is a script file, which the hook does not read.
	return "", false, !given && !dashN && (dashS || i >= len(words) || words[i] == "/dev/stdin")
}

// gitSpawn reads one git command, and answers when it is a `worktree add`.
func (r *reader) gitSpawn(words []string, cwd string, env map[string]string) (spawn, bool) {
	gitDir := env["GIT_DIR"]
	i := 1
	for i < len(words) && strings.HasPrefix(words[i], "-") {
		w := words[i]
		more := i+1 < len(words)
		switch {
		case w == "-C" && more:
			cwd = r.resolve(cwd, words[i+1])
		case w == "--git-dir" && more:
			gitDir = words[i+1]
		case strings.HasPrefix(w, "--git-dir="):
			gitDir = strings.TrimPrefix(w, "--git-dir=")
		}
		if gitOptsWithValue[w] {
			i++
		}
		i++
	}
	if i >= len(words) || words[i] != "worktree" {
		return spawn{}, false
	}
	i++
	for i < len(words) && strings.HasPrefix(words[i], "-") {
		i++
	}
	if i >= len(words) || words[i] != "add" {
		return spawn{}, false
	}
	dest := ""
	for i++; i < len(words); i++ {
		a := words[i]
		if a == "--" {
			if i+1 < len(words) {
				dest = words[i+1]
			}
			break
		}
		if addOptsWithValue[a] {
			i++
			continue
		}
		if !strings.HasPrefix(a, "-") {
			dest = a
			break
		}
	}
	return spawn{cwd: cwd, gitDir: r.resolve(cwd, gitDir), dest: r.resolve(cwd, dest)}, true
}

// spawns is every `worktree add` the command line would run, with where it runs.
func (r *reader) spawns(command, cwd string) []spawn { return r.read(command, cwd, 0, nil) }

func (r *reader) read(command, cwd string, depth int, env map[string]string) []spawn {
	if depth > maxDepth || utf8.RuneCountInString(command) > maxCommand {
		r.unread = true
		return nil
	}
	// A script from another command's words can hold that command's marks.
	return r.run(r.shellText(strings.ReplaceAll(command, quotedMark, "")), cwd, depth, env)
}

// run reads what shellText made of a command, or of a quoted `$(…)` in one.
func (r *reader) run(text, cwd string, depth int, env map[string]string) []spawn {
	words, err := shellWords(text)
	if err != nil {
		// bash may reject the line too, and a refusal on a guess would block
		// commands that never touch a worktree.
		return nil
	}
	exported := map[string]string{}
	for k, v := range env {
		exported[k] = v
	}
	var saved, dirs []string
	var found []spawn
	for _, s := range steps(words) {
		if s.open {
			saved = append(saved, cwd)
			continue
		}
		if s.shut {
			if n := len(saved); n > 0 {
				cwd, saved = saved[n-1], saved[:n-1]
			}
			continue
		}
		for _, index := range s.subs {
			found = append(found, r.run(r.take(index), cwd, depth, exported)...)
		}
		here, at, words := r.stripPrefix(s.words, cwd)
		if len(words) == 0 {
			continue
		}
		for k, v := range exported {
			if _, set := here[k]; !set {
				here[k] = v
			}
		}
		head := baseName(words[0])
		switch {
		case head == "export":
			for _, w := range words[1:] {
				if assignment.MatchString(w) {
					setGitDir(exported, w)
				}
			}
		case head == "cd":
			cwd = r.cd(cwd, words[1:])
		case head == "pushd":
			dirs = append(dirs, cwd)
			cwd = r.cd(cwd, words[1:])
		case head == "popd":
			if n := len(dirs); n > 0 {
				cwd, dirs = dirs[n-1], dirs[:n-1]
			}
		case head == "git":
			if f, ok := r.gitSpawn(words, at, here); ok {
				found = append(found, f)
			}
		case head == "eval":
			found = append(found, r.read(strings.Join(words[1:], " "), at, depth+1, here)...)
		case shells[head]:
			script, ok, stdin := dashC(words)
			if ok {
				found = append(found, r.read(script, at, depth+1, here)...)
				continue
			}
			for _, index := range s.docs { // `bash <<EOF`: the here-document is the script
				found = append(found, r.read(r.take(index), at, depth+1, here)...)
			}
			if stdin { // `bash <<<'…'`
				for _, script := range s.texts {
					found = append(found, r.read(script, at, depth+1, here)...)
				}
			}
		}
	}
	return found
}
