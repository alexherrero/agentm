package main

import (
	"fmt"
	"io"
	"os"
	"time"

	"github.com/alexherrero/agentm/daemon/internal/config"
	"github.com/alexherrero/agentm/daemon/internal/enrich"
)

// attachJudgeShadow puts the cheap model beside the faithfulness judge for the
// A/B of vault task 218's D7 (task 232), when the config switches it on: a
// model in `enrich.judge_shadow_model` and an end date in
// `enrich.judge_shadow_until` that has not passed. Off, it returns the judge it
// was given and a nil caller, and nothing about the night changes.
//
// The shadow caller has no meter of its own on purpose: the night's token lines
// and call guard count the real work, and a shadow that spent them would change
// how many notes the night gets through. The spend ledger still books it, under
// its own job, so the dreaming budget counts it and can stop it.
//
// The caller is returned so the night can attach the spend gate to it with the
// others.
func attachJudgeShadow(cfg *config.Config, real *enrich.Caller, realModel string,
	judge enrich.Judge, now time.Time) (*enrich.Caller, enrich.Judge) {
	if !enrich.ShadowActive(cfg.JudgeShadowModel, cfg.JudgeShadowUntil, now) {
		return nil, judge
	}
	shadow := real.With(enrich.Route{Model: cfg.JudgeShadowModel, Tier: enrich.TierCheap, Job: enrich.ShadowJob},
		"judge shadow")
	shadow.Meter = nil
	fmt.Fprintf(os.Stderr, "judge shadow: asking %s the faithfulness question too, through %s (the real verdict decides)\n",
		cfg.JudgeShadowModel, cfg.JudgeShadowUntil.Format("2006-01-02"))
	return shadow, &enrich.ShadowJudge{
		Real:        enrich.NewCostedJudge(real),
		Shadow:      enrich.NewCostedJudge(shadow),
		RealModel:   realModel,
		ShadowModel: cfg.JudgeShadowModel,
		Log:         enrich.NewShadowLog(enrichStateDir(cfg)),
		Active: func() bool {
			return enrich.ShadowActive(cfg.JudgeShadowModel, cfg.JudgeShadowUntil, time.Now())
		},
		OnError: func(err error) { fmt.Fprintln(os.Stderr, err) },
	}
}

// cmdJudgeShadowReport prints what the judge's shadow found (task 232): how
// many items both models judged, each one's rejection rate, how often they
// agreed, and what the shadow cost. The decision it serves is vault task 218's
// D7: move the judge to the cheap tier only if the rejection rate is the same.
func cmdJudgeShadowReport(args []string) error {
	fs := newFlagSet("judge-shadow-report")
	opts := bindCommon(fs)
	days := fs.Int("days", 0, "only the last N days of the log (default: all of it)")
	if err := fs.Parse(args); err != nil {
		return err
	}
	cfg, err := config.Load(*opts)
	if err != nil {
		return err
	}
	var since time.Time
	if *days > 0 {
		since = time.Now().AddDate(0, 0, -*days)
	}
	path := enrich.NewShadowLog(enrichStateDir(cfg)).Path
	recs, err := enrich.ReadShadowLog(path, since)
	if err != nil {
		return err
	}
	printShadowReport(os.Stdout, cfg, path, enrich.SummarizeShadow(recs), time.Now())
	return nil
}

func printShadowReport(w io.Writer, cfg *config.Config, path string, s enrich.ShadowSummary, now time.Time) {
	state := "off"
	if enrich.ShadowActive(cfg.JudgeShadowModel, cfg.JudgeShadowUntil, now) {
		state = fmt.Sprintf("on: %s through %s", cfg.JudgeShadowModel, cfg.JudgeShadowUntil.Format("2006-01-02"))
	}
	fmt.Fprintf(w, "judge shadow (%s)\nlog: %s\n", state, path)
	if s.Records == 0 {
		fmt.Fprintln(w, "nothing logged: no judge call has been shadowed in this window")
		return
	}
	fmt.Fprintf(w, "window: %s to %s\n", s.First.Format("2006-01-02 15:04"), s.Last.Format("2006-01-02 15:04"))
	fmt.Fprintf(w, "items judged by both: %d (the shadow could not answer %d more)\n", s.Compared, s.ShadowErrors)
	if s.Compared > 0 {
		pct := func(n int) float64 { return 100 * float64(n) / float64(s.Compared) }
		fmt.Fprintf(w, "real judge rejected:   %d (%.1f%%)\n", s.RealRejected, pct(s.RealRejected))
		fmt.Fprintf(w, "shadow judge rejected: %d (%.1f%%)\n", s.ShadowRejected, pct(s.ShadowRejected))
		fmt.Fprintf(w, "agreement: %d of %d (%.1f%%)\n", s.Agreed, s.Compared, pct(s.Agreed))
	}
	fmt.Fprintf(w, "cost: shadow $%.4f, real judge $%.4f over the same calls\n", s.ShadowCost, s.RealCost)
}
