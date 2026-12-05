package e2e

import (
	"encoding/json"
	"errors"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strings"
	"testing"
)

// The build commit, stamped at build time and read back (#819).
//
// `agentmd status` used to print `0.1.0-dev` whatever was built, so a daemon
// behind main looked current. This builds the real binary with the flags
// scripts/daemon-ldflags.sh prints, reads the stamp back from /status's JSON,
// and reads the release the hooks run from the status text (task 211: it
// replaced a comparison with a primary clone, which nothing runs any more).
func TestStatusNamesTheStampedBuildCommit(t *testing.T) {
	built := "aaaaaaaabcdefabcdefabcdefabcdefabcdefabc"
	pkg := "github.com/alexherrero/agentm/daemon/internal/buildinfo"
	bin := buildStamped(t, "-X "+pkg+".commit="+built+" -X "+pkg+".modified=false -X main.version=v0.0.0-e2e")

	release := t.TempDir()
	writeFile(t, filepath.Join(release, "VERSION"), "10.12.0\n"+built+"\n")
	t.Setenv("AGENTM_HOME", release)

	env := newVault(t)
	// A config written before task 211 still carries the installer's clone
	// record; it is ignored.
	env.setConfigKey(t, "source_clones", map[string]any{"agentm": t.TempDir()})
	d := start(t, bin, env)
	defer d.kill(t)

	var payload struct {
		Version string `json:"version"`
		Build   struct {
			Commit   string `json:"commit"`
			Modified bool   `json:"modified"`
			Stamp    string `json:"stamp"`
		} `json:"build"`
	}
	blob := d.httpGet(t, "/status")
	if err := json.Unmarshal(blob, &payload); err != nil {
		t.Fatalf("undecodable status: %v\n%s", err, blob)
	}
	if payload.Build.Commit != built || payload.Build.Stamp != "build-script" || payload.Build.Modified {
		t.Fatalf("status build = %+v, want commit %s stamped by the build script, unmodified", payload.Build, built)
	}
	if payload.Version != "v0.0.0-e2e" {
		t.Errorf("status version = %q, want the stamped v0.0.0-e2e", payload.Version)
	}

	out := statusText(t, bin, env, d)
	for _, want := range []string{
		"agentmd v0.0.0-e2e",
		"running " + built[:8],
		"release  10.12.0 (" + release + ")",
	} {
		if !strings.Contains(out, want) {
			t.Errorf("`agentmd status` is missing %q:\n%s", want, out)
		}
	}
	if strings.Contains(out, "clone") && !strings.Contains(out, "enclosing clone") {
		t.Errorf("`agentmd status` still reports a clone:\n%s", out)
	}
}

// buildStamped compiles agentmd with the given -ldflags, as the deploy script
// does. Not cached with buildDaemon: the stamp is the point.
func buildStamped(t *testing.T, ldflags string) string {
	t.Helper()
	name := "agentmd"
	if runtime.GOOS == "windows" {
		name += ".exe"
	}
	out := filepath.Join(t.TempDir(), name)
	cmd := exec.Command("go", "build", "-ldflags", ldflags, "-o", out, "./cmd/agentmd")
	cmd.Dir = repoRoot(t)
	cmd.Env = append(os.Environ(), "CGO_ENABLED=0")
	if msg, err := cmd.CombinedOutput(); err != nil {
		t.Fatalf("go build: %v\n%s", err, msg)
	}
	return out
}

// statusText runs `agentmd status` whatever its exit code: a scratch vault's
// health is not what this test asks about.
func statusText(t *testing.T, bin string, env *vaultEnv, d *proc) string {
	t.Helper()
	out, err := exec.Command(bin, "status", "--config", env.config, "--port", d.port(t)).CombinedOutput()
	var exit *exec.ExitError
	if err != nil && !errors.As(err, &exit) {
		t.Fatalf("agentmd status: %v\n%s", err, out)
	}
	return string(out)
}

func writeFile(t *testing.T, path, body string) {
	t.Helper()
	if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(path, []byte(body), 0o644); err != nil {
		t.Fatal(err)
	}
}
