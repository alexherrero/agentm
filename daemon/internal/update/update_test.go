//go:build !windows

package update

import (
	"archive/tar"
	"bytes"
	"compress/gzip"
	"crypto/sha256"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"syscall"
	"testing"

	"github.com/alexherrero/agentm/daemon/internal/hookrt"
)

// The updater's cases are in scripts/test_agentm_update.py, which runs the built
// command. Here are the faults nothing outside the process can cause.

func archive(t *testing.T, top string, files map[string]string) []byte {
	t.Helper()
	var out bytes.Buffer
	gz := gzip.NewWriter(&out)
	w := tar.NewWriter(gz)
	for name, body := range files {
		if err := w.WriteHeader(&tar.Header{Name: top + "/" + name, Size: int64(len(body)), Mode: 0o755, Typeflag: tar.TypeReg}); err != nil {
			t.Fatal(err)
		}
		io.WriteString(w, body)
	}
	if err := errors.Join(w.Close(), gz.Close()); err != nil {
		t.Fatal(err)
	}
	return out.Bytes()
}

// published serves releases 1.0.0 and 1.1.0, and returns the environment of an
// empty home that installs from there.
func published(t *testing.T) (env hookrt.Env, home string) {
	t.Helper()
	target, err := hostTarget()
	if err != nil {
		t.Skip(err)
	}
	mux := http.NewServeMux()
	for _, v := range []string{"1.0.0", "1.1.0"} {
		hook := `agentmd="${AGENTM_HOME:-$HOME/.local/share/agentm/current}/bin/agentmd"; [ -x "$agentmd" ] || { [ -n "$AGENTM_HOME" ] || exit 0; ` +
			`echo "agentm: AGENTM_HOME is set to $AGENTM_HOME, which has no bin/agentmd" >&2; exit 1; }; "$agentmd" hook session-start`
		sums := ""
		for name, body := range map[string][]byte{
			"agentm-" + v: archive(t, "agentm-"+v, map[string]string{
				"VERSION": v + "\nabc\n", "harness/hooks/lib/locate-agentm.sh": "echo \"$AGENTM_HOME\"\n",
				"claude/agentm/hooks/hooks.json": fmt.Sprintf(`{"hooks": {"SessionStart": [{"hooks": [{"command": %q}]}]}}`, hook),
			}),
			"agentm-" + v + "-" + target: archive(t, "agentm-"+v+"-"+target, map[string]string{
				"agentmd": "#!/bin/sh\necho 'agentmd v" + v + " session-start'\n", "agentmdream": "#!/bin/sh\n# " + v + "\n",
			}),
		} {
			sums += fmt.Sprintf("%x  %s.tar.gz\n", sha256.Sum256(body), name)
			mux.HandleFunc("/download/v"+v+"/"+name+".tar.gz", func(w http.ResponseWriter, _ *http.Request) { w.Write(body) })
		}
		mux.HandleFunc("/download/v"+v+"/"+sumsFile, func(w http.ResponseWriter, _ *http.Request) { io.WriteString(w, sums) })
	}
	server := httptest.NewServer(mux)
	t.Cleanup(server.Close)
	if home, err = filepath.EvalSymlinks(t.TempDir()); err != nil {
		t.Fatal(err)
	}
	set := map[string]string{"HOME": home, "AGENTM_RELEASES_URL": server.URL, "AGENTM_SERVICE_MANAGER": "none"}
	return hookrt.Env{Getenv: func(k string) string { return set[k] }}, home
}

// installed is everything a refused update must leave as it was.
func installed(t *testing.T, home string) string {
	t.Helper()
	var all []string
	for _, dir := range []string{".local/bin", ".local/share/agentm", ".local/share/agentm/releases"} {
		found, _ := os.ReadDir(filepath.Join(home, dir))
		for _, e := range found {
			path := filepath.Join(home, dir, e.Name())
			to, _ := os.Readlink(path)
			body, _ := os.ReadFile(path)
			all = append(all, fmt.Sprintf("%s -> %s %x", path, to, sha256.Sum256(body)))
		}
	}
	return strings.Join(all, "\n")
}

