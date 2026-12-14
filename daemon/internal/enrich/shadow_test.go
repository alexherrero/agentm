package enrich

import (
	"context"
	"errors"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"testing"
	"time"
)

type stubCosted struct {
	mu     sync.Mutex
	v      Verdict
	u      Usage
	err    error
	prompt []string
}

func (s *stubCosted) JudgeCost(_ context.Context, p string) (Verdict, Usage, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.prompt = append(s.prompt, p)
	return s.v, s.u, s.err
}

func (s *stubCosted) asked() int { s.mu.Lock(); defer s.mu.Unlock(); return len(s.prompt) }

func newShadow(t *testing.T, real, shadow *stubCosted) (*ShadowJudge, *ShadowLog) {
	t.Helper()
	log := NewShadowLog(t.TempDir())
	return &ShadowJudge{Real: real, Shadow: shadow, RealModel: "opus", ShadowModel: "cheap",
		Log: log, Active: func() bool { return true }}, log
}

func TestShadowNeverChangesTheRealVerdict(t *testing.T) {
	cases := map[string]*stubCosted{
		"agrees":    {v: Verdict{Grounded: true}},
		"disagrees": {v: Verdict{Grounded: false, Unsupported: []string{"x"}}},
		"errors":    {err: errors.New("boom")},
		"deferred":  {err: &DeferredError{Reason: "night spent"}},
	}
	for name, sh := range cases {
		t.Run(name, func(t *testing.T) {
			real := &stubCosted{v: Verdict{Grounded: true}, u: Usage{CostUSD: 0.5}}
			j, _ := newShadow(t, real, sh)
			v, err := j.Judge(context.Background(), "q")
			if err != nil || !v.Grounded {
				t.Fatalf("real verdict changed: %+v %v", v, err)
			}
		})
	}
	// A real error is returned as it was, and the shadow is not asked.
	real := &stubCosted{err: errors.New("usage limit")}
	sh := &stubCosted{}
	j, _ := newShadow(t, real, sh)
	if _, err := j.Judge(context.Background(), "q"); err == nil || err.Error() != "usage limit" {
		t.Fatalf("err = %v", err)
	}
	if sh.asked() != 0 {
		t.Fatal("shadow asked after the real judge failed")
	}
}

func TestShadowRecordsBothVerdictsAndCostsWithoutText(t *testing.T) {
	real := &stubCosted{v: Verdict{Grounded: false, Unsupported: []string{"SECRET-CLAIM"}}, u: Usage{CostUSD: 0.30}}
	sh := &stubCosted{v: Verdict{Grounded: true}, u: Usage{CostUSD: 0.02}}
	j, log := newShadow(t, real, sh)
	j.Now = func() time.Time { return time.Date(2026, 12, 20, 3, 0, 0, 0, time.UTC) }
	if _, err := j.Judge(context.Background(), "NOTE-BODY-TEXT"); err != nil {
		t.Fatal(err)
	}
	if sh.prompt[0] != "NOTE-BODY-TEXT" {
		t.Fatal("the shadow was not asked the same question")
	}
	raw, _ := os.ReadFile(log.Path)
	for _, bad := range []string{"NOTE-BODY-TEXT", "SECRET-CLAIM"} {
		if strings.Contains(string(raw), bad) {
			t.Fatalf("log carries text %q: %s", bad, raw)
		}
	}
	recs, err := ReadShadowLog(log.Path, time.Time{})
	if err != nil || len(recs) != 1 {
		t.Fatalf("recs = %v %v", recs, err)
	}
	r := recs[0]
	if r.Real != ShadowRejected || r.Shadow != ShadowGrounded || r.RealCost != 0.30 || r.ShadowCost != 0.02 ||
		r.RealModel != "opus" || r.ShadowModel != "cheap" || r.Item == "" {
		t.Fatalf("record = %+v", r)
	}
}

