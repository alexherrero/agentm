package handoff

import (
	"encoding/json"
	"errors"
	"io/fs"
	"path/filepath"
	"regexp"
	"slices"
	"strings"

	"github.com/alexherrero/agentm/daemon/internal/hookrt"
)

var origin = regexp.MustCompile(`(?i)^(?:[a-z+]+://)?(?:[^/@]*@)?github\.com[:/]([A-Za-z0-9-]+/[A-Za-z0-9._-]+?)(?:\.git)?/?$`)

var repoForm = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9._-]+$`)

// IsRepository says whether a name has the form GitHub's have, owner/name, and can be
// a folder's.
func IsRepository(name string) bool {
	return repoForm.MatchString(name) && !strings.HasSuffix(name, "/.") && !strings.HasSuffix(name, "/..")
}

// OnGitHub is the owner/name an address of git's stands for, "" if it isn't GitHub's.
func OnGitHub(address string) string {
	if m := origin.FindStringSubmatch(address); m != nil {
		return m[1]
	}
	return ""
}

// OriginOf is the owner/name of a git config's origin on GitHub.
func OriginOf(config string) string {
	in := false
	for line := range strings.Lines(config) {
		line = strings.TrimSpace(line)
		if strings.HasPrefix(line, "[") {
			in = line == `[remote "origin"]`
			continue
		}
		key, url, _ := strings.Cut(line, "=")
		if in && strings.TrimSpace(key) == "url" {
			if its := OnGitHub(strings.TrimSpace(url)); its != "" {
				return its
			}
		}
	}
	return ""
}

// Trusted is every folder Claude Code was told to trust, by the file it keeps them in.
func Trusted(file string) (dirs []string, err error) {
	raw, err := hookrt.ReadSmall(file)
	if errors.Is(err, fs.ErrNotExist) {
		return nil, nil
	}
	var known struct { // the file holds more, which is not looked at
		Projects map[string]struct {
			Trusted bool `json:"hasTrustDialogAccepted"`
		} `json:"projects"`
	}
	if err == nil {
		err = json.Unmarshal(raw, &known)
	}
	if err != nil {
		return nil, errors.New("the folders that Claude Code trusts can't be read")
	}
	for dir, p := range known.Projects {
		if p.Trusted {
			dirs = append(dirs, dir)
		}
	}
	return dirs, nil
}

// Own is the folder among dirs that is the repository's own copy: the one named like
// it, then the plainest path. "" for none. What is inside not is left out.
func Own(dirs []string, repository, not string) string {
	_, name, _ := strings.Cut(repository, "/")
	var found []string
	for _, dir := range dirs {
		if !filepath.IsAbs(dir) || strings.Contains(filepath.ToSlash(dir), "/.claude/worktrees/") || strings.HasPrefix(dir, not+string(filepath.Separator)) {
			continue
		}
		config, err := hookrt.ReadText(filepath.Join(dir, ".git", "config")) // a linked worktree has none there
		if err == nil && strings.EqualFold(OriginOf(config), repository) {
			found = append(found, dir)
		}
	}
	slices.SortFunc(found, func(x, y string) int {
		named := func(p string) int {
			if strings.EqualFold(filepath.Base(p), name) {
				return 0
			}
			return 1
		}
		if d := named(x) - named(y); d != 0 {
			return d
		}
		if d := len(x) - len(y); d != 0 {
			return d
		}
		return strings.Compare(x, y)
	})
	if len(found) == 0 {
		return ""
	}
	return found[0]
}
