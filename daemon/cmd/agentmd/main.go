// Command agentmd is the resident memory daemon.
//
// One process. It watches the vault, maintains one FTS5 index, serves
// memory_search and memory_capture over MCP, and is the only thing that runs git.
// Nothing requiring judgment runs inside it.
package main

import (
	"context"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"io"
	"log/slog"
	"net"
	"net/http"
	"os"
	"os/exec"
	"os/signal"
	"path"
	"path/filepath"
	"sort"
	"strings"
	"syscall"
	"time"

	"github.com/alexherrero/agentm/daemon/internal/buildinfo"
	"github.com/alexherrero/agentm/daemon/internal/capture"
	"github.com/alexherrero/agentm/daemon/internal/config"
	"github.com/alexherrero/agentm/daemon/internal/embed"
	"github.com/alexherrero/agentm/daemon/internal/enrich"
	"github.com/alexherrero/agentm/daemon/internal/gate"
	"github.com/alexherrero/agentm/daemon/internal/health"
	"github.com/alexherrero/agentm/daemon/internal/index"
	"github.com/alexherrero/agentm/daemon/internal/ledger"
	"github.com/alexherrero/agentm/daemon/internal/mcpsrv"
	"github.com/alexherrero/agentm/daemon/internal/note"
	"github.com/alexherrero/agentm/daemon/internal/probe"
	"github.com/alexherrero/agentm/daemon/internal/projectbind"
	"github.com/alexherrero/agentm/daemon/internal/pulse"
	"github.com/alexherrero/agentm/daemon/internal/rules"
	"github.com/alexherrero/agentm/daemon/internal/vcs"
	"github.com/alexherrero/agentm/daemon/internal/watch"
)

// version is the daemon's own version: `git describe --tags` of the checkout it
// was built from, stamped by scripts/daemon-ldflags.sh, and honest about being
// a development build when nothing stamped it. The commit is buildinfo's.
var version = "0.1.0-dev"

const usage = `agentmd — the agentm memory daemon

  agentmd serve      run the daemon: watch, index, serve MCP, commit
  agentmd search     one-shot search against the index
  agentmd capture    one-shot capture
  agentmd reindex    rebuild the index from the files
  agentmd embed      compute the vector arm's embeddings for in-scope notes
  agentmd enrich     run the enrichment pass over the unfiled queue
  agentmd crystallize  write the lesson a recurrence taught (weekly)
  agentmd restated   judge the rules stated twice, and merge them (nightly)
  agentmd judge-ideas  judge the sessions' idea remarks: steering, a repeat, or new (nightly)
  agentmd judge-shadow-report  what the faithfulness judge's shadow found (cheap vs strong)
  agentmd status     ask a running daemon how it is doing
  agentmd probe      run the round-trip self-probe now
  agentmd gate       ask whether a corpus-wide write job may start
  agentmd classify   report rank-penalty class counts over the live vault
  agentmd retire     retire the orphaned pre-daemon memory server
  agentmd rules      print the filing contract, or seed a vault with one
  agentmd decay      print the decay curve the contract describes
  agentmd ledger     ask what dreaming has already done, and what is pending
  agentmd queue      show the pending-work queues, or record work owed
  agentmd sources    ask whether a source has been mined, and watermark it
  agentmd tiers      ask which model tier a dreaming job may run on, or audit one
  agentmd graph      ask what the corpus mentions, links to, and lacks
  agentmd meters     measure whether the corpus is converging on itself
  agentmd clusters   group notes that say the same thing, and say which kind
  agentmd slop       score every filed memory for template residue and novelty
  agentmd completeness  sample enriched notes and split their sources into claims
  agentmd door       ask whether a write inside a project needs alignment
  agentmd hook       run one session hook on the payload on stdin (Claude Code, Antigravity)
  agentmd config     read or change one of this machine's settings
  agentmd save-check  allow a project's own check to run when a file in it is saved, or list the allowed
  agentmd update     install, update or roll back AgentM's release: what agentm-update runs

Run any subcommand with -h for its flags.
`

func main() {
	if len(os.Args) < 2 {
		fmt.Fprint(os.Stderr, usage)
		os.Exit(2)
	}
	var err error
	switch os.Args[1] {
	case "serve":
		err = cmdServe(os.Args[2:])
	case "search":
		err = cmdSearch(os.Args[2:])
	case "capture":
		err = cmdCapture(os.Args[2:])
	case "reindex":
		err = cmdReindex(os.Args[2:])
	case "embed":
		err = cmdEmbed(os.Args[2:])
	case "enrich":
		err = cmdEnrich(os.Args[2:])
	case "crystallize":
		err = cmdCrystallize(os.Args[2:])
	case "restated":
		err = cmdRestated(os.Args[2:])
	case "judge-ideas":
		err = cmdJudgeIdeas(os.Args[2:])
	case "judge-shadow-report":
		err = cmdJudgeShadowReport(os.Args[2:])
	case "status":
		err = cmdStatus(os.Args[2:])
	case "probe":
		err = cmdProbe(os.Args[2:])
	case "gate":
		err = cmdGate(os.Args[2:])
	case "classify":
		err = cmdClassify(os.Args[2:])
	case "retire":
		err = cmdRetire(os.Args[2:])
	case "rules":
		err = cmdRules(os.Args[2:])
	case "decay":
		err = cmdDecay(os.Args[2:])
	case "ledger":
		err = cmdLedger(os.Args[2:])
	case "queue":
		err = cmdQueue(os.Args[2:])
	case "sources":
		err = cmdSources(os.Args[2:])
	case "tiers":
		err = cmdTiers(os.Args[2:])
	case "graph":
		err = cmdGraph(os.Args[2:])
	case "meters":
		err = cmdMeters(os.Args[2:])
	case "clusters":
		err = cmdClusters(os.Args[2:])
	case "slop":
		err = cmdSlop(os.Args[2:])
	case "completeness":
		err = cmdCompleteness(os.Args[2:])
	case "door":
		err = cmdDoor(os.Args[2:])
	case "hook":
		runHookCommand()
	case "config":
		err = cmdConfig(os.Args[2:], os.Stdout)
	case "save-check":
		err = cmdSaveCheck(os.Args[2:], os.Stdout)
	case "update":
		err = cmdUpdate(os.Args[2:], os.Stdout, os.Stderr)
	case "version", "-v", "--version":
		b := buildinfo.Read()
		fmt.Printf("agentmd %s (%s, %s)\n", version, b.Short(), b.Stamp)
	case "help", "-h", "--help":
		fmt.Print(usage)
	default:
		fmt.Fprintf(os.Stderr, "unknown subcommand %q\n\n%s", os.Args[1], usage)
		os.Exit(2)
	}
	if err != nil {
		var exit *exitError
		if errors.As(err, &exit) {
			if exit.quiet {
				os.Exit(exit.code)
			}
			fmt.Fprintln(os.Stderr, "agentmd:", err)
			os.Exit(exit.code)
		}
		fmt.Fprintln(os.Stderr, "agentmd:", err)
		os.Exit(1)
	}
}

// exitError carries a specific exit status. It exists for the gate, where a
// caller has to be able to tell "the gate says no" from "the gate broke" — both
// are non-zero, because a gate that cannot decide must fail closed, but a job
// script deserves to know which one happened.
type exitError struct {
	code  int
	quiet bool
	err   error
}

func (e *exitError) Error() string { return e.err.Error() }
func (e *exitError) Unwrap() error { return e.err }

// ---------------------------------------------------------------------------
// serve
// ---------------------------------------------------------------------------

