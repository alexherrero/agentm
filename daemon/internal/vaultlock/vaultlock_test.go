package vaultlock

import (
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strings"
	"syscall"
	"testing"
	"time"
)

func TestTheLockIsWherePythonLooksForIt(t *testing.T) {
	cache, vault := t.TempDir(), t.TempDir()
	got, err := Dir(cache, "", vault)
	if err != nil {
		t.Fatal(err)
	}
	real, _ := filepath.EvalSymlinks(vault)
	sum := sha256.Sum256([]byte(real))
	if want := filepath.Join(cache, "agentm", "locks", hex.EncodeToString(sum[:]), "lock"); got != want {
		t.Errorf("Dir = %s, want %s (sha256 of the realpath, hex, under the cache root)", got, want)
	}
	home := t.TempDir()
	if got, err := Dir("", home, vault); err != nil || !strings.HasPrefix(got, filepath.Join(home, ".cache")) {
		t.Errorf("with no cache named: %s, %v", got, err)
	}
	if got, err := Dir("", "", vault); err == nil {
		t.Errorf("with no home either: %s", got)
	}
}

// python runs a script beside the real vault_lock.py, with the vault as its
// first argument, and is what it printed.
func python(t *testing.T, cache, vault, script string) *exec.Cmd {
	t.Helper()
	py, err := exec.LookPath("python3")
	if err != nil {
		if py, err = exec.LookPath("python"); err != nil {
			t.Skip("no Python here to share the lock with")
		}
	}
	scripts, err := filepath.Abs("../../../scripts")
	if err != nil {
		t.Fatal(err)
	}
	cmd := exec.Command(py, "-c", "import sys\nsys.path.insert(0, sys.argv[2])\nfrom vault_lock import vault_mutex, LockTimeout\n"+script, vault, scripts)
	cmd.Env = append(os.Environ(), "XDG_CACHE_HOME="+cache, "PYTHONDONTWRITEBYTECODE=1")
	cmd.Stderr = os.Stderr
	return cmd
}

const tries = `
try:
    with vault_mutex(sys.argv[1], timeout=0.5): print("got it")
except LockTimeout: print("held")
`

func TestAPythonWriterWaitsForAGoOne(t *testing.T) {
	cache, vault := t.TempDir(), t.TempDir()
	dir, err := Dir(cache, "", vault)
	if err != nil {
		t.Fatal(err)
	}
	l, err := Acquire(dir, 10*time.Second, time.Second)
	if err != nil {
		t.Fatal(err)
	}
	says := func(want string) {
		t.Helper()
		out, err := python(t, cache, vault, tries).Output()
		if got := strings.TrimSpace(string(out)); err != nil || got != want {
			t.Errorf("Python: %q (%v), want %q", got, err, want)
		}
	}
	says("held")
	l.Release()
	says("got it")
}

func TestAGoWriterWaitsForAPythonOne(t *testing.T) {
	cache, vault := t.TempDir(), t.TempDir()
	dir, err := Dir(cache, "", vault)
	if err != nil {
		t.Fatal(err)
	}
	cmd := python(t, cache, vault, "with vault_mutex(sys.argv[1]):\n    print('held', flush=True)\n    sys.stdin.read()\n")
	in, _ := cmd.StdinPipe()
	out, _ := cmd.StdoutPipe()
	if err := cmd.Start(); err != nil {
		t.Fatal(err)
	}
	if _, err := out.Read(make([]byte, 4)); err != nil {
		t.Fatal(err)
	}
	var held *ErrHeld
	if _, err := Acquire(dir, 10*time.Second, 100*time.Millisecond); !errors.As(err, &held) {
		t.Errorf("while Python holds it: %v", err)
	}
	in.Close()
	if err := cmd.Wait(); err != nil {
		t.Fatal(err)
	}
	l, err := Acquire(dir, 10*time.Second, time.Second)
	if err != nil {
		t.Fatalf("after Python let go: %v", err)
	}
	l.Release()
}

// A host kills a hook that runs too long, and Python must get past the lock
// it leaves: its takeover is an rmdir, which a file in the lock would stop.
func TestPythonTakesOverFromAKilledGoHolder(t *testing.T) {
	cache, vault := t.TempDir(), t.TempDir()
	dir, err := Dir(cache, "", vault)
	if err != nil {
		t.Fatal(err)
	}
	l, err := Acquire(dir, time.Hour, time.Second) // so long that it is never touched again
	if err != nil {
		t.Fatal(err)
	}
	defer l.Release()
	old := time.Now().Add(-time.Minute)
	if err := os.Chtimes(dir, old, old); err != nil {
		t.Fatal(err)
	}
	cmd := python(t, cache, vault, tries)
	var out strings.Builder
	cmd.Stdout = &out
	if err := cmd.Start(); err != nil {
		t.Fatal(err)
	}
	stuck := time.AfterFunc(20*time.Second, func() { cmd.Process.Kill() })
	defer stuck.Stop()
	if err := cmd.Wait(); err != nil || strings.TrimSpace(out.String()) != "got it" {
		t.Errorf("Python: %q (%v)", out.String(), err)
	}
}

