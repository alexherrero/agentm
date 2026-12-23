package main

import (
	"context"
	"fmt"
	"log/slog"
	"strings"
	"time"

	"github.com/alexherrero/agentm/daemon/internal/capture"
	"github.com/alexherrero/agentm/daemon/internal/config"
	"github.com/alexherrero/agentm/daemon/internal/health"
	"github.com/alexherrero/agentm/daemon/internal/notify"
	"github.com/alexherrero/agentm/daemon/internal/probe"
)

// thresholds derives what turns the daemon red from what it was configured
// with.
//
// Two of the four are derived rather than configured, because they are not
// independent judgements. Index staleness asks whether the reconcile loop is
// still turning, and only that loop's own period can say. Probe staleness asks
// whether the prover is still running, and one missed daily run is a blip while
// two is a stopped scheduler.
func thresholds(cfg *config.Config) health.Thresholds {
	return health.Thresholds{
		UnfiledAge:   cfg.UnfiledAgeRed,
		UnfiledCount: cfg.UnfiledCountRed,
		IndexStale:   3 * cfg.ReconcileEvery,
		ProbeStale:   2 * cfg.ProbeEvery,
		ProbeBudget:  cfg.ProbeBudget,
		// Not derived: the commit cycle runs on every debounce and reconcile
		// tick, and half an hour is long enough to outlast any CLI command
		// holding index.lock and short enough to page well inside the hour.
		CommitStalled: 30 * time.Minute,
		// Not configured either: three days (task 212, from the home-monitoring
		// design). The backup pushes by a private-network name, so it lands
		// away from home too, and a backup a day or two behind is not urgent. It was
		// three runs of the four-hourly job, twelve hours, until 2026-12-08.
		// Two failed runs in the job's own log still page sooner (task 198).
		BackupStale: backupStale,
		// The runner's launchd StartInterval (com.agentm.runner.plist), and the
		// memory skill's runner_pulse.RUNNER_INTERVAL.
		RunnerInterval: runnerEvery,
	}
}

// backupStale is how long a commit may wait for the backup push before it
// pages.
const backupStale = 3 * 24 * time.Hour

// runnerEvery is the scheduled-job runner's schedule (`StartInterval` 1800 in
// com.agentm.runner.plist).
const runnerEvery = 30 * time.Minute

// watchHealth is the loud half of the loud queue.
//
// On each tick it runs the self-probe if it is due, evaluates the thresholds,
// and — when the result is red — says so in the log and emails the operator.
// The first tick is one interval after startup rather than immediate: the probe
// writes a note and a daemon that probed on every restart would write one per
// restart, which is a strange thing for a health check to do to the vault it is
// checking.
func watchHealth(
	ctx context.Context, cfg *config.Config, log *slog.Logger,
	prober *probe.Runner, report func() health.Report,
) {
	mailer := notify.New(cfg.Email, cfg.StateDir)
	drop := notify.NewDrop(cfg.MailDrop, cfg.StateDir)
	if !mailer.Configured() && !drop.Configured() {
		// Absent-by-default, and said once at startup rather than discovered the
		// first time something goes red at 3am with nowhere to go.
		log.Info("alert email is not configured; red status will be logged only",
			"configure", "plugins.autonomy.email_to + plugins.autonomy.email_smtp_url")
	}

	ticker := time.NewTicker(cfg.HealthEvery)
	defer ticker.Stop()

	for {
		select {
		case <-ctx.Done():
			return
		case <-ticker.C:
		}

		if prober.Due(time.Now()) {
			st, err := prober.Run(time.Now())
			if err != nil {
				log.Error("self-probe FAILED", "detail", st.Detail, "path", st.Path)
			} else {
				log.Info("self-probe ok", "elapsed", st.Elapsed, "path", st.Path)
			}
		}

		rep := report()
		if !rep.Red() {
			continue
		}
		for _, a := range rep.Alerts {
			log.Warn("RED", "code", a.Code, "detail", a.Detail)
		}
		alertUrgent(time.Now(), rep, cfg, log, mailer, drop)
	}
}

