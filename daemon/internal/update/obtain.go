package update

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"regexp"
	"runtime"
	"slices"
	"strings"
	"time"
)

const releasesPage = "https://github.com/alexherrero/agentm/releases"

const sumsFile = "SHA256SUMS.txt"

var (
	packageName = regexp.MustCompile(`^agentm-(\d+\.\d+\.\d+)\.tar\.gz$`)
	sumLine     = regexp.MustCompile(`^([0-9a-f]{64})  ([\w.-]+)$`)
	githubPage  = regexp.MustCompile(`^https://github\.com/([\w.-]+)/([\w.-]+)/releases$`)
)

// download is a release's files on this disk, each checked against its sum.
type download struct {
	version string
	pkg     string // the package's path
	daemon  string // the daemon archive's, for this machine
	digest  string // both sums, which say which candidate of a version this is
}

func (u *updater) obtain(version, from, tmp string) (download, error) {
	none := download{}
	target, err := hostTarget()
	if err != nil {
		return none, err
	}
	dir, base, got := tmp, "", ""
	if from != "" {
		if from, err = filepath.Abs(from); err != nil {
			return none, err
		}
		m := packageName.FindStringSubmatch(filepath.Base(from))
		if m == nil {
			return none, fmt.Errorf("%s is not an agentm-X.Y.Z.tar.gz", filepath.Base(from))
		}
		got = m[1]
		if real, err := filepath.EvalSymlinks(from); err == nil {
			from = real
		}
		dir = filepath.Dir(from)
	} else {
		page, err := u.releasesURL()
		if err != nil {
			return none, err
		}
		if version == "" {
			if version, err = u.latest(tmp); err != nil {
				return none, err
			}
		}
		if base = page + "/latest/download"; version != "" {
			base = page + "/download/v" + version
		}
		if err := fetch(base+"/"+sumsFile, filepath.Join(tmp, sumsFile)); err != nil {
			return none, err
		}
	}
	sums, err := readSums(filepath.Join(dir, sumsFile))
	if err != nil {
		return none, err
	}
	if from == "" {
		if got, err = versionOf(sums); err != nil {
			return none, err
		}
	}
	if version != "" && got != version {
		return none, fmt.Errorf("asked for %s and found %s", version, got)
	}
	names := []string{"agentm-" + got + ".tar.gz", "agentm-" + got + "-" + target + ".tar.gz"}
	for _, name := range names {
		path := filepath.Join(dir, name)
		if sums[name] == "" {
			return none, fmt.Errorf("%s has no line for %s", sumsFile, name)
		}
		if from == "" {
			u.say("downloading %s", name)
			if err := fetch(base+"/"+name, path); err != nil {
				return none, err
			}
		}
		if info, err := os.Stat(path); err != nil || !info.Mode().IsRegular() {
			return none, fmt.Errorf("%s is missing beside the package", name)
		}
		sum, err := sumOf(path)
		if err != nil {
			return none, err
		}
		if sum != sums[name] {
			return none, fmt.Errorf("%s does not match its checksum", name)
		}
	}
	return download{got, filepath.Join(dir, names[0]), filepath.Join(dir, names[1]), sums[names[0]] + " " + sums[names[1]] + "\n"}, nil
}

// hostTarget is this machine as a daemon archive's name spells it.
func hostTarget() (string, error) {
	if !slices.Contains([]string{"darwin", "linux"}, runtime.GOOS) || !slices.Contains([]string{"amd64", "arm64"}, runtime.GOARCH) {
		return "", fmt.Errorf("no release package for %s %s", runtime.GOOS, runtime.GOARCH)
	}
	return runtime.GOOS + "-" + runtime.GOARCH, nil
}

func versionOf(sums map[string]string) (string, error) {
	var found []string
	for name := range sums {
		if m := packageName.FindStringSubmatch(name); m != nil {
			found = append(found, m[1])
		}
	}
	if len(found) != 1 {
		return "", fmt.Errorf("%s does not name one agentm package", sumsFile)
	}
	return found[0], nil
}

func readSums(path string) (map[string]string, error) {
	data, err := os.ReadFile(path)
	if err != nil {
		return nil, fmt.Errorf("%s: %w", sumsFile, err)
	}
	out := map[string]string{}
	for line := range strings.Lines(string(data)) {
		if m := sumLine.FindStringSubmatch(strings.TrimSpace(line)); m != nil {
			out[m[2]] = m[1]
		}
	}
	return out, nil
}

func sumOf(path string) (string, error) {
	f, err := os.Open(path)
	if err != nil {
		return "", err
	}
	defer f.Close()
	h := sha256.New()
	_, err = io.Copy(h, f)
	return hex.EncodeToString(h.Sum(nil)), err
}

