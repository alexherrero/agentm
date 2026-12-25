package guardhook

import (
	"path/filepath"
	"reflect"
	"strings"
	"testing"

	"github.com/alexherrero/agentm/daemon/internal/hookrt"
)

// The reader on its own, with no git and no vault: test_vault_worktree_guard.py's
// TheCommandReader. The words themselves were compared with Python's shlex over
// 200,000 generated lines before that guard was deleted.

func read(t *testing.T, command string) []spawn {
	t.Helper()
	r := &reader{env: hookrt.Env{Getenv: func(string) string { return "" }}}
	return r.spawns(command, realPath("/w"))
}

func one(t *testing.T, command string) spawn {
	t.Helper()
	got := read(t, command)
	if len(got) != 1 {
		t.Fatalf("%q: %d worktree adds, want one", command, len(got))
	}
	return got[0]
}

func TestWhereGitRunsAndWhatItAdds(t *testing.T) {
	for command, want := range map[string]spawn{
		"cd /a && git -C b worktree add --detach ../c HEAD":         {cwd: "/a/b", dest: "/a/c"},
		"git worktree add -b feature -f --reason r /p main":         {cwd: "/w", dest: "/p"},
		"git worktree add 2>/dev/null /p":                           {cwd: "/w", dest: "/p"},
		"git worktree add -- /p":                                    {cwd: "/w", dest: "/p"},
		"git -C /a \\\n  worktree add -b x \\\n  /p \\\n  main":     {cwd: "/a", dest: "/p"},
		"git worktree add $'/p'":                                    {cwd: "/w", dest: "/p"},
		`git worktree add "/p"'/q'\ r`:                              {cwd: "/w", dest: "/p/q r"},
		"(cd /a && ls) && git worktree add x":                       {cwd: "/w", dest: "/w/x"},
		"y=$(cd /a && pwd); git worktree add x":                     {cwd: "/w", dest: "/w/x"},
		"diff <(cd /a && ls) z; git worktree add x":                 {cwd: "/w", dest: "/w/x"},
		"pushd /a; ls; popd; git worktree add x":                    {cwd: "/w", dest: "/w/x"},
		"pushd /a; git worktree add x":                              {cwd: "/a", dest: "/a/x"},
		"cd /b; pushd /a; popd; git worktree add x":                 {cwd: "/b", dest: "/b/x"},
		"(cd /a && git worktree add x)":                             {cwd: "/a", dest: "/a/x"},
		`bash -lc "cd /a && git worktree add x"`:                    {cwd: "/a", dest: "/a/x"},
		"sh -e -c 'cd /a; git worktree add x'":                      {cwd: "/a", dest: "/a/x"},
		"bash <<'EOF'\ncd /a\ngit worktree add x\nEOF":              {cwd: "/a", dest: "/a/x"},
		"bash <<-EOF\n\tcd /a\n\tgit worktree add x\n\tEOF\n":       {cwd: "/a", dest: "/a/x"},
		"eval cd /a '&&' git worktree add x":                        {cwd: "/a", dest: "/a/x"},
		"timeout 30 env -u FOO nice -n 5 git -C /a worktree add x":  {cwd: "/a", dest: "/a/x"},
		"if true; then cd /a; fi; git worktree add x":               {cwd: "/a", dest: "/a/x"},
		"{ cd /a; git worktree add x; }":                            {cwd: "/a", dest: "/a/x"},
		"export GIT_DIR=/g; git worktree add x":                     {cwd: "/w", dest: "/w/x", gitDir: "/g"},
		"GIT_DIR=/g; git worktree add x":                            {cwd: "/w", dest: "/w/x"}, // not exported: git does not see it
		"GIT_DIR=/g git worktree add x":                             {cwd: "/w", dest: "/w/x", gitDir: "/g"},
		"GIT_DIR=/g git --git-dir=/h worktree add x":                {cwd: "/w", dest: "/w/x", gitDir: "/h"},
		`cd "$SOMEWHERE_UNSET_189" && git worktree add x`:           {},
		"cd - && git worktree add x":                                {},
		"git worktree add `pwd`":                                    {cwd: "/w"},
		"echo ok # git worktree add y\n/usr/bin/git worktree add x": {cwd: "/w", dest: "/w/x"},
		"bash -c -- 'cd /a; git worktree add x'":                    {cwd: "/a", dest: "/a/x"},
		"bash -co errexit 'cd /a; git worktree add x'":              {cwd: "/a", dest: "/a/x"},
		"bash --login --norc --rcfile f -c 'git worktree add x'":    {cwd: "/w", dest: "/w/x"},
		"env -iS'git -C /a worktree add x'":                         {cwd: "/a", dest: "/a/x"},
		"env -S 'bash -c \"echo \\\"a b\\\"; git worktree add x\"'": {cwd: "/w", dest: "/w/x"},
		"bash -euo pipefail -c 'git worktree add x'":                {cwd: "/w", dest: "/w/x"},
		"bash -c -O extglob +o posix -x 'git worktree add x'":       {cwd: "/w", dest: "/w/x"},
		"zsh -oerrexit -c 'git worktree add x'":                     {cwd: "/w", dest: "/w/x"},
		"zsh -co errexit 'git worktree add x'":                      {cwd: "/w", dest: "/w/x"},
		"env -S 'git -C /a worktree add x'":                         {cwd: "/a", dest: "/a/x"},
		"env -S 'git\\_worktree\\_add x'":                           {cwd: "/w", dest: "/w/x"},
		`env -S "bash -c 'echo \'x\'; git worktree add x'"`:         {cwd: "/w", dest: "/w/x"},
		`env -S "bash -c 'cd /a\\\\b; git worktree add x'"`:         {cwd: "/ab", dest: "/ab/x"},
		`env -S 'bash -c "cd\_/a\ngit\tworktree add x"'`:            {cwd: "/a", dest: "/a/x"},
		`env -S 'git worktree add "/p\_q\"r"'`:                      {cwd: "/w", dest: `/p q"r`},
		`env -S "\git worktree add '/p\_q'"`:                        {cwd: "/w", dest: `/p\_q`},
		`env -S "git worktree add x # it's"`:                        {cwd: "/w", dest: "/w/x"},
		`env -S 'git worktree add\c -b' x`:                          {cwd: "/w", dest: "/w/x"},
		`env -S 'git worktree add # c' x#y`:                         {cwd: "/w", dest: "/w/x#y"},
		`env -S 'git worktree add x#y'`:                             {cwd: "/w", dest: "/w/x#y"},
		"cat <<E\\\nOF\ny\nEOF\ngit worktree add x":                 {cwd: "/w", dest: "/w/x"},
		"cat <<END:\ny\nEND:\ngit worktree add x":                   {cwd: "/w", dest: "/w/x"},
		"echo $((1<<a$b))\ngit worktree add x":                      {cwd: "/w", dest: "/w/x"},
		"bash +e -c 'git worktree add x'":                           {cwd: "/w", dest: "/w/x"},
		"bash -c - 'git worktree add x'":                            {cwd: "/w", dest: "/w/x"},
		"env -S'git -C /a worktree' add x":                          {cwd: "/a", dest: "/a/x"},
		"env -iS '-u FOO GIT_DIR=/g git worktree' add x":            {cwd: "/w", dest: "/w/x", gitDir: "/g"},
		"env --split-string='git worktree add \"/p q\"'":            {cwd: "/w", dest: "/p q"},
		"env --split-string 'bash -c \"git worktree add x\"'":       {cwd: "/w", dest: "/w/x"},
		`echo foo\ #1 && git worktree add x`:                        {cwd: "/w", dest: "/w/x"},
		"bash <<E'O'F\ncd /a\ngit worktree add x\nEOF":              {cwd: "/a", dest: "/a/x"},
		"cat <<E'O'F\ngit worktree add y\nEOF\ngit worktree add x":  {cwd: "/w", dest: "/w/x"},
		"cat <<-\"E O\"\\F\n\ty\n\tE OF\ngit worktree add x":        {cwd: "/w", dest: "/w/x"},
		"cat <<''\ngit worktree add y\n\ngit worktree add x":        {cwd: "/w", dest: "/w/x"},
		"echo $((1<<\"$n\"))\ngit worktree add x":                   {cwd: "/w", dest: "/w/x"}, // a shift, not a here-document

		// A command substitution in double quotes runs, where the shell is by then.
		`echo "$(git worktree add x)"`:                                    {cwd: "/w", dest: "/w/x"},
		`cd /a; y="a $(cd b && git worktree add "x y") z"`:                {cwd: "/a/b", dest: "/a/b/x y"},
		`echo "$(cd /a)"; git worktree add x`:                             {cwd: "/w", dest: "/w/x"},
		`echo "$(echo "$(git -C /a worktree add x)")"`:                    {cwd: "/a", dest: "/a/x"},
		`(cd /a; echo "$(git worktree add x)"); ls`:                       {cwd: "/a", dest: "/a/x"},
		`ls > "$(git worktree add x)"`:                                    {cwd: "/w", dest: "/w/x"},
		`> "$(git worktree add x)"`:                                       {cwd: "/w", dest: "/w/x"},
		`GIT_DIR=/g echo "$(git worktree add x)"`:                         {cwd: "/w", dest: "/w/x"}, // the command's alone
		`export GIT_DIR=/g; echo "$(git worktree add x)"`:                 {cwd: "/w", dest: "/w/x", gitDir: "/g"},
		`env -C /a echo "$(git worktree add x)"`:                          {cwd: "/w", dest: "/w/x"}, // the shell runs it, not env
		`bash -c "cd /a; echo $(git worktree add x)"`:                     {cwd: "/w", dest: "/w/x"}, // before bash starts
		`bash -c "cd /a; echo \"\$(git worktree add x)\""`:                {cwd: "/a", dest: "/a/x"},
		`git worktree add "$(mktemp -d)/x"`:                               {cwd: "/w"},
		`cd "$(pwd)" && git worktree add /p`:                              {dest: "/p"},
		"echo \"$(cat <<EOF\n)\" it's\nEOF\ngit worktree add x)\"":        {cwd: "/w", dest: "/w/x"},
		"echo \"$(cat <<EOF)\"\ngit worktree add x\nEOF":                  {cwd: "/w", dest: "/w/x"}, // the `)` ends the here-document
		"echo \"$(ls # it's )\n)\"; git worktree add x":                   {cwd: "/w", dest: "/w/x"},
		`echo "$(echo ${v%)}; git worktree add x)"`:                       {cwd: "/w", dest: "/w/x"},
		`echo "$(case $v in a) ls;; (b) git worktree add x;; esac)"`:      {cwd: "/w", dest: "/w/x"},
		`echo "$(case $v in esac; f() { ls; }; git worktree add x)"`:      {cwd: "/w", dest: "/w/x"},
		`echo "$(ls; docase x; do_esac; git worktree add x)"; ls`:         {cwd: "/w", dest: "/w/x"},
		`echo "$( (ls); echo case; git worktree add x)"`:                  {cwd: "/w", dest: "/w/x"},
		"bash <<EOF\necho \"$(git worktree add x)\"\nEOF":                 {cwd: "/w", dest: "/w/x"},
		`echo "$((1 + $(git worktree add x)))"`:                           {cwd: "/w", dest: "/w/x"},
		"echo \"$(echo $((1<<2))\ngit worktree add x)\"":                  {cwd: "/w", dest: "/w/x"},
		"echo \"$(echo ${v:-(} | sed 's/case (//')\"; git worktree add x": {cwd: "/w", dest: "/w/x"},

		"echo \"$((1<<n\n+$(git worktree add x)))\"":        {cwd: "/w", dest: "/w/x"},
		`echo "$(echo ${v:-(}; git worktree add x)"`:        {cwd: "/w", dest: "/w/x"},
		"echo \"$(cat <<EOF\na\nEOF)\"\ngit worktree add x": {cwd: "/w", dest: "/w/x"}, // no end found: read as plain quotes
		`bash -c "echo '$(git worktree add x)'"`:            {cwd: "/w", dest: "/w/x"}, // once

		`echo "$$$(git worktree add x)"`:                                                                  {cwd: "/w", dest: "/w/x"},
		`echo "$(echo $(date) case; git worktree add x)"`:                                                 {cwd: "/w", dest: "/w/x"},
		`echo "$(echo do case; git worktree add x)"`:                                                      {cwd: "/w", dest: "/w/x"},
		`echo "$(if true; then case a in (b) ls;; a) case c in c) git worktree add x;; esac;; esac; fi)"`: {cwd: "/w", dest: "/w/x"},
		`echo "$(if (ls) then case a in a) git worktree add x;; esac; fi)"`:                               {cwd: "/w", dest: "/w/x"},

		// A shift in arithmetic is not a here-document.
		"echo $((1 << n))\ngit worktree add x":                                    {cwd: "/w", dest: "/w/x"},
		"echo $((1<<2))\ngit worktree add x":                                      {cwd: "/w", dest: "/w/x"},
		"((y = 1 << n))\ngit worktree add x":                                      {cwd: "/w", dest: "/w/x"},
		"((y <<= n)); echo $(( (1<<n) + 1 ))\ngit worktree add x":                 {cwd: "/w", dest: "/w/x"},
		"echo $(((1<<n) + (2<<m)))\ngit worktree add x":                           {cwd: "/w", dest: "/w/x"},
		"echo $((1 <<\nn))\ngit worktree add x":                                   {cwd: "/w", dest: "/w/x"},
		"echo ${v:1<<n}\ngit worktree add x":                                      {cwd: "/w", dest: "/w/x"},
		"echo $((1 << $(git worktree add x)))":                                    {cwd: "/w", dest: "/w/x"},
		"echo $((1 + $(wc -l <<n\ngit worktree add y\nn\n)))\ngit worktree add x": {cwd: "/w", dest: "/w/x"},
		"((echo a; bash <<n) )\ngit worktree add x\nn":                            {cwd: "/w", dest: "/w/x"}, // two subshells
		"((cat <<n\ngit worktree add y\nn\n) )\ngit worktree add x":               {cwd: "/w", dest: "/w/x"},

		"bash -c 'cd '\\''/a'\\''\n'\\''git'\\'' worktree add x'": {cwd: "/a", dest: "/a/x"},

		"echo $((1 + \"$(echo \")\")\" << n))\ngit worktree add x": {cwd: "/w", dest: "/w/x"},
		"echo $(($(echo ')') << n))\ngit worktree add x":           {cwd: "/w", dest: "/w/x"},
		"echo ${v:- #1}; git worktree add x":                       {cwd: "/w", dest: "/w/x"},

		"(cd /a; echo $((1 << (n-1))); git worktree add x)": {cwd: "/a", dest: "/a/x"},
		`(cd /a; cat <<< \); git worktree add x)`:           {cwd: "/a", dest: "/a/x"},
		"(cd /a; cat < <(git worktree add x))":              {cwd: "/a", dest: "/a/x"},

		// Nor is a here-string: its text is one word, and a script when a shell reads it.
		"cat <<< foo\ngit worktree add x":                                  {cwd: "/w", dest: "/w/x"},
		"cat <<<foo\ngit worktree add x":                                   {cwd: "/w", dest: "/w/x"},
		"cat 0<<< \"$v\" | tr a b\ngit worktree add x":                     {cwd: "/w", dest: "/w/x"},
		"cat <<< 'two\nlines'\ngit worktree add x":                         {cwd: "/w", dest: "/w/x"},
		"git worktree add <<<y x":                                          {cwd: "/w", dest: "/w/x"},
		"git worktree add<<<y x":                                           {cwd: "/w", dest: "/w/x"},
		"cat <<< $(git worktree add x)":                                    {cwd: "/w", dest: "/w/x"},
		"cat <<< \"$(git worktree add x)\"":                                {cwd: "/w", dest: "/w/x"},
		"cd /a; bash <<< 'git worktree add x'":                             {cwd: "/a", dest: "/a/x"},
		"bash -s y 0<<<'git worktree add x'":                               {cwd: "/w", dest: "/w/x"},
		"bash -o errexit <<< \"cd /a; git worktree add x\"":                {cwd: "/a", dest: "/a/x"},
		"bash /dev/stdin <<< 'git worktree add x'":                         {cwd: "/w", dest: "/w/x"},
		"cat <<< foo - <<EOF\ngit worktree add y\nEOF\ngit worktree add x": {cwd: "/w", dest: "/w/x"},
		"cat - <<EOF <<< foo\ngit worktree add y\nEOF\ngit worktree add x": {cwd: "/w", dest: "/w/x"},
		"cat <<< EOF; bash <<EOF\ngit worktree add x\nEOF":                 {cwd: "/w", dest: "/w/x"},

		// env runs its command in the last folder it is given.
		"env -C /a git worktree add x":                      {cwd: "/a", dest: "/a/x"},
		"env -C/a git worktree add x":                       {cwd: "/a", dest: "/a/x"},
		"env -iC /a GIT_DIR=/g git worktree add x":          {cwd: "/a", dest: "/a/x", gitDir: "/g"},
		"env --chdir=/a -u FOO -- git worktree add x":       {cwd: "/a", dest: "/a/x"},
		"env --chdir /a git worktree add x":                 {cwd: "/a", dest: "/a/x"},
		"env -C /b -C a git worktree add x":                 {cwd: "/w/a", dest: "/w/a/x"},
		"env -C /a env -C b git worktree add x":             {cwd: "/a/b", dest: "/a/b/x"},
		"env -C /a -P /bin -uFOO git -C b worktree add x":   {cwd: "/a/b", dest: "/a/b/x"},
		"env -S '-C /a git worktree' add x":                 {cwd: "/a", dest: "/a/x"},
		"env -C /a bash -c 'git worktree add x'":            {cwd: "/a", dest: "/a/x"},
		"env -C /a bash <<EOF\ngit worktree add x\nEOF":     {cwd: "/a", dest: "/a/x"},
		"env -C /a bash <<< 'git worktree add x'":           {cwd: "/a", dest: "/a/x"},
		"env --unset FOO git worktree add x":                {cwd: "/w", dest: "/w/x"},
		"env -C /a ls; git worktree add x":                  {cwd: "/w", dest: "/w/x"},
		`env -C "$SOMEWHERE_UNSET_189" git worktree add /p`: {dest: "/p"},
		"env -iu FOO git worktree add x":                    {cwd: "/w", dest: "/w/x"},
		"env -u -C git worktree add x":                      {cwd: "/w", dest: "/w/x"}, // -C is the name to unset
	} {
		for _, p := range []*string{&want.cwd, &want.dest, &want.gitDir} {
			if *p != "" {
				*p = realPath(*p) // `/w` is `D:\w` on Windows
			}
		}
		if got := one(t, command); got != want {
			t.Errorf("%q\n got %+v\nwant %+v", command, got, want)
		}
	}
}

