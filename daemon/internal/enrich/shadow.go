package enrich

import (
	"bufio"
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"time"
)

// The judge's shadow (task 232, vault task 218 decision D7).
//
// The faithfulness judge runs on the strong tier. The audit's ruling was to
// keep it there unless a week of evidence shows the cheap tier rejects as often.
// This is that week's instrument: while it is switched on, each real judge call
// is followed by the same prompt to the cheap model, and both verdicts are
// logged. The real verdict alone decides; the shadow never changes what is
// written, and nothing it does can fail a note.

// ShadowJob is the job name the shadow's calls spend under: ledger check
// `agentmd judge-shadow`, so the dreaming budget counts and can stop it.
const ShadowJob = "judge-shadow"

// ShadowLogFile is the log's name in the engine state dir.
const ShadowLogFile = "judge-shadow.jsonl"

// ShadowLogCap is the most lines the log keeps; the oldest go first.
const ShadowLogCap = 5000

// Verdict words in the log.
const (
	ShadowGrounded = "grounded"
	ShadowRejected = "rejected"
	ShadowError    = "error"
)

// ShadowActive says whether the shadow runs at now: a model is named and the
// end date (the last day it runs, inclusive) has not passed. No end date means
// off, so a shadow can never be left running.
func ShadowActive(model string, until, now time.Time) bool {
	if strings.TrimSpace(model) == "" || until.IsZero() {
		return false
	}
	y, m, d := until.Date()
	end := time.Date(y, m, d, 0, 0, 0, 0, now.Location()).AddDate(0, 0, 1)
	return now.Before(end)
}

// CostedJudge is a judge that also says what its call spent.
type CostedJudge interface {
	JudgeCost(ctx context.Context, prompt string) (Verdict, Usage, error)
}

// NewCostedJudge wraps a caller as a CostedJudge.
func NewCostedJudge(c *Caller) CostedJudge { return &callerJudge{c: c} }

// ShadowRecord is one line of the log. It names the question by a hash and
// holds no note text, no claim text and no path.
type ShadowRecord struct {
	TS          time.Time `json:"ts"`
	Item        string    `json:"item"`
	RealModel   string    `json:"real_model"`
	ShadowModel string    `json:"shadow_model"`
	Real        string    `json:"real"`
	Shadow      string    `json:"shadow"`
	RealCost    float64   `json:"real_cost_usd"`
	ShadowCost  float64   `json:"shadow_cost_usd"`
}

// ShadowLog is the bounded JSONL.
type ShadowLog struct {
	Path string
	Cap  int
	mu   sync.Mutex
}

// NewShadowLog is the log in a state dir.
func NewShadowLog(stateDir string) *ShadowLog {
	return &ShadowLog{Path: filepath.Join(stateDir, ShadowLogFile), Cap: ShadowLogCap}
}

// Append adds one record, then drops the oldest lines past the cap.
func (l *ShadowLog) Append(r ShadowRecord) error {
	l.mu.Lock()
	defer l.mu.Unlock()
	line, err := json.Marshal(r)
	if err != nil {
		return err
	}
	if err := os.MkdirAll(filepath.Dir(l.Path), 0o755); err != nil {
		return err
	}
	old, err := os.ReadFile(l.Path)
	if err != nil && !os.IsNotExist(err) {
		return err
	}
	if len(old) > 0 && !bytes.HasSuffix(old, []byte("\n")) {
		old = append(old, '\n')
	}
	lines := bytes.Split(bytes.TrimRight(append(old, append(line, '\n')...), "\n"), []byte("\n"))
	if cap := l.Cap; cap > 0 && len(lines) > cap {
		lines = lines[len(lines)-cap:]
	}
	out := append(bytes.Join(lines, []byte("\n")), '\n')
	tmp := l.Path + ".tmp"
	if err := os.WriteFile(tmp, out, 0o644); err != nil {
		return err
	}
	return os.Rename(tmp, l.Path)
}

