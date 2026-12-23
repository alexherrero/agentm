package main

import (
	"bytes"
	"strings"
	"testing"
)

func TestHookUnknownNameNeverBlocks(t *testing.T) {
	var out, errb bytes.Buffer
	code := cmdHook([]string{"no-such-hook", "--host", "antigravity"}, strings.NewReader("{}"), &out, &errb)
	if code != 0 || out.Len() != 0 || !strings.Contains(errb.String(), "no-such-hook") {
		t.Fatalf("got exit %d, stdout %q, stderr %q", code, out.String(), errb.String())
	}
}

func TestHookUsageListsTheFeedbackHandler(t *testing.T) {
	var out, errb bytes.Buffer
	if code := cmdHook(nil, strings.NewReader(""), &out, &errb); code != 0 || !strings.Contains(errb.String(), feedbackHook) {
		t.Fatalf("got exit %d, stderr %q", code, errb.String())
	}
}

func TestHookFeedbackHandlerAnswersEmptyWithNothingQueued(t *testing.T) {
	t.Setenv("TMPDIR", t.TempDir())
	var out, errb bytes.Buffer
	code := cmdHook([]string{feedbackHook}, strings.NewReader(`{"conversationId": "none-queued"}`), &out, &errb)
	if code != 0 || out.String() != "{}\n" {
		t.Fatalf("got exit %d, stdout %q", code, out.String())
	}
}
