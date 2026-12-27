# install.ps1 — install agentm machine-wide, into ~/.claude/.
#
# Usage:
#   pwsh -NoProfile -File /path/to/agentm/install.ps1 [-LocalState]
#
# There is one install scope: this machine. Customizations land in
# $env:AGENTM_INSTALL_PREFIX (default ~/.claude/) and are shared by every
# project on the host. The per-project install (-Scope project) that copied a
# .claude/ tree into each target repo is retired; so is -Update, because
# re-running this installer IS the refresh.
#
# Options:
#   -LocalState  Opt this machine into repo-local (vault-less) harness state:
#             writes "state_mode": "local" to .agentm-config.json and skips
#             vault auto-detection.
#
# Windows parity with install.sh is SEMANTIC not syntactic: produces the
# same file tree and the same merged settings.json. Uses PowerShell-native
# idioms (ConvertFrom-Json / ConvertTo-Json) instead of translating the jq
# pipeline 1:1. It places the agentmd binary, which the session hooks run from,
# but not the memory service: install.sh's launchd section has no counterpart here.

[CmdletBinding()]
param(
    [switch]$ForceVaultPrompt,   # v4.5.1 task 4: re-fire first-run vault prompt
    [switch]$LocalState          # Hardening I #44 task 4: repo-local (vault-less) state
)

$ErrorActionPreference = 'Stop'

# Installer boundary: this script copies ONLY from $HarnessRoot/harness/,
# $HarnessRoot/adapters/, and $HarnessRoot/templates/, and builds agentmd from
# $HarnessRoot/daemon/. The top-level
# $HarnessRoot/wiki/ tree is this repo's own dogfooded documentation (how to
# use the harness) and must NEVER be installed. Do not add copy paths that
# read from $HarnessRoot/wiki/ or $HarnessRoot/.github/.
$HarnessRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$HarnessVersion = 'dev'
try {
    $v = & git -C $HarnessRoot describe --tags --abbrev=0 2>$null
    if ($LASTEXITCODE -eq 0 -and $v) { $HarnessVersion = $v.Trim() }
} catch { }

# Retired parameters. PowerShell rejects unknown named parameters on its own,
# so -Scope / -Update / -Hooks and a positional target now fail at bind time
# with a parameter-binding error rather than being silently ignored — the same
# outcome install.sh reaches through its explicit _retired_flag branches.

# Hardening I #44 task 4: -LocalState threads `--state-mode local` into the
# install-state persist call, so .agentm-config.json becomes the on-host source
# of truth for repo-local, vault-less harness state (DC-8). Empty array splats
# to nothing when not set.
$PersistStateModeArgs = @()
if ($LocalState) { $PersistStateModeArgs = @('--state-mode', 'local') }

# ── crickets-sibling bootstrap: REMOVED (crickets v3.0 #40 part 5) ──────────
# agentm's installer no longer auto-clones + invokes crickets's install.ps1 —
# crickets dropped its bespoke per-host installer in favor of NATIVE plugins.
# Operators install crickets via its one-line bootstrap or the host's native
# `plugin install`. The two repos are now decoupled at install time.