// alertUrgent tells the operator about a red report by each route there is: this
// machine's own mail, and the mail drop, whose machine does the mailing. Each
// keeps its own record, so one failing does not silence the other.
//
// Only the urgent lane's alerts go; the rest are the weekly summary's to report,
// from the same status.
func alertUrgent(
	now time.Time, rep health.Report, cfg *config.Config, log *slog.Logger,
	mailer *notify.Mailer, drop *notify.Drop,
) {
	urgent := rep.Urgent()
	if len(urgent.Alerts) == 0 {
		return
	}
	told := false
	if mailer.Configured() {
		sent, err := mailer.Send(now, urgent.Fingerprint(), "[agentm] "+alertSubject(urgent), renderReport(rep, cfg))
		switch {
		case err != nil:
			// A failed send is itself worth a line. The whole point of this
			// channel is reaching someone who is not watching the log, and a
			// silent failure to do that is the failure mode it exists to fix.
			log.Error("could not send the alert email", "err", err)
		case sent:
			log.Info("alert email sent", "to", cfg.Email.To, "conditions", urgent.Fingerprint())
			told = true
		}
	}
	if drop.Configured() {
		sent, err := drop.Send(now, urgent.Fingerprint(), alertSubject(urgent), renderReport(rep, cfg))
		switch {
		case err != nil:
			log.Error("could not hand the alert to the mail drop", "err", err)
		case sent:
			log.Info("alert handed to the mail drop", "conditions", urgent.Fingerprint())
			told = true
		}
	}
	if told {
		if err := notify.LogUrgent(cfg.EngineStateDir, now, urgent.Codes()); err != nil {
			log.Warn("could not record the alert for the weekly email", "err", err)
		}
	}
}

func alertSubject(rep health.Report) string {
	codes := make([]string, 0, len(rep.Alerts))
	for _, a := range rep.Alerts {
		codes = append(codes, a.Code)
	}
	return "memory daemon is red: " + strings.Join(codes, ", ")
}

// renderReport is the status surface, for a person. It is what `agentmd status`
// prints and what the alert email carries, deliberately the same text: an alert
// that reads differently from the command you run to check on it makes the
// reader reconcile two descriptions of one machine.
func renderReport(rep health.Report, cfg *config.Config) string {
	var b strings.Builder

	fmt.Fprintf(&b, "%s\n", strings.ToUpper(rep.Level))
	fmt.Fprintf(&b, "  vault    %s\n", cfg.VaultPath)

	// The filing queue: unfiled notes no enrichment has judged yet. A card judged
	// below the floor is listed for you in needs-review rather than counted here.
	queue := fmt.Sprintf("%d awaiting a judgment", rep.Queue.Unfiled)
	if rep.Queue.Since > 0 && rep.Queue.OldestAge > 0 {
		queue += fmt.Sprintf(" · oldest %s old", rep.Queue.OldestAge)
	}
	fmt.Fprintf(&b, "  queue    %-44s (red past %s old, or %d items)\n",
		queue, health.Duration(rep.Thresholds.UnfiledAge), rep.Thresholds.UnfiledCount)
	// The inherited backlog, on its own line, every time. It is excluded from
	// what pages and never from what is reported — the previous system's sin was
	// hiding a pile, not declining to shout about one.
	if rep.Queue.Inherited > 0 {
		fmt.Fprintf(&b, "           of which %d inherited (captured before %s, oldest %s) — "+
			"reported, not paged about\n",
			rep.Queue.Inherited, shortDate(rep.Queue.Baseline), rep.Queue.InheritedOldestAge)
	}
	// The cards the night cannot judge, on their own line: out of the count and
	// the age above, because they never leave the queue on their own (#793).
	if rep.Queue.Refused > 0 {
		fmt.Fprintf(&b, "  refused  %d standing refused at the current pass (oldest %s) — "+
			"the night skips each until its text or the pass changes; not paged about\n",
			rep.Queue.Refused, rep.Queue.RefusedOldestAge)
	}

	index := fmt.Sprintf("%d documents", rep.Index.Documents)
	if rep.Index.LastAt == "" {
		index += " · no reconcile pass yet"
	} else {
		index += fmt.Sprintf(" · last pass %s ago", rep.Index.Age)
	}
	if !rep.Index.Fresh {
		index += " · STALE"
	}
	if rep.Index.Errors > 0 {
		index += fmt.Sprintf(" · %d errors", rep.Index.Errors)
	}
	fmt.Fprintf(&b, "  index    %-44s (red past %s)\n",
		index, health.Duration(rep.Thresholds.IndexStale))

	fmt.Fprintf(&b, "  git      %s\n", rep.Git)
	if !rep.Git.Healthy() {
		b.WriteString("           no undo for a bad write, and `agentmd gate corpus-write` refuses\n")
	}
	if rep.Git.CommitFailures > 0 {
		fmt.Fprintf(&b, "           %d commit cycles failing since %s: %s\n",
			rep.Git.CommitFailures, rep.Git.FirstCommitFailure, rep.Git.LastCommitError)
	}
	for _, sign := range rep.Git.VaultWorktrees {
		fmt.Fprintf(&b, "           ! a git worktree is in the vault: %s\n", sign)
	}
	if len(rep.Git.VaultWorktrees) > 0 {
		b.WriteString("             archive the session that made it; the doctor's vault-worktrees row has the detail\n")
	}

	fmt.Fprintf(&b, "  embedder %s\n", rep.Embedder)
	if rep.Embedder.State == "degraded" {
		// The same shape as the git line above: a degraded capability says what
		// stops working, because "degraded" on its own is a word a reader has to
		// go and interpret at exactly the moment they are least able to.
		b.WriteString("           searches still answer, from the lexical arm only — " +
			"paraphrases and vocabulary gaps will miss\n")
	}

	fmt.Fprintf(&b, "  filing   %s\n", rep.Contract)
	switch rep.Contract.State {
	case health.ContractBroken:
		// Same shape as the git and embedder lines: a degraded capability says
		// what stops working, because the one-word state is a thing a reader has
		// to go and interpret at exactly the moment they are least able to. This
		// one needs it most — every other surface looks fine while it is true.
		b.WriteString("           captures still land and searches still answer; nothing is " +
			"being filed, and a capture that names a type is refused\n")
		b.WriteString("           fix the block and the next health pass picks it up — " +
			"no restart\n")
	case health.ContractDefault:
		b.WriteString("           `agentmd rules --init <vault>/standards/storage-rules.md` " +
			"makes it yours to edit\n")
	}

	// Every refusal the door made since boot, both kinds, zeros included: a
	// capture the volume gate dropped left no trace anywhere else (#813).
	fmt.Fprintf(&b, "  captures refused since boot: %d naming a type with no contract · "+
		"%d over the daily write cap\n", rep.Contract.RefusedCaptures, rep.Contract.RefusedByVolume)

	if rep.Thresholds.BackupStale > 0 {
		fmt.Fprintf(&b, "  backup   %-44s (red past %s)\n",
			rep.Backup, health.Duration(rep.Thresholds.BackupStale))
	} else {
		fmt.Fprintf(&b, "  backup   %s\n", rep.Backup)
	}
	if rep.Backup.LastRunAt != "" {
		fmt.Fprintf(&b, "           the push job's last run: %s\n", rep.Backup.LastRun)
	}

	if rep.Runner.State != health.RunnerNone {
		fmt.Fprintf(&b, "  runner   %s\n", rep.Runner)
	}

	fmt.Fprintf(&b, "  probe    %s\n", describeProbe(rep))

	if len(rep.Alerts) > 0 {
		b.WriteString("\nwhat needs you:\n")
		for _, a := range rep.Alerts {
			fmt.Fprintf(&b, "  · %s — %s\n", a.Code, a.Detail)
		}
	}
	return b.String()
}

