package eventwatch

import (
	"errors"
	"os"
	"path/filepath"
	"regexp"
	"slices"
	"strings"
	"testing"

	"github.com/alexherrero/agentm/daemon/internal/hookrt"
)

func TestAListThatAsksForWhatIsntKnownIsRefusedWhole(t *testing.T) {
	good := oneEvent("one", failingWorkflows)
	swap := func(from, to string) string {
		if !strings.Contains(good, from) {
			t.Fatalf("the good list has no %q", from)
		}
		return strings.Replace(good, from, to, 1)
	}
	pulls := func(event string) string { return oneEvent("one", event) }
	for _, c := range []struct{ list, why string }{
		{"", "empty"},
		{"\tformat: 1", "doesn't read as a list"},
		{good + "---\nformat: 1\n", "more than one document"},
		{swap("format: 1", "format: 2"), "format is 2"},
		{swap("name: one", "name: One List"), "name"},
		{swap("events:", "colour: red\nevents:"), "doesn't read as a list"},
		{swap("events:", "limits: {new_sessions_a_day: 4}\nevents:"), "4 new sessions a day"},
		{swap("events:", "limits: {new_sessions_a_day: 0}\nevents:"), "0 new sessions a day"},
		{swap("github: claude", "github: notepad"), `app "notepad"`},
		{swap("github: claude", "github: claude, mail: claude"), `kind "mail"`},
		{swap("kind: github", "kind: mail"), `kind "mail"`},
		{swap("find: failed-workflows", "find: my-horoscope"), "my-horoscope"},
		{swap("find: failed-workflows", "find: failed-workflows, where: {author: people}"), `"author"`},
		{swap("prompt: go", "prompt: gone"), `prompt "gone"`},
		{swap("Look at {repo}", "Look at {title}"), "{title}"},
		{swap("Look at {repo}", "Look at {person}"), "{person}"},
		{swap("{name} in {repository}", "{body}"), "{body}"},
		{swap(", read_only: false", ""), "read-only"},
		{swap("start: {", "wake: {prompt: go}, start: {"), "can't wake"},
		{swap("start: {", "group: person, start: {"), "grouped"},
		{swap("start: {", "group: repository, start: {"), "{name}"},
		{swap("read_only", "name_for_one: x, read_only"), "name_for_one"},
		{swap(`name: "{name} in {repository}"`, `name: " "`), "needs a name"},
		{swap("start: {", `group: repository, start: {name_for_one: " ", `), "name_for_one"},
		{good + failingWorkflows, "name of its own"},
		{good[:strings.Index(good, "events:")], "no events"},
		{swap("events:", "scripts: [mine@shop/../../elsewhere.sh]\nevents:"), "must be <plugin>@<marketplace>/<path>"},
		{swap("events:", "scripts: [/usr/bin/touch]\nevents:"), "must be <plugin>@<marketplace>/<path>"},
		{swap("events:", "scripts: ['mine@shop/a b.sh']\nevents:"), "must be <plugin>@<marketplace>/<path>"},
		{pulls(strings.Replace(saidOnMine, "read_only: true", "read_only: false", 1)), "must start a read-only session"},
		{pulls(strings.NewReplacer("read_only: true", "read_only: false", "wake: {prompt: hey}, ", "").Replace(saidOnMine)), "must start a read-only session"},
		{pulls(strings.Replace(redPulls, "checks: failed", "checks: odd", 1)), "odd"},
		{pulls(strings.Replace(redPulls, "author: people, ", "", 1)), `needs "author"`},
		{pulls(strings.Replace(redPulls, "author: people", "author: strangers", 1)), "strangers"},
		{pulls(strings.Replace(redPulls, "checks: failed", "checks: failed, waited: 24h", 1)), "waited"},
		{pulls(strings.Replace(stalePulls, "24h", "2 days", 1)), "2 days"},
		{pulls(strings.Replace(stalePulls, "merges_itself: false", "merges_itself: true", 1)), "merges_itself"},
		{pulls(strings.Replace(openedPulls, "opened {number}", "{did} {number}", 1)), `no words for "opened"`},
		{pulls(strings.NewReplacer("opened {number}", "{did} {number}", "start:", `words: {opened: " "}, start:`).Replace(openedPulls)), `no words for "opened"`},
		{pulls(strings.Replace(openedPulls, "start:", "words: {closed: shut}, start:", 1)), `"closed"`},
	} {
		l, err := ReadList([]byte(c.list), []string{"claude"})
		if l != nil || err == nil || !strings.Contains(err.Error(), c.why) {
			t.Errorf("want a refusal that says %q, got %v, %v for\n%s", c.why, l != nil, err, c.list)
		}
	}
	for _, name := range []string{failingWorkflows, saidOnMine, redPulls, stalePulls, openedPulls} {
		readList(t, oneEvent("one", name))
	}
}

