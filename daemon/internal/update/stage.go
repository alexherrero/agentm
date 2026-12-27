package update

import (
	"archive/tar"
	"cmp"
	"compress/gzip"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"regexp"
	"slices"
	"strings"
	"time"

	"github.com/alexherrero/agentm/daemon/internal/hookrt"
)

// digestFile says which files a kept release was made from.
const digestFile = ".package-sha256"

// The three calls a full or failing disk stops, for the tests to stop.
var (
	copyTo  = io.Copy
	symlink = os.Symlink
	rename  = os.Rename
)

// stage puts a checked, healthy release in releases/, and returns its folder. One
// already there is left as it is, so `current` never changes under its readers.
func (u *updater) stage(got download) (string, error) {
	if err := os.MkdirAll(u.releases(), 0o755); err != nil {
		return "", fmt.Errorf("cannot write %s: %w", u.releases(), err)
	}
	partial, err := os.MkdirTemp(u.releases(), "."+got.version+".partial-*")
	if err != nil {
		return "", fmt.Errorf("cannot write %s: %w", u.releases(), err)
	}
	defer os.RemoveAll(partial)
	root := filepath.Join(partial, got.version) // its own name, so nothing sees a half-made release
	if err := extract(got.pkg, root, "agentm-"+got.version, nil); err != nil {
		return "", err
	}
	if err := extract(got.daemon, filepath.Join(root, "bin"), strings.TrimSuffix(filepath.Base(got.daemon), ".tar.gz"), append(slices.Clone(binaries), newer...)); err != nil {
		return "", err
	}
	if err := os.WriteFile(filepath.Join(root, digestFile), []byte(got.digest), 0o644); err != nil {
		return "", fmt.Errorf("could not unpack %s: %w", got.version, err)
	}
	if err := u.health(root, got.version); err != nil {
		return "", err
	}
	inUse := []string{pointedAt(u.current()), pointedAt(u.previous())}
	beside := got.version + "-" + got.digest[:8]
	names := []string{got.version, beside}
	for n := 2; n < 100; n++ {
		names = append(names, fmt.Sprintf("%s-%d", beside, n))
	}
	for _, name := range names {
		target := filepath.Join(u.releases(), name)
		if _, err := os.Stat(target); err == nil {
			if held, _ := os.ReadFile(filepath.Join(target, digestFile)); string(held) != got.digest {
				continue // the same version from other files: another candidate
			}
			if u.health(target, got.version) == nil {
				return name, complete(target, root)
			}
			if slices.Contains(inUse, name) {
				continue
			}
			if err := os.RemoveAll(target); err != nil {
				return "", fmt.Errorf("could not unpack %s: %w", got.version, err)
			}
		}
		if err := rename(root, target); err != nil {
			return "", fmt.Errorf("could not unpack %s: %w", got.version, err)
		}
		return name, nil
	}
	return "", fmt.Errorf("too many copies of %s in %s", got.version, u.releases())
}

// complete puts a binary in a kept release that the updater which unpacked it did not
// know. Nothing that is there is changed.
func complete(kept, fresh string) error {
	for _, name := range newer {
		from, to := filepath.Join(fresh, "bin", name), filepath.Join(kept, "bin", name)
		if !hookrt.Exists(from) || there(to) {
			continue
		}
		if err := rename(from, to); err != nil {
			return fmt.Errorf("could not add %s to %s: %w", name, kept, err)
		}
	}
	return nil
}

// extract unpacks top/ of the archive into dest: all of it, or the names in only.
// Plain files alone: a link, or a path that leaves top, stops the install.
func extract(archive, dest, top string, only []string) error {
	name := filepath.Base(archive)
	unpacked := func(err error) error { return fmt.Errorf("%s did not unpack: %w", name, err) }
	f, err := os.Open(archive)
	if err != nil {
		return unpacked(err)
	}
	defer f.Close()
	gz, err := gzip.NewReader(f)
	if err != nil {
		return unpacked(err)
	}
	for in := tar.NewReader(gz); ; {
		m, err := in.Next()
		if errors.Is(err, io.EOF) {
			return nil
		}
		if err != nil {
			return unpacked(err)
		}
		parts := slices.DeleteFunc(strings.Split(m.Name, "/"), func(p string) bool { return p == "" || p == "." })
		if strings.HasPrefix(m.Name, "/") || slices.Contains(parts, "..") || len(parts) == 0 || parts[0] != top {
			return fmt.Errorf("%s holds %s, outside %s/", name, m.Name, top)
		}
		if m.Typeflag == tar.TypeDir {
			continue
		}
		if m.Typeflag != tar.TypeReg || len(parts) == 1 {
			return fmt.Errorf("%s holds %s, which is not a plain file", name, m.Name)
		}
		rel := strings.Join(parts[1:], "/")
		if only != nil && !slices.Contains(only, rel) {
			continue
		}
		mode := os.FileMode(0o644)
		if m.Mode&0o100 != 0 {
			mode = 0o755
		}
		if err := put(in, filepath.Join(dest, filepath.FromSlash(rel)), mode); err != nil {
			return unpacked(err)
		}
	}
}