// ReadShadowLog reads every record at or after since (zero reads all). A line
// that will not parse is skipped.
func ReadShadowLog(path string, since time.Time) ([]ShadowRecord, error) {
	f, err := os.Open(path)
	if err != nil {
		if os.IsNotExist(err) {
			return nil, nil
		}
		return nil, err
	}
	defer f.Close()
	var out []ShadowRecord
	sc := bufio.NewScanner(f)
	sc.Buffer(make([]byte, 0, 64*1024), 1024*1024)
	for sc.Scan() {
		var r ShadowRecord
		if json.Unmarshal(sc.Bytes(), &r) != nil {
			continue
		}
		if !since.IsZero() && r.TS.Before(since) {
			continue
		}
		out = append(out, r)
	}
	return out, sc.Err()
}

// ShadowJudge is the real judge with a shadow beside it.
type ShadowJudge struct {
	Real        CostedJudge
	Shadow      CostedJudge
	RealModel   string
	ShadowModel string
	Log         *ShadowLog
	// Active is asked per call, so the end date takes effect mid-run.
	Active func() bool
	// OnError hears about a log write that failed; it never changes a verdict.
	OnError func(error)
	// Now is the clock; nil is time.Now.
	Now func() time.Time
}

// Judge returns the real judge's answer, exactly as the real judge gave it.
func (s *ShadowJudge) Judge(ctx context.Context, prompt string) (Verdict, error) {
	v, ru, err := s.Real.JudgeCost(ctx, prompt)
	if err != nil || s.Shadow == nil || s.Log == nil || (s.Active != nil && !s.Active()) {
		return v, err
	}
	sv, su, serr := s.Shadow.JudgeCost(ctx, prompt)
	if _, deferred := Deferral(serr); deferred {
		// The budget said no: nothing was asked, so there is nothing to compare.
		return v, nil
	}
	rec := ShadowRecord{
		TS: s.now(), Item: shadowItem(prompt),
		RealModel: s.RealModel, ShadowModel: s.ShadowModel,
		Real: verdictWord(v), Shadow: verdictWord(sv),
		RealCost: ru.CostUSD, ShadowCost: su.CostUSD,
	}
	if serr != nil {
		rec.Shadow = ShadowError
	}
	if werr := s.Log.Append(rec); werr != nil && s.OnError != nil {
		s.OnError(fmt.Errorf("judge shadow: writing the log: %w", werr))
	}
	return v, nil
}

func (s *ShadowJudge) now() time.Time {
	if s.Now != nil {
		return s.Now()
	}
	return time.Now()
}

func verdictWord(v Verdict) string {
	if v.Grounded {
		return ShadowGrounded
	}
	return ShadowRejected
}

// shadowItem is a short hash naming the question asked.
func shadowItem(prompt string) string {
	h := sha256.Sum256([]byte(prompt))
	return hex.EncodeToString(h[:6])
}

// ShadowSummary is what the report prints.
type ShadowSummary struct {
	Records        int // every logged comparison
	Compared       int // both models answered
	ShadowErrors   int
	RealRejected   int
	ShadowRejected int
	Agreed         int
	RealCost       float64
	ShadowCost     float64
	First, Last    time.Time
}

// SummarizeShadow counts a window. Rejection rates and agreement are over the
// compared items, those both models answered.
func SummarizeShadow(recs []ShadowRecord) ShadowSummary {
	var s ShadowSummary
	for i, r := range recs {
		s.Records++
		if i == 0 || r.TS.Before(s.First) {
			s.First = r.TS
		}
		if r.TS.After(s.Last) {
			s.Last = r.TS
		}
		s.RealCost += r.RealCost
		s.ShadowCost += r.ShadowCost
		if r.Shadow == ShadowError {
			s.ShadowErrors++
			continue
		}
		s.Compared++
		if r.Real == ShadowRejected {
			s.RealRejected++
		}
		if r.Shadow == ShadowRejected {
			s.ShadowRejected++
		}
		if r.Real == r.Shadow {
			s.Agreed++
		}
	}
	return s
}
