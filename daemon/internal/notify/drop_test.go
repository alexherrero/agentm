package notify

import (
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"regexp"
	"runtime"
	"strings"
	"testing"
	"time"

	"github.com/alexherrero/agentm/daemon/internal/config"
)

var dropCfg = config.MailDropConfig{Host: "drop@example.com", To: "me@example.com", IdentityFile: "/keys/a_key"}

func testDrop(t *testing.T) (*Drop, *[]dropMessage) {
	t.Helper()
	got := &[]dropMessage{}
	d := NewDrop(dropCfg, t.TempDir())
	d.hand = func(_ config.MailDropConfig, raw []byte) error {
		var m dropMessage
		if err := json.Unmarshal(raw, &m); err != nil {
			t.Fatal(err)
		}
		*got = append(*got, m)
		return nil
	}
	return d, got
}

func TestTheDropGetsOneMessagePerConditionPerDay(t *testing.T) {
	d, got := testDrop(t)
	for _, at := range []time.Duration{0, time.Hour, 24 * time.Hour} {
		if _, err := d.Send(day.Add(at), "index-stale", "red\r\nBcc: x", "body"); err != nil {
			t.Fatal(err)
		}
	}
	if _, err := d.Send(day, "index-stale+runner-stale", "red", "body"); err != nil {
		t.Fatal(err)
	}
	if len(*got) != 3 {
		t.Fatalf("handed over %d messages, want 3", len(*got))
	}
	m := (*got)[0]
	if m.Format != 1 || m.Kind != "urgent" || m.Source != "agentm" || m.To != dropCfg.To || m.At != day.Unix() {
		t.Errorf("message = %+v", m)
	}
	if strings.ContainsAny(m.Subject, "\r\n") {
		t.Errorf("the subject kept a line break: %q", m.Subject)
	}
	ids := map[string]bool{}
	for _, m := range *got {
		if !regexp.MustCompile(`^[A-Za-z0-9._:-]{1,100}$`).MatchString(m.ID) {
			t.Errorf("id %q is not one the other side takes", m.ID)
		}
		ids[m.ID] = true
	}
	if (*got)[0].Key == (*got)[1].Key {
		t.Errorf("two days share the key %q, so the other machine may hold the second back", (*got)[0].Key)
	}
	if len(ids) != 3 {
		t.Errorf("three different messages share ids: %v", ids)
	}
}

// TestAFailedHandOverGoesAgainUnderTheSameID: the answer may have been lost
// after the message landed, and the other machine mails an id once.
func TestAFailedHandOverGoesAgainUnderTheSameID(t *testing.T) {
	d, got := testDrop(t)
	record := d.hand
	d.hand = func(cfg config.MailDropConfig, raw []byte) error {
		_ = record(cfg, raw)
		return errors.New("no answer")
	}
	if _, err := d.Send(day, "index-stale", "red", "body"); err == nil {
		t.Fatal("a failed hand-over was reported as sent")
	}
	d.hand = record
	if sent, err := d.Send(day.Add(time.Hour), "index-stale", "red", "body"); err != nil || !sent {
		t.Fatalf("the retry was suppressed: sent=%v err=%v", sent, err)
	}
	if len(*got) != 2 || (*got)[0].ID != (*got)[1].ID {
		t.Errorf("messages = %+v, want two with one id", *got)
	}
}

func TestNoDropIsASkip(t *testing.T) {
	d := NewDrop(config.MailDropConfig{}, t.TempDir())
	if sent, err := d.Send(day, "x", "s", "b"); sent || !errors.Is(err, ErrNoDrop) {
		t.Errorf("sent=%v err=%v, want a skip", sent, err)
	}
}

func fakeSSH(t *testing.T, script string) string {
	t.Helper()
	if runtime.GOOS == "windows" {
		t.Skip("the stand-in ssh is a shell script")
	}
	dir := t.TempDir()
	body := "#!/bin/sh\necho \"$@\" > '" + dir + "/args'\ncat > '" + dir + "/stdin'\n" + script + "\n"
	if err := os.WriteFile(filepath.Join(dir, "ssh"), []byte(body), 0o755); err != nil {
		t.Fatal(err)
	}
	t.Setenv("PATH", dir+string(os.PathListSeparator)+os.Getenv("PATH"))
	return dir
}

func TestTheHandOverIsOneSSHCommand(t *testing.T) {
	dir := fakeSSH(t, "echo accepted 1.json")
	if err := handOver(dropCfg, []byte(`{"format":1}`)); err != nil {
		t.Fatal(err)
	}
	args, _ := os.ReadFile(filepath.Join(dir, "args"))
	for _, want := range []string{"BatchMode=yes", "StrictHostKeyChecking=yes", "-i /keys/a_key drop@example.com urgent"} {
		if !strings.Contains(string(args), want) {
			t.Errorf("ssh %s: missing %q", args, want)
		}
	}
	if in, _ := os.ReadFile(filepath.Join(dir, "stdin")); string(in) != `{"format":1}` {
		t.Errorf("stdin = %q", in)
	}
}

func TestOnlyAnAcceptedMessageCounts(t *testing.T) {
	for _, script := range []string{"echo 'refused: no id' >&2; exit 1", "exit 255", "echo Welcome", ":"} {
		t.Run(script, func(t *testing.T) {
			fakeSSH(t, script)
			err := handOver(dropCfg, []byte("{}"))
			if err == nil {
				t.Fatal("counted as handed over")
			}
			if strings.Contains(script, "refused") && !strings.Contains(err.Error(), "refused: no id") {
				t.Errorf("err = %v, want the reason", err)
			}
		})
	}
}