func TestAFullDiskChangesNothing(t *testing.T) {
	full := &os.PathError{Op: "write", Path: "there", Err: syscall.ENOSPC}
	copyFails := func(when string) func() {
		return func() {
			copyTo = func(to io.Writer, from io.Reader) (int64, error) {
				if f, ok := to.(*os.File); ok && strings.Contains(f.Name(), when) {
					return 0, full
				}
				return io.Copy(to, from)
			}
		}
	}
	for what, c := range map[string]struct {
		fails func()
		says  string
	}{
		"downloading":          {copyFails(".tar.gz"), "could not download"},
		"unpacking":            {copyFails(".partial-"), "did not unpack"},
		"keeping the release":  {func() { rename = func(string, string) error { return full } }, "could not unpack"},
		"copying the binaries": {copyFails(".agentmdream.new-"), "could not copy the binaries"},
		"switching":            {func() { symlink = func(string, string) error { return full } }, "could not point current"},
	} {
		t.Run(what, func(t *testing.T) {
			env, home := published(t)
			if problems, err := Run(Asked{Version: "1.0.0"}, env, io.Discard); err != nil || len(problems) > 0 {
				t.Fatal(problems, err)
			}
			before := installed(t, home)
			c.fails()
			t.Cleanup(func() { copyTo, symlink, rename = io.Copy, os.Symlink, os.Rename })
			_, err := Run(Asked{Version: "1.1.0"}, env, io.Discard)
			if !errors.Is(err, syscall.ENOSPC) || !strings.Contains(err.Error(), c.says) {
				t.Errorf("it said %v", err)
			}
			after := installed(t, home)
			if what == "copying the binaries" || what == "switching" {
				// The release is checked and kept by then; the next run finds it there.
				after = strings.Join(without(strings.Split(after, "\n"), "/releases/1.1.0 "), "\n")
			}
			if after != before {
				t.Errorf("it left\n%s\nand had\n%s", after, before)
			}
			copyTo, symlink, rename = io.Copy, os.Symlink, os.Rename
			if problems, err := Run(Asked{Version: "1.0.0"}, env, io.Discard); err != nil || len(problems) > 0 {
				t.Fatal(problems, err)
			}
			if to := pointedAt(filepath.Join(home, ".local/share/agentm/previous")); to != "" {
				t.Errorf("the release in use is its own rollback: %s", to)
			}
		})
	}
}

func TestNothingRunsWhileTheRollbackCannotBeRecorded(t *testing.T) {
	env, home := published(t)
	previous := filepath.Join(home, ".local/share/agentm/previous")
	run := func(asked Asked, unfinished bool) {
		t.Helper()
		if problems, err := Run(asked, env, io.Discard); err != nil || (len(problems) > 0) != unfinished {
			t.Fatal(problems, err)
		}
	}
	run(Asked{Version: "1.0.0"}, false)
	run(Asked{Version: "1.1.0"}, false)
	rename = func(from, to string) error {
		if filepath.Base(to) == "previous" {
			return syscall.ENOSPC
		}
		return os.Rename(from, to)
	}
	t.Cleanup(func() { rename = os.Rename })
	run(Asked{Version: "1.0.0"}, true) // `previous` still says 1.0.0, and it should say 1.1.0
	before := installed(t, home)
	for _, asked := range []Asked{{Rollback: true}, {Version: "1.1.0"}, {}} {
		if _, err := Run(asked, env, io.Discard); !errors.Is(err, syscall.ENOSPC) || !strings.Contains(err.Error(), "to roll back to") {
			t.Errorf("%+v: %v", asked, err)
		}
	}
	if after := installed(t, home); after != before {
		t.Errorf("it left\n%s\nand had\n%s", after, before)
	}
	rename = os.Rename
	run(Asked{Rollback: true}, false)
	if now, back := pointedAt(filepath.Join(home, ".local/share/agentm/current")), pointedAt(previous); now != "1.1.0" || back != "1.0.0" {
		t.Errorf("current is %q and previous %q", now, back)
	}
}