// plugins is a made-up Claude Code folder: what is installed, switched on, and in
// each plugin's own folder.
func plugins(t *testing.T, installed, settings string, lists map[string]string) hookrt.Env {
	t.Helper()
	home := t.TempDir()
	put := func(path, text string) {
		t.Helper()
		path = filepath.Join(home, filepath.FromSlash(path))
		if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(path, []byte(text), 0o644); err != nil {
			t.Fatal(err)
		}
	}
	put(".claude/plugins/installed_plugins.json", strings.ReplaceAll(installed, "HOME", filepath.ToSlash(home)))
	put(".claude/settings.json", settings)
	for plugin, text := range lists {
		put(plugin+"/watch.yaml", text)
	}
	return homeAt(home)
}

func homeAt(home string) hookrt.Env {
	return hookrt.Env{Getenv: func(k string) string {
		if k == "HOME" || k == "USERPROFILE" {
			return home
		}
		return ""
	}}
}

func TestOnlyAListTheUserInstalledIsRead(t *testing.T) {
	const installed = `{"version": 2, "plugins": {
		"mine@shop": [{"scope": "user", "installPath": "HOME/mine", "version": "1"}],
		"off@shop": [{"scope": "user", "installPath": "HOME/off"}],
		"from-a-repository@shop": [{"scope": "project", "projectPath": "HOME/repo", "installPath": "HOME/repo-plugin"}],
		"just-here@shop": [{"scope": "local", "projectPath": "HOME/repo", "installPath": "HOME/local-plugin"}],
		"never-asked@shop": [{"scope": "user", "installPath": "HOME/never-asked"}],
		"no-list@shop": [{"scope": "user", "installPath": "HOME/no-list"}],
		"odd@shop": [{"scope": "user", "installPath": "HOME/odd"}],
		"twin@shop": [{"scope": "user", "installPath": "HOME/twin"}]}}`
	const settings = `{"enabledPlugins": {"mine@shop": true, "off@shop": false, "from-a-repository@shop": true, "just-here@shop": true, "no-list@shop": true, "odd@shop": true, "twin@shop": true}}`
	env := plugins(t, installed, settings, map[string]string{
		"mine": oneEvent("mine", failingWorkflows), "off": oneEvent("off", failingWorkflows), "never-asked": oneEvent("never-asked", failingWorkflows),
		"repo-plugin": oneEvent("theirs", failingWorkflows), "local-plugin": oneEvent("local", failingWorkflows), "repo": oneEvent("in-the-repo", failingWorkflows),
		"odd": "format: 9\n", "twin": oneEvent("mine", failingWorkflows)})
	lists, refused := Installed(env, []string{"claude"})
	if len(lists) != 1 || lists[0].Name != "mine" {
		t.Errorf("read %d lists: %+v", len(lists), lists)
	}
	if len(refused) != 2 || refused[0].From != "odd@shop" || !strings.Contains(refused[0].Why, "format is 9") || refused[1].From != "twin@shop" || !strings.Contains(refused[1].Why, `already called "mine"`) {
		t.Errorf("refused %+v", refused)
	}

	// What is refused starts nothing, and the log says why; the good list still works.
	w := redWatcher(t)
	w.o.Lists, w.o.Refused = lists, refused
	r := w.check()
	w.wantStarted("Tests in gadget")
	if !strings.Contains(r.Line(), "The list from odd@shop isn't used: its format is 9, and this version reads format 1.") {
		t.Errorf("said %q", r.Line())
	}
	w = redWatcher(t)
	w.o.Lists, w.o.Refused = nil, refused[:1]
	if r := w.check(); len(w.started) != 0 || len(w.github.asked) != 0 || !strings.HasPrefix(r.Line(), "Nothing was checked. The list from odd@shop isn't used:") {
		t.Errorf("started %q, asked %q, said %q", w.names(), w.github.asked, r.Line())
	}
}

