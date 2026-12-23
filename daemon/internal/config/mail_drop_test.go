package config

import (
	"encoding/json"
	"os"
	"path/filepath"
	"testing"
)

// TestTheMailDropSwitchReadsLikeThePythonReaders runs the table that
// scripts/test_mail_drop.py runs, through Load: one switch, three readers.
func TestTheMailDropSwitchReadsLikeThePythonReaders(t *testing.T) {
	blob, err := os.ReadFile(filepath.Join("..", "..", "..", "scripts", "fixtures", "mail-drop-cases.json"))
	if err != nil {
		t.Fatal(err)
	}
	var table struct {
		Cases []struct {
			Name     string `json:"name"`
			Config   any    `json:"config"`
			Usable   bool   `json:"usable"`
			MacMails bool   `json:"mac_mails"`
		} `json:"cases"`
	}
	if err := json.Unmarshal(blob, &table); err != nil || len(table.Cases) == 0 {
		t.Fatalf("cases: %v, err %v", len(table.Cases), err)
	}
	for _, tc := range table.Cases {
		t.Run(tc.Name, func(t *testing.T) {
			dir := t.TempDir()
			raw := map[string]any{
				"plugins.obsidian-vault.vault_path": dir,
				"plugins.autonomy.email_to":         "me@example.com",
				"plugins.autonomy.email_smtp_url":   "smtp://relay.invalid:25",
			}
			if tc.Name != "no drop" {
				raw["plugins.autonomy.mail_drop"] = tc.Config
			}
			blob, _ := json.Marshal(raw)
			path := filepath.Join(dir, ".agentm-config.json")
			if err := os.WriteFile(path, blob, 0o600); err != nil {
				t.Fatal(err)
			}
			cfg, err := Load(Options{ConfigPath: path, StateDir: t.TempDir()})
			if err != nil {
				t.Fatal(err)
			}
			if cfg.MailDrop.Configured() != tc.Usable {
				t.Errorf("usable = %v, want %v", cfg.MailDrop.Configured(), tc.Usable)
			}
			if cfg.Email.Configured() != tc.MacMails {
				t.Errorf("this machine mails = %v, want %v", cfg.Email.Configured(), tc.MacMails)
			}
		})
	}
}
