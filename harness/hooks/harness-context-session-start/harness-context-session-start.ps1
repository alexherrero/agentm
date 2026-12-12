#!/usr/bin/env pwsh
# harness-context-session-start (pwsh twin) — inject the project's
# PLAN.md/progress.md paths into session context on SessionStart. State is
# backend-aware: a project's tasks, <vault>/projects/<slug>/tasks/<name>/, when a
# synced backend is active, else device-local <project_root>/.harness/ (ADR 0020, amends ADR 0018
# DC-1). Mirrors harness-context-session-start.sh. Never blocks boot. V4 #39.

$ErrorActionPreference = 'SilentlyContinue'

function Write-Skip([string]$reason) {
    [Console]::Error.WriteLine("[harness-context] $reason — skipped")
    exit 0
}

$python = (Get-Command python3 -ErrorAction SilentlyContinue) ?? (Get-Command python -ErrorAction SilentlyContinue)
if (-not $python) { Write-Skip "python unavailable" }
$py = $python.Source

# ── Read SessionStart event JSON from stdin; extract cwd (DC-6) ──
$payload = [Console]::In.ReadToEnd()
$eventCwd = ""
if ($payload) {
    try { $eventCwd = ([string](($payload | ConvertFrom-Json).cwd)) } catch { $eventCwd = "" }
}
if (-not $eventCwd) { $eventCwd = (Get-Location).Path }
if (-not (Test-Path -LiteralPath $eventCwd -PathType Container)) { Write-Skip "event cwd not a directory" }

# ── The home directory this hook reads settings from ──
# $HOME (the automatic variable) is populated from the OS user-profile API at
# session startup, not a live read of the HOME env var -- on Windows this is
# USERPROFILE-derived and does NOT follow a HOME env var set on the process
# (confirmed: a subprocess launched with HOME overridden still resolved $HOME
# to the real runner profile). $env:HOME is a direct env-var read on every
# platform, so prefer it; fall back to $HOME for real end-user machines that
# don't set HOME at all (the common case on Windows).
$HomeDir = if ($env:HOME) { $env:HOME } else { $HOME }
# Find agentm the one way every hook does (../lib/locate-agentm.ps1). Not found
# is a quiet skip; an AGENTM_HOME that names no agentm tree is an error.
$agentmRoot = & (Join-Path $PSScriptRoot '../lib/locate-agentm.ps1') | Select-Object -First 1
if ($LASTEXITCODE -eq 2) { exit 1 }
if (-not $agentmRoot) { Write-Skip "harness_memory.py resolver unavailable" }
$resolver = Join-Path $agentmRoot 'scripts/harness_memory.py'

# ── The opening brief owns the plan block once it is registered ──
# Checked BEFORE the plan lookup below: when the brief owns the block, the
# lookup's output is never used, and it is the slowest thing this hook does.
# The opening brief (project-brief-session-start, agentm-vault plan 09) owns the
# plan block once it is registered; see the bash twin.
$briefRegistered = $false
if ($env:AGENTM_PLAN_BLOCK_ONLY -ne '1') {
    foreach ($settings in @((Join-Path $HomeDir '.claude/settings.json'), (Join-Path $eventCwd '.claude/settings.json'), (Join-Path $eventCwd '.claude/settings.local.json'), (Join-Path (Split-Path -Parent $PSScriptRoot) 'hooks.json'))) {
        if ((Test-Path -LiteralPath $settings) -and (Select-String -LiteralPath $settings -SimpleMatch 'project-brief-session-start' -Quiet)) {
            $briefRegistered = $true
            break
        }
    }
}

# ── V5-5: route plan discovery through the bridge (harness_memory.py list-plans) ──
# Output: plan paths (one per line) + "active-binding=<slug>" when binding set.
# Routes through state_dir for V5-6 state_mode compat.
$plansOut = ""
if (-not $briefRegistered) { try {
    Push-Location -LiteralPath $eventCwd
    $rawPlansOut = & $py $resolver list-plans --project-root $eventCwd 2>$null
    # `&` returns a scalar string for single-line output but an array for
    # multi-line output (the common case here: a plan path + an
    # active-binding line). Casting an array via [string] joins elements
    # with $OFS (a single space by default), destroying the newlines the
    # parsing below splits on. @(...) -join "`n" handles both shapes
    # uniformly and preserves line boundaries.
    $plansOut = ((@($rawPlansOut) -join "`n")).Trim()
} catch { $plansOut = "" } finally { Pop-Location -ErrorAction SilentlyContinue } }

$namedPlans = @()
$planPath = ""
$activeBinding = ""
foreach ($line in ($plansOut -split "`n")) {
    $line = $line.Trim()
    if (-not $line) { continue }
    if ($line -like 'active-binding=*') {
        $activeBinding = $line.Substring('active-binding='.Length)
    } elseif ($line -clike '*PLAN.md') {
        $planPath = $line
    } elseif ($line -like '*.md') {
        $namedPlans += $line
    }
}
# progress.md is the sibling of the resolved PLAN.md: co-locate it with whatever
# directory the bridge resolved $planPath into, so the singleton injection reads
# the right log (ADR 0020 — amends the V5-3 device-local hardcode). A singleton
# is only ever a repo-local plan now: on a synced backend every plan is a task.
# Fall back to the device-local path only when no singleton plan was resolved.
if ($planPath) {
    $progressPath = Join-Path (Split-Path -Parent $planPath) "progress.md"
} else {
    $progressPath = Join-Path (Join-Path $eventCwd ".harness") "progress.md"
}

