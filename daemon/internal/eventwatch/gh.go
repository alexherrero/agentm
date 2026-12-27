package eventwatch

import (
	"bytes"
	"cmp"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"os/exec"
	"regexp"
	"slices"
	"strings"
	"time"
)

// Asker asks GitHub one read-only question and returns its answer. A test
// answers from saved files.
type Asker interface {
	// Query is a GraphQL query.
	Query(ctx context.Context, query string, vars map[string]any) (json.RawMessage, error)
	// Get is a page of the REST API.
	Get(ctx context.Context, path string) (json.RawMessage, error)
}

// Unreadable is GitHub, or the way to it, not working at all: nothing else is
// asked in this check, and the next one asks again.
type Unreadable string

func (u Unreadable) Error() string { return string(u) }

const (
	noGh       = Unreadable("the gh command isn't installed")
	signedOut  = Unreadable("gh isn't signed in to GitHub; run gh auth login in a terminal")
	noAnswer   = Unreadable("GitHub didn't answer")
	tooMany    = Unreadable("GitHub says this account has asked too many questions this hour")
	oddAnswer  = "GitHub gave an answer that can't be read"
	perRequest = time.Minute
)

// host is the only GitHub asked, and the only one a link may lead to.
const host = "github.com"

// GH asks through the gh command, with the sign-in it already has. The token is
// gh's alone: it is never asked for, and nothing gh prints on its error stream is
// kept or shown.
type GH struct {
	Dir string // where gh runs, so that no repository's own settings are read
}

func (g GH) Query(ctx context.Context, query string, vars map[string]any) (json.RawMessage, error) {
	body, err := json.Marshal(map[string]any{"query": query, "variables": vars})
	if err != nil {
		return nil, err
	}
	out, failed := g.run(ctx, body, "api", "graphql", "--input", "-")
	return graphQLAnswer(out, failed)
}

// graphQLAnswer is the data in a GraphQL answer. gh fails when GitHub left
// anything out, such as a repository whose organization wants another sign-in, and
// prints the rest: what is there is used.
func graphQLAnswer(out []byte, failed error) (json.RawMessage, error) {
	var answer struct {
		Data   json.RawMessage
		Errors []struct{ Type string }
	}
	if json.Unmarshal(out, &answer) != nil || len(answer.Errors) == 0 && len(answer.Data) == 0 {
		if failed != nil {
			return nil, failed
		}
		return nil, errors.New(oddAnswer)
	}
	if len(answer.Errors) == 0 && failed != nil {
		return nil, failed // it broke off: nothing says what is missing
	}
	for _, e := range answer.Errors {
		switch e.Type {
		case "RATE_LIMITED", "RATE_LIMIT":
			return nil, tooMany
		case "FORBIDDEN", "NOT_FOUND":
		case "": // not about the question: a limit, or a sign-in, which gh's own error tells
			return nil, cmp.Or(failed, errors.New("GitHub refused a question"))
		default:
			return nil, errors.New("GitHub refused a question")
		}
	}
	if len(answer.Data) == 0 || string(answer.Data) == "null" {
		return nil, errors.New("GitHub refused a question")
	}
	return answer.Data, nil
}

func (g GH) Get(ctx context.Context, path string) (json.RawMessage, error) {
	out, err := g.run(ctx, nil, "api", "--method", "GET", path)
	if err != nil {
		return nil, err
	}
	if !json.Valid(out) {
		return nil, errors.New(oddAnswer)
	}
	return out, nil
}

var httpStatus = regexp.MustCompile(`\(HTTP (\d{3})\)`)

func (g GH) run(ctx context.Context, in []byte, args ...string) ([]byte, error) {
	ctx, cancel := context.WithTimeout(ctx, perRequest)
	defer cancel()
	cmd := exec.CommandContext(ctx, "gh", args...)
	cmd.Dir = g.Dir
	cmd.Stdin = bytes.NewReader(in)
	// GH_DEBUG prints requests, headers and all.
	cmd.Env = append(slices.DeleteFunc(os.Environ(), func(kv string) bool {
		name, _, _ := strings.Cut(kv, "=")
		return strings.EqualFold(name, "GH_DEBUG") || strings.EqualFold(name, "DEBUG") // Windows takes either case
	}), "GH_HOST="+host, "GH_PROMPT_DISABLED=1", "GH_NO_UPDATE_NOTIFIER=1", "NO_COLOR=1")
	cmd.WaitDelay = 5 * time.Second
	var out, said bytes.Buffer
	cmd.Stdout, cmd.Stderr = &out, &said
	err := cmd.Run()
	if err == nil {
		return out.Bytes(), nil
	}
	return out.Bytes(), whatFailed(err, said.String())
}

// whatFailed says it in this program's own words, never gh's.
func whatFailed(err error, said string) error {
	if errors.Is(err, exec.ErrNotFound) {
		return noGh
	}
	var exit *exec.ExitError
	if !errors.As(err, &exit) {
		return noAnswer
	}
	if exit.ExitCode() == 4 || strings.Contains(said, "gh auth login") {
		return signedOut
	}
	m := httpStatus.FindStringSubmatch(said)
	switch {
	case m == nil:
		return noAnswer
	case m[1] == "401":
		return signedOut
	case m[1] == "429", m[1] == "403" && strings.Contains(strings.ToLower(said), "rate limit"):
		return tooMany
	case m[1][0] == '5':
		return noAnswer
	}
	return fmt.Errorf("GitHub refused a question (code %s)", m[1])
}
