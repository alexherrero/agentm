//go:build unix

package rerank

import (
	"context"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"syscall"
	"testing"
	"time"
)

// launchd kills a job's process group when the job dies, and that is the only
// thing that ends the model server of a daemon killed outright. A child moved
// to a group of its own survives it.
func TestTheChildSharesTheDaemonsProcessGroup(t *testing.T) {
	dir := t.TempDir()
	pidFile := filepath.Join(dir, "pid")
	model := filepath.Join(dir, "m.gguf")
	if err := os.WriteFile(model, nil, 0o644); err != nil {
		t.Fatal(err)
	}
	bin := filepath.Join(dir, "llama-server")
	script := "#!/bin/sh\necho $$ > " + pidFile + ".new\nmv " + pidFile + ".new " + pidFile + "\nexec sleep 60\n"
	if err := os.WriteFile(bin, []byte(script), 0o755); err != nil {
		t.Fatal(err)
	}

	s := New(Options{Model: Model{Name: "stub", Path: model, CtxTokens: 64}, Binary: bin})
	ctx, cancel := context.WithCancel(context.Background())
	done := make(chan struct{})
	go func() { defer close(done); _, _ = s.runOnce(ctx) }()
	defer func() { cancel(); <-done }()

	var pid int
	for deadline := time.Now().Add(20 * time.Second); pid == 0; {
		if raw, err := os.ReadFile(pidFile); err == nil {
			pid, _ = strconv.Atoi(strings.TrimSpace(string(raw)))
		}
		if pid == 0 && time.Now().After(deadline) {
			t.Fatal("the stub child never started")
		}
		time.Sleep(20 * time.Millisecond)
	}
	got, err := syscall.Getpgid(pid)
	if err != nil {
		t.Fatal(err)
	}
	if want := syscall.Getpgrp(); got != want {
		t.Errorf("the child is in process group %d, the daemon in %d", got, want)
	}

	// And the ordinary path still reaps it.
	cancel()
	<-done
	if err := syscall.Kill(pid, 0); err == nil {
		t.Error("the child outlived its supervisor's shutdown")
	}
}
