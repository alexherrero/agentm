package update

import (
	"cmp"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"time"

	"github.com/alexherrero/agentm/daemon/internal/hookrt"
)

// launcher is agentm-update once the updater is the binary's.
const launcher = `#!/bin/sh
exec "$HOME/.local/bin/agentmd" update "$@"
`

// activate makes a staged, healthy release the installed one.
func (u *updater) activate(name, folder string) error {
	root, version := filepath.Join(u.releases(), name), versionIn(name)
	runner, err := u.runnerTrigger()
	if err == nil && runner != nil {
		err = u.checkMove(root, runner)
	}
	if err != nil {
		return err
	}
	before := pointedAt(u.current())
	// What a run did not finish is on disk until one does: exit 3 says to run it again.
	pending, restart := u.pending(), filepath.Join(u.share(), ".daemon-restart")
	files, err := u.stageBinaries(root)
	if err != nil {
		return fmt.Errorf("could not copy the binaries: %w", err)
	}
	daemonChanged := !sameFile(files[0].tmp, files[0].final) || hookrt.Exists(restart)
	switching := before != "" && before != name
	if switching {
		err = os.WriteFile(pending, []byte(before), 0o644)
	}
	if err == nil {
		err = point(u.current(), name)
	}
	if err != nil {
		if switching {
			os.Remove(pending) // this run's own: an earlier one's was recorded before it began
		}
		for _, f := range files {
			os.Remove(f.tmp)
		}
		return fmt.Errorf("could not point current at %s: %w", version, err)
	}
	u.say("current is %s", version)

	// `current` has moved: from here a failure is named, and nothing stops the rest.
	step := func(what string, err error) {
		if err != nil {
			u.problem("%s: %v", what, err)
		}
	}
	step("the release to roll back to was not recorded", u.recordPrevious(name))
	if daemonChanged {
		step("that the memory daemon must restart was not noted", os.WriteFile(restart, nil, 0o644))
	}
	for _, f := range files {
		if f.tmp == "" {
			if there(f.final) {
				step(f.final+" was not removed", os.Remove(f.final))
			}
			continue
		}
		step(f.final+" was not replaced", rename(f.tmp, f.final))
		os.Remove(f.tmp)
	}
	step("the installed version was not recorded", u.settings().SetRelease(version))
	step("the memory folder", u.memoryFolder(folder))
	claude := u.claudePlugin()
	step("the older install", u.retireOldInstall(root, claude, u.agyPlugin(version)))
	err = u.ensureService(daemonChanged)
	step("the memory daemon", err)
	if err == nil {
		os.Remove(restart)
	}
	step("the runner", u.moveRunner(runner))
	step("Antigravity's rules", u.geminiRules())
	step("AgentM Watch in Antigravity", u.agyHelper())
	step("the vault's save-time check", u.vaultCheck())
	u.registerTools()
	step("older releases", u.prune())
	return nil
}

// pending names the release to roll back to until `previous` does.
func (u *updater) pending() string { return filepath.Join(u.share(), ".previous-pending") }

func (u *updater) recordPrevious(name string) error {
	old, err := os.ReadFile(u.pending())
	if errors.Is(err, os.ErrNotExist) {
		return nil
	}
	// It is `name` when a switch failed and left `current` where it was, and no release
	// at all when the write of it was cut off.
	if err == nil && string(old) != name && releaseFolder.Match(old) {
		err = point(u.previous(), string(old))
	}
	if err != nil {
		return err
	}
	return os.Remove(u.pending())
}

// point swaps a link in one rename.
func point(link, version string) error {
	tmp := filepath.Join(filepath.Dir(link), fmt.Sprintf(".%s.%d", filepath.Base(link), os.Getpid()))
	defer os.Remove(tmp)
	if err := symlink(filepath.Join("releases", version), tmp); err != nil {
		return err
	}
	return rename(tmp, link)
}

func sameFile(a, b string) bool {
	x, errX := sumOf(a)
	y, errY := sumOf(b)
	return errX == nil && errY == nil && x == y
}

// staged is a copy to put in place, or with no tmp, a binary to take away.
type staged struct{ tmp, final string }

