// Package vaultlock is the lock that Go and Python writers of one vault share,
// in the protocol scripts/vault_lock.py speaks.
package vaultlock

import (
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"os"
	"os/signal"
	"path/filepath"
	"runtime"
	"strconv"
	"strings"
	"sync"
	"syscall"
	"time"
)

// VaultStale is vault_mutex's stale window, which every taker of a vault's lock
// must share: a shorter one would steal it from a live holder.
const VaultStale = 10 * time.Second

// ErrHeld is returned when the lock is held by a live holder.
type ErrHeld struct {
	Dir string
	Age time.Duration
}

func (e *ErrHeld) Error() string {
	return fmt.Sprintf("lock %s is held (last heartbeat %s ago)", e.Dir, e.Age.Round(time.Millisecond))
}

// Lock is a directory lock in the protocol scripts/vault_lock.py speaks:
// the lock is a directory created with mkdir (atomic on every filesystem
// that matters), liveness is the directory's own mtime — a heartbeat touches
// it every `stale/2` — and a holder whose heartbeat is older than `stale` is
// dead and may be taken over. The protocol carries no PID, so a holder killed
// with -9 leaves a frozen mtime and is taken over only after the stale window.
//
// Two locks use it: the vault mutex the Python writers share (Dir, the same
// sha256-of-realpath key, so a write here waits for a capture there and the
// other way round), and the dreaming pass's singleton, which only Go takes and
// which names its holder's pid (AcquireNamed).
type Lock struct {
	Dir   string
	named bool
	stale time.Duration
	stop  chan struct{}
	done  chan struct{}
	once  sync.Once
}

// Dir is `<cache or home/.cache>/agentm/locks/<sha256(realpath(vault))>/lock`,
// where cache is $XDG_CACHE_HOME: byte for byte what vault_lock.py's
// `_lockdir_for` derives, so the two implementations contend on the same
// directory.
func Dir(cache, home, vault string) (string, error) {
	abs, err := filepath.Abs(vault)
	if err != nil {
		return "", err
	}
	real, err := RealPath(abs)
	if err != nil {
		real = abs
	}
	sum := sha256.Sum256([]byte(real))
	if cache == "" {
		if home == "" {
			return "", errors.New("no home folder to keep the lock in")
		}
		cache = filepath.Join(home, ".cache")
	}
	return filepath.Join(cache, "agentm", "locks", hex.EncodeToString(sum[:]), "lock"), nil
}

// Acquire takes the lock at `dir`, waiting up to `wait` for a live holder to
// release it and taking over a holder whose heartbeat is older than `stale`.
// A holder still alive past the wait returns *ErrHeld.
//
// The lock directory stays empty. Python takes over a dead holder with rmdir,
// which fails on a directory with anything in it, and then tries again without
// end. The folder above it, named for the vault, goes when the lock does: every
// vault has its own, and a test's vault is a new one each time.
func Acquire(dir string, stale, wait time.Duration) (*Lock, error) {
	l, err := acquire(dir, stale, wait, false)
	if err != nil {
		_ = os.Remove(filepath.Dir(dir)) // made here for nothing; one in use is not empty
	}
	return l, err
}

// AcquireNamed is Acquire with the holder's pid in the lock, so that the next
// taker can ask the kernel whether the holder is alive and take over a kill
// -9'd one at once. For a lock only Go takes. A reused pid only delays the
// takeover to the heartbeat rule; it never steals a live lock, because a live
// holder keeps its heartbeat fresh.
func AcquireNamed(dir string, stale, wait time.Duration) (*Lock, error) {
	return acquire(dir, stale, wait, true)
}