func TestShadowErrorIsLoggedAndDeferralIsNot(t *testing.T) {
	real := &stubCosted{v: Verdict{Grounded: true}}
	j, log := newShadow(t, real, &stubCosted{err: errors.New("bad shape")})
	j.Judge(context.Background(), "q")
	recs, _ := ReadShadowLog(log.Path, time.Time{})
	if len(recs) != 1 || recs[0].Shadow != ShadowError {
		t.Fatalf("recs = %+v", recs)
	}
	j2, log2 := newShadow(t, real, &stubCosted{err: &DeferredError{Reason: "x"}})
	j2.Judge(context.Background(), "q")
	if recs, _ := ReadShadowLog(log2.Path, time.Time{}); len(recs) != 0 {
		t.Fatalf("a deferred shadow call was logged: %+v", recs)
	}
}

func TestShadowOffAsksNothing(t *testing.T) {
	real := &stubCosted{v: Verdict{Grounded: true}}
	sh := &stubCosted{}
	j, log := newShadow(t, real, sh)
	j.Active = func() bool { return false }
	j.Judge(context.Background(), "q")
	if sh.asked() != 0 {
		t.Fatal("inactive shadow was asked")
	}
	if _, err := os.Stat(log.Path); err == nil {
		t.Fatal("inactive shadow wrote a log")
	}
}

func TestShadowActiveStopsAtItsEndDate(t *testing.T) {
	loc := time.Local
	until := time.Date(2026, 12, 20, 0, 0, 0, 0, loc)
	at := func(d, h int) time.Time { return time.Date(2026, 12, d, h, 0, 0, 0, loc) }
	cases := []struct {
		name  string
		model string
		until time.Time
		now   time.Time
		want  bool
	}{
		{"on the last day, late", "m", until, at(20, 23), true},
		{"the day after", "m", until, at(21, 0), false},
		{"before", "m", until, at(13, 9), true},
		{"no model", "", until, at(13, 9), false},
		{"blank model", "  ", until, at(13, 9), false},
		{"no end date", "m", time.Time{}, at(13, 9), false},
	}
	for _, c := range cases {
		if got := ShadowActive(c.model, c.until, c.now); got != c.want {
			t.Errorf("%s: got %v want %v", c.name, got, c.want)
		}
	}
}

func TestShadowLogIsBounded(t *testing.T) {
	log := NewShadowLog(t.TempDir())
	log.Cap = 3
	for i := 0; i < 5; i++ {
		log.Append(ShadowRecord{Item: string(rune('a' + i)), TS: time.Unix(int64(i), 0)})
	}
	recs, _ := ReadShadowLog(log.Path, time.Time{})
	if len(recs) != 3 || recs[0].Item != "c" || recs[2].Item != "e" {
		t.Fatalf("recs = %+v", recs)
	}
	if _, err := os.Stat(filepath.Join(filepath.Dir(log.Path), ShadowLogFile+".tmp")); err == nil {
		t.Fatal("temp file left behind")
	}
}

func TestSummarizeShadow(t *testing.T) {
	recs := []ShadowRecord{
		{TS: time.Unix(10, 0), Real: ShadowGrounded, Shadow: ShadowGrounded, RealCost: 0.3, ShadowCost: 0.02},
		{TS: time.Unix(20, 0), Real: ShadowRejected, Shadow: ShadowRejected, RealCost: 0.3, ShadowCost: 0.02},
		{TS: time.Unix(30, 0), Real: ShadowRejected, Shadow: ShadowGrounded, RealCost: 0.3, ShadowCost: 0.02},
		{TS: time.Unix(40, 0), Real: ShadowGrounded, Shadow: ShadowError, RealCost: 0.3, ShadowCost: 0.01},
	}
	s := SummarizeShadow(recs)
	if s.Records != 4 || s.Compared != 3 || s.ShadowErrors != 1 || s.RealRejected != 2 ||
		s.ShadowRejected != 1 || s.Agreed != 2 {
		t.Fatalf("summary = %+v", s)
	}
	if d := s.ShadowCost - 0.07; d > 1e-9 || d < -1e-9 {
		t.Fatalf("shadow cost = %v", s.ShadowCost)
	}
}