// put writes a whole file and gives it its mode, whatever this shell's umask is.
func put(from io.Reader, path string, mode os.FileMode) error {
	if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
		return err
	}
	f, err := os.OpenFile(path, os.O_WRONLY|os.O_CREATE|os.O_TRUNC, mode)
	if err != nil {
		return err
	}
	_, err = copyTo(f, from)
	if err == nil {
		err = f.Chmod(mode)
	}
	if shut := f.Close(); err == nil {
		err = shut
	}
	return err
}

// ── is it well ───────────────────────────────────────────────────────────────

// A hook the binary runs, as build_claude_plugin.py's AGENTMD writes it, and a hook
// that is a script of the release's own, as every one was before task 214.
var (
	agentmdHook = regexp.MustCompile("^" + regexp.QuoteMeta(
		`agentmd="${AGENTM_HOME:-$HOME/.local/share/agentm/current}/bin/agentmd"; `+
			`[ -x "$agentmd" ] || { [ -n "$AGENTM_HOME" ] || exit 0; `+
			`echo "agentm: AGENTM_HOME is set to $AGENTM_HOME, which has no bin/agentmd" >&2; exit 1; }; `+
			`"$agentmd"`) + ` hook ([\w-]+)$`)
	scriptHook = regexp.MustCompile(`^bash "\$\{CLAUDE_PLUGIN_ROOT\}/(.+)"$`)
)

// health says whether a release's tree can run AgentM, by the first thing that
// says no.
func (u *updater) health(root, version string) error {
	no := func(format string, a ...any) error {
		return fmt.Errorf("health check of %s failed: %s", version, fmt.Sprintf(format, a...))
	}
	held, _ := os.ReadFile(filepath.Join(root, "VERSION"))
	if said, _, _ := strings.Cut(string(held), "\n"); strings.TrimSuffix(said, "\r") != version {
		return no("its VERSION says %s", cmp.Or(said, "nothing"))
	}
	r := u.run([]string{"bash", filepath.Join(root, "harness", "hooks", "lib", "locate-agentm.sh")}, with("AGENTM_HOME", root))
	if r.code != 0 || strings.TrimSpace(r.out) != root {
		return no("its locator said: %s", r.last())
	}

	plugin := filepath.Join(root, "claude", "agentm")
	commands, err := hookCommands(filepath.Join(plugin, "hooks", "hooks.json"))
	if err != nil {
		return no("hooks.json: %v", err)
	}
	if len(commands) == 0 {
		return no("hooks.json registers nothing")
	}
	for _, name := range binaries {
		if info, err := os.Stat(filepath.Join(root, "bin", name)); err != nil || !info.Mode().IsRegular() || info.Mode()&0o111 == 0 {
			return no("bin/%s is missing", name)
		}
	}
	agentmd := filepath.Join(root, "bin", "agentmd")
	if r := u.run([]string{agentmd, "version"}, within(30*time.Second)); r.code != 0 || !slices.Contains(strings.Fields(r.out), "v"+version) {
		return no("bin/agentmd version said: %s", r.last())
	}
	usage := u.run([]string{agentmd, "hook"}, within(30*time.Second)) // it names each hook it runs
	known := strings.Fields(usage.out + usage.err)
	scripts := false
	for _, command := range commands {
		if m := agentmdHook.FindStringSubmatch(command); m != nil {
			if !slices.Contains(known, m[1]) {
				return no("hooks.json runs %s, a hook bin/agentmd does not have", command)
			}
			continue
		}
		m := scriptHook.FindStringSubmatch(command)
		if m == nil {
			return no("hooks.json runs %s", command)
		}
		script := filepath.Join(plugin, m[1])
		if info, err := os.Stat(script); err != nil || !info.Mode().IsRegular() {
			return no("hooks.json runs %s", command)
		}
		if r := u.run([]string{"bash", "-n", script}); r.code != 0 {
			return no("%s: %s", filepath.Base(script), r.last())
		}
		scripts = true
	}

	// The engine is Python: the background jobs', and those scripts'.
	if scripts || u.jobsOn() {
		in := filepath.Join(root, "scripts")
		path := strings.TrimSuffix(in+string(os.PathListSeparator)+u.env.Get("PYTHONPATH"), string(os.PathListSeparator))
		if r := u.run([]string{"python3", "-c", "import harness_memory, project_brief, runner.cli"}, from(in), with("PYTHONPATH", path)); r.code != 0 {
			return no("its engine does not import: %s", r.last())
		}
	}
	return nil
}

func hookCommands(path string) (commands []string, err error) {
	data, err := os.ReadFile(path)
	if err != nil {
		return nil, err
	}
	var file struct {
		Hooks map[string][]struct {
			Hooks []struct{ Command string }
		}
	}
	if err := json.Unmarshal(data, &file); err != nil {
		return nil, err
	}
	for _, groups := range file.Hooks {
		for _, g := range groups {
			for _, h := range g.Hooks {
				commands = append(commands, h.Command)
			}
		}
	}
	return commands, nil
}