# ── merge installed hooks' settings fragments (GH #72) ──────────────────────
# pwsh twin of install.sh's _agentm_merge_user_hook_fragments (the V4 #39
# fix). The install (symlink/copy) drops hook DIRS into
# <prefix>/hooks/<name>/ but never merged their settings-fragment-pwsh.json
# into <prefix>/settings.json — so no hook ever fired on a Windows user-scope
# install. Walks the installed hook dirs, merges each pwsh fragment, and
# absolutizes the command to the user-scope layout ("pwsh -NoProfile -File
# <prefix>/hooks/<name>/<name>.ps1") — source fragments stay project-relative
# on disk; the command gets rewritten per scope, mirroring the bash side's
# same rule. Returns a {path, sha256} record array (as JSON) for the
# install-state fragments field. Idempotent: re-running merges nothing new.
function Merge-AgentmUserHookFragments {
    param([string]$Prefix, [string]$RecordsOutFile, $PythonCmd, [string]$AgentmdPath)
    $hooksDir = Join-Path $Prefix 'hooks'
    $records = @()
    $merged = 0
    if ((Test-Path -LiteralPath $hooksDir -PathType Container) -and $PythonCmd) {
        Get-ChildItem -LiteralPath $hooksDir -Directory | ForEach-Object {
            $name = $_.Name
            $frag = Join-Path $_.FullName 'settings-fragment-pwsh.json'
            $script = Join-Path $_.FullName "$name.ps1"
            # A hook has a script, or a fragment that runs `agentmd hook <name>`.
            if ((Test-Path -LiteralPath $frag) -and ((Test-Path -LiteralPath $script) -or (Select-String -LiteralPath $frag -SimpleMatch '"agentmd hook ' -Quiet))) {
                $settingsPath = Join-Path $Prefix 'settings.json'
                $command = "pwsh -NoProfile -File $script"
                & $PythonCmd.Source (Join-Path $HarnessRoot 'scripts/merge-settings-fragment.py') $settingsPath $frag '--command' $command '--agentmd' $AgentmdPath 2>$null
                if ($LASTEXITCODE -eq 0) {
                    $merged++
                    $sha = (Get-FileHash -LiteralPath $frag -Algorithm SHA256).Hash.ToLower()
                    $records += [ordered]@{ path = $frag; sha256 = $sha }
                } else {
                    Write-Warning "failed to merge settings fragment for user-scope hook '$name'"
                }
            }
        }
    }
    ($records | ConvertTo-Json -AsArray -Depth 5) | Set-Content -LiteralPath $RecordsOutFile
    Write-Host "    hooks: merged $merged settings fragment(s) into $Prefix\settings.json"
}

# ── agentmd (task 214) ──────────────────────────────────────────────────────
# The release's files for this checkout: its tag's, or the latest release's when
# the checkout has no tag. https only, or http to this machine for a test, as in
# daemon/internal/update/obtain.go.
function Get-AgentmReleaseBase {
    $url = if ($env:AGENTM_RELEASES_URL) { $env:AGENTM_RELEASES_URL.TrimEnd('/') } else { 'https://github.com/alexherrero/agentm/releases' }
    if ($url -notmatch '^(https://|http://(127\.0\.0\.1|localhost)(:\d+)?(/|$))') { throw "$url is not an https address" }
    if ($HarnessVersion -match '^v\d+\.\d+\.\d+(-rc\.\d+)?$') { return "$url/download/$HarnessVersion" }
    return "$url/latest/download"
}