func TestWhatIsNotAWorktreeAdd(t *testing.T) {
	for _, command := range []string{
		"git worktree list", "git worktree prune", "git worktree remove x", "echo git worktree add x", "git log --grep worktree",
		"git worktree add 'x", // a quote that never closes: a refusal on a guess would block commands that touch no worktree
		"git worktree add x\\",
		`git commit -m $'don\'t document worktree add'`,
		"bash script.sh worktree add", // a script file is not read
		"echo '&&' git worktree add x",
		"cat <<EOF\ngit worktree add x\nEOF",
		"env -u -S git worktree list",
		"env -S 'ls && git worktree add x'", // `ls` is given the rest: no shell reads it
		"bash -o c script.sh 'git worktree add x'",
		"cat <<E'O'F\ngit worktree add x\nEOF",
		`echo '$(git worktree add x)'`,
		`echo "\$(git worktree add x)"`,
		"git commit -m \"$(cat <<'EOF'\nit's \"half\" a (\ngit worktree add x\nEOF\n)\"",
		"echo \"$(cat <<EOF\ngit worktree add x\nEOF\n)\"",
		"echo \"$(ls # git worktree add x\n)\"",
		`echo "$(echo git worktree add x)"`,
		`echo "$(ls" git worktree add x`, // it never closes
		"echo $((1 + $(wc -l <<n\ngit worktree add x\nn\n)))",
		"((cat <<n\ngit worktree add x\nn\n) )",
		"cat <<< 'git worktree add x'",
		"cat <<< \"\ngit worktree add x\n\"",
		"bash script.sh <<< 'git worktree add x'", // the script's input
		"bash -c ls <<< 'git worktree add x'",
		"bash -c <<< 'git worktree add x'",
		"bash -n <<< 'git worktree add x'",
		"bash 3<<< 'git worktree add x'",
		`cat <<< \; git worktree add x`, // all of it is what cat is given
		`git commit -m "Makefile: x=$$(git worktree add x)"`,
		"cat <<EOF\ncat <<< foo\ngit worktree add x\nEOF",
		"cat <<< foo - <<EOF\ngit worktree add x\nEOF",
		"env -C git worktree add x", // the folder is git
	} {
		if got := read(t, command); len(got) != 0 {
			t.Errorf("%.60q: %+v, want nothing", command, got)
		}
	}
}

