package enrich

import (
	"context"
	"reflect"
	"testing"
	"time"
)

// Vault task 244: a call asks for "opus" and the CLI decides which model that
// is, so the record has to say which one answered.

const oneModel = `{"claude-opus-5-6":{"outputTokens":4,"canonicalModel":"claude-opus-5-6"}}`

func TestTheMeterCountsTheModelThatAnswered(t *testing.T) {
	for _, c := range []struct {
		name, usage string
		want        map[string]int
	}{
		{"one model", oneModel, map[string]int{"claude-opus-5-6": 1}},
		{"no canonical name, longer window", `{"claude-opus-5-6[1m]":{"outputTokens":4}}`,
			map[string]int{"claude-opus-5-6": 1}},
		{"several models: the one that wrote most",
			`{"claude-haiku-4-5":{"outputTokens":9},"claude-opus-5-6":{"outputTokens":40}}`,
			map[string]int{"claude-opus-5-6": 1}},
		{"a tie goes to the first by name",
			`{"claude-sonnet-5-6":{"outputTokens":4},"claude-opus-5-6":{"outputTokens":4}}`,
			map[string]int{"claude-opus-5-6": 1}},
		{"a reply that names none", "", map[string]int{UnknownModel: 1}},
		{"an empty part", "{}", map[string]int{UnknownModel: 1}},
		// The answer was paid for: a part that cannot be read costs its name only.
		{"a part of another shape", `["claude-opus-5-6"]`, map[string]int{UnknownModel: 1}},
		{"a count that is not a number", `{"claude-opus-5-6":{"outputTokens":"many"}}`,
			map[string]int{UnknownModel: 1}},
	} {
		t.Run(c.name, func(t *testing.T) {
			caller := newStubCaller(t, stubOpts{stdout: "ok", outTokens: 4, modelUsage: c.usage})
			m := NewMeter()
			var seen CallRecord
			m.OnCall = func(r CallRecord) { seen = r }
			caller.Meter = m
			if _, err := caller.Call(context.Background(), "prompt"); err != nil {
				t.Fatal(err)
			}
			if got := m.Answered(); !reflect.DeepEqual(got, c.want) {
				t.Errorf("answered %v, want %v", got, c.want)
			}
			if seen.Model != "sonnet" || c.want[seen.Answered] != 1 {
				t.Errorf("the call record asked for %q and was answered by %q", seen.Model, seen.Answered)
			}
		})
	}
}

// The split prompt answers as a stream; its last line names the model too.
func TestASharedCallCountsItsModel(t *testing.T) {
	caller := newStubCaller(t, stubOpts{stdout: "ok", modelUsage: oneModel})
	caller.Meter = NewMeter()
	if _, err := caller.CallShared(context.Background(), "head", "rest"); err != nil {
		t.Fatal(err)
	}
	if got := caller.Meter.Answered(); got["claude-opus-5-6"] != 1 {
		t.Errorf("answered %v", got)
	}
}

// A call that got no reply was answered by nobody: it is a failure the record
// already counts, not an unnamed model.
func TestACallWithNoReplyCountsForNoModel(t *testing.T) {
	for name, o := range map[string]stubOpts{
		"a refused login": {stdout: "OAuth session expired", exit: 1},
		"no envelope":     {stdout: "ok", raw: true},
	} {
		caller := newStubCaller(t, o)
		caller.Meter = NewMeter()
		if _, err := caller.Call(context.Background(), "prompt"); err == nil {
			t.Fatalf("%s: the call succeeded", name)
		}
		if got := caller.Meter.Answered(); len(got) != 0 {
			t.Errorf("%s: answered %v, want nothing", name, got)
		}
	}
	slow := newStubCaller(t, stubOpts{stdout: "ok", modelUsage: oneModel, sleep: 3 * time.Second})
	slow.Meter, slow.Timeout = NewMeter(), 200*time.Millisecond
	if _, err := slow.Call(context.Background(), "prompt"); err == nil {
		t.Fatal("the slow call succeeded")
	}
	if got := slow.Meter.Answered(); len(got) != 0 {
		t.Errorf("a timed-out call: answered %v, want nothing", got)
	}
}

// An error the model itself replied with was answered, and says by whom.
func TestAnErrorReplyCountsForTheModelItNames(t *testing.T) {
	for name, o := range map[string]stubOpts{
		"a failed exit": {stdout: "refused", exit: 1, modelUsage: oneModel},
		"a clean exit": {raw: true, stdout: `{"type":"result","is_error":true,"result":"refused",` +
			`"usage":{"output_tokens":4},"modelUsage":` + oneModel + `}`},
	} {
		caller := newStubCaller(t, o)
		caller.Meter = NewMeter()
		if _, err := caller.Call(context.Background(), "prompt"); err == nil {
			t.Fatalf("%s: the call succeeded", name)
		}
		if got := caller.Meter.Answered(); !reflect.DeepEqual(got, map[string]int{"claude-opus-5-6": 1}) {
			t.Errorf("%s: answered %v", name, got)
		}
	}
}

// The night's report carries it, which is what the run record is written from.
func TestTheBatchReportNamesTheModelsThatAnswered(t *testing.T) {
	m := NewMeter()
	m.Record(CallRecord{Tier: TierStrong, Model: "opus", Answered: "claude-opus-5-6", Usage: Usage{Calls: 1}})
	m.Record(CallRecord{Tier: TierStrong, Model: "opus", Answered: "claude-opus-5-6", Usage: Usage{Calls: 1}})
	var rep BatchReport
	rep.fillUsage(m)
	if rep.Answered["claude-opus-5-6"] != 2 {
		t.Errorf("the report reads %v", rep.Answered)
	}
}
