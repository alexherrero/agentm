package antigravityapp

import (
	"context"
	"crypto/rand"
	"encoding/json"
	"errors"
	"fmt"
	"net/url"
	"os"
	"path/filepath"
	"strings"
	"time"

	"github.com/alexherrero/agentm/daemon/internal/handoff"
	"github.com/alexherrero/agentm/daemon/internal/hookrt"
)

// project is one of Antigravity's own files: the folders that sessions open in.
type project struct {
	ID        string `json:"id"`
	Name      string `json:"name"`
	Resources struct {
		All []resource `json:"resources"`
	} `json:"projectResources"`
	// A sidecar's own project isn't one for a person's sessions.
	Sidecar json.RawMessage `json:"sidecar,omitempty"`
}

type resource struct {
	Folder string `json:"folderUri,omitempty"`
	Git    *struct {
		Folder string `json:"folderUri"`
	} `json:"gitFolder,omitempty"`
}

// dir is the folder a project's sessions open in, its first, "" for none.
func (p project) dir() string {
	if len(p.Resources.All) == 0 || p.Sidecar != nil {
		return ""
	}
	at := p.Resources.All[0].Folder
	if git := p.Resources.All[0].Git; git != nil {
		at = git.Folder
	}
	u, err := url.Parse(at)
	if err != nil || u.Scheme != "file" || !filepath.IsAbs(u.Path) {
		return ""
	}
	return filepath.Clean(u.Path)
}

func (a *App) projects() (all []project, err error) {
	files, err := filepath.Glob(filepath.Join(a.gemini, "config", "projects", "*.json"))
	if err != nil {
		return nil, err
	}
	for _, f := range files {
		var p project
		raw, err := hookrt.ReadSmall(f)
		if err == nil && json.Unmarshal(raw, &p) == nil && uuid.MatchString(p.ID) && p.dir() != "" {
			all = append(all, p)
		}
	}
	return all, nil
}

// folder is the repository's own folder on this Mac: one that Antigravity has a
// project for, or one that Claude Code was told to trust. With neither, it is a copy
// made once for all of the repository's jobs.
func (a *App) folder(ctx context.Context, repository string) (string, error) {
	all, err := a.projects()
	if err != nil {
		return "", err
	}
	var dirs []string
	for _, p := range all {
		dirs = append(dirs, p.dir())
	}
	if dir := handoff.Own(dirs, repository, a.home); dir != "" {
		return dir, nil
	}
	dirs, _ = handoff.Trusted(a.trusted) // a file it can't read only costs a copy
	if dir := handoff.Own(dirs, repository, a.home); dir != "" {
		return dir, nil
	}
	// An owner's name has no _, so no two repositories share a folder.
	copied := own(a.home, "copies", strings.ToLower(strings.Replace(repository, "/", "_", 1)))
	if hookrt.Exists(copied) {
		return filepath.EvalSymlinks(copied) // a project keeps the folder's real name
	}
	half := own(a.home, "copies", ".half") // one check at a time
	if err := errors.Join(os.RemoveAll(half), os.MkdirAll(filepath.Dir(half), 0o700)); err != nil {
		return "", err
	}
	if _, err = a.run(ctx, "gh", "repo", "clone", repository, half); err == nil {
		err = os.Rename(half, copied)
	}
	if err != nil {
		_ = os.RemoveAll(half)
		return "", fmt.Errorf("%s couldn't be copied to this Mac", repository)
	}
	return filepath.EvalSymlinks(copied)
}

// project is the id of Antigravity's project for a folder: one with only that folder,
// then one that has it first. With neither, it makes one, as `agy --new-project` does:
// by writing the file.
func (a *App) project(dir, name string) (string, error) {
	all, err := a.projects()
	if err != nil {
		return "", err
	}
	found := ""
	for _, p := range all {
		if p.dir() != filepath.Clean(dir) {
			continue
		}
		if len(p.Resources.All) == 1 {
			return p.ID, nil
		}
		if found == "" {
			found = p.ID
		}
	}
	if found != "" {
		return found, nil
	}
	var b [16]byte
	_, _ = rand.Read(b[:]) // it never fails
	b[6], b[8] = b[6]&0x0f|0x40, b[8]&0x3f|0x80
	p := project{ID: fmt.Sprintf("%x-%x-%x-%x-%x", b[:4], b[4:6], b[6:8], b[8:10], b[10:]), Name: name}
	p.Resources.All = []resource{{Folder: (&url.URL{Scheme: "file", Path: dir}).String()}}
	raw, err := json.Marshal(p)
	at := filepath.Join(a.gemini, "config", "projects", p.ID+".json")
	if err = errors.Join(err, os.MkdirAll(filepath.Dir(at), 0o755)); err == nil {
		err = hookrt.ReplaceFile(at, string(raw))
	}
	if err != nil {
		return "", errors.New("Antigravity's list of projects can't be written")
	}
	return p.ID, nil
}

func treeOf(dir, job string) (path, branch string) {
	branch = "watch-" + job
	return filepath.Join(dir, ".claude", "worktrees", branch), branch
}

// git runs git in a folder, and none of the hooks a repository has.
func (a *App) git(ctx context.Context, dir string, args ...string) error {
	_, err := a.run(ctx, "git", append([]string{"-C", dir, "-c", "core.hooksPath=/dev/null"}, args...)...)
	return err
}

// tree makes the job a git worktree of its own, where Claude Code makes them too, so
// that the person's own copy stays as it is. It begins at the newest that GitHub has.
func (a *App) tree(ctx context.Context, dir, job string) (string, error) {
	path, branch := treeOf(dir, job)
	fetching, cancel := context.WithTimeout(ctx, time.Minute)
	_ = a.git(fetching, dir, "fetch", "--quiet", "origin") // offline, what is here will do
	cancel()
	var err error
	for _, from := range []string{"origin/HEAD", "HEAD"} {
		if err = a.git(ctx, dir, "worktree", "add", "--quiet", "--no-track", "-b", branch, path, from); err == nil {
			return path, nil
		}
	}
	if ctx.Err() != nil {
		return "", ctx.Err()
	}
	return "", errors.New("its session's own copy of the repository couldn't be made")
}

// fell takes back the worktree of a job that no session got.
func (a *App) fell(ctx context.Context, dir, job string) {
	ctx, cancel := context.WithTimeout(context.WithoutCancel(ctx), time.Minute)
	defer cancel()
	path, branch := treeOf(dir, job)
	_ = a.git(ctx, dir, "worktree", "remove", "--force", path)
	_ = a.git(ctx, dir, "branch", "--quiet", "-D", branch)
}
