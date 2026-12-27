package eventwatch

import (
	"regexp"
	"slices"
	"strconv"
	"strings"
	"unicode"
)

// What GitHub returns is written by other people, and a prompt is read by a
// model that may act on it. So a prompt gets links, numbers, names of
// repositories, workflows and branches, and usernames, each checked here. No
// title, comment, commit message or label is ever passed on.

var (
	repoForm = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9_-]{0,38}/[A-Za-z0-9._-]{1,100}$`)
	// What an app or git names a branch. GitHub allows far more, a shell command too.
	branchForm = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9._/+#@-]{0,199}$`)
	slashes    = regexp.MustCompile(`//+`)
	loginForm  = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9_-]{0,38}$`)
)

const longestName = 80

// link is a link GitHub gave, if it is the page it should be and nothing more.
func link(given, repo, page string, number int64) (string, bool) {
	want := "https://" + host + "/" + repo + "/" + page + "/" + strconv.FormatInt(number, 10)
	return want, given == want && number > 0 && repoForm.MatchString(repo)
}

// cleanName is a workflow's or a branch's name, on one line, short, and with
// nothing in it that could end a sentence's quoting, start a fill-in part or be a
// link.
func cleanName(s string) string {
	s = strings.Map(func(r rune) rune {
		switch {
		case unicode.IsLetter(r), unicode.IsDigit(r), strings.ContainsRune("._-/()[]&+#@,:", r):
			return r
		}
		return ' '
	}, s)
	return oneLine(slashes.ReplaceAllString(s, " "), longestName)
}

// safeBranch is a pull request's branch as it is, or nothing if its name is odd.
func safeBranch(s string) string {
	if !branchForm.MatchString(s) {
		return ""
	}
	return s
}

// oneLine is text on one line, cut to a length.
func oneLine(s string, most int) string {
	s = strings.Map(func(r rune) rune {
		if unicode.IsControl(r) || !unicode.IsPrint(r) {
			return ' '
		}
		return r
	}, s)
	s = strings.Join(strings.Fields(s), " ")
	if r := []rune(s); len(r) > most {
		s = strings.TrimSpace(string(r[:most-1])) + "…"
	}
	return s
}

// fill puts the parts into a text once: what a part holds is never read again for
// more parts.
func fill(text string, parts map[string]string) string {
	return part.ReplaceAllStringFunc(text, func(m string) string {
		if v, ok := parts[m[1:len(m)-1]]; ok {
			return v
		}
		return m
	})
}

const mostPeople = 5

// inWords is "a", "a and b", or "a, b and c", each once.
func inWords(all []string) string {
	var once []string
	for _, s := range all {
		if s != "" && !slices.Contains(once, s) {
			once = append(once, s)
		}
	}
	if extra := len(once) - mostPeople; extra > 0 {
		once = append(once[:mostPeople], counted(extra, "other", "others"))
	}
	if len(once) < 2 {
		return strings.Join(once, "")
	}
	return strings.Join(once[:len(once)-1], ", ") + " and " + once[len(once)-1]
}

func counted(n int, one, many string) string {
	if n == 1 {
		return "1 " + one
	}
	return strconv.Itoa(n) + " " + many
}

var quoteOrTag = regexp.MustCompile(`<(/?)blockquote\b|<a [^>]*\bclass="user-mention\b[^>]*>@([A-Za-z0-9_-]+)</a>`)

// mentions says whether a comment, as GitHub shows it, tags a user outside a quote.
// GitHub marks what it took for a tag, so code and plain text need no reading here.
func mentions(text, login string) bool {
	quotes := 0
	for _, m := range quoteOrTag.FindAllStringSubmatch(text, -1) {
		switch {
		case m[2] != "":
			if quotes == 0 && strings.EqualFold(m[2], login) {
				return true
			}
		case m[1] == "":
			quotes++
		default:
			quotes--
		}
	}
	return false
}