func without(lines []string, any ...string) (left []string) {
	for _, l := range lines {
		drop := false
		for _, a := range any {
			drop = drop || strings.Contains(l, a)
		}
		if !drop {
			left = append(left, l)
		}
	}
	return left
}

func TestWhereTheLatestIsAsked(t *testing.T) {
	for _, c := range []struct{ page, api, want string }{
		{"", "", "https://api.github.com/repos/alexherrero/agentm/releases/latest"},
		{"https://mirror.example/agentm/releases", "", ""}, // a server that is not GitHub has no releases API
		{"https://mirror.example/agentm/releases", "https://mirror.example/latest", "https://mirror.example/latest"},
		{"", "http://127.0.0.1:9/latest", "http://127.0.0.1:9/latest"},
		{"", "http://example.com/latest", "refused"},
		{"http://localhost.example.com", "", "refused"},
	} {
		set := map[string]string{"AGENTM_RELEASES_URL": c.page, "AGENTM_RELEASES_API_URL": c.api}
		u := &updater{env: hookrt.Env{Getenv: func(k string) string { return set[k] }}}
		got, err := u.latestURL()
		if err != nil {
			got = "refused"
		}
		if got != c.want {
			t.Errorf("%q, %q: %q, %v", c.page, c.api, got, err)
		}
	}
}

func TestARedirectOffHTTPSIsRefused(t *testing.T) {
	ask := func(address string) *http.Request {
		r, err := http.NewRequest(http.MethodGet, address, nil)
		if err != nil {
			t.Fatal(err)
		}
		return r
	}
	for _, c := range []struct {
		from, to string
		ok       bool
	}{
		{"https://github.com/x", "https://objects.example/y", true},
		{"http://127.0.0.1:8/x", "http://127.0.0.1:9/y", true},
		{"http://127.0.0.1:8/x", "https://objects.example/y", true},
		{"https://github.com/x", "http://example.com/x", false},
		{"https://github.com/x", "http://127.0.0.1:9/x", false},
		{"http://127.0.0.1:8/x", "http://example.com/x", false},
		{"https://github.com/x", "ftp://example.com/x", false},
	} {
		if err := client.CheckRedirect(ask(c.to), []*http.Request{ask(c.from)}); (err == nil) != c.ok {
			t.Errorf("%s to %s: %v", c.from, c.to, err)
		}
	}
}

func TestNoProgramIsToldWhichAgentMToUse(t *testing.T) {
	t.Setenv("AGENTM_HOME", "/elsewhere")
	t.Setenv("AGENTM_ROOT", "/elsewhere")
	u := &updater{}
	if r := u.run([]string{"sh", "-c", `echo "$AGENTM_HOME$AGENTM_ROOT $ASKED"`}, with("ASKED", "yes")); r.out != " yes\n" {
		t.Errorf("%+v", r)
	}
}

func TestTheLaunchdFileHoldsAnyPath(t *testing.T) {
	got := daemonPlist(`/Users/x/a & <b> "c"/bin`, "/l")
	if !strings.Contains(got, `<string>/Users/x/a &amp; &lt;b&gt; "c"/bin/agentmd</string>`) {
		t.Error(got)
	}
}

