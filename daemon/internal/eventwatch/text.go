package eventwatch

import (
	"net/url"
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
	repoForm  = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9_-]{0,38}/[A-Za-z0-9._-]{1,100}$`)
	loginForm = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9_-]{0,38}$`)
	hostForm  = regexp.MustCompile(`^[a-z0-9-]+(\.[a-z0-9-]+)+$`)
)

const longestName = 80

// link is a link GitHub gave, if it is the page it should be and nothing more.
func link(given, repo, page string, number int64) (string, bool) {
	u, err := url.Parse(given)
	if err != nil || !repoForm.MatchString(repo) || number < 1 || !hostForm.MatchString(u.Host) {
		return "", false
	}
	want := "https://" + u.Host + "/" + repo + "/" + page + "/" + strconv.FormatInt(number, 10)
	return want, given == want
}

// cleanName is a workflow's or a branch's name, on one line, short, and with
// nothing in it that could end a sentence's quoting or start a fill-in part.
func cleanName(s string) string {
	s = strings.Map(func(r rune) rune {
		switch {
		case unicode.IsLetter(r), unicode.IsDigit(r), strings.ContainsRune("._-/()[]&+#@,:", r):
			return r
		}
		return ' '
	}, s)
	return oneLine(s, longestName)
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

var code = regexp.MustCompile("(?s)```.*?(```|$)|`[^`\n]*`")

// mentions says whether a text tags a user, outside code and quoted lines, which
// GitHub sends no word of either.
func mentions(text, login string) bool {
	text = code.ReplaceAllString(text, " ")
	at := regexp.MustCompile(`(?i)(^|[^A-Za-z0-9_/.-])@` + regexp.QuoteMeta(login) + `($|[^A-Za-z0-9_/-])`)
	for line := range strings.Lines(text) {
		if !strings.HasPrefix(strings.TrimSpace(line), ">") && at.MatchString(line) {
			return true
		}
	}
	return false
}
