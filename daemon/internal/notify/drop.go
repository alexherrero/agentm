package notify

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/json"
	"errors"
	"fmt"
	"os/exec"
	"path/filepath"
	"strings"
	"time"

	"github.com/alexherrero/agentm/daemon/internal/config"
)

// ErrNoDrop means no mail drop is configured: a skip, like ErrUnconfigured.
var ErrNoDrop = errors.New("no mail drop configured (plugins.autonomy.mail_drop)")

const dropTimeout = 60 * time.Second

// Drop hands an urgent alert to another machine of the operator's, which mails
// it (task 212). The memory skill's mail_drop.py is the same hand-over for the
// weekly report and the urgent lane, and documents the message.
type Drop struct {
	cfg       config.MailDropConfig
	statePath string
	// hand is the transport, swappable for tests. Production always uses ssh.
	hand func(cfg config.MailDropConfig, message []byte) error
}

// NewDrop builds a drop with its own record of what it handed over, so an alert
// one route could not deliver is still tried by the other.
func NewDrop(cfg config.MailDropConfig, stateDir string) *Drop {
	return &Drop{cfg: cfg, statePath: filepath.Join(stateDir, "drop-state.json"), hand: handOver}
}

// Configured reports whether a message can be handed over.
func (d *Drop) Configured() bool { return d.cfg.Configured() }

type dropMessage struct {
	Format  int    `json:"format"`
	Kind    string `json:"kind"`
	Source  string `json:"source"`
	To      string `json:"to"`
	At      int64  `json:"at"`
	ID      string `json:"id"`
	Key     string `json:"key"`
	Subject string `json:"subject"`
	Text    string `json:"text"`
}

// Send hands one alert over unless the same conditions already went today.
//
// The id is the day and the conditions, so a message whose answer got lost is
// the same message when it is tried again, and the other machine mails it once.
func (d *Drop) Send(now time.Time, fingerprint, subject, body string) (bool, error) {
	if !d.Configured() {
		return false, ErrNoDrop
	}
	today := now.UTC().Format("2006-01-02")
	sum := sha256.Sum256([]byte(fingerprint))
	msg, err := json.Marshal(dropMessage{
		Format: 1, Kind: "urgent", Source: "agentm", To: d.cfg.To, At: now.Unix(),
		ID: fmt.Sprintf("daemon-%s-%x", today, sum[:6]),
		// The day is in the key because the other machine holds back a repeat
		// of a key for some hours, and a new day's reminder is not a repeat.
		Key: "daemon:" + fingerprint + ":" + today, Subject: scrubHeader(subject), Text: body,
	})
	if err != nil {
		return false, err
	}
	return oncePerDay(d.statePath, now, fingerprint, func() error { return d.hand(d.cfg, msg) })
}

// sshArgs is the ssh command line. It never prompts, never trusts a host it has
// not met, and opens no tunnel.
func sshArgs(cfg config.MailDropConfig) []string {
	args := []string{"-T"}
	for _, option := range []string{"BatchMode=yes", "StrictHostKeyChecking=yes", "ConnectTimeout=15",
		"ServerAliveInterval=10", "ServerAliveCountMax=3", "ClearAllForwardings=yes"} {
		args = append(args, "-o", option)
	}
	if cfg.IdentityFile != "" {
		args = append(args, "-o", "IdentitiesOnly=yes", "-i", cfg.IdentityFile)
	}
	return append(args, cfg.Host, "urgent")
}

func handOver(cfg config.MailDropConfig, message []byte) error {
	ctx, cancel := context.WithTimeout(context.Background(), dropTimeout)
	defer cancel()
	cmd := exec.CommandContext(ctx, "ssh", sshArgs(cfg)...)
	// A child of ssh that keeps its output open must not hold the health loop.
	cmd.WaitDelay = 5 * time.Second
	cmd.Stdin = bytes.NewReader(message)
	var stdout, stderr bytes.Buffer
	cmd.Stdout, cmd.Stderr = &stdout, &stderr
	err := cmd.Run()
	if err == nil && strings.HasPrefix(strings.TrimSpace(stdout.String()), "accepted") {
		return nil
	}
	said := lastLine(stderr.String())
	if said == "" {
		said = lastLine(stdout.String())
	}
	if err != nil {
		return fmt.Errorf("the mail drop did not take the message: %w: %s", err, said)
	}
	return fmt.Errorf("the mail drop did not say it accepted the message: %s", said)
}

func lastLine(s string) string {
	lines := strings.Split(strings.TrimSpace(s), "\n")
	last := scrubHeader(lines[len(lines)-1])
	if len(last) > 200 {
		last = last[:200]
	}
	return last
}