// The template's crontab line spells the home folder as $HOME, and crontab is the
// login user's whichever HOME this runs in.
func TestAPurgeKeepsTheMemoryHoweverItsPathIsSaid(t *testing.T) {
	base, err := filepath.EvalSymlinks(t.TempDir())
	if err != nil {
		t.Fatal(err)
	}
	t.Chdir(base)
	home, alias := filepath.Join(base, "home"), filepath.Join(base, "alias")
	state := filepath.Join(home, ".local", "state", "agentm")
	if err := os.Mkdir(home, 0o755); err != nil {
		t.Fatal(err)
	}
	unmounted := filepath.Join("home", ".local", "state", "agentm", "unmounted")
	for link, to := range map[string]string{alias: home, "straight": unmounted, "twice": "straight",
		filepath.Join(home, "up"): filepath.Join("..", unmounted), "loop": "loop", "grows": "grows/sub",
		"inner": filepath.Join("home", ".local", "state", "agentm", "sub"), "back": "inner/../unmounted",
		"slash": filepath.Join(base, unmounted) + "/"} {
		if err := os.Symlink(to, link); err != nil {
			t.Fatal(err)
		}
	}
	for _, c := range []struct{ name, home, memory, xdg, stays string }{
		{"a relative state folder", home, filepath.Join(base, "state", "agentm"), "state", filepath.Join(base, "state", "agentm")},
		{"a relative memory folder", home, filepath.Join("home", ".local", "state", "agentm", "notes"), "", state},
		{"a link to a disk that is not mounted", home, filepath.Join(base, "straight"), "", state},
		{"a link to that link", home, filepath.Join(base, "twice"), "", state},
		{"the same through another name of HOME", alias, filepath.Join(alias, "up"), "", state},
		{"a folder of a disk that is not mounted", home, filepath.Join(base, "straight", "notes"), "", state},
		{"a link through a link and up again", home, filepath.Join(base, "back"), "", state},
		{"the same, said outright", home, base + "/inner/../unmounted", "", state},
	} {
		set := map[string]string{"HOME": c.home, "MEMORY_ROOT": c.memory, "XDG_STATE_HOME": c.xdg,
			"AGENTM_SERVICE_MANAGER": "none", "AGENTM_CRONTAB": filepath.Join(base, "no-crontab")}
		if err := os.MkdirAll(c.stays, 0o755); err != nil {
			t.Fatal(err)
		}
		problems, err := Uninstall(true, hookrt.Env{Getenv: func(k string) string { return set[k] }}, io.Discard)
		if err != nil || len(problems) != 1 || !strings.Contains(problems[0], "was left in place") {
			t.Errorf("%s: %q, %v", c.name, problems, err)
		}
		if !hookrt.IsDir(c.stays) {
			t.Fatalf("%s: %s was removed", c.name, c.stays)
		}
	}
	for link, to := range map[string]string{"slash": filepath.Join(base, unmounted), "straight/../x": filepath.Join(state, "x"),
		home + "/none/../x": filepath.Join(home, "x"), "/": "/"} {
		if got := real(link); got != to {
			t.Errorf("%s leads to %s, not %s", link, got, to)
		}
	}
	for _, loop := range []string{"loop", "grows"} {
		if got := real(loop); !strings.HasPrefix(got, filepath.Join(base, loop)) {
			t.Errorf("%s leads to %s", loop, got)
		}
	}
	// An empty one is the memory folder all the same.
	empty := filepath.Join(home, ".agentm")
	if err := os.MkdirAll(empty, 0o755); err != nil {
		t.Fatal(err)
	}
	for _, memory := range []string{empty, home} {
		set := map[string]string{"HOME": home, "MEMORY_ROOT": memory, "AGENTM_SERVICE_MANAGER": "none", "AGENTM_CRONTAB": "no-crontab"}
		if problems, err := Uninstall(true, hookrt.Env{Getenv: func(k string) string { return set[k] }}, io.Discard); err != nil || !hookrt.IsDir(empty) {
			t.Error("an empty folder of the memory was removed", memory, problems, err)
		}
	}
}