func cmdServe(args []string) error {
	fs := newFlagSet("serve")
	opts := bindCommon(fs)
	verbose := fs.Bool("verbose", false, "log every indexed file")
	healthEvery := fs.Duration("health-every", 0,
		"how often to evaluate the queue thresholds and run the self-probe if it is due")
	fs.DurationVar(&opts.ProbeEvery, "probe-every", 0,
		"how often the round-trip self-probe runs")
	ef := bindEmbedderFlags(fs)
	if err := fs.Parse(args); err != nil {
		return err
	}
	markPortSet(fs, opts)

	cfg, err := config.Load(*opts)
	if err != nil {
		return err
	}
	if *healthEvery > 0 {
		cfg.HealthEvery = *healthEvery
	}
	// Uptime is measured from here rather than from the moment the listener
	// binds, because the initial index pass is time the daemon was up and not
	// answering, and a status surface that hid it would hide a slow start.
	bootedAt := time.Now()

	level := slog.LevelInfo
	if *verbose {
		level = slog.LevelDebug
	}
	log := slog.New(slog.NewTextHandler(os.Stderr, &slog.HandlerOptions{Level: level}))

	log.Info("resolved vault", "path", cfg.VaultPath, "source", cfg.VaultSource)

	idx, err := index.OpenWithSidecar(cfg.IndexPath, cfg.VaultPath, cfg.MemoryRoot, cfg.EngineStateDir, cfg.DecayEnabled)
	if err != nil {
		return err
	}
	defer idx.Close()

	repo := vcs.Open(cfg.VaultPath)
	repo.SetLogger(log)
	// An absence has to outlive a reconcile interval before it counts as a
	// deletion, because the pass that would notice the file back runs on that
	// interval. On a cloud-sync mount the alternative is recording a deletion for
	// a file that was only being replaced at its own path.
	repo.SetDeletionGrace(max(cfg.ReconcileEvery, vcs.DefaultDeletionGrace))
	if repo.Available() {
		log.Info("git", "status", repo.Status())
		// A pack git named anything but pack-* is invisible to go-git. Fold it in
		// now rather than failing the first commit to find out (vcs/heal.go).
		if _, err := repo.RepairUnlistedPacks(); err != nil {
			log.Error("could not repair unlisted packs", "err", err)
		}
		// The vault repository's packing is the daemon's: no client's command
		// repacks behind it (vcs/maintain.go).
		if err := repo.OwnMaintenance(); err != nil {
			log.Error("could not take over the vault repository's maintenance", "err", err)
		}
		// A git worktree in the vault is named from the first status call, not
		// from the first reconcile tick (vcs/worktrees.go).
		if signs := repo.CheckWorktrees(); len(signs) > 0 {
			log.Warn("a git worktree is in the vault", "signs", signs)
		}
	} else {
		// Loud, every start. Without git there is no undo for a bad write, and a
		// capability that is quietly missing is the exact failure mode principle 4
		// exists to prevent.
		log.Warn("git DEGRADED — no commits, no undo", "reason", repo.Status())
	}

	// Signals are wired before the embedder so the child process is born under the
	// context that Ctrl-C cancels. A model spawned outside it would outlive the
	// daemon that spawned it, which is the one way a supervised child becomes
	// exactly the independently-managed resident process the design declined.
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()

	// A bare hook-issued `agentmd search -mode hybrid` (see cmdSearch) has no
	// way to find this process's embedder once it spawns one — the child binds
	// a kernel-assigned port that only this process knows. Fixing the port
	// this daemon spawns on to a well-known default is what lets that one-shot
	// caller attach instead of loading its own model per query.
	ef.port = embedderSpawnPort(*ef, cfg)

	// The embedder is started but never waited on. A cold 600MB model takes tens
	// of seconds, and a daemon that refused to answer lexical searches until its
	// vector arm warmed up would be strictly worse than the lexical-only daemon
	// this replaces. Hybrid turns itself on when the child reports warm.
	embedder, err := resolveEmbedder(cfg, *ef, log)
	if err != nil {
		return err
	}
	embedder.Start(ctx)
	defer embedder.Close()
	if st, detail := embedder.State(); st == embed.StateOff {
		log.Info("embedder off — hybrid unavailable, lexical-only", "reason", detail)
	} else {
		log.Info("embedder starting", "model", embedder.Model().Name,
			"scope", strings.Join(cfg.EmbedScope, ","))
	}

	cp := capture.New(cfg, idx)
	w := watch.New(cfg, idx, repo, log)

	// Bind before the initial reconcile so a port collision fails in a second
	// rather than after a full vault walk.
	addr := fmt.Sprintf("127.0.0.1:%d", cfg.Port)
	ln, err := net.Listen("tcp", addr)
	if err != nil {
		if isAddrInUse(err) {
			return fmt.Errorf(
				"port %d is already in use — if that is the orphaned pre-daemon memory "+
					"server, run `agentmd retire` first; otherwise pass --port: %w",
				cfg.Port, err)
		}
		return err
	}
	defer ln.Close()

	// Index everything before answering anything. A search served against a
	// half-built index is how a memory system convinces its user a fact was never
	// saved. On an existing index this is a stat-and-compare, not a re-read.
	started := time.Now()
	rep, err := w.ReconcileInitial()
	if err != nil {
		return fmt.Errorf("initial index pass: %w", err)
	}
	log.Info("index ready",
		"documents", rep.Scanned, "added", rep.Added, "updated", rep.Updated,
		"removed", rep.Removed, "errors", len(rep.Errors),
		"elapsed", time.Since(started).Round(time.Millisecond))

	baseURL := "http://" + ln.Addr().String()
	prober := probe.New(cfg, idx, baseURL, func(rel string) {
		w.MarkOrigin(rel, vcs.OriginProbe)
	})

	// The daemon's account of itself, evaluated fresh on every read. It is not
	// cached: a status surface reporting a number from ten minutes ago is how a
	// stalled queue looks fine.
	baseline := health.Baseline(cfg.StateDir, cfg.QueueBaseline, time.Now())
	log.Info("queue baseline", "at", baseline.Format(time.RFC3339),
		"meaning", "unfiled items captured before this are the inherited backlog: "+
			"reported, not paged about")

	report := func() health.Report {
		in := health.Input{
			Now:                 time.Now(),
			Uptime:              time.Since(bootedAt),
			GitAvailable:        repo.Available(),
			GitReason:           repo.Status(),
			LastReconcile:       w.LastReconcileAt(),
			LastReconcileErrors: w.LastReconcileErrors(),
			Baseline:            baseline,
			Thresholds:          thresholds(cfg),
		}
		if st, err := idx.Stats(); err == nil {
			in.Unfiled, in.Documents = st.Unfiled, st.Documents
			if oldest, ok := st.OldestUnfiledTime(); ok {
				in.OldestUnfiled = oldest
			}
		}
		if q, err := idx.UnfiledSince(baseline); err == nil {
			in.UnfiledSince, in.OldestUnfiledSince = q.Count, q.Oldest
		}
		if in.Unfiled > 0 {
			if q, ok := splitRefused(cfg, idx, baseline); ok {
				in.Unfiled, in.OldestUnfiled = q.Unfiled, q.Oldest
				in.UnfiledSince, in.OldestUnfiledSince = q.Since, q.OldestSince
				in.Refused, in.OldestRefused = q.Refused, q.OldestRefused
			}
		}
		if st, ok := prober.Load(); ok {
			in.Probe, in.ProbeAt = probe.AsHealth(st, true)
		}
		in.Embedder = embedderHealth(embedder, idx, cfg)
		in.Contract = contractHealth(cfg, cp)
		stall := w.CommitStall()
		in.CommitFailures, in.FirstCommitFailure, in.LastCommitError =
			stall.Failures, stall.FirstAt, stall.LastError
		in.VaultWorktrees = repo.WorktreeSigns()
		bk := repo.Backup(cfg.BackupRemote)
		in.Backup = health.BackupInput{
			Remote: bk.Remote, Configured: bk.Configured, Tracked: bk.Tracked,
			LastPush: bk.LastPush, Pending: bk.Pending, OldestPending: bk.OldestPending,
			Err: bk.Err,
		}
		if bk.Configured {
			lg := pulse.ReadBackupLog(cfg.BackupLog)
			in.Backup.LogPath, in.Backup.LogFound = cfg.BackupLog, lg.Found
			in.Backup.LastRun, in.Backup.LastRunOK = lg.LastRun, lg.LastRunOK
			in.Backup.LastRunText, in.Backup.Failing = lg.LastRunText, lg.Failing
		}
		rn := pulse.ReadRunner(cfg.RunnerState)
		in.Runner = health.RunnerInput{
			Found: rn.Found, LastCycle: rn.LastCycle, Running: rn.Running,
			RunningSince: rn.RunningSince, StartupError: rn.StartupError, Err: rn.Err,
			Wake: pulse.LastWake(),
		}
		return health.Evaluate(in)
	}

	statusFn := func() map[string]any {
		out := map[string]any{
			"vault":        cfg.VaultPath,
			"vault_source": cfg.VaultSource,
			"config":       cfg.ConfigPath,
			"spaces":       cfg.Spaces,
			"shard":        cfg.Shard,
			"switches":     cfg.Switches(),
			"uptime":       time.Since(bootedAt).Round(time.Second).String(),
			"build":        buildinfo.Read(),
			"health":       report(),
			"watcher":      w.Status(),
		}
		if st, err := idx.Stats(); err == nil {
			out["index_detail"] = st
		} else {
			out["index_detail"] = map[string]any{"error": err.Error()}
		}
		return out
	}

	srv0 := mcpsrv.New(cfg, idx, cp, log, statusFn, w.MarkSelfWritten, version)
	srv0.SetProbe(func() (any, error) { return prober.Run(time.Now()) })
	// The vector arm, behind the same seam. A caller asking for hybrid before the
	// child is warm gets a nil vector and therefore the lexical arm, which is the
	// degradation the mode is specified to have rather than an error.
	srv0.SetEmbedder(func(ctx context.Context, query, question string) ([]float32, string) {
		text := queryEmbedText(query, question, embedder.Model().CtxTokens)
		return embedQuery(ctx, embedder, text), embedder.Model().Name
	})
	srv := &http.Server{
		Handler:           srv0.Handler(),
		ReadHeaderTimeout: 10 * time.Second,
	}

	go func() {
		if err := w.Run(ctx); err != nil {
			log.Error("watcher stopped", "err", err)
		}
	}()

	// The address line is the readiness signal: it means indexed, watching, and
	// serving. Tests and supervisors both wait on it.
	fmt.Printf("agentmd %s listening http://%s\n", version, ln.Addr().String())
	_ = os.Stdout.Sync()

	errc := make(chan error, 1)
	go func() {
		if err := srv.Serve(ln); err != nil && !errors.Is(err, http.ErrServerClosed) {
			errc <- err
		}
	}()

	go watchHealth(ctx, cfg, log, prober, report)

	select {
	case err := <-errc:
		return err
	case <-ctx.Done():
		log.Info("shutting down")
		shutdownCtx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
		defer cancel()
		return srv.Shutdown(shutdownCtx)
	}
}

func isAddrInUse(err error) bool {
	return errors.Is(err, syscall.EADDRINUSE) ||
		strings.Contains(err.Error(), "address already in use")
}

// ---------------------------------------------------------------------------
// one-shot commands
// ---------------------------------------------------------------------------

// noteVectorLate is appended to a hybrid search's note when -embed-budget-ms
// ran out before the query vector arrived. The prompt hook reads the words
// "was not ready within" to record that the dense arm was late, so they are a
// contract with recall.py's _DAEMON_VECTOR_LATE_MARK, not prose to reword.
const noteVectorLate = "the query vector was not ready within %dms"

// joinSearchNotes joins two notes the way the index joins its own.
func joinSearchNotes(a, b string) string {
	switch {
	case a == "":
		return b
	case b == "":
		return a
	}
	return a + "; " + b
}

// searchRequest is one search as its caller wants it: the query, with
// modeRerank allowed as its mode, and what the arms that need a model use.
type searchRequest struct {
	index.Query
	question      string // what the dense arm embeds, "" for the query's own text
	embedBudgetMS int    // how long the query vector may take, 0 for as long as it needs
	embedder      embedderFlags
	reranker      rerankerFlags
}

// runSearch is `agentmd search` between its flags and its printing, and the
// prompt hook's search (hookSearch). The second answer is whether the dense arm
// had a vector to search with.
func runSearch(ctx context.Context, cfg *config.Config, idx *index.Index, req searchRequest) (index.SearchOutcome, bool, error) {
	q := req.Query
	ctx, cancel := context.WithCancel(ctx)
	defer cancel()

	// "rerank" is a CLI-level arm, not an index.Query.Mode — see modeRerank's
	// doc comment. It runs the index's own hybrid mode at the rerank depth
	// rather than the caller's requested k, since the cross-encoder needs the
	// fused top-20 to have anything worth reranking; the caller's k is applied
	// after the floor, in rerankFused.
	rerankRequested := q.Mode == modeRerank
	if rerankRequested {
		q.Mode, q.K = index.ModeHybrid, rerankDepth
	}

	vectorLate := false
	if q.Mode == index.ModeHybrid {
		// A one-shot hybrid search has to have a model in hand before it can ask
		// anything, so unlike `serve` it waits. Attaching to a running server via
		// -embedder-url is what keeps a measurement run from paying one model load
		// per query — and a bare invocation with no explicit pointer (this is
		// what the prompt-submit hook issues) defaults to the resident `agentmd
		// serve` daemon's own embedder (embedderAttachDefault/embedderSpawnPort).
		ef := req.embedder
		if u := embedderAttachDefault(ef, cfg); u != "" {
			ef.url = u
		}
		// A caller with a deadline (the prompt hook) names how long the vector
		// may take. The clock covers the wait for a warm model and the embedding
		// both: a model still loading and a model busy with another session's
		// prompt are the same thing to a caller that has to answer now.
		wait := 3 * time.Minute
		embedCtx := ctx
		if req.embedBudgetMS > 0 {
			wait = time.Duration(req.embedBudgetMS) * time.Millisecond
			var stop context.CancelFunc
			embedCtx, stop = context.WithTimeout(ctx, wait)
			defer stop()
		}
		sup, err := startEmbedder(ctx, cfg, ef, quietLogger(), wait)
		if err != nil && (sup == nil || req.embedBudgetMS == 0) {
			return index.SearchOutcome{}, false, err
		}
		defer sup.Close()
		if err != nil {
			// The model was not warm inside the budget.
			vectorLate = true
		} else {
			q.Vector = embedQuery(embedCtx, sup, queryEmbedText(q.Text, req.question, sup.Model().CtxTokens))
			vectorLate = len(q.Vector) == 0 && errors.Is(embedCtx.Err(), context.DeadlineExceeded)
		}
		q.EmbedModel = sup.Model().Name
	}
	hadVector := len(q.Vector) > 0

	out, err := idx.Search(q)
	if err != nil {
		return out, hadVector, err
	}
	if vectorLate {
		// Search has already said this is the lexical arm alone. This says why,
		// which is what tells "the model was slow" from "there is no model".
		out.Note = joinSearchNotes(out.Note, fmt.Sprintf(noteVectorLate, req.embedBudgetMS))
	}

	if rerankRequested {
		rsup, err := startReranker(ctx, cfg, req.reranker, quietLogger(), 3*time.Minute)
		if err != nil {
			return out, hadVector, err
		}
		defer rsup.Close()
		out, err = rerankFused(ctx, idx, rsup, q.Text, out, req.K)
		if err != nil {
			return out, hadVector, err
		}
		// The cross-encoder reorders what Search returned; the exact-name rule
		// (task 179) holds over it too, for an unbounded query as in Search.
		if q.After == "" && q.Before == "" {
			out.Results = index.WithoutExcluded(idx.PutNamedEntityFirst(q.Text, out.Results, req.K), q.ExcludeProjects)
		}
	}
	return out, hadVector, nil
}