// Past either limit nothing is found, and the reader says that it did not look.
func TestWhatIsNotReadIsSaid(t *testing.T) {
	add := "git worktree add x"
	for command, want := range map[string]bool{
		add + " " + strings.Repeat("y", maxCommand):            true,
		add + " " + strings.Repeat("y", maxCommand-len(add)-1): false,
		nested(add, maxDepth+1):                                true,
		nested(add, maxDepth):                                  false,
		nested("bash <<EOF\n"+add+"\nEOF", maxDepth):           true,
		nested("eval "+add, maxDepth):                          true,
		nested("bash script.sh; ls", maxDepth):                 false,
		"env " + strings.Repeat("-S", 1_000) + " " + add:       true, // a thousand texts, one in another
		"env -S -S -S 'ls'; ls":                                false,
		"git worktree add 'x " + strings.Repeat("y", 10):       false, // quoting it cannot follow is not one of them
	} {
		r := &reader{blind: true}
		if found := r.spawns(command, ""); r.unread != want || want && len(found) != 0 {
			t.Errorf("%.60q: unread %v, found %d", command, r.unread, len(found))
		}
	}
}

func TestCommentsAndHereDocumentsAreStripped(t *testing.T) {
	r := &reader{}
	text := r.shellText("a # c\nb 'x#y' \"#z\" $# <<-E\n\tbody\n\tE\nd")
	if want := "a \nb 'x#y' \"#z\" $# << " + docMark + "0" + "\nd"; text != want {
		t.Errorf("got  %q\nwant %q", text, want)
	}
	if !reflect.DeepEqual(r.bodies, []string{"\tbody"}) {
		t.Errorf("bodies %q", r.bodies)
	}
}

func TestAVariableAndAHomeAreExpanded(t *testing.T) {
	home := t.TempDir()
	t.Setenv("GUARD_TEST_DIR", filepath.ToSlash(home))
	r := &reader{env: hookrt.Env{Getenv: func(k string) string { return map[string]string{"HOME": home, "USERPROFILE": home}[k] }}}
	want := realPath(filepath.Join(home, "w"))
	for _, raw := range []string{"~/w", "$GUARD_TEST_DIR/w", "${GUARD_TEST_DIR}/w"} {
		if got := r.resolve("", raw); got != want {
			t.Errorf("%s: %q, want %q", raw, got, want)
		}
		if got := r.spawns("git worktree add "+raw, "/elsewhere"); len(got) != 1 || got[0].dest != want {
			t.Errorf("git worktree add %s: %+v, want %q", raw, got, want)
		}
	}
	if got := r.spawns("cd && git worktree add w", "/elsewhere"); len(got) != 1 || got[0].dest != want {
		t.Errorf("after a bare cd: %+v", got)
	}
}
