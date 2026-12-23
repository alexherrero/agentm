package main

import (
	"errors"
	"flag"
	"fmt"
	"io"
	"os"
	"strings"

	"github.com/alexherrero/agentm/daemon/internal/hookrt"
	"github.com/alexherrero/agentm/daemon/internal/settings"
)

const configUsage = `usage: agentmd config [--install-prefix PATH] <one of these>

  --get FIELD         print one setting; exits 1, printing nothing, when it is not set
  --set FIELD=VALUE   change one setting: %s
  --vault-path PATH   set the vault's folder, which must be there, and make the vault the storage backend
  --unset FIELD       clear one setting; exits 1 when it is not set

The settings are in .agentm-config.json under PATH, else $AGENTM_INSTALL_PREFIX, else ~/.claude.
`

// cmdConfig runs `agentmd config`, and exits as scripts/agentm_config.py does: 1
// for a setting that is not there, 2 for a request it refuses.
func cmdConfig(args []string, stdout io.Writer) error {
	fs := newFlagSet("config")
	fs.Usage = func() { fmt.Fprintf(fs.Output(), configUsage, strings.Join(settings.Settable(), ", ")) }
	prefix := fs.String("install-prefix", "", "")
	get, set := fs.String("get", "", ""), fs.String("set", "", "")
	vault, unset := fs.String("vault-path", "", ""), fs.String("unset", "", "")
	if err := fs.Parse(args); errors.Is(err, flag.ErrHelp) {
		return nil
	} else if err != nil {
		return &exitError{code: 2, quiet: true, err: err} // the flag package has said it
	}
	var asked []string
	fs.Visit(func(f *flag.Flag) {
		if f.Name != "install-prefix" {
			asked = append(asked, f.Name)
		}
	})
	if len(asked) != 1 || fs.NArg() > 0 {
		fs.Usage()
		return &exitError{code: 2, quiet: true, err: errors.New("one thing at a time")}
	}
	env := hookrt.OSEnv()
	file := settings.In(env, *prefix)
	notSet := &exitError{code: 1, quiet: true, err: errors.New("not set")}

	var name, now, written string
	var err error
	switch asked[0] {
	case "get":
		v, ok := file.Get(*get)
		if !ok {
			return notSet
		}
		fmt.Fprintln(stdout, v)
		return nil
	case "unset":
		var cleared bool
		if cleared, err = file.Unset(*unset); err == nil && !cleared {
			return notSet
		}
	case "vault-path":
		name, now, written, err = file.SetVault(env, *vault)
	case "set":
		field, value, _ := strings.Cut(*set, "=") // no setting takes an empty value
		name, now, written, err = file.Set(field, value)
	}
	var refused settings.Refusal
	if errors.As(err, &refused) {
		return &exitError{code: 2, err: err}
	}
	if err == nil && written != "" {
		fmt.Fprintf(stdout, "%s = %s\n", name, now)
		fmt.Fprintf(os.Stderr, "(written to %s)\n", written)
	}
	return err
}
