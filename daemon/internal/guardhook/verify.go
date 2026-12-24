package guardhook

import (
	"errors"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"syscall"
	"unicode/utf8"

	"github.com/alexherrero/agentm/daemon/internal/hookrt"
)

// VerifyHook is `agentmd hook verify-dispatch`: it runs the saved file's own
// project's check, `.harness/verify.sh` (`verify.ps1` first on Windows), with
// the file's path as its one argument. The check's exit code is the hook's. It
// runs only for a project on this machine's list (SaveChecks); in any other the
// session is told once that it did not.
//
// The project is found from the file, never from the session's folder, which is
// often another project's. One with no check is the normal case: the hook runs
// on every Write and Edit on the machine, and says nothing there.
var VerifyHook = hookrt.Hook{Name: "verify-dispatch", Event: hookrt.PostToolUse, Run: verify}

// keepBytes is how much of each stream is passed on, from its end, where a
// failing check prints its verdict. The host shows a preview of anything over
// 10,000 characters in place of the text.
const keepBytes = 4500

func verify(c *hookrt.Context) hookrt.Result {
	path, _ := c.In.ToolInput()["file_path"].(string)
	if path == "" {
		response, _ := c.In.Payload["tool_response"].(map[string]any)
		path, _ = response["filePath"].(string)
	}
	if path == "" || !hookrt.Exists(path) {
		return hookrt.Result{}
	}
	dir, err := filepath.Abs(filepath.Dir(path))
	if err != nil {
		return hookrt.Result{}
	}
	for _, d := range above(dir) {
		if noProject(c.Env, d) {
			break
		}
		if argv := check(d); argv != nil {
			d = realPath(d)
			if ok, err := SaveChecksIn(c.Env).allows(d); !ok {
				return didNotRun(c, d, argv[len(argv)-1], err)
			}
			return runCheck(append(argv, path))
		}
	}
	return hookrt.Result{}
}

// noProject: a stray ~/.harness/verify.sh must not take every file on the
// machine, and neither must one at `/`. A Windows drive can be a project itself.
func noProject(env hookrt.Env, dir string) bool {
	home := env.Home()
	return home != "" && sameDir(dir, home) || runtime.GOOS != "windows" && dir == "/"
}

// check is how to run the folder's check, nil when it has none.
func check(dir string) []string {
	sh := filepath.Join(dir, ".harness", "verify.sh")
	hasSh := isFile(sh)
	if runtime.GOOS == "windows" {
		hasSh = hasSh && onPath("bash")
		// A .sh counts only where there is a bash, as in the PowerShell hook: a
		// machine without one is not told so on every save. With no pwsh the .sh
		// is run, and a .ps1 with neither is what the hook says it could not run.
		if ps1 := filepath.Join(dir, ".harness", "verify.ps1"); isFile(ps1) && (onPath("pwsh") || !hasSh) {
			return []string{"pwsh", "-NoProfile", "-File", ps1}
		}
	}
	if !hasSh {
		return nil
	}
	if canRun(sh) {
		return []string{sh} // its own first line says what runs it
	}
	// One with no x bit still runs: a check that is there and silently never
	// runs is the most confusing outcome.
	return []string{"bash", sh}
}

func onPath(command string) bool {
	_, err := exec.LookPath(command)
	return err == nil
}

func isFile(p string) bool {
	info, err := os.Stat(p)
	return err == nil && info.Mode().IsRegular()
}

func runCheck(argv []string) hookrt.Result {
	// Files and not pipes, so something the check leaves running in the
	// background does not hold the hook.
	out, outErr := os.CreateTemp("", "agentm-verify-")
	errs, errsErr := os.CreateTemp("", "agentm-verify-")
	for _, f := range []*os.File{out, errs} {
		if f != nil {
			defer os.Remove(f.Name())
			defer f.Close()
		}
	}
	run := func(argv []string) error {
		cmd := exec.Command(argv[0], argv[1:]...)
		if outErr == nil && errsErr == nil {
			cmd.Stdout, cmd.Stderr = out, errs
		}
		return cmd.Run()
	}
	err := run(argv)
	if errors.Is(err, syscall.ENOEXEC) { // no `#!` line: a shell runs it itself
		err = run(append([]string{"bash"}, argv...))
	}
	res := hookrt.Result{Stdout: tail(out), Stderr: tail(errs)}
	if outErr != nil || errsErr != nil {
		res.Stderr = fmt.Sprintf("agentmd hook verify-dispatch: what the check said is lost: %v\n", errors.Join(outErr, errsErr))
	}
	var exit *exec.ExitError
	switch {
	case err == nil:
	case errors.As(err, &exit):
		res.Code = exit.ExitCode()
		if status, ok := exit.Sys().(syscall.WaitStatus); ok && status.Signaled() {
			res.Code = 128 + int(status.Signal()) // as a shell reports it
		}
	default:
		res.Stderr += fmt.Sprintf("agentmd hook verify-dispatch: could not run %s: %v\n", argv[0], err)
		res.Code = 126
	}
	return res
}

// tail is what a stream ends with, never from the middle of a character.
func tail(f *os.File) string {
	if f == nil {
		return ""
	}
	size, err := f.Seek(0, io.SeekEnd)
	if err != nil {
		return ""
	}
	note := ""
	if size > keepBytes {
		note = fmt.Sprintf("[verify output cut to its last %d characters]\n", keepBytes)
	}
	b := make([]byte, min(size, keepBytes))
	n, _ := f.ReadAt(b, size-int64(len(b)))
	b = b[:n]
	for i := 0; note != "" && i < utf8.UTFMax-1 && len(b) > 0 && !utf8.RuneStart(b[0]); i++ {
		b = b[1:]
	}
	return note + string(b)
}