func TestAHolderKeepsItsLockFresh(t *testing.T) {
	dir := filepath.Join(t.TempDir(), "lock")
	l, err := Acquire(dir, 200*time.Millisecond, time.Second)
	if err != nil {
		t.Fatal(err)
	}
	defer l.Release()
	old := time.Now().Add(-time.Hour)
	if err := os.Chtimes(dir, old, old); err != nil {
		t.Fatal(err)
	}
	for end := time.Now().Add(10 * time.Second); ; time.Sleep(20 * time.Millisecond) {
		if age, _ := lockAge(dir); age < time.Minute {
			return
		}
		if time.Now().After(end) {
			t.Fatal("the holder never touched its lock again, so the next taker would steal it")
		}
	}
}

func TestADeadLockThatWillNotGoIsNotWaitedForForever(t *testing.T) {
	dir := filepath.Join(t.TempDir(), "lock")
	if err := os.MkdirAll(dir, 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(dir, "keep"), nil, 0o644); err != nil {
		t.Fatal(err)
	}
	old := time.Now().Add(-time.Hour)
	if err := os.Chtimes(dir, old, old); err != nil {
		t.Fatal(err)
	}
	if err := os.Chmod(dir, 0o555); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { os.Chmod(dir, 0o755) })
	if os.Remove(filepath.Join(dir, "keep")) == nil {
		t.Skip("this user, or this system, removes it anyway")
	}
	said := make(chan error, 1)
	go func() {
		_, err := Acquire(dir, 10*time.Second, 50*time.Millisecond)
		said <- err
	}()
	var held *ErrHeld
	select {
	case err := <-said:
		if !errors.As(err, &held) {
			t.Errorf("got %v, want it held", err)
		}
	case <-time.After(10 * time.Second):
		t.Error("still trying")
	}
}

func TestAGoWriterTakesOverADeadHoldersLock(t *testing.T) {
	dir := filepath.Join(t.TempDir(), "lock")
	if err := os.MkdirAll(dir, 0o755); err != nil {
		t.Fatal(err)
	}
	old := time.Now().Add(-time.Minute)
	if err := os.Chtimes(dir, old, old); err != nil {
		t.Fatal(err)
	}
	l, err := Acquire(dir, 10*time.Second, 100*time.Millisecond)
	if err != nil {
		t.Fatalf("a holder a minute past its last heartbeat is dead: %v", err)
	}
	l.Release()
}

func TestALinkToNowhereIsNotWaitedForForever(t *testing.T) {
	root := t.TempDir()
	dir := filepath.Join(root, "lock")
	if err := os.Symlink(filepath.Join(root, "gone"), dir); err != nil {
		t.Skip("no links here")
	}
	said := make(chan error, 1)
	go func() {
		_, err := Acquire(dir, 10*time.Second, 50*time.Millisecond)
		said <- err
	}()
	select {
	case err := <-said:
		if err == nil {
			t.Error("took a lock that was never made")
		}
	case <-time.After(10 * time.Second):
		t.Error("still trying")
	}
}

func TestAWaitEndsAtItsLimit(t *testing.T) {
	dir := filepath.Join(t.TempDir(), "lock")
	l, err := Acquire(dir, time.Minute, time.Second)
	if err != nil {
		t.Fatal(err)
	}
	defer l.Release()
	const wait = 480 * time.Millisecond // the backoff's own steps end at 780
	started := time.Now()
	if _, err := Acquire(dir, time.Minute, wait); err == nil {
		t.Fatal("took a held lock")
	}
	if took := time.Since(started); took < wait || took > wait+200*time.Millisecond {
		t.Errorf("asked to wait %s, waited %s", wait, took)
	}
}

