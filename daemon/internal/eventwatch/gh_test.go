package eventwatch

import (
	"context"
	"encoding/json"
	"errors"
	"io"
	"os"
	"path/filepath"
	"runtime"
	"slices"
	"strconv"
	"strings"
	"testing"
)

// This test binary stands in for gh when it is copied under that name: it writes
// down how it was called, and says what the test told it to.
func TestMain(m *testing.M) {
	if dir := os.Getenv("FAKE_GH"); dir != "" {
		in, _ := io.ReadAll(os.Stdin)
		called, _ := json.Marshal(map[string]any{"args": os.Args[1:], "stdin": string(in), "debug": os.Getenv("GH_DEBUG")})
		_ = os.WriteFile(filepath.Join(dir, "called"), called, 0o600)
		out, _ := os.ReadFile(filepath.Join(dir, "out"))
		errs, _ := os.ReadFile(filepath.Join(dir, "err"))
		code, _ := os.ReadFile(filepath.Join(dir, "code"))
		_, _ = os.Stdout.Write(out)
		_, _ = os.Stderr.Write(errs)
		n, _ := strconv.Atoi(string(code))
		os.Exit(n)
	}
	os.Exit(m.Run())
}

func fakeGh(t *testing.T) (dir string) {
	t.Helper()
	dir = t.TempDir()
	self, err := os.Executable()
	if err != nil {
		t.Fatal(err)
	}
	raw, err := os.ReadFile(self)
	if err != nil {
		t.Fatal(err)
	}
	name := "gh"
	if runtime.GOOS == "windows" {
		name += ".exe"
	}
	if err := os.WriteFile(filepath.Join(dir, name), raw, 0o755); err != nil {
		t.Fatal(err)
	}
	t.Setenv("PATH", dir)
	t.Setenv("FAKE_GH", dir)
	t.Setenv("GH_DEBUG", "api")
	return dir
}

func TestGhIsAskedAndItsTroubleSaidInOurWords(t *testing.T) {
	dir := fakeGh(t)
	const secret = "gho_madeUpAndNeverShown"
	refused := `{"data": {"repository": null}, "errors": [{"type": "NOT_FOUND"}]}`
	for _, c := range []struct {
		name, out, errs string
		code            int
		want            string // the answer, or part of the error
		all             bool   // nothing at all can be read
	}{
		{"an answer", `{"data": {"a": 1}}`, "", 0, `{"a": 1}`, false},
		{"part of one", refused, "gh: Could not resolve " + secret, 1, `{"repository": null}`, false},
		{"signed out", "", "To get started, please run:  gh auth login " + secret, 4, "gh isn't signed in", true},
		{"a bad token", `{"message": "Bad credentials"}`, "gh: Bad credentials (HTTP 401) " + secret, 1, "gh isn't signed in", true},
		{"no network", "", "error connecting to api.github.com " + secret, 1, "GitHub didn't answer", true},
		{"a broken GitHub", "", "gh: HTTP 502 (HTTP 502)", 1, "GitHub didn't answer", true},
		{"too many", "", "gh: API rate limit exceeded (HTTP 403)", 1, "too many questions", true},
		{"too many, in the answer", `{"errors": [{"type": "RATE_LIMITED"}]}`, "gh: slow down", 1, "too many questions", true},
		{"not allowed", "", "gh: Resource not accessible (HTTP 403) " + secret, 1, "refused a question (code 403)", false},
		{"a question it doesn't take", `{"errors": [{"type": "undefinedField"}]}`, "gh: no " + secret, 1, "refused a question", false},
		{"nonsense", "<html>", "", 0, "can't be read", false},
	} {
		for file, text := range map[string]string{"out": c.out, "err": c.errs, "code": strconv.Itoa(c.code)} {
			if err := os.WriteFile(filepath.Join(dir, file), []byte(text), 0o600); err != nil {
				t.Fatal(err)
			}
		}
		got, err := GH{Dir: dir}.Query(context.Background(), "query{x}", map[string]any{"n": "v"})
		said := string(got)
		if err != nil {
			said = err.Error()
		}
		var all Unreadable
		if !strings.Contains(said, c.want) || errors.As(err, &all) != c.all {
			t.Errorf("%s: %q, %v; want %q, nothing readable: %v", c.name, got, err, c.want, c.all)
		}
		if strings.Contains(said, secret) {
			t.Errorf("%s: gh's own words came through: %q", c.name, said)
		}
	}
	var called struct {
		Args         []string
		Stdin, Debug string
	}
	if err := json.Unmarshal([]byte(readFile(t, filepath.Join(dir, "called"))), &called); err != nil {
		t.Fatal(err)
	}
	if !slices.Equal(called.Args, []string{"api", "graphql", "--input", "-"}) || called.Stdin != `{"query":"query{x}","variables":{"n":"v"}}` || called.Debug != "" {
		t.Errorf("gh was called as %+v", called)
	}

	if err := os.WriteFile(filepath.Join(dir, "out"), []byte(`{"workflows": []}`), 0o600); err != nil {
		t.Fatal(err)
	}
	if got, err := (GH{Dir: dir}).Get(context.Background(), "repos/a/b"); err != nil || string(got) != `{"workflows": []}` {
		t.Errorf("Get gave %q, %v", got, err)
	}
	if err := json.Unmarshal([]byte(readFile(t, filepath.Join(dir, "called"))), &called); err != nil || !slices.Equal(called.Args, []string{"api", "--method", "GET", "repos/a/b"}) {
		t.Errorf("gh was called as %+v, %v", called, err)
	}
}

func TestNoGh(t *testing.T) {
	t.Setenv("PATH", t.TempDir())
	if _, err := (GH{}).Get(context.Background(), "x"); !errors.Is(err, noGh) {
		t.Errorf("error %v", err)
	}
}
