package main

import (
	"context"
	"errors"
	"io/fs"
	"os"

	"github.com/alexherrero/agentm/daemon/internal/config"
	"github.com/alexherrero/agentm/daemon/internal/index"
	"github.com/alexherrero/agentm/daemon/internal/note"
	"github.com/alexherrero/agentm/daemon/internal/recallhook"
)

// hookSearch is the prompt hook's search: the one `agentmd search -mode hybrid`
// runs, in this process. An index file that is missing or empty is
// recallhook.ErrNoIndex. Opening it would make one, and an index a hook made
// would look like memory with nothing in it.
//
// It is asked as a measurement, so the search leaves no row and moves no date.
// The hook records what it sent, which is less than what was found.
func hookSearch(ctx context.Context, ask recallhook.Ask) (recallhook.Found, error) {
	cfg, err := config.Load(config.Options{})
	if err != nil {
		return recallhook.Found{}, err
	}
	if st, err := os.Stat(cfg.IndexPath); errors.Is(err, fs.ErrNotExist) || (err == nil && st.Size() == 0) {
		return recallhook.Found{}, recallhook.ErrNoIndex
	}
	idx, err := index.OpenWithSidecar(cfg.IndexPath, cfg.VaultPath, cfg.MemoryRoot, cfg.EngineStateDir, cfg.DecayEnabled)
	if err != nil {
		return recallhook.Found{}, err
	}
	defer idx.Close()
	out, hybrid, err := runSearch(ctx, cfg, idx, searchRequest{
		Query: index.Query{Text: ask.Terms, K: ask.K, After: ask.After, Before: ask.Before, Mode: index.ModeHybrid,
			Project: ask.Project, ExcludeProjects: ask.Exclude, Surface: note.SurfaceMeasure},
		question: ask.Question, embedBudgetMS: ask.VectorMS,
	})
	if err != nil {
		return recallhook.Found{}, err
	}
	documents, err := idx.CountDocuments()
	return recallhook.Found{SearchOutcome: out, Hybrid: hybrid, Documents: documents, Root: cfg.VaultPath}, err
}
