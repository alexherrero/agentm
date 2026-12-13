# memory-reflect-idle — retire the old session markers (Windows / pwsh).
# Mirrors memory-reflect-idle.sh: mining moved to the night (lesson_compile.py,
# task 199), so the orphan sweep is gone and any .harness/session-id-* marker
# left behind is deleted. The idle chain (skill discovery) it also launched
# retired on 2026-12-12 (GH #840).
#
# See hook.md in this directory for full documentation.

# NOTE: no `$ErrorActionPreference = 'Stop'` — graceful-skip pattern.

# ── Retired markers (task 199) ─────────────────────────────────────────────
# Nothing writes or reads a session marker any more; a marker was a pointer to a
# transcript, so deleting one loses nothing.
if (Test-Path ".harness") {
    $old = @(Get-ChildItem -LiteralPath ".harness" -Filter 'session-id-*' -ErrorAction SilentlyContinue |
             Where-Object { $_.Name -match '\.(start|reflected)$' })
    foreach ($m in $old) {
        try { Remove-Item -LiteralPath $m.FullName -Force -ErrorAction Stop } catch {}
    }
    if ($old.Count -gt 0) {
        [Console]::Error.WriteLine("[memory-reflect-idle] cleared $($old.Count) retired session markers")
    }
}

exit 0