func TestAPurgeKeepsTheMemoryWhateverItsCase(t *testing.T) {
	home := t.TempDir()
	for _, c := range []struct{ there, said string }{{"Memory", ""}, {"Notes", "notes"}} {
		note := filepath.Join(home, ".agentm", c.there, "note.md")
		if err := errors.Join(os.MkdirAll(filepath.Dir(note), 0o755), os.WriteFile(note, []byte("mine"), 0o644)); err != nil {
			t.Fatal(err)
		}
		if !hookrt.Exists(filepath.Join(home, ".AGENTM")) {
			t.Skip("this disk tells the two spellings apart")
		}
		set := map[string]string{"HOME": home, "AGENTM_SERVICE_MANAGER": "none", "AGENTM_CRONTAB": filepath.Join(home, "no-crontab")}
		if c.said != "" {
			set["MEMORY_ROOT"] = filepath.Join(home, ".agentm", c.said)
		}
		if _, err := Uninstall(true, hookrt.Env{Getenv: func(k string) string { return set[k] }}, io.Discard); err != nil || !hookrt.Exists(note) {
			t.Fatalf("%s was removed (%v)", note, err)
		}
	}
}

// A job that will not unload would go on running the tree its jobs just left.
func TestARunnerJobThatDoesNotStopIsNotMoved(t *testing.T) {
	home, log := t.TempDir(), filepath.Join(t.TempDir(), "calls")
	put := func(path, body string) string {
		if err := errors.Join(os.MkdirAll(filepath.Dir(path), 0o755), os.WriteFile(path, []byte(body), 0o755)); err != nil {
			t.Fatal(err)
		}
		return path
	}
	share := filepath.Join(home, ".local/share/agentm")
	put(filepath.Join(share, "current", runnerScript), "echo \"$@\" >> '"+log+"'\n")
	set := map[string]string{"HOME": home, "PATH": os.Getenv("PATH"),
		"AGENTM_LAUNCHCTL": put(filepath.Join(home, "launchctl"), "#!/bin/sh\n[ \"$1\" = print ]\n")}
	was := retryAfter
	retryAfter = 0
	t.Cleanup(func() { retryAfter = was })
	u := &updater{env: hookrt.Env{Getenv: func(k string) string { return set[k] }}, home: home, out: io.Discard}
	err := u.moveRunner(&trigger{path: filepath.Join(home, "job.plist"), tree: "/old/tree"})
	if err == nil || !strings.Contains(err.Error(), "did not stop") || !strings.Contains(err.Error(), "/old/tree") {
		t.Error(err)
	}
	if ran, _ := os.ReadFile(log); strings.Count(string(ran), "\n") != 1 || !strings.Contains(string(ran), "--check") {
		t.Errorf("the jobs were moved: %s", ran)
	}
	if !hookrt.Exists(filepath.Join(share, ".runner-stopped")) {
		t.Error("a job that stops late would never be loaded again")
	}
}

func TestACrontabLineIsSaidInTheLoginUsersOwnHome(t *testing.T) {
	home, other := t.TempDir(), t.TempDir()
	stub := filepath.Join(home, "crontab")
	line := "*/30 * * * * /bin/bash $HOME/.local/share/agentm/current/scripts/agentm-runner.sh run"
	if err := os.WriteFile(stub, []byte("#!/bin/sh\necho '"+line+"'\n"), 0o755); err != nil {
		t.Fatal(err)
	}
	set := map[string]string{"HOME": home, "AGENTM_CRONTAB": stub, "AGENTM_SERVICE_MANAGER": "none"}
	env := hookrt.Env{Getenv: func(k string) string { return set[k] }}
	was := loginHome
	t.Cleanup(func() { loginHome = was })
	for whose, said := range map[string]bool{home: true, other: false, "": false} {
		loginHome = func() string { return whose }
		var out bytes.Buffer
		if problems, err := Uninstall(false, env, &out); err != nil || len(problems) > 0 {
			t.Fatal(problems, err)
		}
		if strings.Contains(out.String(), "crontab -e") != said {
			t.Errorf("the login user's home is %q: %s", whose, out.String())
		}
	}
}