# ── Inject: named-plan mode → singleton (DC-7, locked) → nudge/skip ──
if ($briefRegistered) {
    [Console]::Error.WriteLine("[harness-context] plan block left to project-brief-session-start")
} elseif ($namedPlans.Count -gt 0) {
    # Named-plan mode: surface every PLAN*.md + the .harness/active-plan binding.
    Write-Output "[agentm] Project state for this repo lives in .harness/:"
    Write-Output "Named-plan mode - this repo has more than one active plan:"
    if ($planPath) {
        Write-Output ("  {0,-22} {1}" -f "PLAN.md", $planPath)
    }
    # At most 25 are listed: the host replaces a hook's output over 10,000
    # characters with a preview, and a project with hundreds of task plans would
    # pass that on this list alone. The active plan is named below either way.
    foreach ($pf in ($namedPlans | Select-Object -First 25)) {
        # A task's plan is tasks/<slug>/plan.md (agentm-vault plan 09).
        $pfName = if ($pf -match '[\\/]tasks[\\/]([^\\/]+)[\\/]plan\.md$') { "tasks/$($Matches[1])" } else { Split-Path $pf -Leaf }
        Write-Output ("  {0,-22} {1}" -f $pfName, $pf)
    }
    if ($namedPlans.Count -gt 25) {
        Write-Output ("  ... and {0} more (the active plan is named below)" -f ($namedPlans.Count - 25))
    }
    # Active-plan binding — resolved by list-plans from .harness/active-plan.
    if ($activeBinding) {
        $boundPath = $namedPlans | Where-Object { ((Split-Path $_ -Leaf) -eq "PLAN-$activeBinding.md") -or ($_ -match ('[\\/]tasks[\\/]' + [regex]::Escape($activeBinding) + '[\\/]plan\.md$')) } | Select-Object -First 1
        if ($boundPath) {
            Write-Output "Active plan (.harness/active-plan -> $activeBinding): $boundPath"
        } else {
            Write-Output "Active plan (.harness/active-plan -> $activeBinding): DANGLING - PLAN-$activeBinding.md not found, nor tasks/$activeBinding/plan.md; run doctor."
        }
    }
    Write-Output "Read the plan you own (or the .harness/active-plan one) before /work or /release."
    $slug = Split-Path $eventCwd -Leaf
    [Console]::Error.WriteLine("[harness-context] injected $($namedPlans.Count) named plan(s) for slug=$slug")
} elseif ($planPath -and $progressPath -and (Test-Path -LiteralPath $planPath) -and (Test-Path -LiteralPath $progressPath)) {
    # Singleton path - LOCKED DC-7 4-line block, byte-identical (back-compat).
    Write-Output "[agentm] Project state for this repo lives in .harness/:"
    Write-Output "  PLAN.md:     $planPath"
    Write-Output "  progress.md: $progressPath"
    Write-Output "Read PLAN.md before answering plan-status questions or running /work or /release."
    $slug = Split-Path $eventCwd -Leaf
    [Console]::Error.WriteLine("[harness-context] injected vault paths for slug=$slug")
} else {
    # Unconfigured project? Delegate the nudge decision to project_config.py
    # should-nudge (.git + not registered + no .agentm-no-register + not a
    # harness-source bypass). All logic in testable Python; the hook only emits. V4 #32.
    $pc = Join-Path (Split-Path $resolver -Parent) "project_config.py"
    $nudge = $false
    if (Test-Path -LiteralPath $pc) {
        try {
            Push-Location -LiteralPath $eventCwd
            & $py $pc should-nudge . 2>$null | Out-Null
            if ($LASTEXITCODE -eq 0) { $nudge = $true }
        } catch {
            $nudge = $false
        } finally {
            Pop-Location -ErrorAction SilentlyContinue
        }
    }
    if ($nudge) {
        Write-Output "[agentm] New project — I haven't configured this repo. Say 'configure this project' or run /setup --detect."
        [Console]::Error.WriteLine("[harness-context] configure-nudge emitted for $eventCwd")
    } else {
        [Console]::Error.WriteLine("[harness-context] non-harness cwd or vault paths unresolved — skipped")
    }
}

# ── Observability session brief (autonomy Delivery → the workhorse line) ──
# One VISIBLE line: the latest digest headline + how long ago the last cycle
# ran, or the deadman "no digest in N days — ladder stalled" when the digest
# ladder has gone quiet. Emitted HERE — the same small-output, operator-visible
# surface as the "[agentm] Project state" line above — rather than appended to
# the memory-recall hook's multi-KB always-load dump, which the host collapses
# into a single unread <persisted-output> blob (2026-07-17 visibility fix). The
# script self-resolves the vault + telemetry paths, anti-fatigues itself, and is
# graceful on every edge. It lives next to the digest/park writers it reads.
# The opening brief asking for the plan block alone gets nothing more.
if ($env:AGENTM_PLAN_BLOCK_ONLY -eq '1') { exit 0 }

$sessionBrief = Join-Path (Split-Path $resolver -Parent) "health/session_brief.py"
if (Test-Path -LiteralPath $sessionBrief) {
    try { & $py $sessionBrief 2>$null } catch { }
}
exit 0
