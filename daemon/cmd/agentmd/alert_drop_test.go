package main

import (
	"io"
	"log/slog"
	"net"
	"os"
	"path/filepath"
	"runtime"
	"strings"
	"sync/atomic"
	"testing"
	"time"

	"github.com/alexherrero/agentm/daemon/internal/config"
	"github.com/alexherrero/agentm/daemon/internal/health"
	"github.com/alexherrero/agentm/daemon/internal/notify"
)

// relay counts connections: a daemon that opens none has mailed nothing.
func relay(t *testing.T) (string, *atomic.Int32) {
	t.Helper()
	ln, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { ln.Close() })
	var n atomic.Int32
	go func() {
		for {
			c, err := ln.Accept()
			if err != nil {
				return
			}
			n.Add(1)
			c.Close()
		}
	}()
	return "smtp://" + ln.Addr().String(), &n
}

// TestTheDaemonSendsNoMailWhileTheDropIsTheOnlySender is the daemon's half of
// the switch (task 212); scripts/test_mail_drop.py holds the scheduled jobs'.
// The first case proves the same alert does reach the relay when both send.
func TestTheDaemonSendsNoMailWhileTheDropIsTheOnlySender(t *testing.T) {
	if runtime.GOOS == "windows" {
		t.Skip("the stand-in ssh is a shell script")
	}
	for _, only := range []bool{false, true} {
		bin := t.TempDir()
		script := "#!/bin/sh\ncat > '" + bin + "/message'\necho accepted 1.json\n"
		if err := os.WriteFile(filepath.Join(bin, "ssh"), []byte(script), 0o755); err != nil {
			t.Fatal(err)
		}
		t.Setenv("PATH", bin+string(os.PathListSeparator)+os.Getenv("PATH"))
		url, mails := relay(t)
		cfg := &config.Config{
			StateDir: t.TempDir(), EngineStateDir: t.TempDir(),
			Email:    config.EmailConfig{To: "me@example.com", SMTPURL: url, Off: only},
			MailDrop: config.MailDropConfig{Host: "drop@example.com", To: "me@example.com", OnlySender: only},
		}
		rep := health.Report{Level: health.LevelRed, Alerts: []health.Alert{
			{Code: health.AlertIndexStale, Detail: "no pass"}, {Code: "queue-age", Detail: "old"}}}
		log := slog.New(slog.NewTextHandler(io.Discard, nil))
		alertUrgent(time.Now(), rep, cfg, log, notify.New(cfg.Email, cfg.StateDir), notify.NewDrop(cfg.MailDrop, cfg.StateDir))

		if got := mails.Load() > 0; got == only {
			t.Errorf("only sender %v: the daemon reached the relay = %v", only, got)
		}
		msg, err := os.ReadFile(filepath.Join(bin, "message"))
		if err != nil || !strings.Contains(string(msg), "memory daemon is red: index-stale\"") {
			t.Errorf("only sender %v: the drop got %q (%v)", only, msg, err)
		}
		if _, err := os.Stat(filepath.Join(cfg.EngineStateDir, notify.UrgentLogName)); err != nil {
			t.Errorf("only sender %v: the alert was not logged for the weekly email: %v", only, err)
		}
	}
}
