package main

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"time"

	"github.com/alexherrero/agentm/daemon/internal/enrich"
)

// The dreaming budget, reached from the daemon (task 229).
//
// The spend ledger is `scripts/health/spend_ledger.py`. It keeps the nightly
// run's spending, works out tonight's share of the Claude week from the status
// line's snapshots, and refuses a call once that share or the week's floor says
// no. Every model call the daemon makes goes through it: `ask` before the call,
// `settle` after, `release` for a call that never started. Python stays the
// only code that reads or writes the ledger; this is a client.
//
// Where the ledger is:
//
//	AGENTM_SPEND_LEDGER=off      no gate: the calls run unbooked, and the run says so
//	AGENTM_SPEND_LEDGER=<path>   that script (a `.py` runs under python3) or executable
//	otherwise                    <tree>/scripts/health/spend_ledger.py, the tree being
//	                             AGENTM_ROOT (the runner exports it), else AGENTM_HOME,
//	                             else ~/.local/share/agentm/current
//
// A ledger that cannot be reached refuses the call: an unbooked call is what the
// budget exists to prevent, and a deferral is visible where a silent spend is not.

const spendLedgerEnv = "AGENTM_SPEND_LEDGER"

// spendLedgerTimeout bounds one ask or settle. The ledger works out the night's
// allowance from a file of snapshots; a second is usual.
const spendLedgerTimeout = 60 * time.Second

type spendLedger struct {
	// argv is the command up to the subcommand: `python3 <script>` or the
	// executable alone.
	argv []string
	// missing is set when the script is not there, so each ask says where it
	// looked rather than relaying an interpreter's complaint.
	missing string
}

// spendLedgerPath is where the ledger is, by the rule above; "" for off.
func spendLedgerPath() string {
	if v := strings.TrimSpace(os.Getenv(spendLedgerEnv)); v != "" {
		if strings.EqualFold(v, "off") {
			return ""
		}
		return expandUser(v)
	}
	tree := strings.TrimSpace(os.Getenv("AGENTM_ROOT"))
	if tree == "" {
		tree = strings.TrimSpace(os.Getenv("AGENTM_HOME"))
	}
	if tree == "" {
		home, err := os.UserHomeDir()
		if err != nil {
			home = "~"
		}
		tree = filepath.Join(home, ".local", "share", "agentm", "current")
	}
	return filepath.Join(expandUser(tree), "scripts", "health", "spend_ledger.py")
}

func expandUser(p string) string {
	if p == "~" || strings.HasPrefix(p, "~/") {
		if home, err := os.UserHomeDir(); err == nil {
			return filepath.Join(home, strings.TrimPrefix(p, "~"))
		}
	}
	return p
}

// newSpendGate is the gate every model-calling command attaches, and the one
// line it prints when there is none.
func newSpendGate() (enrich.SpendGate, string) {
	path := spendLedgerPath()
	if path == "" {
		return nil, "spend ledger: " + spendLedgerEnv + "=off — this run's model calls are neither " +
			"bounded by the dreaming budget nor counted in it"
	}
	l := &spendLedger{argv: []string{path}}
	if strings.HasSuffix(path, ".py") {
		l.argv = []string{"python3", path}
	}
	if _, err := os.Stat(path); err != nil {
		l.missing = fmt.Sprintf("no spend ledger at %s (%v)", path, err)
	}
	return l, ""
}

// attachSpend puts the dreaming budget on every caller given, reporting a
// failed booking on w. The notice, when there is one, is printed once.
func attachSpend(w io.Writer, callers ...*enrich.Caller) {
	gate, notice := newSpendGate()
	if notice != "" {
		fmt.Fprintln(w, notice)
	}
	for _, c := range callers {
		if c == nil {
			continue
		}
		c.Spend = gate
		c.SpendErr = func(err error) { fmt.Fprintf(os.Stderr, "spend ledger: %v\n", err) }
	}
}

// run runs one subcommand and decodes its one line of JSON.
func (l *spendLedger) run(ctx context.Context, stdin []byte, out any, args ...string) error {
	if l.missing != "" {
		return errors.New(l.missing)
	}
	ctx, cancel := context.WithTimeout(ctx, spendLedgerTimeout)
	defer cancel()
	argv := append(append([]string{}, l.argv...), args...)
	cmd := exec.CommandContext(ctx, argv[0], argv[1:]...)
	cmd.Stdin = bytes.NewReader(stdin)
	var stdout, stderr bytes.Buffer
	cmd.Stdout, cmd.Stderr = &stdout, &stderr
	cmd.WaitDelay = 2 * time.Second
	if err := cmd.Run(); err != nil {
		detail := strings.TrimSpace(stderr.String())
		if detail == "" {
			detail = strings.TrimSpace(stdout.String())
		}
		if len(detail) > 300 {
			detail = detail[:300] + "…"
		}
		return fmt.Errorf("%s %s: %v: %s", filepath.Base(argv[len(l.argv)-1]), args[0], err, detail)
	}
	if err := json.Unmarshal(bytes.TrimSpace(stdout.Bytes()), out); err != nil {
		return fmt.Errorf("the spend ledger's %s answer is not JSON: %v: %q", args[0], err, stdout.String())
	}
	return nil
}

// askAnswer is `spend_ledger.py ask`'s answer.
type askAnswer struct {
	Go      *bool           `json:"go"`
	Mode    string          `json:"mode"`
	Hold    json.RawMessage `json:"hold"`
	Why     string          `json:"why"`
	Floor   bool            `json:"floor"`
	Message string          `json:"message"`
}

func (l *spendLedger) Ask(ctx context.Context, c enrich.SpendCall) (enrich.SpendHold, error) {
	var a askAnswer
	if err := l.run(ctx, nil, &a, "ask", "--check", c.Check, "--model", c.Model); err != nil {
		return enrich.SpendHold{}, err
	}
	if a.Go == nil {
		return enrich.SpendHold{}, errors.New("the spend ledger's ask answer says neither go nor stop")
	}
	if !*a.Go {
		reason := strings.TrimSpace(a.Message)
		if reason == "" {
			reason = a.Why
		}
		return enrich.SpendHold{}, &enrich.DeferredError{Reason: reason, Floor: a.Floor}
	}
	h := enrich.SpendHold{Mode: a.Mode, Check: c.Check}
	if t := bytes.TrimSpace(a.Hold); len(t) > 0 && !bytes.Equal(t, []byte("null")) {
		h.Token = string(t)
	}
	return h, nil
}

func (l *spendLedger) Settle(ctx context.Context, h enrich.SpendHold, u enrich.Usage, answered bool) error {
	args := []string{"settle", "--check", h.Check}
	if h.Token != "" {
		args = append(args, "--hold", h.Token)
	}
	var stdin []byte
	if answered {
		// The envelope's own shape, which is what the ledger reads a price from.
		stdin, _ = json.Marshal(map[string]any{
			"total_cost_usd": u.CostUSD,
			"usage": map[string]int64{
				"input_tokens": u.InputTokens, "output_tokens": u.OutputTokens,
				"cache_creation_input_tokens": u.CacheCreationTokens,
				"cache_read_input_tokens":     u.CacheReadTokens,
			},
		})
	} else {
		args = append(args, "--failed")
	}
	var out map[string]any
	return l.run(ctx, stdin, &out, args...)
}

func (l *spendLedger) Release(ctx context.Context, h enrich.SpendHold) error {
	if h.Token == "" {
		return nil
	}
	var out map[string]any
	return l.run(ctx, nil, &out, "release", "--hold", h.Token)
}