func cmdSearch(args []string) error {
	fs := newFlagSet("search")
	opts := bindCommon(fs)
	k := fs.Int("k", 5, "how many results")
	after := fs.String("after", "", "only notes captured on or after this date")
	before := fs.String("before", "", "only notes captured before this date")
	mode := fs.String("mode", index.ModeAnd,
		"how to combine terms: `and` (every term in one note), `fusion` (best two-term subset), "+
			"`hybrid` (fusion + dense vectors, fused by reciprocal rank), or "+
			"`rerank` (hybrid's fused top-20, cross-encoder reranked and floored)")
	question := fs.String("question", "",
		"natural-language question; when set, `hybrid`/`rerank`'s dense arm embeds this "+
			"instead of the terms query below, truncated to the embedder's window — the "+
			"lexical arms always search the terms below regardless")
	lex3 := fs.Bool("lex3", false,
		"widen `fusion`/`hybrid`'s lexical arm from 2-term to 2- and 3-term subsets "+
			"(task 4, column `+lex3`); false reproduces `lexical-fusion`/`+question` exactly")
	project := fs.String("project", "",
		"the session's vault project: a note whose project: names another one, or none, ranks a little "+
			"lower (agentm-vault, projects and tasks); empty ranks exactly as before")
	sessionDir := fs.String("cwd", "",
		"the folder the session works in, which decides whether its project's recall_excludes rule applies "+
			"and which recall_cwd_match projects it may be served; empty means the folder this command runs in")
	noteProject := fs.String("note-project", "",
		"for a scheduled job: the project of the note this search is for, or empty (`-note-project=`) for a note "+
			"with none. Leaves out every project a recall rule keeps apart, except that one, whatever folder the "+
			"job runs in, and the generated pages that list other notes")
	includeArchived := fs.Bool("include-archived", false,
		"also return notes whose lifecycle is archived or superseded — the contract's explicit archive query; "+
			"off by default, both have left everyday search while staying on disk (a superseded note comes back demoted beside its successor)")
	surface := fs.String("surface", note.SurfaceCLI,
		"who is asking, which decides whether this counts as a genuine recall and resets each hit's clock. "+
			"`cli` (the default) is a person searching. `measure` is a pass grading the ranker — the retrieval "+
			"gate, the scorecards, the verify scripts, the probe — and never touches a clock; without it the "+
			"gate's 64 nightly questions would hold three hundred notes at day zero forever")
	embedBudget := fs.Int("embed-budget-ms", 0,
		"how long `hybrid`'s dense arm may take to produce the query vector, in milliseconds. "+
			"When the vector is late the search answers from its lexical arm alone and says so in the note, "+
			"so a caller with a deadline gets the words' answer rather than none. "+
			"0 (the default) waits as long as it takes")
	ef := bindEmbedderFlags(fs)
	rf := bindRerankerFlags(fs)
	asJSON := fs.Bool("json", false, "emit JSON")
	if err := fs.Parse(args); err != nil {
		return err
	}
	query := strings.Join(fs.Args(), " ")
	if strings.TrimSpace(query) == "" {
		return errors.New("usage: agentmd search [flags] <query terms>")
	}
	if *embedBudget < 0 {
		return errors.New("-embed-budget-ms must not be negative")
	}

	cfg, idx, err := openReadOnly(opts)
	if err != nil {
		return err
	}
	defer idx.Close()

	// The rule follows the folder, so a session that shells out to this command
	// is held to it without anyone passing a flag. An unreadable rule stops the
	// search: a printed error is the fail-closed answer here. A folder nobody can
	// name may be a covered session, so it is held to every rule.
	dir := *sessionDir
	if dir == "" {
		dir, _ = os.Getwd()
	}
	forNote := false
	fs.Visit(func(f *flag.Flag) { forNote = forNote || f.Name == "note-project" })
	var exclude []string
	if forNote {
		var apart projectbind.KeptApart
		apart, err = projectbind.ReadKeptApart(cfg.VaultPath)
		exclude = apart.HiddenFrom(*noteProject)
	} else if dir == "" {
		exclude, err = projectbind.EveryExclusion(cfg.VaultPath)
	} else {
		exclude, err = projectbind.Exclusions(cfg.VaultPath, dir)
	}
	if err != nil {
		return err
	}

	keep := *k
	if forNote {
		keep += listingRoom
	}
	out, _, err := runSearch(context.Background(), cfg, idx, searchRequest{
		Query: index.Query{Text: query, K: keep, After: *after, Before: *before, Mode: *mode, Lex3: *lex3,
			IncludeArchived: *includeArchived, Project: *project, ExcludeProjects: exclude,
			Surface: note.NormalizeSurface(*surface)},
		question: *question, embedBudgetMS: *embedBudget, embedder: *ef, reranker: *rf,
	})
	if err != nil {
		return err
	}
	if forNote {
		out.Results = withoutGenerated(out.Results)
		out.Results = out.Results[:min(len(out.Results), max(*k, 0))]
	}
	if *asJSON {
		return json.NewEncoder(os.Stdout).Encode(out)
	}
	if out.Note != "" {
		fmt.Println("note:", out.Note)
	}
	for i, r := range out.Results {
		// The card's readable head, then the address, then the evidence — the
		// same order and the same fields `memory_search` returns and
		// `/memory search` prints. A hit that reads three different ways is
		// three things a reader has to learn.
		fmt.Printf("%d. %s\n", i+1, headline(r))
		if line := kindLine(r); line != "" {
			fmt.Printf("   %s\n", line)
		}
		if r.Summary != "" {
			fmt.Printf("   %s\n", r.Summary)
		}
		fmt.Printf("   %s\n", r.Path)
		fmt.Printf("   score %.4f", r.Score)
		if r.Penalty != "" {
			fmt.Printf("  raw %.4f  penalty %s", r.RawScore, r.Penalty)
		}
		fmt.Printf("  captured %s (%s)\n", r.Captured, r.CapturedSource)
		if r.Snippet != "" {
			fmt.Printf("   %s\n", r.Snippet)
		}
	}
	if len(out.Results) == 0 {
		fmt.Println("(no results)")
	}
	return nil
}

func cmdCapture(args []string) error {
	fs := newFlagSet("capture")
	opts := bindCommon(fs)
	title := fs.String("title", "", "short title")
	// The help text names the types the contract currently defines. Resolved
	// leniently: a flag description is not worth failing a capture over, and the
	// capture itself validates against the same contract a moment later.
	knownTypes := "see `agentmd rules`"
	if r, err := rules.Load(""); err == nil {
		knownTypes = strings.Join(r.TypesSorted(), ", ")
	}
	noteType := fs.String("type", "", "one of: "+knownTypes)
	// No --status flag. Status is derived from -type and -why: name both and
	// the card lands `active`, leave either out and it lands `unfiled`. A flag
	// that asserted it would be a way to claim a judgment nothing made.
	summary := fs.String("summary", "", "one line: what this is and when it applies")
	why := fs.String("why", "",
		"why this was kept — what was happening, and what it decides later; "+
			"with -type, this is what files the card as judged")
	importance := fs.Int("importance", 0, "1-10, how much this matters")
	related := fs.String("related", "", "comma-separated notes this sits beside, by slug or [[wikilink]]")
	project := fs.String("project", "", "the project slug this was captured under")
	task := fs.String("task", "", "the task's verb-slug this was captured under")
	instructions := fs.String("instructions", "",
		"an operator-typed action to run after absorb; typed here and nowhere else")
	tags := fs.String("tags", "", "comma-separated tags")
	aliases := fs.String("aliases", "", "comma-separated other names the note itself uses")
	source := fs.String("source", "", "how it arrived: operator-direct | conversation | external-fetch | email")
	sourceID := fs.String("source-id", "",
		"the unit it was mined from, as <namespace>:<ref>")
	sourceURL := fs.String("source-url", "",
		"the address of the page it was fetched from")
	sourceHash := fs.String("source-hash", "",
		"content hash the source had when it was read")
	sourceVersion := fs.String("source-version", "",
		"the ingest pass version that read it")
	space := fs.String("space", "", "which space to write into")
	if err := fs.Parse(args); err != nil {
		return err
	}

	text := strings.Join(fs.Args(), " ")
	if strings.TrimSpace(text) == "" {
		blob, err := io.ReadAll(os.Stdin)
		if err != nil {
			return err
		}
		text = string(blob)
	}

	cfg, err := config.Load(*opts)
	if err != nil {
		return err
	}
	idx, err := index.OpenWithSidecar(cfg.IndexPath, cfg.VaultPath, cfg.MemoryRoot, cfg.EngineStateDir, cfg.DecayEnabled)
	if err != nil {
		return err
	}
	defer idx.Close()

	res, err := capture.New(cfg, idx).Do(capture.Request{
		Text: text, Title: *title, Type: *noteType,
		Summary: *summary, Why: *why, Importance: *importance,
		Related: splitList(*related), Project: *project, Task: *task,
		Instructions: *instructions,
		Tags:         splitList(*tags), Aliases: splitList(*aliases),
		Source: *source, SourceID: *sourceID, SourceURL: *sourceURL,
		SourceHash: *sourceHash, SourceVersion: *sourceVersion,
		Space: *space, Cwd: workingDir(),
	})
	if err != nil {
		return err
	}
	return json.NewEncoder(os.Stdout).Encode(res)
}

func cmdReindex(args []string) error {
	fs := newFlagSet("reindex")
	opts := bindCommon(fs)
	scratch := fs.Bool("from-scratch", false,
		"delete the index file first, proving it is rebuildable from the files alone")
	if err := fs.Parse(args); err != nil {
		return err
	}
	cfg, err := config.Load(*opts)
	if err != nil {
		return err
	}
	if *scratch {
		for _, suffix := range []string{"", "-wal", "-shm"} {
			if err := os.Remove(cfg.IndexPath + suffix); err != nil && !errors.Is(err, os.ErrNotExist) {
				return err
			}
		}
		fmt.Println("deleted", cfg.IndexPath)
	}
	idx, err := index.OpenWithSidecar(cfg.IndexPath, cfg.VaultPath, cfg.MemoryRoot, cfg.EngineStateDir, cfg.DecayEnabled)
	if err != nil {
		return err
	}
	defer idx.Close()

	started := time.Now()
	rep, err := idx.Reconcile()
	if err != nil {
		return err
	}
	fmt.Printf("scanned %d, added %d, updated %d, removed %d in %s\n",
		rep.Scanned, rep.Added, rep.Updated, rep.Removed,
		time.Since(started).Round(time.Millisecond))
	// The orphan sweep, printed whatever it found. A silent zero is worth a line
	// here: this is the command an operator runs to find out whether the index
	// is carrying rows whose note is gone, and "nothing to remove" is the answer
	// they came for as much as a count is.
	fmt.Println("orphan sweep:", rep.Swept)
	for i, e := range rep.Errors {
		if i >= 10 {
			fmt.Printf("… and %d more errors\n", len(rep.Errors)-10)
			break
		}
		fmt.Println("error:", e)
	}
	st, err := idx.Stats()
	if err != nil {
		return err
	}
	blob, _ := json.MarshalIndent(st, "", "  ")
	fmt.Println(string(blob))
	return nil
}

