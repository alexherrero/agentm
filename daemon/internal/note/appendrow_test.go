package note

import (
	"os"
	"path/filepath"
	"testing"
)

func TestARowIsAddedOnALineOfItsOwn(t *testing.T) {
	for held, want := range map[string]string{
		"":                  "new\n",
		"one\n":             "one\nnew\n",
		"one\n{\"cut\": of": "one\n{\"cut\": of\nnew\n",
	} {
		path := filepath.Join(t.TempDir(), "folder", "log.jsonl")
		if held != "" {
			if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
				t.Fatal(err)
			}
			if err := os.WriteFile(path, []byte(held), 0o644); err != nil {
				t.Fatal(err)
			}
		}
		if err := AppendRow(path, "new"); err != nil {
			t.Fatal(err)
		}
		if got, _ := os.ReadFile(path); string(got) != want {
			t.Errorf("after %q: %q, want %q", held, got, want)
		}
	}
}
