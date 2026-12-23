package projectbind

import (
	"encoding/json"
	"os"
	"path/filepath"
	"reflect"
	"slices"
	"testing"
)

type keptApartTable struct {
	Files      map[string]string
	HiddenFrom []struct {
		Why, Project string
		Hidden       []string
	} `json:"hidden_from"`
	Owners []struct {
		Rel, Label string
		Owners     []string
	}
	Unreadable []struct{ Why, File, Text string }
	Ruled      map[string]bool
}

func readKeptApartTable(t *testing.T) keptApartTable {
	t.Helper()
	raw, err := os.ReadFile(filepath.Join("testdata", "kept_apart.json"))
	if err != nil {
		t.Fatal(err)
	}
	var table keptApartTable
	if err := json.Unmarshal(raw, &table); err != nil {
		t.Fatal(err)
	}
	return table
}

// keptApartVault writes the table's vault, with one file replaced when named.
func keptApartVault(t *testing.T, table keptApartTable, file, text string) string {
	t.Helper()
	vault := t.TempDir()
	write := func(rel, body string) {
		p := filepath.Join(vault, filepath.FromSlash(rel))
		if err := os.MkdirAll(filepath.Dir(p), 0o755); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(p, []byte(body), 0o644); err != nil {
			t.Fatal(err)
		}
	}
	for rel, body := range table.Files {
		write(rel, body)
	}
	if file != "" {
		write(file, text)
	}
	return vault
}

func TestKeptApartAnswersTheSharedTable(t *testing.T) {
	table := readKeptApartTable(t)
	k, err := ReadKeptApart(keptApartVault(t, table, "", ""))
	if err != nil {
		t.Fatal(err)
	}
	for _, c := range table.HiddenFrom {
		if got := k.HiddenFrom(c.Project); !reflect.DeepEqual(got, c.Hidden) {
			t.Errorf("%s: HiddenFrom(%q) = %v, want %v", c.Why, c.Project, got, c.Hidden)
		}
	}
	for _, c := range table.Owners {
		if got := k.Owners(c.Rel, c.Label); !slices.Equal(got, c.Owners) {
			t.Errorf("Owners(%q, %q) = %v, want %v", c.Rel, c.Label, got, c.Owners)
		}
	}
	for label, named := range table.Ruled {
		if got := k.Named(label) != ""; got != named {
			t.Errorf("Named(%q) = %q, want named: %v", label, k.Named(label), named)
		}
	}
	if got := k.Named("Sealed-Work"); got != "sealed" {
		t.Errorf("a project under its folder's name is named %q", got)
	}
}

func TestKeptApartRefusesARuleItCannotRead(t *testing.T) {
	table := readKeptApartTable(t)
	for _, c := range table.Unreadable {
		if _, err := ReadKeptApart(keptApartVault(t, table, c.File, c.Text)); err == nil {
			t.Errorf("%s: no error", c.Why)
		}
	}
}

func TestKeptApartWithNoRuleHidesNothing(t *testing.T) {
	for _, vault := range []string{"", t.TempDir()} {
		k, err := ReadKeptApart(vault)
		if err != nil {
			t.Fatal(err)
		}
		if got := k.HiddenFrom(""); len(got) != 0 {
			t.Errorf("vault %q hides %v", vault, got)
		}
	}
}