// cmdEmbed computes the vector arm's embeddings for every in-scope note that
// does not have a current one.
//
// It is a separate command rather than part of reindex because the two have
// different costs by two orders of magnitude. Rebuilding the lexical index over
// ten thousand notes is seconds and happens on any schema change; embedding the
// same corpus is minutes of model time, and folding it into reindex would make
// every routine rebuild pay for it.
func cmdEmbed(args []string) error {
	fs := newFlagSet("embed")
	opts := bindCommon(fs)
	ef := bindEmbedderFlags(fs)
	batch := fs.Int("batch", 16, "how many notes to embed per request")
	limit := fs.Int("limit", 0, "stop after this many notes (0 = all)")
	scope := fs.String("embed-scope", "",
		"comma-separated vault-relative directories to embed (default: the configured scope). "+
			"Two models compared on different scopes are not compared at all, so a bake-off "+
			"names this explicitly rather than inheriting it")
	reset := fs.Bool("reset", false,
		"discard every stored vector first — required when changing models, since "+
			"vectors from two models are not comparable")
	asJSON := fs.Bool("json", false, "emit the report as JSON")
	if err := fs.Parse(args); err != nil {
		return err
	}
	cfg, err := config.Load(*opts)
	if err != nil {
		return err
	}
	idx, err := index.OpenWithSidecar(cfg.IndexPath, cfg.VaultPath, cfg.MemoryRoot, cfg.EngineStateDir, cfg.DecayEnabled)
	if err != nil {
		return err
	}
	defer idx.Close()

	ctx, cancel := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer cancel()

	log := slog.New(slog.NewTextHandler(os.Stderr, &slog.HandlerOptions{Level: slog.LevelInfo}))
	sup, err := startEmbedder(ctx, cfg, *ef, log, 3*time.Minute)
	if err != nil {
		return err
	}
	defer sup.Close()
	if st, detail := sup.State(); st != embed.StateWarm {
		return fmt.Errorf("no embedder to run the backfill with (state %s: %s)", st, detail)
	}

	if *reset {
		if err := idx.DropVectors(); err != nil {
			return err
		}
		fmt.Fprintln(os.Stderr, "discarded every stored vector")
	}

	// A model swap without --reset would leave the table holding two geometries
	// at once. That is not a search that is a bit worse; the arms would rank
	// against different spaces and the result would be arbitrary, so it is
	// refused rather than warned about.
	models, err := idx.VectorModels()
	if err != nil {
		return err
	}
	for _, m := range models {
		if m != sup.Model().Name {
			return fmt.Errorf(
				"the index already holds vectors from %q and this run would add %q; "+
					"vectors from two models are not comparable — re-run with -reset",
				m, sup.Model().Name)
		}
	}

	embedScope := cfg.EmbedScope
	if *scope != "" {
		embedScope = splitList(*scope)
	}

	rep, err := runBackfill(ctx, idx, sup, embedScope, *batch, *limit, log)
	if err != nil {
		return err
	}
	if *asJSON {
		return json.NewEncoder(os.Stdout).Encode(rep)
	}
	fmt.Printf("embedded %d notes with %s (%d dims) in %s\n",
		rep.Embedded, rep.Model, rep.Dim, rep.ElapsedS)
	fmt.Printf("scope %s\n", strings.Join(rep.Scope, ", "))
	if rep.Chunked > 0 {
		fmt.Printf("%d note(s) were longer than the model's %d-token window and were split "+
			"into %d chunks total instead of being truncated\n",
			rep.Chunked, sup.Model().CtxTokens, rep.Chunks)
	}
	if rep.Shortened > 0 {
		fmt.Printf("%d chunk(s) were rejected at their first size and re-sent shorter "+
			"before the server accepted them\n", rep.Shortened)
	}
	if rep.Failed > 0 {
		fmt.Printf("%d note(s) could not be embedded at all and were skipped — they stay "+
			"pending, so a later run retries them:\n", rep.Failed)
		for _, p := range rep.FailedPaths {
			fmt.Printf("  %s\n", p)
		}
		if rep.Failed > len(rep.FailedPaths) {
			fmt.Printf("  … and %d more\n", rep.Failed-len(rep.FailedPaths))
		}
	}
	if rep.Stalled {
		fmt.Println("stopped early: an entire batch failed, so the run would have looped " +
			"over the same notes. The embedder may be out of memory — try a smaller -batch.")
	}
	if rep.Remaining > 0 {
		fmt.Printf("%d still pending\n", rep.Remaining)
	}
	return nil
}

// cmdStatus asks a running daemon how it is doing, and prints the answer as
// something a person can read at a glance.
//
// Four numbers and a verdict, which is the whole loud-queue mechanism from the
// operator's side: how many items are waiting to be filed, how old the oldest
// one is, whether the index still tracks the vault, whether there is an undo,
// and whether the round trip was working the last time anything checked.
func cmdStatus(args []string) error {
	fs := newFlagSet("status")
	opts := bindCommon(fs)
	asJSON := fs.Bool("json", false, "emit the raw status document")
	if err := fs.Parse(args); err != nil {
		return err
	}
	markPortSet(fs, opts)
	cfg, err := config.Load(*opts)
	if err != nil {
		return err
	}
	blob, err := daemonGet(cfg.Port, "/status")
	if err != nil {
		return err
	}
	if *asJSON {
		_, err := os.Stdout.Write(blob)
		return err
	}

	var payload struct {
		Version string         `json:"version"`
		Uptime  string         `json:"uptime"`
		Build   buildinfo.Info `json:"build"`
		Health  health.Report  `json:"health"`
	}
	if err := json.Unmarshal(blob, &payload); err != nil {
		return fmt.Errorf("the daemon's status was not readable: %w", err)
	}
	fmt.Printf("agentmd %s · up %s\n", payload.Version, payload.Uptime)
	fmt.Print(renderBuild(describeBuild(payload.Build, buildinfo.Read())))
	userHome, _ := os.UserHomeDir()
	fmt.Print(describeRelease(os.Getenv("AGENTM_HOME"), userHome))
	fmt.Print(renderReport(payload.Health, cfg))
	if payload.Health.Red() {
		// Non-zero, so a shell script can ask "is it fine" without parsing the
		// output — the same reason the gate has an exit code.
		return &exitError{code: 3, quiet: true, err: errors.New("status is red")}
	}
	return nil
}

// cmdProbe runs the round trip now, against the running daemon.
//
// Same code path as the daily run, deliberately: a probe you can only trigger
// on a timer is one nobody can check when they need to know.
func cmdProbe(args []string) error {
	fs := newFlagSet("probe")
	opts := bindCommon(fs)
	asJSON := fs.Bool("json", false, "emit the raw result")
	if err := fs.Parse(args); err != nil {
		return err
	}
	markPortSet(fs, opts)
	cfg, err := config.Load(*opts)
	if err != nil {
		return err
	}
	blob, err := daemonPost(cfg.Port, "/probe")
	if err != nil {
		return err
	}
	if *asJSON {
		_, err := os.Stdout.Write(blob)
		return err
	}
	var out struct {
		OK     bool        `json:"ok"`
		Detail string      `json:"detail"`
		Result probe.State `json:"result"`
	}
	if err := json.Unmarshal(blob, &out); err != nil {
		return fmt.Errorf("the daemon's probe result was not readable: %w", err)
	}
	for _, q := range out.Result.Queries {
		verdict := "MISSED"
		if q.Found {
			verdict = fmt.Sprintf("found at rank %d", q.Rank)
		}
		fmt.Printf("  %-6s %-24s %s\n", q.Kind, q.Query, verdict)
	}
	if !out.OK {
		fmt.Printf("self-probe FAILED after %s\n", out.Result.Elapsed)
		return &exitError{code: 3, err: errors.New(out.Detail)}
	}
	fmt.Printf("self-probe ok in %s — captured %s and found it again by two "+
		"queries it does not contain\n", out.Result.Elapsed, out.Result.Path)
	return nil
}

// cmdGate answers whether a corpus-wide write job may start.
//
// Exit codes are the contract: 0 passes, 3 refuses, 1 means the gate could not
// decide. A caller that treats anything non-zero as "do not start" is correct,
// which is the point — the gate fails closed.
func cmdGate(args []string) error {
	fs := newFlagSet("gate")
	opts := bindCommon(fs)
	asJSON := fs.Bool("json", false, "emit the verdict as JSON")

	// The gate's name is positional and Go's flag package stops parsing at the
	// first non-flag argument, so `gate corpus-write --vault X` would otherwise
	// leave every flag unparsed and fold them into the name. Pull the positional
	// out first and both orderings work — which matters because the natural one
	// is the one every caller writes.
	name, flagArgs := splitPositional(args)
	if err := fs.Parse(flagArgs); err != nil {
		return err
	}
	if extra := fs.Args(); len(extra) > 0 {
		return fmt.Errorf("unexpected argument %q; usage: agentmd gate %s [flags]",
			extra[0], gate.CorpusWrite)
	}
	if name == "" {
		return fmt.Errorf("usage: agentmd gate %s [--json]", gate.CorpusWrite)
	}
	if name != gate.CorpusWrite {
		return fmt.Errorf("unknown gate %q; this daemon defines %q", name, gate.CorpusWrite)
	}
	cfg, err := config.Load(*opts)
	if err != nil {
		return err
	}

	res, gateErr := gate.Evaluate(cfg)
	if *asJSON {
		if err := json.NewEncoder(os.Stdout).Encode(res); err != nil {
			return err
		}
	} else {
		fmt.Print(res.Explain())
	}
	if res.Pass {
		return nil
	}
	if gateErr == nil {
		gateErr = gate.ErrRefused
	}
	return &exitError{code: 3, quiet: true, err: gateErr}
}

func daemonGet(port int, path string) ([]byte, error) {
	url := fmt.Sprintf("http://127.0.0.1:%d%s", port, path)
	resp, err := (&http.Client{Timeout: 30 * time.Second}).Get(url)
	if err != nil {
		return nil, fmt.Errorf("no daemon answering on %s — start one with `agentmd serve`: %w",
			url, err)
	}
	defer resp.Body.Close()
	return io.ReadAll(resp.Body)
}

func daemonPost(port int, path string) ([]byte, error) {
	url := fmt.Sprintf("http://127.0.0.1:%d%s", port, path)
	resp, err := (&http.Client{Timeout: 60 * time.Second}).Post(url, "application/json", nil)
	if err != nil {
		return nil, fmt.Errorf("no daemon answering on %s — start one with `agentmd serve`: %w",
			url, err)
	}
	defer resp.Body.Close()
	return io.ReadAll(resp.Body)
}

