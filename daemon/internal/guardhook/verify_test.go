package guardhook

import (
	"bytes"
	"encoding/json"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strings"
	"testing"
	"time"
	"unicode/utf8"

	"github.com/alexherrero/agentm/daemon/internal/hookrt"
)

type project struct {
	t          *testing.T
	root, home string
}

func newProject(t *testing.T) *project {
	t.Helper()
	if _, err := exec.LookPath("bash"); err != nil {
		t.Skip("no bash here")
	}
	root := realPath(t.TempDir())
	p := &project{t: t, root: root, home: filepath.Join(root, "home")}
	p.write("home/x", "")
	return p
}

func (p *project) write(rel, text string) string {
	return (&world{t: p.t, root: p.root}).write(rel, text)
}

func (p *project) script(rel, text string) string {
	path := p.write(rel, text)
	if err := os.Chmod(path, 0o755); err != nil {
		p.t.Fatal(err)
	}
	return path
}

func (p *project) save(path string) (string, string, int) {
	p.t.Helper()
	b, _ := json.Marshal(map[string]any{"hook_event_name": "PostToolUse", "tool_name": "Write", "tool_input": map[string]any{"file_path": path}})
	var out, errs bytes.Buffer
	env := map[string]string{"HOME": p.home, "USERPROFILE": p.home}
	code := hookrt.Main(VerifyHook, nil, bytes.NewReader(b), &out, &errs, hookrt.Env{Getenv: func(k string) string { return env[k] }})
	return out.String(), errs.String(), code
}

// The check is the saved file's project's, not the session's folder's.
func TestTheFilesOwnProjectIsChecked(t *testing.T) {
	p := newProject(t)
	p.script("session/.harness/verify.sh", "#!/usr/bin/env bash\necho wrong project\n")
	p.script("proj/.harness/verify.sh", "#!/usr/bin/env bash\necho \"checked $1\"; echo bad >&2; exit 3\n")
	file := p.write("proj/a/b/f.txt", "x")
	t.Chdir(filepath.Join(p.root, "session"))
	out, errs, code := p.save(file)
	if out != "checked "+file+"\n" || errs != "bad\n" || code != 3 {
		t.Fatalf("exit %d\n%s%s", code, out, errs)
	}
	t.Chdir(filepath.Join(p.root, "proj", "a"))
	if out, _, code := p.save(filepath.Join("b", "f.txt")); !strings.HasPrefix(out, "checked b") || code != 3 {
		t.Fatalf("a path from the session's folder: exit %d, %q", code, out)
	}
}

// ~/.harness/verify.sh is no project's, however the home folder is reached.
func TestTheHomeFolderIsNoProject(t *testing.T) {
	p := newProject(t)
	p.script("home/.harness/verify.sh", "#!/usr/bin/env bash\necho took it\n")
	file := p.write("home/notes/f.txt", "x")
	if out, errs, code := p.save(file); out+errs != "" || code != 0 {
		t.Fatalf("exit %d, %q %q", code, out, errs)
	}
	link := filepath.Join(p.root, "link-home")
	if err := os.Symlink(p.home, link); err != nil {
		t.Skip("no links here")
	}
	if out, errs, code := p.save(filepath.Join(link, "notes", "f.txt")); out+errs != "" || code != 0 {
		t.Fatalf("through a link: exit %d, %q %q", code, out, errs)
	}
}

// A script with no `#!` line runs, as it does from a shell, whether or not it
// is marked executable.
func TestAScriptWithNoFirstLineRuns(t *testing.T) {
	p := newProject(t)
	p.script("one/.harness/verify.sh", "echo \"ran $1\"\nexit 5\n")
	p.write("two/.harness/verify.sh", "echo \"ran $1\"\nexit 5\n")
	for _, name := range []string{"one", "two"} {
		file := p.write(name+"/f.txt", "x")
		if out, errs, code := p.save(file); out != "ran "+file+"\n" || errs != "" || code != 5 {
			t.Errorf("%s: exit %d, %q %q", name, code, out, errs)
		}
	}
}

