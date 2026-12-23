package update

import (
	"bytes"
	"cmp"
	"context"
	"encoding/xml"
	"errors"
	"fmt"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"slices"
	"strconv"
	"strings"
	"time"

	"github.com/alexherrero/agentm/daemon/internal/hookrt"
)

const (
	daemonLabel = "com.agentm.daemon"
	runnerLabel = "com.agentm.runner"
	daemonUnit  = "agentmd.service"
	runnerTimer = "agentm-runner.timer"
)

// ensureService is the memory daemon as a login service, running the binary just
// installed.
func (u *updater) ensureService(changed bool) error {
	manager, err := u.serviceManager()
	if err != nil {
		return err
	}
	start := u.launchdService
	switch manager {
	case "":
		u.say("no login service here for the memory daemon: run `agentmd serve` yourself")
		return nil
	case "systemd":
		start = u.systemdService
	}
	did, err := start(changed)
	if err != nil {
		return err
	}
	health := fmt.Sprintf("http://127.0.0.1:%d/health", u.daemonPort())
	wait := 45
	if set := u.env.Get("AGENTM_DAEMON_HEALTH_TIMEOUT"); set != "" {
		if wait, err = strconv.Atoi(set); err != nil || wait < 0 {
			return fmt.Errorf("AGENTM_DAEMON_HEALTH_TIMEOUT=%s is not a whole number of seconds", set)
		}
	}
	for deadline := time.Now().Add(time.Duration(wait) * time.Second); !answers(health); time.Sleep(500 * time.Millisecond) {
		if time.Now().After(deadline) {
			return fmt.Errorf("it does not answer on %s", health)
		}
	}
	u.say("memory daemon %s (%s)", cmp.Or(did, "running"), manager)
	return nil
}

// serviceManager is launchd, systemd, or "" for a machine whose daemon its owner
// runs.
func (u *updater) serviceManager() (string, error) {
	switch chosen := u.env.Get("AGENTM_SERVICE_MANAGER"); chosen {
	case "launchd", "systemd":
		return chosen, nil
	case "none":
		return "", nil
	case "":
	default:
		return "", fmt.Errorf("AGENTM_SERVICE_MANAGER=%s is not launchd, systemd or none", chosen)
	}
	if runtime.GOOS == "darwin" {
		return "launchd", nil
	}
	if _, err := exec.LookPath(cmp.Or(u.env.Get("AGENTM_SYSTEMCTL"), "systemctl")); err == nil {
		return "systemd", nil
	}
	return "", nil
}

func (u *updater) daemonPort() int {
	set, _ := u.settings().Get("daemon.port")
	if port, err := strconv.Atoi(set); err == nil && port >= 0 {
		return port
	}
	return 7821
}

func answers(address string) bool {
	local := http.Client{Transport: &http.Transport{DisableKeepAlives: true}, Timeout: 2 * time.Second} // through no proxy
	answer, err := local.Get(address)
	if err != nil {
		return false
	}
	answer.Body.Close()
	return answer.StatusCode == http.StatusOK
}

// ── launchd ──────────────────────────────────────────────────────────────────

func (u *updater) launchctl(argv ...string) result {
	return u.run(append([]string{cmp.Or(u.env.Get("AGENTM_LAUNCHCTL"), "launchctl")}, argv...))
}

func domain() string { return fmt.Sprintf("gui/%d", os.Getuid()) }

func (u *updater) plist(label string) string {
	return filepath.Join(u.home, "Library", "LaunchAgents", label+".plist")
}

// retryAfter is how long launchd is given between tries.
var retryAfter = time.Second

func (u *updater) launchdService(changed bool) (string, error) {
	path, job := u.plist(daemonLabel), domain()+"/"+daemonLabel
	if !hookrt.Exists(path) { // one that is there is the operator's, and stays as it is
		logs := filepath.Join(u.home, "Library", "Logs", "agentm")
		if err := os.MkdirAll(logs, 0o755); err != nil {
			return "", err
		}
		if err := put(strings.NewReader(daemonPlist(u.bin(), filepath.Join(logs, "daemon.log"))), path, 0o644); err != nil {
			return "", err
		}
		u.say("wrote %s", path)
	}
	loaded := func() bool { return u.launchctl("print", job).code == 0 }
	if !loaded() {
		// bootout returns before the job is gone, so one refusal is not the answer.
		for try := 1; u.launchctl("bootstrap", domain(), path).code != 0 && !loaded(); try++ {
			if try == 5 {
				return "", fmt.Errorf("its launchd job did not load: launchctl bootstrap %s %s", domain(), path)
			}
			time.Sleep(retryAfter)
		}
		u.launchctl("kickstart", job) // a loaded job launchd has not spawned yet
		return "started", nil
	}
	if !changed {
		return "", nil
	}
	if r := u.launchctl("kickstart", "-k", job); r.code != 0 {
		return "", fmt.Errorf("it was not restarted: %s", r.last())
	}
	return "restarted", nil
}