// shortDate trims an RFC3339 stamp to the day, which is the resolution anyone
// reads a baseline at.
func shortDate(s string) string {
	if len(s) >= 10 {
		return s[:10]
	}
	if s == "" {
		return "the daemon's first run"
	}
	return s
}

func describeProbe(rep health.Report) string {
	switch {
	case !rep.Probe.Recorded:
		return "never run"
	case !rep.Probe.OK:
		return fmt.Sprintf("FAILED at %s — %s", rep.Probe.At, rep.Probe.Detail)
	default:
		out := fmt.Sprintf("ok %s ago (round trip %s)", rep.Probe.Age, rep.Probe.Elapsed)
		if rep.Probe.Path != "" {
			out += " · " + rep.Probe.Path
		}
		return out
	}
}

// contractHealth re-reads the filing contract and reports what it found.
//
// The re-read is the point. `config.Load` resolves the contract once at startup,
// so without this a daemon that came up against a broken rules file would stay
// halted after the operator fixed it — turning a pause into an outage, and making
// "fix the block and the next cycle picks up where this one stopped" false for
// the longest-running process in the system. Health already runs fresh on every
// status read, for the same reason a cached queue number is worse than none, so
// it is the right place to ask.
//
// Cheap enough to belong here: one small file read and a YAML parse, off the
// capture path entirely — capture reads the held pointer and never parses.
func contractHealth(cfg *config.Config, cp *capture.Capturer) health.Contract {
	now := time.Now()
	loaded, err := cfg.Rules.Refresh(now)
	// A re-read that does not reach the ranker is half a re-read. The contract
	// hot-reloads here, but the push into the classifier ran once at boot, so an
	// edit to `dampened_spaces` looked like it had taken effect and had not —
	// found while landing the axis-per-space contract, which edits four of those
	// lines at once. The wall in `recall_exempt_areas` makes it matter more than
	// ranking: an area named in the contract has to start being refused without
	// waiting for a restart.
	cfg.ApplyContractToRanking()

	out := health.Contract{CheckedAt: now}
	if cp != nil {
		out.RefusedCaptures = cp.RefusedCaptures()
		out.RefusedByVolume = cp.RefusedByVolume()
	}
	if err != nil {
		out.State = health.ContractBroken
		out.Detail = err.Error()
		return out
	}

	out.Source = loaded.Source
	out.Hash = loaded.Hash
	if loaded.IsPackagedDefault {
		out.State = health.ContractDefault
		return out
	}
	out.State = health.ContractHealthy
	return out
}
