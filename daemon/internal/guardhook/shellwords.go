package guardhook

import (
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
// line continuations, `bash -c` and `-lc`, `env -S`, `eval`, and a here-document
// fed to a shell. A path built from a variable the hook cannot see, quoting it cannot
// follow, or a script file that runs git itself gets past it.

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
		"env":     set("-u", "-C"),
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
	bareWord   = regexp.MustCompile(`^[A-Za-z0-9_.-]`)
	docMarkRE  = regexp.MustCompile(`^` + docMark + `(\d+)$`)
	ansiEscape = regexp.MustCompile("[\\\\\"$`]")
	variable   = regexp.MustCompile(`\$(?:[A-Za-z0-9_]+|\{[^}]*\})`)
)

// spawn is one `worktree add` found in a command line. "" is not known.
type spawn struct {
	cwd    string // where git runs, after `cd` and `-C`
	gitDir string // from `--git-dir` or `GIT_DIR=`
	dest   string // the new worktree's path
}

// shellText is the command as the shell's parser sees it, and its here-document
// bodies. The word splitter then reads it as bash does:
//
//   - A backslash before a newline, outside single quotes, goes with the newline.
//   - `$'…'` becomes an ordinary double-quoted word.
//   - A `#` starts a comment only at the start of a word and outside quotes, and
//     an escaped blank before it is part of the word.
//   - A quoted word made only of shell punctuation, such as `'&&'`, gets a marker
//     inside its quotes, or it would read as the operator.
//   - A here-document's body leaves the text, with a marker in place of its
//     delimiter. A body is text, not commands, unless it is fed to a shell.
func shellText(command string) (string, []string) {
	type doc struct {
		word  string
		dash  bool
		index int
	}
	var out []byte
	var bodies []string
	var pending []doc
	var quote byte
	opened := 0 // where the open quote's text starts in out
	prev := byte('\n')
	closeQuote := func() {
		quote = 0
		if inner := string(out[opened : len(out)-1]); isPunctuation(inner) {
			out = append(out[:opened], quotedMark+inner+string(out[len(out)-1])...)
		}
	}
	n := len(command)
	for i := 0; i < n; {
		ch := command[i]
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
		case quote == '"':
			out = append(out, ch)
			if ch == '"' {
				closeQuote()
			}
			prev, i = ch, i+1
		case strings.HasPrefix(command[i:], "$'"):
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
		case ch == '#' && strings.IndexByte(" \t\n;&|()", prev) >= 0:
			if j := strings.IndexByte(command[i:], '\n'); j >= 0 {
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
				bodies[d.index] = strings.Join(lines, "\n")
			}
			pending = nil
			prev = '\n'
		default:
			if strings.HasPrefix(command[i:], "<<") && !strings.HasPrefix(command[i:], "<<<") {
				m := heredoc.FindStringSubmatch(command[i:])
				if word, size := endWord(command[i+len(m[0]):]); size > 0 {
					pending = append(pending, doc{word: word, dash: m[1] != "", index: len(bodies)})
					out = append(out, "<< "+docMark+strconv.Itoa(len(bodies))...)
					bodies = append(bodies, "")
					i += len(m[0]) + size
					prev = command[i-1]
					continue
				}
			}
			out = append(out, ch)
			prev, i = ch, i+1
		}
	}
	return string(out), bodies
}

// endWord is the word that ends a here-document, its quotes taken off as bash
// does (`E'O'F` is EOF), and how much of the text it takes. 0 is no here-document:
// with nothing quoted the word has to start as a name does, and one with a `$`
// that bash might expand elsewhere is none. `$((1<<"$n"))` shifts a number, and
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

// shellWords splits the text into words and runs of punctuation, as Python's
// shlex does in POSIX mode with these punctuation characters: quotes are taken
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
			// In double quotes only the quote and the backslash can be escaped.
			if before == '"' && c != '\\' && c != '"' {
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
// simple command, with the here-documents fed to it.
type step struct {
	open, shut bool
	words      []string
	docs       []int
}

// steps groups the words. A `cd` inside a subshell, a command substitution or a
// process substitution does not move the commands after it.
func steps(words []string) []step {
	var out []step
	var cur step
	flush := func() {
		if len(cur.words) > 0 {
			out = append(out, cur)
		}
		cur = step{}
	}
	for i := 0; i < len(words); i++ {
		w := words[i]
		switch {
		case !isPunctuation(w):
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
			if n := len(cur.words); n > 0 && isNumber(cur.words[n-1]) {
				cur.words = cur.words[:n-1]
			}
			i++
			if i < len(words) && strings.HasPrefix(w, "<<") {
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
// command, and gives GIT_DIR when it was assigned and what is left.
func (r *reader) stripPrefix(words []string) (map[string]string, []string) {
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
		for i < len(words) && strings.HasPrefix(words[i], "-") && words[i] != "-" {
			if base == "env" {
				if text, used, ok := splitString(words[i:]); ok {
					// `-S-S-S…` is one text in another thousands deep, and splitting
					// each would take longer than a host waits.
					if split += len(strings.Join(words[i:i+used], "")); split > maxCommand {
						r.unread = true
						return env, nil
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
			}
			if takesValue[words[i]] {
				i++
			}
			i++
		}
		if base == "timeout" {
			i++ // the duration
		}
	}
	return env, words[min(i, len(words)):]
}

// splitString is the words env takes from its option `-S text`, however that is
// written (`-Stext`, `-iS text`, `--split-string=text`), and how many words the
// option is. No shell reads the text: `&&` in it is a word like any other.
func splitString(words []string) ([]string, int, bool) {
	option, text, used := words[0], "", 1
	long, isLong := strings.CutPrefix(option, "--")
	switch {
	case isLong:
		name, value, given := strings.Cut(long, "=")
		if name != "split-string" {
			return nil, 0, false
		}
		if text = value; !given {
			used = 2
		}
	default:
		at := strings.IndexByte(option, 'S')
		if at < 0 || strings.ContainsAny(option[:at], "uC") { // those two take the rest as their value
			return nil, 0, false
		}
		if text = option[at+1:]; text == "" {
			used = 2
		}
	}
	if used == 2 {
		if len(words) < 2 {
			return nil, 0, false
		}
		text = words[1]
	}
	split, err := splitWords(text, "", true)
	return split, used, err == nil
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
// options, whichever of them holds the c (`-lc`, `-co errexit`, `-c --`).
func dashC(words []string) (string, bool) {
	glued := gluedNames[baseName(words[0])]
	given := false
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
			if letter == 'o' || letter == 'O' { // the option's name is a word of its own
				if glued && at+2 < len(w) {
					break
				}
				i++
			}
		}
	}
	if !given || i >= len(words) {
		return "", false // a script file, which the hook does not read
	}
	return words[i], true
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
	text, bodies := shellText(command)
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
		here, words := r.stripPrefix(s.words)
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
			if f, ok := r.gitSpawn(words, cwd, here); ok {
				found = append(found, f)
			}
		case head == "eval":
			script := strings.ReplaceAll(strings.Join(words[1:], " "), quotedMark, "")
			found = append(found, r.read(script, cwd, depth+1, here)...)
		case shells[head]:
			if script, ok := dashC(words); ok {
				found = append(found, r.read(script, cwd, depth+1, here)...)
				continue
			}
			for _, index := range s.docs { // `bash <<EOF`: the here-document is the script
				if index < len(bodies) {
					found = append(found, r.read(bodies[index], cwd, depth+1, here)...)
				}
			}
		}
	}
	return found
}