// cmdClassify reports rank-penalty class counts over the live vault.
//
// This is the drift check on the classifier, and it exists because of a specific
// lesson: session 1's test suite passed unchanged after the classifier's behaviour
// changed. A suite that does not notice a real behavioural change is reporting on
// itself. Unit tests pin hand-written cases; this pins the population, against the
// counts the Python reference measured on the corpus the +3.75 result came from.
func cmdClassify(args []string) error {
	fs := newFlagSet("classify")
	opts := bindCommon(fs)
	showSamples := fs.Int("samples", 0, "print this many example paths per class")
	asJSON := fs.Bool("json", false,
		"emit one JSON object per note instead of the summary, so another tool can "+
			"filter on the classifier's own verdict rather than guessing at it")
	one := fs.String("path", "",
		"classify this one vault-relative path and print its verdict, without "+
			"walking the vault or needing one")
	if err := fs.Parse(args); err != nil {
		return err
	}
	cfg, err := config.Load(*opts)
	if err != nil {
		return err
	}
	enc := json.NewEncoder(os.Stdout)

	// One path, no walk. The classes this prints are the ones a path earns from
	// where it sits — the dampened areas, the archive family, the wall — which
	// is what the Python recall arm has to agree with. `always_load` is the one
	// answer that opens the vault's file: the Python arm asks here whether the
	// loader sends it whole, and keeps no copy of that rule. Two implementations of a
	// path rule is a drift surface, and the only honest way to check two
	// implementations is to run both; this is the door the parity test knocks on.
	if strings.TrimSpace(*one) != "" {
		rel := filepath.ToSlash(strings.TrimSpace(*one))
		n := note.Parse(rel, "---\ntitle: probe\n---\n\nA body.\n", time.Time{})
		flags := n.Flags
		if flags == nil {
			flags = []string{}
		}
		row := map[string]any{
			"path":          rel,
			"flags":         flags,
			"weight":        note.Multiplier(n.Flags),
			"recall_walled": note.InRecallExemptArea(rel),
			"always_load":   index.SentWhole(cfg.VaultPath, rel),
		}
		if *asJSON {
			return enc.Encode(row)
		}
		fmt.Printf("%s  weight x%.4f  flags %s  walled %v  always-load %v\n",
			rel, row["weight"], strings.Join(flags, ","), row["recall_walled"],
			row["always_load"])
		return nil
	}

	counts := map[string]int{}
	samples := map[string][]string{}
	total, unreadable, probes := 0, 0, 0
	signals := map[string]int{}

	err = filepath.WalkDir(cfg.VaultPath, func(abs string, d os.DirEntry, err error) error {
		if err != nil {
			return nil
		}
		if d.IsDir() {
			if abs != cfg.VaultPath && strings.HasPrefix(d.Name(), ".") {
				return filepath.SkipDir
			}
			return nil
		}
		if !strings.HasSuffix(d.Name(), ".md") || strings.HasPrefix(d.Name(), ".") {
			return nil
		}
		raw, readErr := os.ReadFile(abs)
		if readErr != nil {
			unreadable++
			return nil
		}
		rel, _ := filepath.Rel(cfg.VaultPath, abs)
		rel = filepath.ToSlash(rel)
		info, _ := d.Info()
		mod := time.Time{}
		if info != nil {
			mod = info.ModTime()
		}
		n := note.Parse(rel, string(raw), mod)
		if *asJSON {
			flags := n.Flags
			if flags == nil {
				flags = []string{}
			}
			// `probe` travels with every row so a downstream job can exclude
			// synthetic notes on the marker rather than on a path convention it
			// would have to keep in step with the shard.
			return enc.Encode(map[string]any{
				"path":   rel,
				"flags":  flags,
				"status": n.Status,
				"probe":  n.Probe,
				"weight": note.Multiplier(n.Flags),
			})
		}
		// The daemon's own self-probe notes are synthetic and are counted apart
		// rather than into the population: a class percentage that silently
		// included them would drift by one note a day for no reason anyone
		// reading it could see.
		if n.Probe {
			probes++
			return nil
		}
		total++
		for _, f := range n.Flags {
			counts[f]++
			if len(samples[f]) < *showSamples {
				samples[f] = append(samples[f], rel)
			}
		}
		// Per-signal breakdown, so a drift in one detector is attributable rather
		// than showing up only as a moved total. Read through the classifier's own
		// detectors — counting these a second way is how a drift check ends up
		// reporting on itself.
		sig := note.DetectSignals(rel, string(raw))
		if sig.LeadIn {
			signals["lead-in"]++
		}
		if sig.MiningConfidence {
			signals["mining_confidence"]++
		}
		if sig.TruncatedSlug {
			signals["truncated-slug"]++
		}
		return nil
	})
	if err != nil {
		return err
	}
	if *asJSON {
		return nil
	}

	fmt.Printf("vault:      %s\n", cfg.VaultPath)
	fmt.Printf("notes:      %d (%d unreadable)\n", total, unreadable)
	fmt.Printf("excluded:   %d self-probe notes (frontmatter `%s: %s`, not a path rule)\n",
		probes, note.ProbeMarker, note.ProbeMarkerValue)
	fmt.Println("classes:")
	keys := make([]string, 0, len(counts))
	for k := range counts {
		keys = append(keys, k)
	}
	sort.Strings(keys)
	for _, k := range keys {
		pct := 0.0
		if total > 0 {
			pct = 100 * float64(counts[k]) / float64(total)
		}
		weight := note.Weights[k]
		mark := fmt.Sprintf("weight %.2f", weight)
		if weight == 0 {
			mark = "UNPENALIZED (classified only)"
		}
		fmt.Printf("  %-20s %6d  %5.1f%%  %s\n", k, counts[k], pct, mark)
		for _, s := range samples[k] {
			fmt.Printf("      %s\n", s)
		}
	}
	// The report's figures for the same three detectors on the 8,700-note snapshot
	// the +3.75 R@5 result came from. Printed alongside so drift is visible here
	// rather than discovered by a score moving months later.
	fmt.Println("signals (report figures at 8,700 notes in parentheses):")
	for _, ref := range []struct {
		key      string
		reported int
	}{
		{"lead-in", 3413},
		{"mining_confidence", 5741},
		{"truncated-slug", 32},
	} {
		fmt.Printf("  %-20s %6d  (%d)\n", ref.key, signals[ref.key], ref.reported)
	}
	return nil
}

// ---------------------------------------------------------------------------
// retire
// ---------------------------------------------------------------------------

// retiredLaunchdLabel is the orphaned FastMCP daemon: it ran under launchd on port
// 7821, health-checked clean, and was wired to nothing for the project's entire
// life. Principle 4 allows one resident service; this is the second one.
const retiredLaunchdLabel = "com.agentm.memory-server"

func cmdRetire(args []string) error {
	fs := newFlagSet("retire")
	dryRun := fs.Bool("dry-run", false, "report what would happen and change nothing")
	if err := fs.Parse(args); err != nil {
		return err
	}

	home, err := os.UserHomeDir()
	if err != nil {
		return err
	}
	plist := filepath.Join(home, "Library", "LaunchAgents", retiredLaunchdLabel+".plist")

	fmt.Println("Retiring the orphaned pre-daemon memory server")
	fmt.Println("  label: ", retiredLaunchdLabel)
	fmt.Println("  plist: ", plist)

	loaded := launchdLoaded(retiredLaunchdLabel)
	_, plistErr := os.Stat(plist)
	present := plistErr == nil
	fmt.Printf("  state:  loaded=%v plist_present=%v\n", loaded, present)

	if !loaded && !present {
		fmt.Println("nothing to retire — already gone")
		return nil
	}
	if *dryRun {
		fmt.Println("\ndry run: would bootout the job and archive the plist alongside itself")
		return nil
	}

	if loaded {
		// bootout is the modern form; unload is the fallback for older launchd.
		target := fmt.Sprintf("gui/%d/%s", os.Getuid(), retiredLaunchdLabel)
		if out, err := exec.Command("launchctl", "bootout", target).CombinedOutput(); err != nil {
			if out2, err2 := exec.Command("launchctl", "unload", "-w", plist).CombinedOutput(); err2 != nil {
				return fmt.Errorf("could not stop %s: bootout: %v (%s); unload: %v (%s)",
					retiredLaunchdLabel, err, strings.TrimSpace(string(out)),
					err2, strings.TrimSpace(string(out2)))
			}
		}
		fmt.Println("  stopped the launchd job")
	}

	if present {
		// Archived beside itself rather than deleted: retiring a service should be
		// one `mv` away from reversible.
		archived := plist + ".retired-" + time.Now().Format("20060102")
		if err := os.Rename(plist, archived); err != nil {
			return fmt.Errorf("archiving the plist: %w", err)
		}
		fmt.Println("  archived the plist to", filepath.Base(archived))
		fmt.Println("    (restore with: mv", archived, plist+")")
	}

	// Verify rather than assume.
	time.Sleep(500 * time.Millisecond)
	if free := portIsFree(config.DefaultPort); free {
		fmt.Printf("  port %d is now free\n", config.DefaultPort)
	} else {
		fmt.Printf("  WARNING: port %d is still held — something else is listening\n",
			config.DefaultPort)
	}

	fmt.Println()
	fmt.Println("Remaining, and not something this command can do for you:")
	fmt.Println("  The `agentmemory` MCP entry resolves to the stock filesystem server")
	fmt.Println("  pointed at the vault's parent directory — a coincidence of naming, not")
	fmt.Println("  a relationship. It is registered in the Claude Code app's own settings,")
	fmt.Println("  not in a file this command can safely rewrite, so removing it and")
	fmt.Println("  registering the daemon under that name is a two-step you run yourself:")
	fmt.Println()
	fmt.Println("    1. Remove the existing `agentmemory` entry in the app's MCP settings.")
	fmt.Printf("    2. claude mcp add --transport http agentmemory http://127.0.0.1:%d/mcp\n",
		config.DefaultPort)
	return nil
}

func launchdLoaded(label string) bool {
	out, err := exec.Command("launchctl", "list").CombinedOutput()
	if err != nil {
		return false
	}
	for _, line := range strings.Split(string(out), "\n") {
		if strings.HasSuffix(strings.TrimSpace(line), label) {
			return true
		}
	}
	return false
}

func portIsFree(port int) bool {
	ln, err := net.Listen("tcp", fmt.Sprintf("127.0.0.1:%d", port))
	if err != nil {
		return false
	}
	ln.Close()
	return true
}

func openReadOnly(opts *config.Options) (*config.Config, *index.Index, error) {
	cfg, err := config.Load(*opts)
	if err != nil {
		return nil, nil, err
	}
	idx, err := index.OpenWithSidecar(cfg.IndexPath, cfg.VaultPath, cfg.MemoryRoot, cfg.EngineStateDir, cfg.DecayEnabled)
	if err != nil {
		return nil, nil, err
	}
	return cfg, idx, nil
}

func splitList(s string) []string {
	if strings.TrimSpace(s) == "" {
		return nil
	}
	parts := strings.Split(s, ",")
	out := make([]string, 0, len(parts))
	for _, p := range parts {
		if p = strings.TrimSpace(p); p != "" {
			out = append(out, p)
		}
	}
	return out
}