func acquire(dir string, stale, wait time.Duration, named bool) (*Lock, error) {
	if stale <= 0 {
		stale = 30 * time.Second
	}
	deadline := time.Now().Add(wait)
	backoff := 25 * time.Millisecond
	misses := 0
	for {
		l := &Lock{Dir: dir, named: named, stale: stale, stop: make(chan struct{}), done: make(chan struct{})}
		err := l.take()
		if err == nil {
			if named {
				_ = os.WriteFile(filepath.Join(dir, "pid"), []byte(strconv.Itoa(os.Getpid())), 0o644)
			}
			go l.heartbeat()
			return l, nil
		}
		if errors.Is(err, os.ErrNotExist) || errors.Is(err, syscall.EINVAL) {
			// The folder above is not there yet, or a holder's release has just
			// removed it; macOS says "invalid" when it goes during the mkdir.
			if misses++; misses > 2 {
				time.Sleep(time.Millisecond)
			}
			// "Exists" is a folder that went between MkdirAll's two looks at it.
			if err = os.MkdirAll(filepath.Dir(dir), 0o755); err == nil || errors.Is(err, os.ErrExist) {
				if misses > 2 && time.Now().After(deadline) {
					return nil, &ErrHeld{Dir: dir}
				}
				continue
			}
		}
		if runtime.GOOS == "windows" && errors.Is(err, os.ErrPermission) && time.Now().Before(deadline) {
			// Windows says this, and not "exists", to the loser of two mkdirs
			// at the same moment, and of a folder being removed. Elsewhere it is
			// a folder nobody may write, and there is nothing to wait for.
			time.Sleep(5 * time.Millisecond)
			continue
		}
		if !errors.Is(err, os.ErrExist) {
			return nil, err
		}
		age, ok := lockAge(dir)
		// Not ok is a lock that went between the mkdir and the stat, or a link to
		// nowhere, which never goes: either way it is waited for, not spun on.
		if ok && (age > stale || holderDead(dir)) {
			// A dead holder. Remove and retry; a concurrent taker loses the
			// mkdir race cleanly. One that will not go is waited for like a live
			// one, or this would go round for ever.
			if os.RemoveAll(dir) == nil {
				continue
			}
		}
		if time.Now().After(deadline) {
			return nil, &ErrHeld{Dir: dir, Age: age}
		}
		time.Sleep(min(backoff, time.Until(deadline)))
		if backoff < 250*time.Millisecond {
			backoff *= 2
		}
	}
}

// holderDead reports whether the pid the lock names is gone. A lock with
// no pid file (a Python holder) or an unreadable one is not known dead.
func holderDead(dir string) bool {
	blob, err := os.ReadFile(filepath.Join(dir, "pid"))
	if err != nil {
		return false
	}
	pid, err := strconv.Atoi(strings.TrimSpace(string(blob)))
	if err != nil || pid <= 0 {
		return false
	}
	alive, known := processAlive(pid)
	return known && !alive
}

func lockAge(dir string) (time.Duration, bool) {
	st, err := os.Stat(dir)
	if err != nil {
		return 0, false
	}
	return time.Since(st.ModTime()), true
}

func (l *Lock) heartbeat() {
	defer close(l.done)
	t := time.NewTicker(l.stale / 2)
	defer t.Stop()
	for {
		select {
		case <-l.stop:
			return
		case <-t.C:
			now := time.Now()
			_ = os.Chtimes(l.Dir, now, now)
		}
	}
}

// Release stops the heartbeat and removes the lock directory. Idempotent.
func (l *Lock) Release() {
	l.once.Do(func() {
		close(l.stop)
		<-l.done
		held.Lock()
		defer held.Unlock()
		l.remove()
		delete(held.locks, l)
	})
}

func (l *Lock) remove() {
	_ = os.RemoveAll(l.Dir)
	if !l.named {
		_ = os.Remove(filepath.Dir(l.Dir)) // refused while another holder's lock is in it
	}
}

// held is every lock this process has. A lock is made and removed under the
// mutex, so that ReleaseOnSignal finds each one it must remove and none that is
// already another process's.
var held = struct {
	sync.Mutex
	locks map[*Lock]bool
}{locks: map[*Lock]bool{}}

// take makes the lock directory, or says why not.
func (l *Lock) take() error {
	held.Lock()
	defer held.Unlock()
	err := os.Mkdir(l.Dir, 0o755)
	if err == nil {
		held.locks[l] = true
	}
	return err
}

// ReleaseAll removes every lock this process holds, for one about to end with
// work it gave up on still running. No lock can be taken after it.
func ReleaseAll() {
	held.Lock() // and never unlocked
	for l := range held.locks {
		l.remove()
	}
}

// ReleaseOnSignal makes an interrupt or a SIGTERM end the process with its
// locks removed, as vault_lock.py's handlers do. Without it the next writer
// waits out the stale window. For a command that has no shutdown of its own.
func ReleaseOnSignal() {
	c := make(chan os.Signal, 1)
	for _, s := range []os.Signal{os.Interrupt, syscall.SIGTERM} {
		if !signal.Ignored(s) {
			signal.Notify(c, s)
		}
	}
	go func() {
		s := <-c
		ReleaseAll()
		code := 1
		if n, ok := s.(syscall.Signal); ok {
			code = 128 + int(n)
		}
		os.Exit(code)
	}()
}
