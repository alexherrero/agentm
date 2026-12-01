# memory-automemory-note.ps1 — Windows twin of memory-automemory-note.sh.
#
# A PostToolUse hook on Write, Edit and MultiEdit: a note saved under
# ~/.claude/projects/<folder>/memory/ is recorded for the night's lesson compile
# (task 199). Nothing is filed from here. Every error means "carry on".

try {
    $payload = [Console]::In.ReadToEnd()
} catch {
    exit 0
}
if (-not $payload) { exit 0 }
$norm = $payload -replace '\\\\', '/'
if (-not ($norm -like '*/.claude/projects/*/memory/*')) { exit 0 }

# Find agentm the one way every hook does (../lib/locate-agentm.ps1). Not found
# is a quiet skip; an AGENTM_HOME that names no agentm tree is an error.
$agentmRoot = & (Join-Path $PSScriptRoot '../lib/locate-agentm.ps1') | Select-Object -First 1
if ($LASTEXITCODE -eq 2) { exit 1 }
if (-not $agentmRoot) { exit 0 }
$script = Join-Path $agentmRoot 'harness/skills/memory/scripts/lesson_compile.py'
if (-not (Test-Path -LiteralPath $script)) { exit 0 }

$python = $null
foreach ($name in @('python3', 'python')) {
    $cmd = Get-Command $name -ErrorAction SilentlyContinue
    if ($cmd) { $python = $cmd.Source; break }
}
if (-not $python) { exit 0 }

$env:PYTHONDONTWRITEBYTECODE = '1'
try {
    $payload | & $python $script note-automemory | Out-Null
} catch {}
exit 0