// cmdEnrich drives the batch trigger.
//
// A command rather than only a scheduled job, because the batch pass is the half
// of enrichment that spends real money over a long stretch, and the operator
// should be able to run one bounded slice and look at what it did before
// anything runs it unattended. The nightly schedule belongs to dreaming, which
// is a later part; this is the thing that part will call.
//
// It refuses to run with enrichment disabled rather than silently doing nothing,
// because "I ran the command and nothing happened" is the report this project
// has had to debug too many times.
func cmdEnrich(args []string) error {
	fs := newFlagSet("enrich")
	opts := bindCommon(fs)
	maxCalls := fs.Int("max-calls", 0,
		fmt.Sprintf("lower the call guard below %d model calls (0 keeps it)", enrich.CallGuard))
	strongTokens := fs.Int64("strong-tokens", 0,
		fmt.Sprintf("lower the strong tier's token line below %d (0 keeps it)", enrich.StrongTokenLine))
	cheapTokens := fs.Int64("cheap-tokens", 0,
		fmt.Sprintf("lower the cheap tier's token line below %d (0 keeps it)", enrich.CheapTokenLine))
	maxMinutes := fs.Int("max-minutes", 0,
		"stop after this many minutes (0 uses the default budget)")
	pageSize := fs.Int("page-size", 0, "how many notes to fetch at a time")
	after := fs.String("after", "",
		"resume from this vault-relative path (a previous run's cursor)")
	model := fs.String("model", "", "override the configured enrichment model")
	dryRun := fs.Bool("dry-run", false,
		"list what the queue would offer and stop, making no model calls")
	asJSON := fs.Bool("json", false, "emit the report as JSON")
	dumpDir := fs.String("dump", "",
		"write before/after pairs into this directory for review")
	sample := fs.Int("sample", 0,
		"draw this many notes at random from the whole queue instead of taking "+
			"the next page in cursor order")
	seed := fs.Int64("seed", 0, "seed for --sample (0 picks one and prints it)")
	yes := fs.Bool("yes", false,
		"run this one batch even though scheduled enrichment is off")
	if err := fs.Parse(args); err != nil {
		return err
	}

	cfg, err := config.Load(*opts)
	if err != nil {
		return err
	}
	idx, err := index.OpenWithSidecar(cfg.IndexPath, cfg.VaultPath, cfg.MemoryRoot, cfg.EngineStateDir, cfg.DecayEnabled)
	if err != nil {
		return err
	}
	defer idx.Close()

	// The coverage ledger, opened before anything is spent. Without it the
	// fingerprint gate is inert and this run re-enriches everything a previous
	// run already wrote — which on the live corpus means the notes that landed
	// below the confidence floor, because those keep `status: unfiled` and are
	// therefore offered by the queue again on every cycle.
	led, err := openLedger(context.Background(), cfg, idx, os.Stderr)
	if err != nil {
		return err
	}
	defer led.Close()

	// The operator's budget, which a flag may lower and never raise: a by-hand
	// run measuring the first few notes wants a smaller slice, and nothing run
	// by hand or by schedule is entitled to a bigger one than was said.
	budget := enrich.DefaultBudget()
	lower := lowerOnly
	calls, err := lower("max-calls", int64(*maxCalls), int64(budget.MaxCalls))
	if err != nil {
		return err
	}
	budget.MaxCalls = int(calls)
	if budget.TokenLines[enrich.TierStrong], err = lower("strong-tokens", *strongTokens,
		budget.TokenLines[enrich.TierStrong]); err != nil {
		return err
	}
	if budget.TokenLines[enrich.TierCheap], err = lower("cheap-tokens", *cheapTokens,
		budget.TokenLines[enrich.TierCheap]); err != nil {
		return err
	}
	if *maxMinutes > 0 {
		budget.MaxDuration = time.Duration(*maxMinutes) * time.Minute
	}
	if *pageSize > 0 {
		budget.PageSize = *pageSize
	}

	// The queue is the drop folder, then the cards in the contract's class
	// directories, then the project records — each tier oldest first, taken
	// once (agentm-vault plan 16). It used to be every `unfiled` note, which
	// stopped being the question when eligibility moved from status to stamp:
	// an `active` card nothing ever judged is owed the deep pass as much as an
	// unfiled one. Then it was the cards and the records in path order, which
	// let a filename decide what the night reached. The lister pages this slice
	// by position, so the order here is the order served.
	queue, err := enrichServeOrder(cfg, idx, true)
	if err != nil {
		return err
	}
	// Before anything reads the ledger: a note the night moved since its last
	// judgment takes its row with it, rather than reading as never judged.
	followMoves(context.Background(), cfg, led, queue, os.Stderr)
	// Then by cause (task 181 step 4): what the night owes, never judged first
	// and an older judgment hash last, least recently judged first inside a
	// cause, and the notes it is current on after all of it.
	causes, since, err := enrichCauses(context.Background(), cfg, led, queue)
	if err != nil {
		return err
	}
	queue = orderByCause(queue, causes, since)
	owed := countCauses(causes)

	// A random sample is drawn once, up front, and then served page by page.
	//
	// Drawn once rather than per page because a sample re-drawn on every call is
	// not a sample of anything — the cursor would walk through a different
	// population each time and the dispersion number would be over a set that
	// never existed.
	if *sample > 0 {
		if *seed == 0 {
			*seed = time.Now().UnixNano()
		}
		queue = sampleQueue(queue, *sample, *seed)
		fmt.Printf("sampled %d of the queue at random (seed %d — pass "+
			"--seed %d to draw the same notes again)\n", len(queue), *seed, *seed)
	}

	// The lister reads the snapshot for identity and the disk for content. The
	// index holds a cache of the frontmatter; the pass needs the bytes.
	list := func(ctx context.Context, cursor string, limit int) ([]enrich.Candidate, error) {
		// By position, not by path: the records queue after the cards.
		paths := queueAfter(queue, cursor, limit)
		out := make([]enrich.Candidate, 0, len(paths))
		for _, rel := range paths {
			raw, err := os.ReadFile(filepath.Join(cfg.VaultPath, filepath.FromSlash(rel)))
			if err != nil {
				// A note in the index and not on disk is a drifted index, which the
				// reconcile pass fixes. Skipping it here is right — it is not this
				// pass's job to repair, and failing the whole run over one missing
				// file would make a drifted index look like a broken enrichment.
				continue
			}
			out = append(out, enrich.Candidate{Rel: rel, Raw: string(raw)})
		}
		return out, nil
	}

	if *dryRun {
		// The night sized before anything is spent: what each note is owed, read
		// the same way the pass will read it, and the line it runs under.
		fp := enrichFingerprint(cfg, led)
		// Counted apart, because they are three populations under one queue:
		// the drop folder, the cards in the contract's class directories, and
		// the records from the projects space. One number over them read as a
		// card count and was not — on the live vault of 2026-09-13 it said 503
		// cards where there were 211 and 292 records.
		dirs, derr := enrichQueueDirs(cfg)
		if derr != nil {
			return derr
		}
		inboxDir := enrichInboxDir(cfg)
		var inbox, cards, ideas, records int
		for _, rel := range queue {
			switch {
			case strings.HasPrefix(rel, inboxDir):
				inbox++
			case enrich.IsProjectRecord(rel):
				records++
			case enrich.IsIdeaCard(rel):
				// In the cards' tier, but not under the directories the line
				// names, so counted apart rather than folded into a number that
				// would then describe the wrong folders.
				ideas++
			default:
				cards++
			}
		}
		var deep, light, unchanged, unreadable int
		// From the position the lister would page from, not from every path that
		// sorts after the cursor: the queue serves the inbox, then the cards,
		// then the records, each oldest first, so a path comparison names a
		// different population than the pager does.
		for _, rel := range queue[queueStart(queue, *after):] {
			raw, err := os.ReadFile(filepath.Join(cfg.VaultPath, filepath.FromSlash(rel)))
			if err != nil {
				unreadable++
				continue
			}
			switch {
			case fp.Seen != nil && fp.Seen(rel, fp.Key(string(raw))):
				unchanged++
			case enrich.PassDepth(string(raw)) == enrich.DepthDeep:
				deep++
			default:
				light++
			}
		}
		// The idea cards' clause appears only when there are any, so a vault
		// without the folder reads exactly as it always did.
		ideaClause := ""
		if ideas > 0 {
			ideaClause = fmt.Sprintf(", %d idea card(s) under %s", ideas, enrich.IdeasDir)
		}
		fmt.Printf("dry run: %d inbox card(s) under %s, %d card(s) under %s%s and "+
			"%d project record(s), served in that order and oldest first\n",
			inbox, inboxDir, cards, strings.Join(dirs, ", "), ideaClause, records)
		// The notes the queue-age alert counts, which the queue serves right after
		// the inbox; a line only when there are any, so a drained queue reads as
		// it always did.
		awaiting, err := idx.AwaitingJudgment()
		if err != nil {
			return err
		}
		waiting := 0
		for _, rel := range queue {
			if awaiting[rel] && !strings.HasPrefix(rel, inboxDir) {
				waiting++
			}
		}
		if waiting > 0 {
			fmt.Printf("  %d awaiting a first judgment, served right after the inbox\n", waiting)
		}
		fmt.Printf("  owed the deep pass %d · the light pass %d · unchanged at this "+
			"pass %d · unreadable %d\n", deep, light, unchanged, unreadable)
		fmt.Printf("  by cause, the order the night takes them: %s · current %d\n",
			formatCauses(owed), len(queue)-len(causes))
		fmt.Printf("  budget: the %d-call guard · strong %s tokens · cheap %s tokens · %s\n",
			budget.MaxCalls, commasInt(budget.TokenLines[enrich.TierStrong]),
			commasInt(budget.TokenLines[enrich.TierCheap]), budget.MaxDuration)
		page, err := list(context.Background(), *after, budget.PageSize)
		if err != nil {
			return err
		}
		fmt.Printf("  the next %d the queue would offer:\n", len(page))
		for _, c := range page {
			fmt.Println("    ", c.Rel)
		}
		return nil
	}

	// `daemon.enrich_enabled` governs the standing behaviour — whether the
	// nightly batch runs on its own. An explicit `agentmd enrich --yes` is
	// already a deliberate act, so it does not need that switch thrown, and
	// requiring it would mean turning on scheduled enrichment in order to test
	// enrichment once.
	//
	// The refusal stays the default, because "I ran the command and nothing
	// happened" is a report this project has debugged too many times.
	if !cfg.EnrichEnabled && !*yes {
		return fmt.Errorf("enrichment is off — pass --yes to run this one batch, " +
			"or set daemon.enrich_enabled to let the nightly batch run on its own " +
			"(this refuses rather than doing nothing quietly)")
	}

	name := strongModel(cfg)
	if *model != "" {
		name = *model
	}

	// Every call the night makes adds up here, the judge's included, and each
	// one prints a line as it finishes — the per-call half of "usage printed".
	meter := enrich.NewMeter()
	budget.Meter = meter
	meter.OnCall = callLinePrinter(meter, os.Stdout)

	caller := enrich.DefaultCaller(name)
	caller.Meter = meter
	pass := enrich.NewPass(caller, cfg.EnrichConcurrency)
	pass.SetEnabled(true)
	pass.SetRouter(enrichRouter(cfg, name))
	pass.SetTypes(func() []string {
		if loaded, err := cfg.Rules.Get(); err == nil {
			return loaded.TypesSorted()
		}
		return nil
	})
	// The contract's importance paragraph, read at call time like the types,
	// so an edit to it reaches the next note rather than the next release.
	pass.SetRubric(func() string {
		if loaded, err := cfg.Rules.Get(); err == nil {
			return loaded.ImportanceRubric
		}
		return ""
	})
	neighbours, err := enrichNeighbours(cfg, idx, modelMayRead(cfg))
	if err != nil {
		return fmt.Errorf("enrich: no card was judged: %w", err)
	}
	pass.SetNeighbours(neighbours)

	// What the post-gates refused before, so a card the judge already said no
	// to is not bought a second answer to the same question. A record that will
	// not read is reported and then ignored: the night costs what it used to,
	// which is the direction that loses money rather than work.
	refusals, err := enrich.NewRefusals(enrichStateDir(cfg))
	if err != nil {
		fmt.Fprintf(os.Stderr, "enrich: reading %s: %v — every card will be "+
			"offered as though nothing had been refused\n", refusals.Path(), err)
	}
	attachPreGates(pass, cfg, budget, led, refusals)

	// The judge is a second caller rather than the same one. They want
	// different things: enrichment wants prose and a long answer is fine, while
	// a judge wants a verdict and anything long is a sign it is reasoning its
	// way out of a clear answer.
	judgeCaller := enrich.DefaultCaller(name)
	judgeCaller.Meter, judgeCaller.Label = meter, "faithfulness judge"
	judge := enrich.NewJudge(judgeCaller)
	shadowCaller, judge := attachJudgeShadow(cfg, judgeCaller, name, judge, time.Now())
	attachPostGates(pass, cfg, judge)

	// The dreaming budget (task 229): every caller asks the spend ledger before
	// every call and books what it cost. A refusal stops the batch, deferred
	// (the judge's shadow, when there is one, is only skipped).
	attachSpend(os.Stderr, caller, judgeCaller, shadowCaller)

	// Writes go through the Applier, so class membership, the while-unlinked
	// slug rule and the journal all engage. Writing bytes directly here would
	// have been shorter and would have bypassed all three.
	applier := &enrich.Applier{
		Membership: enrich.DefaultMembership(),
		Slug: &enrich.SlugRule{Linked: func(rel string) (bool, error) {
			back, err := idx.Backlinks(rel)
			return len(back) > 0, err
		}},
		Journal: enrich.NewFileJournal(filepath.Dir(cfg.IndexPath)),
		// Atomically: a temporary file in the destination's own directory, then
		// a rename over the target. `os.WriteFile` truncates first and fills
		// after, so a reader — Obsidian, a recall, DriveFS taking the file up —
		// that opens the card in between sees an empty or half-written note. In
		// the drop folder that window is not theoretical: the whole point of
		// the folder is that something on another device is writing into it.
		Put: func(_ context.Context, rel, body string) error {
			return atomicWrite(filepath.Join(cfg.VaultPath, filepath.FromSlash(rel)), body)
		},
		Move: func(_ context.Context, from, to string) error {
			return os.Rename(
				filepath.Join(cfg.VaultPath, filepath.FromSlash(from)),
				filepath.Join(cfg.VaultPath, filepath.FromSlash(to)))
		},
	}

	// The keys the ledger stores are computed by the same gate that reads them
	// back. Constructed once, from the same helper `attachPreGates` uses, because
	// a key written under one version and looked up under another is a row that
	// silently never matches.
	keyer := enrichFingerprint(cfg, nil)

	// What the night decided about the notes it wrote, for the report and the
	// morning note: filed active, left below the floor, sank. And the bytes that
	// landed, so --dump shows the note on disk rather than a re-rendering.
	var verdicts enrichVerdicts
	landed := map[string]string{}
	// What the night judged, by the cause it was owed for (task 181 step 4).
	judgedBy := map[string]int{}

	// The notes whose lifecycle the operator set, which no verdict sinks
	// (task 187). Read once: the batch's own writes never add an operator line.
	handStates := enrichHandStates(cfg)

	write := func(ctx context.Context, rel string, out enrich.Outcome) error {
		r, err := enrich.ParseResponse(out.Body)
		if err != nil {
			return err
		}
		// A card that cannot be read now is not written: composed over nothing,
		// the judgment would replace the card and miss the operator's mark.
		previous, err := os.ReadFile(filepath.Join(cfg.VaultPath, filepath.FromSlash(rel)))
		if err != nil {
			return fmt.Errorf("enrich: reading %s before writing it: %w", rel, err)
		}
		stamp := enrichStamp(cfg, time.Now())
		// The drop folder's posture, set from the path because the path is the
		// fact. Nothing files an inbox card except the operator at the review
		// pass (agentm-vault plan 16), so the night may enrich one — that is the
		// whole reason it reaches the folder — and may never promote it to
		// `active`, however sure the model is.
		stamp.NeverFiles = strings.HasPrefix(rel, enrichInboxDir(cfg))
		// An idea card's posture, the same way and for the same reason: the
		// operator filed it, so the night may think it through under its own
		// heading and may never re-grade it (agentm-vault part 13, ruling 6).
		stamp.OperatorFiled = enrich.IsIdeaCard(rel)
		// A memory card the operator filed says so itself. Read from the bytes on
		// disk now, and ignored in the drop folder, whose writers could add it.
		stamp.MarkedFiled = !stamp.NeverFiles && enrich.FiledByOperator(string(previous))
		stamp.HandLifecycle = handStates[enrichMemoryRel(cfg, rel)] != ""
		// New frontmatter over the card's own text, byte for byte, and on a deep
		// pass the dated section below it. Compose refuses a composition that
		// would change a byte of what the session wrote.
		var (
			next    string
			verdict enrich.FilingVerdict
		)
		record := enrich.IsProjectRecord(rel)
		if record {
			// A project record is merged into, never rendered over, and never
			// renamed: its path is the project's, not the pass's.
			next, err = enrich.ComposeRecord(string(previous), r, stamp, out.Depth, out.Neighbours)
			r.Slug = ""
		} else {
			next, verdict, err = enrich.Compose(string(previous), r, stamp, out.Depth,
				out.Neighbours)
		}
		if err != nil {
			return err
		}
		// No rename inside the drop folder, for a reason the class directories
		// do not have: the folder is a Drive mirror, and the surface that wrote
		// the card still holds the name it chose. A rename there is a
		// delete-and-create pair over Drive, it breaks the `--file <name>` the
		// operator was just shown by `/memory inbox`, and it re-titles the
		// operator's own words before a person has read them. The slug rule's
		// own bargain — correct a name early, while nothing links to it — is
		// about notes this machine wrote; this folder's notes are somebody
		// else's until they are filed.
		newSlug := r.Slug
		// Nor inside `personal/ideas/`: the space is the operator's, the card's
		// name is the one they filed it under, and `Ideas.md` links it by that
		// name.
		// Nor a card the operator marked as filed: its name is part of the filing.
		if stamp.NeverFiles || stamp.OperatorFiled || stamp.MarkedFiled {
			newSlug = ""
		}
		// An unchanged judgment writes nothing (task 181 step 5). When the
		// rendering differs from the note on disk only in the stamps a
		// re-judgment may leave as they are, and the pass is not renaming it,
		// the file stays exactly as it is: Drive and every synced device see no
		// change. The judgment is still recorded below, against the bytes that
		// stay on disk, so the note is not owed again.
		dest, written := rel, next
		unchanged := (newSlug == "" || path.Base(rel) == newSlug+".md") &&
			enrich.SameButStamps(string(previous), next)
		if unchanged {
			written = string(previous)
			verdicts.Unchanged++
		} else {
			dest, err = applier.Apply(ctx, enrich.WriteRequest{
				Rel: rel, Previous: string(previous), Next: next,
				NewSlug: newSlug, Trigger: enrich.TriggerBatch,
				Version: stamp.Version,
			})
		}
		if err != nil {
			// Recorded as a failure rather than left silent. A note that was
			// enriched and then failed to land is a different state from one
			// nothing ever reached, and the digest has to be able to tell them
			// apart — the row is what makes that possible.
			recordEnrich(ctx, led, ledger.Entry{
				Stage: ledger.StageEnrich, Target: rel, Version: stamp.Version,
				RulesHash: stamp.RulesHash, InputKey: keyer.Key(string(previous)),
				Outcome: ledger.Failed, Reason: err.Error(), At: stamp.At,
			})
			return err
		}
		switch {
		case record:
			verdicts.Records++
		case stamp.OperatorFiled:
			verdicts.Ideas++
		default:
			verdicts.count(dest, verdict)
		}
		if verdict.Sank && !unchanged {
			// The sink is the machinery's, and says so in the lifecycle journal.
			// A failure to record it is reported, not fatal: the card is written.
			if err := journalSink(cfg, dest, previous, stamp.At); err != nil {
				fmt.Fprintf(os.Stderr, "enrich: %s sank, but its lifecycle journal line failed: %v\n", dest, err)
			}
		}
		landed[rel] = written
		if c, ok := causes[rel]; ok {
			judgedBy[c.String()]++
		}
		// Whatever the post-gates once said about this card, they have now said
		// otherwise. The row would stop matching on its own, because the write
		// moved the body and so the key; dropping it here is what keeps the
		// standing count right in the meantime.
		refusals.Resolve(rel)
		// Against the destination rather than the source: a slug correction moves
		// the note, and a row filed under the path it no longer has would leave
		// the path it does have looking untouched.
		recordEnrich(ctx, led, ledger.Entry{
			Stage: ledger.StageEnrich, Target: dest, Version: stamp.Version,
			RulesHash: stamp.RulesHash,
			InputKey:  keyer.Key(string(previous)),
			// The bytes that actually landed — or, for an unchanged judgment,
			// the bytes that stayed. This is the half that stops a
			// below-the-floor enrichment — which keeps `status: unfiled` and so
			// stays in the queue — from being paid for again on every cycle.
			OutputKey: keyer.Key(written),
			Outcome:   ledger.Done, At: stamp.At,
		})
		return nil
	}

	pass.SetObserver(enrichObserver(cfg, led, keyer, refusals))

	rep, err := pass.RunBatch(context.Background(), list, write, *after, budget)
	if err != nil {
		return err
	}

	// The homogenization measurement, over exactly the pairs this run wrote.
	//
	// It runs before anything is reported, because a batch that flattened the
	// corpus should say so in the same breath as saying how many notes it
	// enriched — a run that reports "30 enriched" and buries the dispersion
	// number is a run that reads as a success.
	if len(rep.Pairs) >= 2 {
		rels := make([]string, len(rep.Pairs))
		sources := make([]string, len(rep.Pairs))
		results := make([]string, len(rep.Pairs))
		for i, p := range rep.Pairs {
			rels[i], sources[i], results[i] = p.Rel, p.Source, p.Result
		}
		// `EmbedderURL` is only set when attaching to a server somebody else
		// runs. The daemon spawns its own and binds it to the fixed loopback
		// port, which is how every other one-shot command reaches it — the
		// first run of this measurement used the config field, found it empty,
		// and reported "unsupported protocol scheme" after the batch had
		// already spent 30 model calls.
		base := cfg.EmbedderURL
		if base == "" {
			base = fmt.Sprintf("http://127.0.0.1:%d", embed.DefaultAttachPort)
		}
		client := embed.NewClient(base, 60*time.Second)
		disp, derr := enrich.Measure(context.Background(),
			func(ctx context.Context, texts []string) ([][]float32, error) {
				return client.Embed(ctx, texts)
			}, rels, sources, results)
		if derr != nil {
			// Reported, not fatal. The notes are written and the run happened;
			// a cold embedder means the measurement is missing, which is a
			// different thing from the run having failed.
			fmt.Fprintf(os.Stderr, "dispersion unavailable: %v\n", derr)
		} else {
			fmt.Println(disp.Report())
			if disp.Homogenized() {
				fmt.Println("\nthis batch made the corpus more alike. The notes are " +
					"written and journalled; revert with the journal before running " +
					"more.")
			}
		}
	}

	if *dumpDir != "" {
		if err := dumpPairs(*dumpDir, rep.Pairs, landed); err != nil {
			return err
		}
		fmt.Printf("wrote %d before/after pair(s) to %s\n", len(rep.Pairs), *dumpDir)
	}

	// The night's own record, for the morning note's enrichment row and its
	// spend line. Written before anything is printed, so a run whose output
	// nobody captured still left its numbers somewhere.
	// The refusal record, folded back to one standing row per card. Appending is
	// what makes a refusal survive a run that is killed; compacting is what
	// stops the file growing by the whole refused set each time the prompt
	// moves. A failure here costs a larger file and nothing else.
	refusals.PruneMissing(cfg.VaultPath)
	if cerr := refusals.Compact(); cerr != nil {
		fmt.Fprintf(os.Stderr, "enrich: compacting %s: %v\n", refusals.Path(), cerr)
	}
	run := newEnrichRun(rep, verdicts, name, budget)
	run.Owed, run.JudgedBy = owed, judgedBy
	run.RefusalsOpen = refusals.Open(enrich.PassVersion, currentJudgmentHash(cfg),
		enrich.GatesVersion)
	if err := appendEnrichRun(cfg, run); err != nil {
		fmt.Fprintf(os.Stderr, "enrich: recording the run: %v\n", err)
	}

	if *asJSON {
		return json.NewEncoder(os.Stdout).Encode(run)
	}
	fmt.Printf("considered %d · enriched %d (filed active %d · below the floor %d) · "+
		"skipped %d · failed %d · %d note(s) sent in %s\n",
		rep.Considered, rep.Enriched, verdicts.Active, verdicts.BelowFloor,
		rep.Skipped, rep.Failed, rep.Calls, rep.Elapsed.Round(time.Millisecond))
	if verdicts.Unchanged > 0 {
		fmt.Printf("unchanged: %d judgment(s) matched what the note already said, "+
			"so the file was left as it was\n", verdicts.Unchanged)
	}
	fmt.Printf("by cause: judged %s\n          owed at the start %s\n",
		formatCauses(judgedBy), formatCauses(owed))
	if run.RefusalsOpen > 0 {
		fmt.Printf("refused: %d card(s) stand refused at this pass · %d skipped "+
			"free this run rather than re-judged · %s\n",
			run.RefusalsOpen, rep.Refused, refusals.Path())
	}
	for _, tier := range meter.Tiers() {
		fmt.Printf("%s tier: %s of the %s-token line\n", tier, meter.Tier(tier),
			commasInt(budget.TokenLines[tier]))
	}
	fmt.Printf("night: %d model call(s) of the %d-call guard · %s\n",
		rep.ModelCalls, budget.MaxCalls, meter.Total())
	if rep.StoppedBy != "" {
		fmt.Printf("stopped by %s at %s — resume with --after %q\n",
			rep.StoppedBy, rep.Cursor, rep.Cursor)
	}
	for _, e := range rep.Errors {
		fmt.Println("error:", e)
	}
	// Last, and on a line of its own: the runner reads a job's cost from the
	// last line it prints, as a JSON object with `total_cost_usd`. This is the
	// same number the lines above print, so the spend line and the report
	// cannot disagree.
	return json.NewEncoder(os.Stdout).Encode(run.summary())
}