# Save the release's Windows agentmd as $To, after checking its archive's SHA-256,
# and its agentmwatch beside it. A release from before the watcher has none.
function Save-ReleasedAgentmd {
    param([string]$To, [string]$WorkDir)
    $ProgressPreference = 'SilentlyContinue'   # the bar makes a download many times slower
    $base = Get-AgentmReleaseBase
    $sums = Join-Path $WorkDir 'SHA256SUMS.txt'
    Invoke-WebRequest -Uri "$base/SHA256SUMS.txt" -OutFile $sums -TimeoutSec 60
    $line = @(Get-Content -LiteralPath $sums | Where-Object { $_ -match '^[0-9a-f]{64}\s+\*?agentm-\d+\.\d+\.\d+-windows-amd64\.zip$' })
    if ($line.Count -ne 1) { throw "$base/SHA256SUMS.txt does not name one Windows archive" }
    $want, $name = $line[0] -split '\s+\*?', 2
    Write-Host "    agentmd: downloading $name"
    $zip = Join-Path $WorkDir $name
    Invoke-WebRequest -Uri "$base/$name" -OutFile $zip -TimeoutSec 60
    if ((Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash -ne $want) { throw "$name does not match its checksum" }
    $inside = [IO.Path]::GetFileNameWithoutExtension($name) + '/' + (Split-Path -Leaf $To)
    $archive = [IO.Compression.ZipFile]::OpenRead($zip)
    try {
        $entry = $archive.Entries | Where-Object { ($_.FullName -replace '\\', '/') -eq $inside }
        if (-not $entry) { throw "$name holds no $inside" }
        [IO.Compression.ZipFileExtensions]::ExtractToFile($entry, $To)
        $inside = $inside -replace 'agentmd\.exe$', 'agentmwatch.exe'
        $entry = $archive.Entries | Where-Object { ($_.FullName -replace '\\', '/') -eq $inside }
        if ($entry) { [IO.Compression.ZipFileExtensions]::ExtractToFile($entry, (Join-Path $WorkDir 'agentmwatch.exe')) }
    } finally { $archive.Dispose() }
}

# Put agentmd in <prefix>/bin and return its path: built from this tree when Go is
# here, else the released one. The new file must answer `version` before it
# replaces the old. Session hooks run from it and their scripts are gone, so a
# failure stops the install, before anything else in the prefix has changed. The
# event watcher, agentmwatch, goes beside it; nothing runs from that one yet, so a
# failure there is only said.
function Install-Agentmd {
    param([string]$Prefix)
    $exe = if ($IsWindows) { 'agentmd.exe' } else { 'agentmd' }
    $binDir = Join-Path $Prefix 'bin'
    $dest = Join-Path $binDir $exe
    $watchExe = if ($IsWindows) { 'agentmwatch.exe' } else { 'agentmwatch' }
    $old = "$dest.old"
    $work = Join-Path $binDir ('new-' + [System.Guid]::NewGuid().ToString('N'))
    $cgo = $env:CGO_ENABLED
    try {
        New-Item -ItemType Directory -Path $work -Force | Out-Null
        $new = Join-Path $work $exe
        if (Get-Command go -ErrorAction SilentlyContinue) {
            Write-Host '    agentmd: building from daemon/'
            $env:CGO_ENABLED = '0'
            & go -C (Join-Path $HarnessRoot 'daemon') build -ldflags "-X main.version=$HarnessVersion" -o $new ./cmd/agentmd 2>&1 | Out-Host
            if ($LASTEXITCODE -ne 0) { throw 'the build failed' }
            & go -C (Join-Path $HarnessRoot 'daemon') build -ldflags "-X main.version=$HarnessVersion" -o (Join-Path $work $watchExe) ./cmd/agentmwatch 2>&1 | Out-Host
        } elseif ($IsWindows) {
            Save-ReleasedAgentmd -To $new -WorkDir $work
        } else {
            throw 'Go is not on PATH'
        }
        $says = & $new version
        if ($LASTEXITCODE -ne 0 -or "$says" -notlike 'agentmd *') { throw 'the new binary does not run' }
        # A running .exe cannot be replaced on Windows, but it can be renamed.
        if (Test-Path -LiteralPath $dest) { Move-Item -LiteralPath $dest -Destination $old -Force }
        Move-Item -LiteralPath $new -Destination $dest
        Write-Host "    agentmd: $says -> $dest"
        try {
            Move-Item -LiteralPath (Join-Path $work $watchExe) -Destination (Join-Path $binDir $watchExe) -Force
            Write-Host "    agentmwatch: $(Join-Path $binDir $watchExe)"
        } catch { Write-Warning "agentmwatch was not placed: $_" }
        return $dest
    } catch {
        if ((Test-Path -LiteralPath $old) -and -not (Test-Path -LiteralPath $dest)) { Move-Item -LiteralPath $old -Destination $dest }
        [Console]::Error.WriteLine("Error: agentmd was not placed: $_. The session hooks run from it; install Go, or check the connection, and run this again.")
        exit 1
    } finally {
        $env:CGO_ENABLED = $cgo
        Remove-Item -LiteralPath $work -Recurse -Force -ErrorAction SilentlyContinue
        Remove-Item -LiteralPath $old -Force -ErrorAction SilentlyContinue
    }
}

# ── install dispatch ────────────────────────────────────────────────────────
# Install customizations into $env:AGENTM_INSTALL_PREFIX (default ~/.claude/).
# Nothing per-project is created: state lives in the vault (V4 #26), and the
# per-project install flow is retired.
$UserInstallPrefix = if ($env:AGENTM_INSTALL_PREFIX) {
    $env:AGENTM_INSTALL_PREFIX
} else {
    Join-Path $HOME '.claude'
}
New-Item -ItemType Directory -Path $UserInstallPrefix -Force | Out-Null
Write-Host "==> installing agentm into: $UserInstallPrefix (version $HarnessVersion)"

$pythonCmd = Get-Command python3 -ErrorAction SilentlyContinue
if (-not $pythonCmd) { $pythonCmd = Get-Command python -ErrorAction SilentlyContinue }
if (-not $pythonCmd) {
    Write-Error 'agentm requires python3 on PATH'
    exit 1
}

$agentmdPath = Install-Agentmd -Prefix $UserInstallPrefix

$installStatePy = Join-Path $HarnessRoot 'lib/install/python/install_state.py'
$installCopyPy = Join-Path $HarnessRoot 'lib/install/python/install_copy.py'

# Copy customizations from this tree into the prefix. There is no source mode
# any more (task 211): an install never links a clone.
# harness/{skills,hooks} each need their own name as the destination's
# top-level dir (install_copy.py relativizes against source_dir).
foreach ($srcSubdir in @('harness/skills', 'harness/hooks')) {
    $srcPath = Join-Path $HarnessRoot $srcSubdir
    if (Test-Path $srcPath) {
        $destPath = Join-Path $UserInstallPrefix (Split-Path -Leaf $srcSubdir)
        & $pythonCmd.Source $installCopyPy $srcPath $destPath *>$null
    }
}
# The adapt-evaluator agent retired with skill discovery (GH #840), and
# nothing copies agents any more. A copy or link an earlier run left would keep
# loading in Claude Code: take it out when it is agentm's (a link into a
# harness/ tree, or a file that names the agent and its pipeline).
$oldAgent = Join-Path $UserInstallPrefix 'agents/adapt-evaluator.md'
$oldItem = Get-Item -LiteralPath $oldAgent -Force -ErrorAction SilentlyContinue
if ($oldItem) {
    if ($oldItem.LinkType) {
        if ("$($oldItem.Target)" -match '[\\/]harness[\\/]agents[\\/]adapt-evaluator\.md$') { Remove-Item -LiteralPath $oldAgent -Force }
    } else {
        $oldBody = Get-Content -LiteralPath $oldAgent -Raw -ErrorAction SilentlyContinue
        if ($oldBody -and $oldBody.Contains('name: adapt-evaluator') -and $oldBody.Contains('adapt_skills.py')) { Remove-Item -LiteralPath $oldAgent -Force }
    }
}
# A hook that retired is no longer copied, but an earlier run's copy would be
# registered again below, and its settings.json entry would keep firing. The
# same goes for the old script of a hook that agentmd runs now.
& $pythonCmd.Source (Join-Path $HarnessRoot 'scripts/retire_hooks.py') $UserInstallPrefix
# adapters/claude-code already nests commands/, skills/, agents/ as its own
# immediate children, so it copies straight into the prefix.
$adaptersPath = Join-Path $HarnessRoot 'adapters/claude-code'
if (Test-Path $adaptersPath) {
    & $pythonCmd.Source $installCopyPy $adaptersPath $UserInstallPrefix *>$null
}
Write-Host '    customizations: copied'

# GH #72: merge installed hooks' settings fragments into settings.json —
# the missing pwsh half of the V4 #39 fix (bash side: install.sh's
# _agentm_merge_user_hook_fragments).
$fragRecordsFile = Join-Path ([System.IO.Path]::GetTempPath()) ("agentm-frag-" + [System.Guid]::NewGuid().ToString('N') + '.json')
Merge-AgentmUserHookFragments -Prefix $UserInstallPrefix -RecordsOutFile $fragRecordsFile -PythonCmd $pythonCmd -AgentmdPath $agentmdPath

# Persist install state (incl. the merged-fragments records for drift detection)
& $pythonCmd.Source $installStatePy 'persist' `
    $UserInstallPrefix `
    '--harness-version' $HarnessVersion `
    '--fragments-file' $fragRecordsFile `
    '--agentmd' $agentmdPath `
    @PersistStateModeArgs | Out-Null
Remove-Item -LiteralPath $fragRecordsFile -Force -ErrorAction SilentlyContinue

# ── v4.5.1 task 4: first-run vault detection ─────────────────────────────
# CI runners + non-Darwin hosts auto-skip (Windows operators currently use
# manual `agentm_config.py --vault-path <path>`; macOS auto-detect on
# PowerShell is deferred — no operator running PowerShell on macOS today).
if ($LocalState) {
    Write-Host "    state_mode: local (repo-local, vault-less); skipping vault detection"
} elseif ($env:CI -eq 'true') {
    Write-Host "    vault prompt: CI detected; skipping (set via agentm_config.py --vault-path if needed)"
} else {
    $configCli = Join-Path $HarnessRoot 'scripts/agentm_config.py'
    $env:AGENTM_INSTALL_PREFIX = $UserInstallPrefix
    $existing = ''
    try {
        $existing = (& $pythonCmd.Source $configCli '--get' 'vault_path' 2>$null | Out-String).Trim()
    } catch { }
    $env:AGENTM_INSTALL_PREFIX = $null
    if ($existing -and -not $ForceVaultPrompt) {
        Write-Host "    vault_path: $existing (use -ForceVaultPrompt to re-select)"
    } else {
        # Cross-platform auto-detect is out of scope for v4.5.1 (locked DC-7,
        # macOS-only). pwsh-on-macOS is rare; pwsh-on-Windows operators set
        # the path manually until a follow-up adds Windows-side detection.
        Write-Host "    vault prompt: pwsh host; auto-detect not yet implemented"
        Write-Host "    set the vault path manually via:"
        Write-Host "      python3 $configCli --vault-path <path-to-your-Obsidian-vault>"
    }
}

# Task 195 — the vault's verify script, as install.sh installs it: the nearest
# `.harness/verify.ps1` above a saved file is what verify-dispatch runs, so
# one at the vault root checks every note saved there, once the vault is on the
# list (`agentmd save-check allow`). A script there that
# isn't AgentM's is left alone. No vault, nothing installed.
if (-not $LocalState) {
    $env:AGENTM_INSTALL_PREFIX = $UserInstallPrefix
    try {
        & $pythonCmd.Source (Join-Path $HarnessRoot 'scripts/vault_note_check.py') '--install' 2>&1 |
            ForEach-Object { Write-Host "    save-time check: $_" }
        if ($LASTEXITCODE -ne 0) {
            Write-Warning "    the vault's save-time check was not installed (continuing)"
        }
    } catch {
        Write-Warning "    the vault's save-time check was not installed (continuing)"
    }
    $env:AGENTM_INSTALL_PREFIX = $null
}

# Antigravity GLOBAL rules (V4 #22 Task 4b) — the user-scope Antigravity
# channel, parity with ~/.claude/. Merge the AgentMemory vault-usage payload
# into ~/.gemini/GEMINI.md (Antigravity's global rules file, applied across
# every workspace) as a managed section so Antigravity picks up the vault
# everywhere without a per-project install. Only when ~/.gemini/ exists (the
# operator runs Antigravity/Gemini). Idempotent; preserves the operator's own
# GEMINI.md. Source = templates/agentmemory-context.md rendered by
# payload_render.py, the one renderer behind every copy; rendering rather than
# copying the rule file lets this machine-local copy carry the configured
# capture address while the tracked rule stays neutral. --gemini-only: an
# install must never dirty the repo's tracked rule.
$geminiDir = Join-Path $HOME '.gemini'
if (Test-Path -LiteralPath $geminiDir -PathType Container) {
    $renderScript = Join-Path $HarnessRoot 'scripts/payload_render.py'
    Write-Host '    Antigravity global rules -> ~/.gemini/GEMINI.md'
    & $pythonCmd.Source $renderScript '--write' '--gemini-only'
    if ($LASTEXITCODE -ne 0) {
        Write-Warning '    failed to merge agentmemory-context into ~/.gemini/GEMINI.md (continuing)'
    }
}
# ── done ────────────────────────────────────────────────────────────────────

Write-Host ''
Write-Host "==> done (agentm $HarnessVersion installed to $UserInstallPrefix)."
Write-Host ''
Write-Host 'Next steps:'
Write-Host '  1. Run /doctor (Claude Code) to verify the install'
Write-Host '  2. Re-run this installer any time to refresh; it is idempotent'