// A list may name scripts its read-only sessions run besides. Each is a file of a
// plugin the user installed and switched on, or the list isn't used.
func TestTheScriptsAListNames(t *testing.T) {
	const installed = `{"plugins": {
		"mine@shop": [{"scope": "user", "installPath": "HOME/mine"}],
		"tools@shop": [{"scope": "user", "installPath": "HOME/tools"}],
		"off@shop": [{"scope": "user", "installPath": "HOME/off"}],
		"theirs@shop": [{"scope": "project", "installPath": "HOME/theirs"}]}}`
	const settings = `{"enabledPlugins": {"mine@shop": true, "tools@shop": true, "off@shop": false, "theirs@shop": true}}`
	for script, works := range map[string]bool{
		"tools@shop/scripts/look.sh": true, "tools@shop/scripts/gone.sh": false, "off@shop/scripts/look.sh": false,
		"theirs@shop/scripts/look.sh": false, "nobody@shop/scripts/look.sh": false,
	} {
		env := plugins(t, installed, settings, map[string]string{
			"mine": strings.Replace(oneEvent("mine", failingWorkflows), "events:", "scripts: ["+script+"]\nevents:", 1)})
		for _, plugin := range []string{"tools", "off", "theirs"} {
			at := filepath.Join(env.Home(), plugin, "scripts")
			if err := errors.Join(os.MkdirAll(at, 0o755), os.WriteFile(filepath.Join(at, "look.sh"), nil, 0o644)); err != nil {
				t.Fatal(err)
			}
		}
		lists, refused := Installed(env, []string{"claude"})
		if !works {
			if len(lists) != 0 || len(refused) != 1 || !strings.Contains(refused[0].Why, "isn't installed") {
				t.Errorf("%s: read %d lists, refused %+v", script, len(lists), refused)
			}
			continue
		}
		if len(lists) != 1 || !slices.Equal(lists[0].scripts, []string{filepath.Join(env.Home(), "tools", "scripts", "look.sh")}) {
			t.Fatalf("%s: read %+v, refused %+v", script, lists, refused)
		}
		// They go with a job that only reads, and with no other.
		for readOnly, want := range map[bool][]string{true: lists[0].scripts, false: nil} {
			w := redWatcher(t)
			w.o.Lists = lists
			*lists[0].Events[0].Start.ReadOnly = readOnly
			if w.check(); len(w.started) != 1 || !slices.Equal(w.started[0].Scripts, want) {
				t.Errorf("a job with read_only %v got %+v", readOnly, w.started)
			}
		}
	}
}

func TestInstalledWithNothingToRead(t *testing.T) {
	if lists, refused := Installed(homeAt(t.TempDir()), nil); lists != nil || refused != nil {
		t.Errorf("with no Claude Code: %v, %v", lists, refused)
	}
	for _, broken := range [][2]string{{"{", "{}"}, {"{}", "{"}} {
		if lists, refused := Installed(plugins(t, broken[0], broken[1], nil), nil); lists != nil || len(refused) != 1 || !strings.Contains(refused[0].Why, "can't be read") {
			t.Errorf("with a broken file: %v, %v", lists, refused)
		}
	}
}

// The page that documents the format holds a whole list, which must work.
func TestTheDocumentedListIsRead(t *testing.T) {
	page := readFile(t, "../../../wiki/internals/Event-Watcher.md")
	_, rest, _ := strings.Cut(page, "```yaml\n")
	example, _, found := strings.Cut(rest, "```\n")
	if !found {
		t.Fatal("the page has no example list")
	}
	l := readList(t, example)
	if l.limit() != 2 || len(l.Events) != 2 {
		t.Errorf("read %+v", l)
	}
	for name, q := range questions {
		if !strings.Contains(page, "| `"+name+"` |") {
			t.Errorf("the page doesn't describe %s", name)
		}
		for _, w := range append(append([]string{}, q.takes...), q.says...) {
			if !regexp.MustCompile("`" + w + "[`:]").MatchString(page) {
				t.Errorf("the page doesn't name %s, which %s takes", w, name)
			}
		}
	}
}