// ── the network ──────────────────────────────────────────────────────────────

// allowed is https, or a server on this machine.
func allowed(address string) bool {
	parts, err := url.Parse(address)
	return err == nil && (parts.Scheme == "https" || parts.Scheme == "http" && slices.Contains([]string{"127.0.0.1", "localhost"}, parts.Hostname()))
}

func (u *updater) releasesURL() (string, error) {
	page := u.env.Get("AGENTM_RELEASES_URL")
	if page == "" {
		page = releasesPage
	}
	page = strings.TrimRight(page, "/")
	if !allowed(page) {
		return "", fmt.Errorf("%s is not an https address", page)
	}
	return page, nil
}

// latestURL is where to ask which release is the latest: $AGENTM_RELEASES_API_URL,
// or GitHub's API for a github.com page. Another server has no API, and its
// latest/download link is all there is.
func (u *updater) latestURL() (string, error) {
	if set := strings.TrimSpace(u.env.Get("AGENTM_RELEASES_API_URL")); set != "" {
		if !allowed(set) {
			return "", fmt.Errorf("%s is not an https address", set)
		}
		return set, nil
	}
	page, err := u.releasesURL()
	if m := githubPage.FindStringSubmatch(page); m != nil {
		return "https://api.github.com/repos/" + m[1] + "/" + m[2] + "/releases/latest", nil
	}
	return "", err
}

// latest is the latest release's version from the releases API. GitHub's
// latest/download link can go on serving the release before for a while after a new
// one is published; the API names the new one at once. "" when the API cannot be
// asked or names no version: the link is used.
func (u *updater) latest(tmp string) (string, error) {
	api, err := u.latestURL()
	if err != nil || api == "" {
		return "", err
	}
	path := filepath.Join(tmp, "latest.json")
	var said struct {
		Tag any `json:"tag_name"`
	}
	err = fetch(api, path)
	if err == nil {
		var data []byte
		if data, err = os.ReadFile(path); err == nil {
			err = json.Unmarshal(data, &said)
		}
	}
	if err != nil {
		u.say("could not ask %s for the latest release (%v); using the latest download link", api, err)
		return "", nil
	}
	tag, _ := said.Tag.(string)
	version := strings.TrimPrefix(tag, "v")
	if !Version.MatchString(version) {
		u.say("%s names no release version (%q); using the latest download link", api, tag)
		return "", nil
	}
	return version, nil
}

const patience = 60 * time.Second // for each answer, and each part of one

var client = &http.Client{
	Transport:     &http.Transport{Proxy: http.ProxyFromEnvironment, DisableCompression: true, ResponseHeaderTimeout: patience, TLSHandshakeTimeout: patience},
	CheckRedirect: redirect,
}

// redirect follows one to https, or from a server on this machine to one.
func redirect(to *http.Request, via []*http.Request) error {
	if !allowed(to.URL.String()) || via[len(via)-1].URL.Scheme == "https" && to.URL.Scheme != "https" {
		return fmt.Errorf("sent on to %s, which is not an https address", to.URL)
	}
	if len(via) >= 10 {
		return errors.New("sent on ten times")
	}
	return nil
}

func fetch(address, dest string) error {
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	err := func() error {
		req, err := http.NewRequestWithContext(ctx, http.MethodGet, address, nil)
		if err != nil {
			return err
		}
		req.Header.Set("User-Agent", "agentm-update")
		stalled := time.AfterFunc(patience, cancel)
		defer stalled.Stop()
		answer, err := client.Do(req)
		if err != nil {
			return err
		}
		defer answer.Body.Close()
		if answer.StatusCode < 200 || answer.StatusCode > 299 {
			return errors.New(answer.Status)
		}
		f, err := os.Create(dest)
		if err != nil {
			return err
		}
		got, err := copyTo(f, &watched{answer.Body, stalled})
		if errors.Is(err, io.ErrUnexpectedEOF) {
			err = fmt.Errorf("it was cut off at %d of %d bytes", got, answer.ContentLength)
		}
		if shut := f.Close(); err == nil {
			err = shut
		}
		return err
	}()
	if err != nil {
		return fmt.Errorf("could not download %s: %w", address, err)
	}
	return nil
}

// watched gives the server its time again whenever something arrives.
type watched struct {
	io.Reader
	stalled *time.Timer
}

func (w *watched) Read(p []byte) (int, error) {
	n, err := w.Reader.Read(p)
	w.stalled.Reset(patience)
	return n, err
}