// stageBinaries puts copies beside the live binaries, the daemon's first, so the
// copy that can fail is made before `current` moves and the swap after it is a
// rename. A release that ships its own updater has that one put in place: one from
// before this command did the work keeps working after a rollback to it. A binary the
// release does not have goes, so that no newer release's stays behind.
func (u *updater) stageBinaries(root string) (files []staged, err error) {
	defer func() {
		if err != nil {
			for _, f := range files {
				os.Remove(f.tmp)
			}
		}
	}()
	for _, name := range slices.Concat(binaries, newer, []string{"agentm-update"}) {
		src := filepath.Join(root, "bin", name)
		if name == "agentm-update" {
			src = filepath.Join(root, "scripts", "agentm_update.py")
		}
		f := staged{filepath.Join(u.bin(), fmt.Sprintf(".%s.new-%d", name, os.Getpid())), filepath.Join(u.bin(), name)}
		if slices.Contains(newer, name) && !there(src) {
			files = append(files, staged{final: f.final})
			continue
		}
		files = append(files, f)
		in, err := os.Open(src)
		switch {
		case err == nil:
			err = put(in, f.tmp, 0o755)
			in.Close()
		case name == "agentm-update" && errors.Is(err, os.ErrNotExist):
			err = put(strings.NewReader(launcher), f.tmp, 0o755)
		}
		if err != nil {
			return files, err
		}
	}
	return files, nil
}

// memoryFolder names a memory folder where nothing names one. An existing setting
// stays.
func (u *updater) memoryFolder(chosen string) error {
	file := u.settings()
	if err := file.Check(); err != nil {
		return err
	}
	held, _ := file.Get("vault_path")
	backend, _ := file.Get("storage.backend")
	if held != "" || backend != "" && backend != "vault" {
		if chosen != "" && chosen != filepath.Clean(held) {
			u.say("the memory folder stays %s: --memory-folder changes no existing setting (agentmd config --vault-path does)", cmp.Or(held, backend))
		}
		return nil
	}
	folder := cmp.Or(chosen, filepath.Join(u.home, defaultMemory))
	if err := os.MkdirAll(folder, 0o755); err != nil {
		return err
	}
	if _, _, _, err := file.SetVault(u.env, folder); err != nil {
		return fmt.Errorf("%s was not set: %w", folder, err)
	}
	// SetVault also makes the storage backend `vault`, which needs crickets'
	// obsidian-vault plugin: without it every plan lookup refuses to run. The
	// daemon needs only the folder, so a backend nobody chose stays unchosen.
	if backend == "" {
		if _, err := file.Unset("storage.backend"); err != nil {
			return fmt.Errorf("storage.backend was not cleared: %w", err)
		}
	}
	u.say("memory folder: %s", folder)
	return nil
}

type folder struct {
	name string
	at   time.Time
}

// kept is every release here, the newest first.
func (u *updater) kept() (found []folder) {
	all, _ := os.ReadDir(u.releases())
	for _, e := range all {
		if info, err := e.Info(); err == nil && releaseFolder.MatchString(e.Name()) && hookrt.IsDir(filepath.Join(u.releases(), e.Name())) {
			found = append(found, folder{e.Name(), info.ModTime()})
		}
	}
	slices.SortStableFunc(found, func(a, b folder) int { return b.at.Compare(a.at) })
	return found
}

// prune keeps the running release, the one before it, and the newest of the rest.
// It also clears what a killed run left: the lock is held.
func (u *updater) prune() (err error) {
	for _, left := range []string{filepath.Join(u.releases(), ".*.partial-*"), filepath.Join(u.share(), ".download-*")} {
		found, _ := filepath.Glob(left)
		for _, p := range found {
			err = errors.Join(err, os.RemoveAll(p))
		}
	}
	unrecorded, _ := os.ReadFile(u.pending())
	stay := slices.DeleteFunc([]string{pointedAt(u.current()), cmp.Or(string(unrecorded), pointedAt(u.previous()))}, func(n string) bool { return n == "" })
	all := u.kept()
	for _, f := range all {
		if !slices.Contains(stay, f.name) && len(stay) < keep {
			stay = append(stay, f.name)
		}
	}
	for _, f := range all {
		if !slices.Contains(stay, f.name) {
			err = errors.Join(err, os.RemoveAll(filepath.Join(u.releases(), f.name)))
		}
	}
	return err
}