// daemonPlist is the launchd agent, as Python's plistlib and a source install's
// install.sh --daemon write it.
func daemonPlist(bin, log string) string {
	text := func(s string) string {
		var b bytes.Buffer
		xml.EscapeText(&b, []byte(s))
		return strings.NewReplacer("&#34;", `"`, "&#39;", "'").Replace(b.String())
	}
	return `<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
	<key>EnvironmentVariables</key>
	<dict>
		<key>PATH</key>
		<string>/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:` + text(bin) + `</string>
	</dict>
	<key>KeepAlive</key>
	<true/>
	<key>Label</key>
	<string>` + daemonLabel + `</string>
	<key>ProcessType</key>
	<string>Standard</string>
	<key>ProgramArguments</key>
	<array>
		<string>` + text(filepath.Join(bin, "agentmd")) + `</string>
		<string>serve</string>
	</array>
	<key>RunAtLoad</key>
	<true/>
	<key>StandardErrorPath</key>
	<string>` + text(log) + `</string>
	<key>StandardOutPath</key>
	<string>` + text(log) + `</string>
	<key>ThrottleInterval</key>
	<integer>10</integer>
</dict>
</plist>
`
}

// ── systemd ──────────────────────────────────────────────────────────────────

func (u *updater) unit(name string) string {
	config := cmp.Or(u.env.Get("XDG_CONFIG_HOME"), filepath.Join(u.home, ".config"))
	return filepath.Join(config, "systemd", "user", name)
}

func (u *updater) systemctl(argv ...string) result {
	return u.run(append([]string{cmp.Or(u.env.Get("AGENTM_SYSTEMCTL"), "systemctl"), "--user"}, argv...))
}

func (u *updater) systemdService(changed bool) (string, error) {
	unit := u.unit(daemonUnit)
	do := func(what string) error {
		if r := u.systemctl(what, daemonUnit); r.code != 0 {
			return fmt.Errorf("systemctl --user %s %s: %s", what, daemonUnit, r.last())
		}
		return nil
	}
	if !hookrt.Exists(unit) { // one that is there is the operator's, and stays as it is
		from, err := os.Open(filepath.Join(u.current(), "templates", "services", daemonUnit))
		if err != nil {
			return "", err
		}
		defer from.Close()
		if err := put(from, unit, 0o644); err != nil {
			return "", err
		}
		u.say("wrote %s", unit)
		if r := u.systemctl("daemon-reload"); r.code != 0 {
			return "", fmt.Errorf("systemd did not read %s: %s (is a systemd user manager running?)", unit, r.last())
		}
	}
	if u.systemctl("is-enabled", "--quiet", daemonUnit).code != 0 {
		if err := do("enable"); err != nil {
			return "", err
		}
	}
	if u.systemctl("is-active", "--quiet", daemonUnit).code != 0 {
		return "started", do("start")
	}
	if changed {
		return "restarted", do("restart")
	}
	return "", nil
}

// ── other programs ───────────────────────────────────────────────────────────

type result struct {
	code     int // 127 when it did not run, or ran out of time
	out, err string
}

// last is the last line a program said, which says what went wrong.
func (r result) last() string {
	said := cmp.Or(strings.TrimSpace(r.err), strings.TrimSpace(r.out))
	if said == "" {
		return fmt.Sprintf("exit %d", r.code)
	}
	return said[strings.LastIndex(said, "\n")+1:]
}

type runOption func(*exec.Cmd, *time.Duration)

func with(name, value string) runOption {
	return func(c *exec.Cmd, _ *time.Duration) { c.Env = append(c.Env, name+"="+value) }
}
func unset(name string) runOption {
	return func(c *exec.Cmd, _ *time.Duration) {
		c.Env = slices.DeleteFunc(c.Env, func(kv string) bool { return strings.HasPrefix(kv, name+"=") })
	}
}
func from(dir string) runOption {
	return func(c *exec.Cmd, _ *time.Duration) { c.Dir = dir }
}
func within(limit time.Duration) runOption {
	return func(_ *exec.Cmd, l *time.Duration) { *l = limit }
}

// run starts another program with nothing of this shell's say on which AgentM to
// use, and with no way to leave Python's cache in a release.
func (u *updater) run(argv []string, options ...runOption) result {
	limit := 120 * time.Second
	cmd := &exec.Cmd{}
	for _, kv := range os.Environ() {
		if name, _, _ := strings.Cut(kv, "="); name != "AGENTM_HOME" && name != "AGENTM_ROOT" {
			cmd.Env = append(cmd.Env, kv)
		}
	}
	cmd.Env = append(cmd.Env, "PYTHONDONTWRITEBYTECODE=1")
	for _, o := range options {
		o(cmd, &limit)
	}
	ctx, cancel := context.WithTimeout(context.Background(), limit)
	defer cancel()
	c := exec.CommandContext(ctx, argv[0], argv[1:]...)
	var out, err bytes.Buffer
	c.Env, c.Dir, c.Stdout, c.Stderr, c.WaitDelay = cmd.Env, cmd.Dir, &out, &err, time.Second
	failed := c.Run()
	var exit *exec.ExitError
	switch {
	case ctx.Err() != nil:
		return result{127, "", fmt.Sprintf("%s gave no answer in %s", argv[0], limit)}
	case errors.As(failed, &exit):
		return result{exit.ExitCode(), out.String(), err.String()}
	case failed != nil && !errors.Is(failed, exec.ErrWaitDelay):
		return result{127, "", failed.Error()}
	}
	return result{0, out.String(), err.String()}
}
