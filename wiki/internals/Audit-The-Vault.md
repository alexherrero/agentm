<!-- mode: how-to -->
# How to audit the MemoryVault for off-spec entries

> [!NOTE]
> **Goal:** Run the read-only vault lint, read the categorized report it writes under `diagnostics/lint/`, and apply the suggested fixes by hand — the lint never edits the vault.
> **Prereqs:** agentm v4.9.0+ (ships V4 #33), `python3` on `PATH`, and a reachable vault (`MEMORY_ROOT` set, or pass `--vault PATH`). The lint reads only; it surfaces candidate fixes for you to review and apply.

## Steps

1. **Preview the findings (optional).** Run the lint and print findings to your terminal — `text` for skimming, `json` for piping:

   ```bash
   python3 harness/skills/memory/scripts/vault_lint.py --format text
   python3 harness/skills/memory/scripts/vault_lint.py --format json
   ```

   Narrow the corpus with `--scope` (`all` · `always-load` · `projects` · `memory` · `incubator`; default `all`). Point at a specific vault with `--vault PATH` if `MEMORY_ROOT` is unset.

2. **Write the audit report.** Add `--audit` to write a grouped operator-review report instead of printing:

   ```bash
   python3 harness/skills/memory/scripts/vault_lint.py --audit
   ```

   The report lands at `<vault>/diagnostics/lint/latest_vault_lint.md`, one page that each run rewrites (override with `--out PATH`), and the run's counts by severity and by check are added to `history.jsonl` beside it. The command prints a one-line summary (`N error · N warn · N info across N entries → <path>`). The page and that history row are the **only** things the lint writes — it never touches an entry.

3. **Read the report.** Open `<vault>/diagnostics/lint/latest_vault_lint.md`. Findings are grouped by severity (Errors → Warnings → Info), then by check, then collapsed by identical message so a repeated pattern (e.g. one unknown key across 30 entries) shows once with the affected entry list. Each finding names the entry path and a suggested fix.

4. **Apply fixes by hand.** Edit the flagged entries yourself. The lint applies nothing — every suggestion is advisory and operator-gated. Re-run step 1 to confirm a clean pass.

For what each finding's `check_id` and `severity` mean, see [Vault lint checks](Vault-Lint-Checks).

## Related

- [Vault lint checks reference](Vault-Lint-Checks) — the check catalog: id / severity / what each checks / suggested-fix shape.