func TestAStoppedHolderLeavesNoLock(t *testing.T) {
	if dir := os.Getenv("AGENTM_TEST_HOLD"); dir != "" {
		ReleaseOnSignal()
		if _, err := Acquire(dir, time.Minute, time.Second); err != nil {
			t.Fatal(err)
		}
		time.Sleep(time.Minute)
	}
	if runtime.GOOS == "windows" {
		t.Skip("Windows ends a process with no signal to it")
	}
	dir := filepath.Join(t.TempDir(), "vault", "lock")
	c := exec.Command(os.Args[0], "-test.run=^TestAStoppedHolderLeavesNoLock$")
	c.Env = append(os.Environ(), "AGENTM_TEST_HOLD="+dir)
	if err := c.Start(); err != nil {
		t.Fatal(err)
	}
	defer c.Process.Kill()
	for end := time.Now().Add(20 * time.Second); ; time.Sleep(10 * time.Millisecond) {
		if _, ok := lockAge(dir); ok {
			break
		}
		if time.Now().After(end) {
			t.Fatal("the holder never took the lock")
		}
	}
	if err := c.Process.Signal(syscall.SIGTERM); err != nil {
		t.Fatal(err)
	}
	c.Wait()
	if got := c.ProcessState.ExitCode(); got != 128+int(syscall.SIGTERM) {
		t.Errorf("exit %d", got)
	}
	if _, err := os.Stat(filepath.Dir(dir)); !os.IsNotExist(err) {
		t.Errorf("the lock, or the vault's folder above it, is still there: %v", err)
	}
}

// The folder above a vault's lock is the vault's own, and nothing else is ever in
// it. The one above a named lock belongs to whoever named it.
func TestTheVaultsFolderGoesWithItsLock(t *testing.T) {
	dir := filepath.Join(t.TempDir(), "vault", "lock")
	l, err := Acquire(dir, time.Minute, time.Second)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := Acquire(dir, time.Minute, 0); err == nil {
		t.Fatal("took a held lock")
	} else if _, ok := lockAge(dir); !ok {
		t.Fatal("a writer that gave up removed the holder's lock")
	}
	l.Release()
	if _, err := os.Stat(filepath.Dir(dir)); !os.IsNotExist(err) {
		t.Errorf("the vault's folder was left: %v", err)
	}
	if l, err = AcquireNamed(dir, time.Minute, 0); err != nil { // no time to wait is still one try
		t.Fatal(err)
	}
	l.Release()
	if _, err := os.Stat(filepath.Dir(dir)); err != nil {
		t.Errorf("a named lock took the folder above it along: %v", err)
	}
}

// Nobody holds a lock that cannot be made.
func TestACacheNobodyMayWriteIsSaidAtOnce(t *testing.T) {
	cache := t.TempDir()
	if err := os.Chmod(cache, 0o555); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { os.Chmod(cache, 0o755) })
	if os.Mkdir(filepath.Join(cache, "probe"), 0o755) == nil {
		t.Skip("this user, or this system, writes it anyway")
	}
	started := time.Now()
	_, err := Acquire(filepath.Join(cache, "vault", "lock"), time.Minute, 5*time.Second)
	if !errors.Is(err, os.ErrPermission) {
		t.Errorf("got %v, want a refusal", err)
	}
	if took := time.Since(started); took > 2*time.Second {
		t.Errorf("waited %s for it", took)
	}
}

// Another holder's release removes the vault's folder once it is empty, so it can
// go between the making of it and the making of the lock.
func TestALockIsTakenWhileItsFolderComesAndGoes(t *testing.T) {
	if runtime.GOOS == "windows" {
		t.Skip("Windows answers a folder mid-removal with access denied, a race of its own")
	}
	folder := filepath.Join(t.TempDir(), "vault")
	stop, done := make(chan struct{}), make(chan struct{})
	go func() {
		defer close(done)
		for {
			select {
			case <-stop:
				return
			default:
				for range 200 {
					_ = os.Remove(folder) // refused while the lock is in it
				}
				time.Sleep(time.Millisecond) // or it wins nearly every time
			}
		}
	}()
	defer func() { close(stop); <-done }()
	for i := range 200 {
		l, err := Acquire(filepath.Join(folder, "lock"), time.Minute, 10*time.Second)
		if err != nil {
			t.Fatalf("take %d: %v", i, err)
		}
		l.Release()
	}
}

// A vault reached by another name has the one lock, in both languages.
func TestAVaultBehindALinkHasPythonsLock(t *testing.T) {
	cache, vault := t.TempDir(), t.TempDir()
	link := filepath.Join(t.TempDir(), "linked")
	if runtime.GOOS == "windows" {
		if out, err := exec.Command("cmd", "/c", "mklink", "/J", link, vault).CombinedOutput(); err != nil {
			t.Fatalf("%v: %s", err, out)
		}
	} else if err := os.Symlink(vault, link); err != nil {
		t.Fatal(err)
	}
	for _, name := range []string{vault, link} {
		out, err := python(t, cache, name, "import vault_lock\nprint(vault_lock._lockdir_for(sys.argv[1], None), end='')").Output()
		if err != nil {
			t.Fatal(err)
		}
		if got, err := Dir(cache, "", name); err != nil || got != string(out) {
			t.Errorf("%s: Go locks %s (%v), Python %s", name, got, err, out)
		}
	}
}