func TestAScriptThatCannotStartSaysSo(t *testing.T) {
	if runtime.GOOS == "windows" {
		t.Skip("bash reads the script there, and its first line is a comment")
	}
	p := newProject(t)
	p.script("proj/.harness/verify.sh", "#!/no/such/interpreter\n")
	out, errs, code := p.save(p.write("proj/f.txt", "x"))
	if code != 126 || out != "" || !strings.Contains(errs, "could not run") || !strings.Contains(errs, "verify.sh") {
		t.Fatalf("exit %d, %q %q", code, out, errs)
	}
}

// Something a check leaves running holds its output open, and not the hook.
func TestWhatACheckLeavesRunningDoesNotHoldTheHook(t *testing.T) {
	p := newProject(t)
	p.script("proj/.harness/verify.sh", "#!/usr/bin/env bash\nsleep 20 &\necho done\n")
	file := p.write("proj/f.txt", "x")
	begun := time.Now()
	out, _, code := p.save(file)
	if took := time.Since(begun); took > 10*time.Second || out != "done\n" || code != 0 {
		t.Fatalf("%s, exit %d, %q", took, code, out)
	}
}

// Each stream keeps its end, and the cut never leaves half a character.
func TestALongOutputKeepsItsEnd(t *testing.T) {
	p := newProject(t)
	for _, pad := range []string{"", "a", "ab"} { // every place in a three-byte character
		p.write("proj/text", strings.Repeat("€", 3000)+pad+"END")
		p.script("proj/.harness/verify.sh", "#!/usr/bin/env bash\ncd \"$(dirname \"$1\")\"\ncat text; cat text >&2; exit 1\n")
		out, errs, code := p.save(p.write("proj/f.txt", "x"))
		for _, s := range []string{out, errs} {
			note, kept, _ := strings.Cut(s, "\n")
			if code != 1 || !strings.Contains(note, "cut to its last 4500") || !strings.HasSuffix(kept, pad+"END") ||
				len(kept) > keepBytes || len(kept) < keepBytes-3 || !utf8.ValidString(kept) {
				t.Errorf("pad %q: exit %d, note %q, %d bytes kept, valid %v", pad, code, note, len(kept), utf8.ValidString(kept))
			}
		}
	}
	p.write("proj/text", strings.Repeat("x", keepBytes))
	if out, _, _ := p.save(filepath.Join(p.root, "proj", "f.txt")); out != strings.Repeat("x", keepBytes) {
		t.Errorf("an output of exactly the limit was changed: %d bytes", len(out))
	}
}

// The check's own files are gone when the hook ends.
func TestNoFileIsLeftBehind(t *testing.T) {
	p := newProject(t)
	tmp := t.TempDir()
	for _, k := range []string{"TMPDIR", "TMP", "TEMP"} {
		t.Setenv(k, tmp)
	}
	p.script("proj/.harness/verify.sh", "#!/usr/bin/env bash\necho hi\n")
	if out, _, _ := p.save(p.write("proj/f.txt", "x")); out != "hi\n" {
		t.Fatalf("%q", out)
	}
	left, err := os.ReadDir(tmp)
	if err != nil || len(left) != 0 {
		t.Fatalf("left %v, %v", left, err)
	}
}

func TestWindowsPrefersThePowerShellCheck(t *testing.T) {
	if runtime.GOOS != "windows" {
		t.Skip("Windows only")
	}
	p := newProject(t)
	p.write("proj/.harness/verify.sh", "echo from sh\n")
	file := p.write("proj/f.txt", "x")
	if out, errs, code := p.save(file); strings.TrimSpace(out) != "from sh" || code != 0 {
		t.Fatalf("only a .sh: exit %d, %q %q", code, out, errs)
	}
	p.write("proj/.harness/verify.ps1", "Write-Output \"from ps1 $($args[0])\"\nexit 4\n")
	if out, errs, code := p.save(file); strings.TrimSpace(out) != "from ps1 "+file || code != 4 {
		t.Fatalf("both: exit %d, %q %q", code, out, errs)
	}
	// With no pwsh, the .sh is what can run.
	bash, _ := exec.LookPath("bash")
	t.Setenv("PATH", filepath.Dir(bash))
	if _, err := exec.LookPath("pwsh"); err == nil {
		t.Skip("bash and pwsh share a folder here")
	}
	if out, errs, code := p.save(file); strings.TrimSpace(out) != "from sh" || code != 0 {
		t.Fatalf("no pwsh: exit %d, %q %q", code, out, errs)
	}
}
