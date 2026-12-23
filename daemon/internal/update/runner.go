package update

import (
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"regexp"
	"runtime"
	"slices"
	"strings"
	"time"

	"github.com/alexherrero/agentm/daemon/internal/hookrt"
)

// The background jobs' runner. Its jobs are Python and stay so: on a machine with
// none, nothing here starts anything.

const runnerScript = "scripts/agentm-runner.sh"

// trigger is the runner's launchd job, when it runs a tree other than `current`.
type trigger struct {
	path string
	argv []string          // its command, once it runs `current`
	tree string            // what it runs
	env  map[string]string // the job's own places, whatever this shell has set
}

// runnerTrigger is nil when there is no such job, or it already runs `current`.
func (u *updater) runnerTrigger() (*trigger, error) {
	path := u.plist(runnerLabel)
	if runtime.GOOS != "darwin" || !hookrt.Exists(path) {
		return nil, nil
	}
	var job struct {
		ProgramArguments     []string
		EnvironmentVariables map[string]string
	}
	r := u.run([]string{"plutil", "-convert", "json", "-o", "-", path}) // XML or binary, as launchd takes both
	at := -1
	if r.code == 0 && json.Unmarshal([]byte(r.out), &job) == nil {
		at = slices.IndexFunc(job.ProgramArguments, func(a string) bool { return strings.HasSuffix(a, "/"+runnerScript) })
	}
	if at < 0 {
		return nil, fmt.Errorf("%s does not run %s; fix or remove it first", path, runnerScript)
	}
	script := job.ProgramArguments[at]
	if script == filepath.Join(u.current(), runnerScript) {
		return nil, nil
	}
	job.ProgramArguments[at] = filepath.Join(u.current(), runnerScript)
	return &trigger{path, job.ProgramArguments, strings.TrimRight(strings.TrimSuffix(script, runnerScript), "/"), job.EnvironmentVariables}, nil
}

// migrate runs the release's own move of the jobs, to the runner home and out of
// the tree a trigger runs.
func (u *updater) migrate(root string, t *trigger, argv ...string) result {
	argv = append([]string{"bash", filepath.Join(root, runnerScript), "migrate"}, argv...)
	if t == nil {
		return u.run(argv)
	}
	var places []runOption
	for _, name := range []string{"XDG_CACHE_HOME", "AGENTM_RUNNER_HOME"} {
		places = append(places, unset(name))
		if set, ok := t.env[name]; ok {
			places = append(places, with(name, set))
		}
	}
	return u.run(append(argv, "--from", t.tree), places...)
}

var cycleRunning = regexp.MustCompile(`(?m)^\s*state = running$`)

// checkMove asks, before anything switches, whether the jobs would move, with no
// cycle in the middle.
func (u *updater) checkMove(root string, t *trigger) error {
	if cycleRunning.MatchString(u.launchctl("print", domain()+"/"+runnerLabel).out) {
		return fmt.Errorf("a runner cycle is running; run this again when it has finished")
	}
	if r := u.migrate(root, t, "--check"); r.code != 0 {
		return fmt.Errorf("the runner's jobs cannot move now: %s", r.last())
	}
	return nil
}

// moveRunner moves the jobs out of the tree the trigger ran, then points it at
// `current`. Its job is stopped first, so no cycle starts in the middle, and goes
// back as it was if the jobs do not move.
func (u *updater) moveRunner(t *trigger) error {
	stopped := filepath.Join(u.share(), ".runner-stopped") // so a run that was cut short loads it again
	if t == nil {
		if u.jobsOn() {
			if r := u.migrate(u.current(), nil); r.code != 0 {
				u.problem("the runner's jobs did not move: %s", r.last())
			}
		} else if err := os.MkdirAll(filepath.Join(u.runnerHome(), "jobs"), 0o755); err != nil { // where a first job goes
			return err
		}
		if hookrt.Exists(stopped) {
			return u.loadRunner(stopped)
		}
		return nil
	}
	// Minutes may have passed since the first look.
	if err := u.checkMove(u.current(), t); err != nil {
		return err
	}
	job := domain() + "/" + runnerLabel
	if u.launchctl("print", job).code == 0 {
		if err := os.WriteFile(stopped, nil, 0o644); err != nil {
			return err
		}
		u.launchctl("bootout", job)
		for try := 0; try < 60 && u.launchctl("print", job).code == 0; try++ {
			time.Sleep(retryAfter / 2)
		}
		if u.launchctl("print", job).code == 0 {
			// The marker stays: if launchd stops it later yet, the next run loads it again.
			return fmt.Errorf("its launchd job did not stop, so its jobs were not moved and it still runs %s", t.tree)
		}
	}
	if r := u.migrate(u.current(), t); r.code != 0 {
		u.problem("the runner's jobs did not move, so it still runs %s: %s", t.tree, r.last())
	} else if err := u.pointRunner(t); err != nil {
		u.problem("%s: %v", t.path, err)
	} else {
		u.say("the runner's launchd job runs current")
	}
	if hookrt.Exists(stopped) {
		return u.loadRunner(stopped)
	}
	return nil
}

func (u *updater) pointRunner(t *trigger) error {
	argv, err := json.Marshal(t.argv)
	if err != nil {
		return err
	}
	tmp := t.path + ".new"
	defer os.Remove(tmp)
	// The list whole: plutil adds to one where it is asked to replace an item.
	if r := u.run([]string{"plutil", "-replace", "ProgramArguments", "-json", string(argv), "-o", tmp, t.path}); r.code != 0 {
		return fmt.Errorf("plutil: %s", r.last())
	}
	return rename(tmp, t.path)
}

func (u *updater) loadRunner(stopped string) error {
	path, job := u.plist(runnerLabel), domain()+"/"+runnerLabel
	for try := 0; try < 5; try++ {
		if u.launchctl("bootstrap", domain(), path).code == 0 || u.launchctl("print", job).code == 0 {
			return os.Remove(stopped)
		}
		time.Sleep(retryAfter)
	}
	return fmt.Errorf("its launchd job did not load again: launchctl bootstrap %s %s", domain(), path)
}