// attachPreGates registers the seven deterministic checks, in order.
//
// Wired here rather than inside the enrich package because two of them need
// things the package deliberately does not import: the filing contract, for
// which spaces a background pass may read, and the rules hash that versions the
// idempotency key. Passing them in keeps `enrich` a pass rather than a
// dependency hub.
func attachPreGates(pass *enrich.Pass, cfg *config.Config, budget enrich.Budget,
	led *ledger.Ledger, refusals *enrich.Refusals) {
	// The fingerprint gate reads the coverage ledger, which is what turns
	// its idempotency claim from a description into a mechanism. A nil
	// ledger leaves it inert, which is honest — a gate with nothing to
	// remember costs a call it might not have needed, rather than
	// pretending to an idempotency it cannot provide.
	fp := enrichFingerprint(cfg, led)
	pass.AddPre(freeGates(cfg)...)
	// The drop folder's own gate: a card that changed in the last few minutes
	// may still be coming down from Drive (agentm-vault plan 16). Added here
	// rather than in freeGates because the tier audit draws its sample through
	// those, and a sample that skipped whatever arrived this afternoon would be
	// measuring the calendar.
	pass.AddPre(&enrich.Settle{
		Dir: enrichInboxDir(cfg),
		ModTime: func(rel string) (time.Time, error) {
			st, err := os.Stat(filepath.Join(cfg.VaultPath, filepath.FromSlash(rel)))
			if err != nil {
				return time.Time{}, err
			}
			return st.ModTime(), nil
		},
	})
	pass.AddPre(
		fp,
		// The refusal gate, on the fingerprint's own Key, so "keyed the same
		// way the fingerprint gate is" is one function two gates call rather
		// than two implementations that agree until one of them is edited.
		// Between the fingerprint and the budget: the fingerprint answers the
		// commoner case, and the budget counts a call the instant it agrees to
		// one, so everything that can still decline has to decline first.
		enrichRefused(cfg, fp, refusals),
		enrich.NewCycleBudget(budget.MaxCalls, budget.MaxDuration),
	)
}

