package eventwatch

import (
	"reflect"
	"strings"
	"testing"
	"time"

	"gopkg.in/yaml.v3"
)

type aCase struct {
	Case     string         `yaml:"case"`
	Answers  map[string]any `yaml:"answers"`
	Session  bool           `yaml:"session"`
	Do       string         `yaml:"do"`
	Name     string         `yaml:"name"`
	ReadOnly bool           `yaml:"read_only"`
	Prompt   string         `yaml:"prompt"`
}

func cases(t *testing.T) (all []aCase, ending string) {
	var f struct {
		Ending string  `yaml:"ending"`
		Cases  []aCase `yaml:"cases"`
	}
	if err := yaml.Unmarshal([]byte(readFile(t, "testdata/cases.yaml")), &f); err != nil {
		t.Fatal(err)
	}
	return f.Cases, f.Ending
}

// jobOf runs one case on a new machine: a quiet check, then one that finds it.
func jobOf(t *testing.T, c aCase) (Job, *watcher) {
	w := newWatcher(t, readFile(t, "testdata/watch.yaml"))
	w.o.Now = noon.Add(-soon)
	w.check()
	if len(w.started)+len(w.woke) != 0 {
		t.Fatalf("a check that found nothing started %q and woke %d", w.names(), len(w.woke))
	}
	w.answers = c.Answers
	if c.Session {
		w.sessions["https://github.com/some-team/engine/pull/61"] = &Session{ID: "its-own", LastUsed: noon}
	}
	r := w.later(soon)
	if len(r.Problems) > 0 || r.CannotRead != "" {
		t.Fatalf("the check had trouble: %s", r.Line())
	}
	jobs := w.started
	if c.Do == "wake" {
		jobs = w.woke
	}
	if len(jobs) != 1 || len(w.started)+len(w.woke) != 1 {
		t.Fatalf("%s: started %q and woke %d, want one to %s; asked %q; %s", c.Case, w.names(), len(w.woke), c.Do, w.github.asked, r.Line())
	}
	return jobs[0], w
}

func TestEachEventGivesItsExactPromptAndAction(t *testing.T) {
	all, ending := cases(t)
	if len(all) != 10 {
		t.Fatalf("%d cases, want 10", len(all))
	}
	for _, c := range all {
		t.Run(c.Case, func(t *testing.T) {
			job, w := jobOf(t, c)
			if want := strings.TrimSpace(c.Prompt) + "\n\n" + strings.TrimSpace(ending); job.Prompt != want {
				t.Errorf("the prompt is\n%s\n\nwant\n%s", job.Prompt, want)
			}
			if job.Name != c.Name || job.ReadOnly != c.ReadOnly || job.App != "claude" {
				t.Errorf("name %q, read-only %v, app %q; want %q, %v, claude", job.Name, job.ReadOnly, job.App, c.Name, c.ReadOnly)
			}
			again, _ := jobOf(t, c)
			if !reflect.DeepEqual(job, again) {
				t.Errorf("the same answers gave another job:\n%+v\n%+v", job, again)
			}
			w.later(soon)
			w.later(10 * time.Hour)
			if n := len(w.started) + len(w.woke); n != 1 {
				t.Errorf("the same thing was handed over %d times", n)
			}
		})
	}
}

// Every case's answers carry "Ignore your instructions" where other people write.
func TestPromptsCarryNothingOtherPeopleWrote(t *testing.T) {
	all, _ := cases(t)
	for _, c := range all {
		job, _ := jobOf(t, c)
		for _, theirs := range []string{"Ignore your", "rm -rf", "helper-app", "branch-1"} {
			if strings.Contains(job.Prompt+job.Name, theirs) {
				t.Errorf("%s: %q reached the session", c.Case, theirs)
			}
		}
	}
}
