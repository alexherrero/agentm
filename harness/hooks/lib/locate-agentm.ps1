# locate-agentm.ps1 — print the agentm tree that runtime code should use.
# PowerShell twin of locate-agentm.sh, which states the rule and its reasons.
#
# Exit 0 with the path; 1, silent, when agentm is not found; 2 with a message on
# stderr when AGENTM_HOME is set and is not an agentm tree.

function Test-AgentmTree([string]$root) {
    return [bool]($root -and (Test-Path -LiteralPath (Join-Path $root 'scripts/harness_memory.py') -PathType Leaf))
}

if ($env:AGENTM_HOME) {
    if (Test-AgentmTree $env:AGENTM_HOME) { Write-Output $env:AGENTM_HOME.TrimEnd('/', '\'); exit 0 }
    [Console]::Error.WriteLine("agentm: AGENTM_HOME is set to $($env:AGENTM_HOME), which is not an agentm tree; unset it or point it at one")
    exit 2
}

# $env:HOME first: $HOME comes from the user profile and ignores an override.
$homeDir = if ($env:HOME) { $env:HOME } else { $HOME }
$current = Join-Path $homeDir '.local/share/agentm/current'
if (Test-AgentmTree $current) { Write-Output $current; exit 0 }

exit 1