// enrichRefused is the standing-refusal gate wired to the record.
//
// A nil record leaves it inert, the same way a nil ledger leaves the
// fingerprint inert: the cards are offered and paid for, which is what happened
// before the record existed.
func enrichRefused(cfg *config.Config, fp *enrich.Fingerprint,
	refusals *enrich.Refusals) *enrich.Refused {
	g := &enrich.Refused{Key: fp.Key}
	if refusals == nil {
		return g
	}
	g.Standing = func(rel, key string) (enrich.Refusal, bool) {
		return refusals.Standing(rel, key, enrich.GatesVersion)
	}
	return g
}

// freeGates are the four pre-gates that read nothing but the contract and
// the note — the self-probe, eligibility, privacy, size — in the order they
// run. Shared with the tier audit, which draws its sample through the same four
// so a card no model may see is never offered to one there either. The
// self-probe gate belongs in the shared set for the same reason: an audit that
// sampled the daemon's own test fixture would be scoring a note nobody wrote.
func freeGates(cfg *config.Config) []enrich.Gate {
	eligibility := enrich.DefaultEligibility(modelMayRead(cfg))
	eligibility.ProjectRecord = enrich.IsProjectRecord
	eligibility.IsWalled = func(rel string) bool {
		loaded, err := cfg.Rules.Get()
		// No contract, no way to tell a walled path from an ordinary one. The
		// wall is the one rule that refuses in that direction: every other gate
		// here decides how a note is treated, and this one decides whether the
		// operator's certificates can reach a model.
		return err != nil || loaded.IsRecallExempt(rel)
	}
	eligibility.IsRecordKind = func(kind string) bool {
		loaded, err := cfg.Rules.Get()
		// No contract, no way to tell a record from a card: refuse, the same
		// direction mayRead takes.
		return err != nil || loaded.IsRecordKind(kind)
	}
	return []enrich.Gate{
		&enrich.SelfProbe{}, &enrich.Instrument{}, eligibility, enrich.DefaultPrivacy(), enrich.DefaultSize(),
	}
}

// callLinePrinter prints one line per call as it finishes — the per-call half
// of "usage printed" — for every command that spends. A failed call carries
// its reason on the line: the first tier audit failed thirty calls in a row
// and the only word on each line was "failed", while the reason — a lapsed
// login — was in the envelope nothing printed.
func callLinePrinter(meter *enrich.Meter, w io.Writer) func(enrich.CallRecord) {
	return func(r enrich.CallRecord) {
		status := ""
		if r.Err != nil {
			status = " · failed: " + oneLine(r.Err.Error(), 200)
		}
		// The model that answered, when one did: the name asked for is what a
		// CLI update quietly gives a new meaning.
		model := r.Model
		if r.Answered != "" {
			model = r.Answered
		}
		fmt.Fprintf(w, "call %d · %s · %s/%s · %s%s\n", meter.Total().Calls, r.Label,
			model, r.Tier, r.Usage, status)
	}
}

// oneLine flattens a message onto one line and bounds it, for a log line
// that has to stay a line.
func oneLine(s string, max int) string {
	s = strings.Join(strings.Fields(s), " ")
	if len(s) > max {
		return s[:max] + "…"
	}
	return s
}

// modelMayRead is the contract's answer to "may a background model read this
// path". When the contract will not parse, nothing is readable — the safe
// direction, and the same one `applyDampenedSpaces` takes: dampening too
// little is a leak the operator can see, and sending `personal/` to a model is
// not. The eligibility gate reads it for the card, and the neighbour search for
// every note it would put beside one.
func modelMayRead(cfg *config.Config) func(string) bool {
	return func(rel string) bool {
		loaded, err := cfg.Rules.Get()
		if err != nil {
			return false
		}
		return loaded.MayReadWithModel(rel)
	}
}

// attachPostGates registers the checks that run on what the model returned.
//
// Schema first, for the same reason eligibility is first among the pre-gates:
// it is the cheapest and it rejects the most. Every later post-gate reads
// fields, and a response that will not parse has no fields to read.
//
// The token-preservation gate is gone (agentm-vault plan 04). It held a
// rewrite to keep every identifier its source had, and the deep pass no longer
// rewrites: the card's text is carried byte for byte, and Compose refuses a
// write that would change it — which is the stronger form of what that gate
// checked.
func attachPostGates(pass *enrich.Pass, cfg *config.Config, judge enrich.Judge) {
	isType := func(v string) bool {
		loaded, err := cfg.Rules.Get()
		if err != nil {
			// No contract, no way to validate a type against one. Refusing every
			// type is the same direction capture takes when it refuses a
			// caller-supplied type with the contract broken: the thing that
			// depends on the contract stops, and the things that do not keep
			// working.
			return false
		}
		return loaded.IsMemoryType(v)
	}
	typesSorted := func() []string {
		if loaded, err := cfg.Rules.Get(); err == nil {
			return loaded.TypesSorted()
		}
		return nil
	}
	pass.AddPost(
		// Schema also strips a `why` the model offers and never writes one.
		enrich.DefaultSchema(isType, typesSorted),
		// Deterministic, and before the judge: an alias the note cannot account
		// for is a mechanical fact, and paying a model to notice it would be
		// paying for arithmetic. (It was registered twice until this plan; the
		// second copy checked the same thing again.)
		enrich.DefaultAliases(),
		// Last, and the only one that costs a model call, so a response that
		// fails a mechanical check never reaches a judge. Its source is the
		// card and the neighbours it was shown.
		&enrich.Grounding{Judge: judge},
	)
}

// dumpPairs writes each note's before and after side by side.
//
// For a person to read, not for a diff tool. The whole point of the bounded
// batch is that somebody looks at the prose and says whether it hit the mark,
// and that judgment is the one thing the dispersion number cannot make.
func dumpPairs(dir string, pairs []enrich.Pair, landed map[string]string) error {
	if err := os.MkdirAll(dir, 0o755); err != nil {
		return err
	}
	for i, p := range pairs {
		name := fmt.Sprintf("%02d-%s.md", i+1,
			strings.TrimSuffix(filepath.Base(p.Rel), ".md"))
		var b strings.Builder
		fmt.Fprintf(&b, "# %s\n\n", p.Rel)
		fmt.Fprintf(&b, "%s pass · %d neighbour(s) offered\n\n", p.Depth, len(p.Neighbours))
		b.WriteString("## BEFORE\n\n````markdown\n")
		b.WriteString(p.Source)
		b.WriteString("\n````\n\n## AFTER\n\n````markdown\n")
		// The bytes that landed, byte for byte — what the reader judges is the
		// note on disk, not the envelope it arrived in. Four backticks, because
		// a card can carry a fenced block of its own.
		if after, ok := landed[p.Rel]; ok {
			b.WriteString(after)
		} else {
			b.WriteString(p.Result)
		}
		b.WriteString("\n````\n")
		if err := os.WriteFile(filepath.Join(dir, name), []byte(b.String()), 0o644); err != nil {
			return err
		}
	}
	return nil
}

// workingDir is this process's folder, for finding the capturing session's
// project; "" when it cannot be read.
func workingDir() string {
	wd, err := os.Getwd()
	if err != nil {
		return ""
	}
	return wd
}
