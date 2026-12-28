# smoke-install-pwsh.ps1 — install agentm machine-wide into a scratch prefix and
# assert the expected tree, the installer boundary, idempotence, and that a
# re-run preserves the operator's own settings.json entries.
#
# Used by tests-windows.yml. Invoked from repo root:
#   pwsh -NoProfile -File scripts/smoke-install-pwsh.ps1
#
# Semantic twin of smoke-install-bash.sh. Exits non-zero on failure.
#
# HERMETIC BY CONSTRUCTION — a scratch HOME as well as a scratch prefix.
# $env:AGENTM_INSTALL_PREFIX redirects only the customizations tree; the
# installer keys its PATH launcher (and, on the bash side, the launchd daemon
# and ~/.gemini/GEMINI.md) off $HOME. Without the fake HOME this suite would
# rewrite the developer's real launcher.
#
# An install always copies (task 211 retired the source mode that symlinked a
# detected clone), so the copy path this suite checks is the only one. It once
# landed harness/{agents,skills,hooks} flat under the prefix instead of nested.

$ErrorActionPreference = 'Stop'
$HarnessRoot = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)

$scratch = Join-Path ([System.IO.Path]::GetTempPath()) ("harness-smoke-" + [System.Guid]::NewGuid().ToString('N'))
$prefix = Join-Path $scratch 'prefix'
$fakeHome = Join-Path $scratch 'home'
New-Item -ItemType Directory -Path $prefix -Force | Out-Null
New-Item -ItemType Directory -Path $fakeHome -Force | Out-Null

$origHome = $env:HOME
$origPrefix = $env:AGENTM_INSTALL_PREFIX
$origCI = $env:CI
$origPath = $env:PATH
$origReleases = $env:AGENTM_RELEASES_URL
# The install builds agentmd; the scratch HOME must not make Go fetch its modules again.
if (Get-Command go -ErrorAction SilentlyContinue) {
    $env:GOMODCACHE = & go env GOMODCACHE
    $env:GOCACHE = & go env GOCACHE
}
$exe = if ($IsWindows) { 'agentmd.exe' } else { 'agentmd' }
$watchExe = if ($IsWindows) { 'agentmwatch.exe' } else { 'agentmwatch' }
$server = $null

function Invoke-Install {
    param([string[]]$InstallArgs = @(), [string]$Into = $prefix)
    $env:HOME = $fakeHome
    $env:AGENTM_INSTALL_PREFIX = $Into
    $env:CI = 'true'
    & pwsh -NoProfile -File (Join-Path $HarnessRoot 'install.ps1') @InstallArgs
    if ($LASTEXITCODE -ne 0) { throw "install.ps1 exited $LASTEXITCODE" }
}

# The binary in $Into runs, says $Version when one is given, and is the one recorded.
function Assert-Agentmd {
    param([string]$Into, [string]$Version = '')
    $bin = Join-Path $Into "bin/$exe"
    if (-not (Test-Path -LiteralPath $bin)) { Write-Host "FAIL: no $bin"; exit 1 }
    $says = & $bin version
    if ($LASTEXITCODE -ne 0) { Write-Host "FAIL: $bin version exited $LASTEXITCODE"; exit 1 }
    if ($Version -and "$says" -notlike "agentmd $Version *") { Write-Host "FAIL: expected agentmd $Version, got: $says"; exit 1 }
    $recorded = (Get-Content -Raw -LiteralPath (Join-Path $Into '.agentm-config.json') | ConvertFrom-Json).agentmd
    if (-not $recorded -or [IO.Path]::GetFullPath($recorded) -ne [IO.Path]::GetFullPath($bin)) {
        Write-Host "FAIL: .agentm-config.json records agentmd as '$recorded', not $bin"; exit 1
    }
    $left = @(Get-ChildItem -LiteralPath (Join-Path $Into 'bin') | Where-Object { $_.Name -notin $exe, $watchExe })
    if ($left.Count) { Write-Host "FAIL: the install left $($left.Name -join ', ') in bin/"; exit 1 }
    $watch = Join-Path $Into "bin/$watchExe"
    if (-not (Test-Path -LiteralPath $watch)) { Write-Host "FAIL: no $watch"; exit 1 }
    $watchSays = & $watch version
    if ($LASTEXITCODE -ne 0 -or ($Version -and "$watchSays" -notlike "agentmwatch $Version *")) { Write-Host "FAIL: $watch version said: $watchSays"; exit 1 }
    Write-Host "    $says"
    Write-Host "    $watchSays"
}

# A release folder holding one Windows archive, whose two binaries say $Version.
function New-Release {
    param([string]$Folder, [string]$Version, [switch]$WrongChecksum)
    $top = "agentm-$Version-windows-amd64"
    $stage = Join-Path $scratch "stage-$Version/$top"
    New-Item -ItemType Directory -Path $stage -Force | Out-Null
    & go -C (Join-Path $HarnessRoot 'daemon') build -ldflags "-X main.version=v$Version" -o (Join-Path $stage $exe) ./cmd/agentmd
    if ($LASTEXITCODE -ne 0) { throw 'the release binary did not build' }
    & go -C (Join-Path $HarnessRoot 'daemon') build -ldflags "-X main.version=v$Version" -o (Join-Path $stage $watchExe) ./cmd/agentmwatch
    if ($LASTEXITCODE -ne 0) { throw 'the release watcher did not build' }
    $zip = Join-Path $scratch "$top.zip"
    Compress-Archive -Path $stage -DestinationPath $zip
    $sum = if ($WrongChecksum) { '0' * 64 } else { (Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash.ToLower() }
    # The installer asks for its checkout's tag, or for the latest when there is none.
    $tag = & git -C $HarnessRoot describe --tags --abbrev=0 2>$null
    foreach ($at in @('latest/download') + @(if ($tag) { "download/$tag" })) {
        $dir = Join-Path $Folder $at
        New-Item -ItemType Directory -Path $dir -Force | Out-Null
        Copy-Item -LiteralPath $zip -Destination $dir
        "$sum  $top.zip`n" | Set-Content -NoNewline -LiteralPath (Join-Path $dir 'SHA256SUMS.txt')
    }
}

try {
    Write-Host "==> fresh install into $prefix"
    Invoke-Install | Out-File (Join-Path $scratch 'install.log')

    $fail = $false

    # ── the install copied, and recorded no clone (task 211) ───
    $configPath = Join-Path $prefix '.agentm-config.json'
    if (-not (Test-Path -LiteralPath $configPath)) {
        Write-Host 'FAIL: install did not write .agentm-config.json'
        $fail = $true
    } else {
        $config = Get-Content -Raw -LiteralPath $configPath | ConvertFrom-Json
        if ($config.mode -ne 'release') {
            Write-Host "FAIL: .agentm-config.json mode is not 'release': $($config.mode)"
            $fail = $true
        }
        foreach ($k in @('source_clones', 'installer_source')) {
            if ($config.PSObject.Properties.Name -contains $k) { Write-Host "FAIL: .agentm-config.json records a clone ($k)"; $fail = $true }
        }
    }

    # ── expected files: the machine-wide tree ──────────────────────────────
    $expected = @(
        '.agentm-config.json'
        'settings.json'
        'skills/doctor/SKILL.md'
        'skills/memory/SKILL.md'
        'skills/console/SKILL.md'
        'hooks/harness-context-session-start/hook.md'
        'hooks/memory-recall-prompt-submit/hook.md'
        "bin/$exe"
        'hooks/memory-recall-session-start/hook.md'
        'hooks/memory-reflect-stop/hook.md'
        'hooks/verify-dispatch/hook.md'
        'hooks/compaction-marker/hook.md'
        'hooks/compaction-reanchor/hook.md'
        'hooks/project-brief-session-start/hook.md'
        'hooks/vault-worktree-guard/hook.md'
        'hooks/read-only-sessions/hook.md'
        'hooks/memory-automemory-note/hook.md'
    )
    foreach ($p in $expected) {
        if (-not (Test-Path -LiteralPath (Join-Path $prefix $p))) {
            Write-Host "MISSING: $p"
            $fail = $true
        }
    }

    # A hook that agentmd runs keeps no script (task 214).
    foreach ($name in @('memory-recall-session-start', 'memory-recall-prompt-submit', 'harness-context-session-start',
                        'compaction-marker', 'compaction-reanchor', 'project-brief-session-start',
                        'vault-worktree-guard', 'verify-dispatch', 'memory-reflect-stop', 'memory-automemory-note', 'read-only-sessions')) {
        foreach ($ext in @('sh', 'ps1')) {
            if (Test-Path -LiteralPath (Join-Path $prefix "hooks/$name/$name.$ext")) {
                Write-Host "FAIL: $name still installs its .$ext"
                $fail = $true
            }
        }
    }

    # ── installer boundary: this repo's own tooling must NOT leak ──────────
    $leaks = @(
        '.github/workflows/tests-linux.yml'
        '.github/workflows/tests-mac.yml'
        '.github/workflows/tests-windows.yml'
        'scripts/smoke-install-bash.sh'
        'scripts/smoke-install-pwsh.ps1'
        'scripts/check-parity.sh'
        'scripts/validate-adapters.py'
        'scripts/check-references.py'
        'scripts/check-integrity-bash.sh'
        'scripts/check-integrity-pwsh.ps1'
        'wiki/Home.md'
    )
    foreach ($p in $leaks) {
        if (Test-Path -LiteralPath (Join-Path $prefix $p)) {
            Write-Host "LEAK: $p should not be in the install prefix (installer boundary)"
            $fail = $true
        }
    }

    # ── the per-project install is really gone ─────────────────────────────
    # Every one of these was produced by the retired -Scope project path.
    # Finding any means a project-scope code path survived the collapse.
    $retiredProjectArtifacts = @(
        '.harness/PLAN.md'
        '.harness/features.json'
        '.harness/progress.md'
        '.harness/init.sh'
        '.harness/.version'
        '.harness/verify.ps1'
        '.harness/hooks/precompact.ps1'
        '.harness/hooks/session-start-compact.ps1'
        '.claude/settings.json'
        '.agents/rules/harness.md'
        '.gemini/settings.json'
        'AGENTS.md'
        'CLAUDE.md'
    )
    foreach ($p in $retiredProjectArtifacts) {
        foreach ($root in @($prefix, $fakeHome)) {
            if (Test-Path -LiteralPath (Join-Path $root $p)) {
                Write-Host "PROJECT-SCOPE LEAK: $root/$p — the per-project install is retired"
                $fail = $true
            }
        }
    }

    # ── V5 dev-loop slim: phase commands + review sub-agents must NOT install ─
    $slimmed = @(
        'commands/plan.md'
        'commands/work.md'
        'commands/review.md'
        'commands/release.md'
        'commands/setup.md'
        'commands/bugfix.md'
        'agents/explorer.md'
        'agents/adversarial-reviewer.md'
        'agents/adversarial-reviewer-cross.md'
        'skills/explorer/SKILL.md'
    )
    foreach ($p in $slimmed) {
        if (Test-Path -LiteralPath (Join-Path $prefix $p)) {
            Write-Host "SLIM-LEAK: $p should NOT install after the V5 dev-loop slim"
            $fail = $true
        }
    }

    # ── settings.json: valid JSON, all hook events stored as arrays ────────
    $settingsPath = Join-Path $prefix 'settings.json'
    if (-not (Test-Path -LiteralPath $settingsPath)) {
        Write-Host 'FAIL: settings.json was never created'
        $fail = $true
    } else {
        $settings = Get-Content -Raw -LiteralPath $settingsPath | ConvertFrom-Json
        if (-not $settings.hooks) {
            Write-Host 'FAIL: hooks missing'
            $fail = $true
        } else {
            foreach ($evt in $settings.hooks.PSObject.Properties.Name) {
                $v = $settings.hooks.$evt
                if ($v -isnot [System.Array]) {
                    Write-Host "FAIL: hooks.$evt is not an array (got $($v.GetType().Name))"
                    $fail = $true
                } elseif ($v.Count -lt 1) {
                    Write-Host "FAIL: hooks.$evt is empty"
                    $fail = $true
                }
            }
            Write-Host "    settings.json OK ($($settings.hooks.PSObject.Properties.Name.Count) events)"
        }
    }

    # ── every installed hook's fragment actually merged ────────────────────
    # Installing hook dirs is not enough: each hook's settings-fragment-pwsh.json
    # must be merged into <prefix>/settings.json, absolutized to the installed
    # script. Dropping the dirs without merging is the bug GH #72 fixed on this
    # side, and it is silent — the hooks simply never fire. This assertion was
    # deferred when the pwsh merge did not yet exist; it does now.
    if (Test-Path -LiteralPath $settingsPath) {
        $settings = Get-Content -Raw -LiteralPath $settingsPath | ConvertFrom-Json
        $commands = @()
        foreach ($evt in $settings.hooks.PSObject.Properties.Name) {
            foreach ($entry in $settings.hooks.$evt) {
                foreach ($h in $entry.hooks) { $commands += $h.command }
            }
        }
        $moved = @('session-start', 'prompt-submit', 'harness-context', 'compaction-marker', 'compaction-reanchor', 'project-brief', 'vault-worktree-guard', 'verify-dispatch', 'reflect-stop', 'automemory-note', 'read-only-sessions')
        $missing = @($moved | Where-Object { $name = $_; @($commands | Where-Object { $_ -like "*/bin/$exe hook $name" }).Count -ne $(if ($name -eq 'read-only-sessions') { 3 } else { 1 }) })
        if ($missing.Count -gt 0) {
            Write-Host "FAIL: settings.json has no merged fragment for: $($missing -join ', ')"
            $fail = $true
        } else {
            Write-Host "    settings.json: all $($moved.Count) hook fragments merged"
        }
    }

    if ($fail) {
        Write-Host 'FAIL: expected-files / boundary / settings.json assertions failed'
        exit 1
    }

    # ── post-install integrity ─────────────────────────────────────────────
    Write-Host '==> post-install integrity'
    & pwsh -NoProfile -File (Join-Path $HarnessRoot 'scripts/check-integrity-pwsh.ps1') $prefix
    if ($LASTEXITCODE -ne 0) {
        Write-Host 'FAIL: check-integrity-pwsh failed'
        exit 1
    }

    # ── agentmd: built here, or taken from the release ─────────────────────
    Write-Host '==> agentmd is placed, runs and is recorded'
    Assert-Agentmd -Into $prefix
    if ($IsWindows) {
        Write-Host '==> with no Go, the released agentmd.exe is placed'
        $releases = Join-Path $scratch 'releases'
        New-Release -Folder $releases -Version '9.9.9'
        $listener = [Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback, 0)
        $listener.Start(); $port = $listener.LocalEndpoint.Port; $listener.Stop()
        $server = Start-Process -PassThru -FilePath (Get-Command python).Source `
            -ArgumentList '-m', 'http.server', $port, '--bind', '127.0.0.1', '--directory', "`"$releases`"" `
            -RedirectStandardOutput (Join-Path $scratch 'server.out') -RedirectStandardError (Join-Path $scratch 'server.err')
        $env:AGENTM_RELEASES_URL = "http://127.0.0.1:$port"
        foreach ($try in 1..60) {
            try { [Net.Sockets.TcpClient]::new('127.0.0.1', $port).Dispose(); break }
            catch { if ($try -eq 60) { throw "the release server never answered: $_" }; Start-Sleep -Milliseconds 500 }
        }
        $noGo = ($origPath -split ';' | Where-Object { $_ -and -not (Test-Path -LiteralPath (Join-Path $_ 'go.exe')) }) -join ';'
        # An empty prefix: nothing an earlier run placed can stand in for the download.
        $released = Join-Path $scratch 'released-prefix'
        $env:PATH = $noGo
        Invoke-Install -Into $released | Out-File (Join-Path $scratch 'released.log')
        Assert-Agentmd -Into $released -Version 'v9.9.9'

        Write-Host '==> a wrong checksum stops the install and leaves the binary that was there'
        $env:PATH = $origPath
        Remove-Item -Recurse -Force -LiteralPath (Join-Path $releases 'latest'), (Join-Path $releases 'download') -ErrorAction SilentlyContinue
        New-Release -Folder $releases -Version '9.9.8' -WrongChecksum
        $env:PATH = $noGo
        $env:HOME = $fakeHome; $env:AGENTM_INSTALL_PREFIX = $released; $env:CI = 'true'
        $said = & pwsh -NoProfile -File (Join-Path $HarnessRoot 'install.ps1') 2>&1 | Out-String
        if ($LASTEXITCODE -ne 1) { Write-Host "FAIL: the install went on without agentmd (exit $LASTEXITCODE): $said"; exit 1 }
        if ($said -notlike '*does not match its checksum*') { Write-Host "FAIL: the bad checksum was not named: $said"; exit 1 }
        Assert-Agentmd -Into $released -Version 'v9.9.9'
        $env:PATH = $origPath
        if ($origReleases) { $env:AGENTM_RELEASES_URL = $origReleases } else { Remove-Item Env:\AGENTM_RELEASES_URL }
    }

    # ── a re-run is idempotent, and preserves what the operator owns ───────
    # The retired -Update flag used to carry this contract for cp_user files.
    # The machine-wide equivalent is settings.json: a refresh must merge without
    # duplicating its own entries and without dropping entries the operator
    # added by hand. Same intent, current contract.
    Write-Host '==> re-run is idempotent + preserves operator-authored settings'
    $settings = Get-Content -Raw -LiteralPath $settingsPath | ConvertFrom-Json
    $marker = [PSCustomObject]@{
        matcher = '.*'
        hooks   = @([PSCustomObject]@{ type = 'command'; command = 'pwsh -NoProfile -File C:/operator/authored/marker.ps1' })
    }
    if ($settings.hooks.PSObject.Properties.Name -contains 'Stop') {
        $settings.hooks.Stop = @($settings.hooks.Stop) + $marker
    } else {
        $settings.hooks | Add-Member -NotePropertyName 'Stop' -NotePropertyValue @($marker)
    }
    ($settings | ConvertTo-Json -Depth 10) | Set-Content -LiteralPath $settingsPath

    $before = 0
    foreach ($evt in $settings.hooks.PSObject.Properties.Name) {
        foreach ($entry in $settings.hooks.$evt) { $before += @($entry.hooks).Count }
    }

    # An install from before the hook moved into agentmd: its script, and the
    # entry that ran it. The refresh takes both out, or the hook would run twice.
    $oldHook = Join-Path $prefix 'hooks/memory-recall-session-start/memory-recall-session-start.ps1'
    'exit 0' | Set-Content -LiteralPath $oldHook
    $old = [PSCustomObject]@{ matcher = '.*'; hooks = @([PSCustomObject]@{ type = 'command'; command = "pwsh -NoProfile -File $oldHook"; timeout = 5 }) }
    $settings.hooks.SessionStart = @($settings.hooks.SessionStart) + $old
    ($settings | ConvertTo-Json -Depth 10) | Set-Content -LiteralPath $settingsPath

    Invoke-Install | Out-File (Join-Path $scratch 'rerun.log')
    if ((Test-Path -LiteralPath $oldHook) -or (Select-String -LiteralPath $settingsPath -SimpleMatch 'memory-recall-session-start.ps1' -Quiet)) {
        Write-Host 'FAIL: a refresh left the old session-start script or its settings.json entry'
        exit 1
    }

    $after = Get-Content -Raw -LiteralPath $settingsPath | ConvertFrom-Json
    $afterCommands = @()
    foreach ($evt in $after.hooks.PSObject.Properties.Name) {
        foreach ($entry in $after.hooks.$evt) {
            foreach ($h in $entry.hooks) { $afterCommands += $h.command }
        }
    }
    if (-not ($afterCommands | Where-Object { $_ -like '*C:/operator/authored/marker.ps1*' })) {
        Write-Host 'FAIL: re-run dropped an operator-authored settings.json hook'
        exit 1
    }
    if ($afterCommands.Count -ne $before) {
        Write-Host "FAIL: re-run changed the hook count $before -> $($afterCommands.Count) (a refresh must not duplicate its own entries)"
        exit 1
    }
    Write-Host "    re-run idempotent ($($afterCommands.Count) hook commands, operator entry intact)"

    # ── -LocalState: first-class repo-local (vault-less) mode ──────────────
    # Hardening I #44 task 4. The state-mode axis is orthogonal to install
    # scope and survives it intact.
    Write-Host '==> -LocalState writes state_mode:local + state lands repo-local'
    $localPrefix = Join-Path $scratch 'local-prefix'
    $localProject = Join-Path $scratch 'local-project'
    New-Item -ItemType Directory -Path $localPrefix -Force | Out-Null
    New-Item -ItemType Directory -Path (Join-Path $localProject '.harness') -Force | Out-Null

    $env:AGENTM_INSTALL_PREFIX = $localPrefix
    & pwsh -NoProfile -File (Join-Path $HarnessRoot 'install.ps1') -LocalState | Out-File (Join-Path $scratch 'local.log')
    if ($LASTEXITCODE -ne 0) { Write-Host 'FAIL: -LocalState install failed'; exit 1 }

    $localConfig = Get-Content -Raw -LiteralPath (Join-Path $localPrefix '.agentm-config.json') | ConvertFrom-Json
    if ($localConfig.state_mode -ne 'local') {
        Write-Host "FAIL: state_mode not 'local': $($localConfig.state_mode)"
        exit 1
    }
    Write-Host '    state_mode:local OK'

    '{"vault_project": "smokedemo"}' | Set-Content -LiteralPath (Join-Path $localProject '.harness/project.json')
    $py = Get-Command python3 -ErrorAction SilentlyContinue
    if (-not $py) { $py = Get-Command python -ErrorAction SilentlyContinue }
    if ($py) {
        $prevVault = $env:MEMORY_VAULT_PATH
        $prevRoot = $env:MEMORY_ROOT
        Remove-Item Env:\MEMORY_VAULT_PATH -ErrorAction SilentlyContinue
        Remove-Item Env:\MEMORY_ROOT -ErrorAction SilentlyContinue
        try {
            # A project with no vault keeps its plan pair in the repo's .harness/:
            # the resolver names it there, and a progress append lands there.
            $pair = & $py.Source (Join-Path $HarnessRoot 'scripts/harness_memory.py') `
                resolve-active-plan --project-root $localProject
            $planPath = ("$pair" -split "`t")[0]
            if ([IO.Path]::GetFullPath($planPath) -ne [IO.Path]::GetFullPath((Join-Path $localProject '.harness/PLAN.md'))) {
                Write-Host "FAIL: -LocalState resolve-active-plan did not name .harness/PLAN.md: got '$pair'"
                exit 1
            }
            $log = Join-Path $localProject '.harness/progress.md'
            [IO.File]::WriteAllText($log, "# smoke log`n")
            'appended' | & $py.Source (Join-Path $HarnessRoot 'scripts/harness_memory.py') `
                append-progress --project-root $localProject | Out-Null
            $got = [IO.File]::ReadAllText($log) -replace "`r`n", "`n"
            if ($got.TrimEnd() -ne "# smoke log`nappended") {
                Write-Host "FAIL: -LocalState append-progress round-trip mismatch: got '$got'"
                exit 1
            }
            Write-Host '    repo-local resolve + append round-trip OK'
        } finally {
            if ($prevVault) { $env:MEMORY_VAULT_PATH = $prevVault }
            if ($prevRoot) { $env:MEMORY_ROOT = $prevRoot }
        }
    }

    # ── retired parameters fail rather than being ignored ──────────────────
    # PowerShell rejects unknown named parameters at bind time, so this asserts
    # the parameters really were removed rather than quietly accepted.
    Write-Host '==> retired parameters are rejected'
    $env:AGENTM_INSTALL_PREFIX = $prefix
    foreach ($p in @('-Scope', '-Update', '-Hooks')) {
        & pwsh -NoProfile -File (Join-Path $HarnessRoot 'install.ps1') $p 2>&1 | Out-Null
        if ($LASTEXITCODE -eq 0) {
            Write-Host "FAIL: $p was accepted — retired parameters must fail, not no-op"
            exit 1
        }
    }
    Write-Host '    -Scope / -Update / -Hooks all rejected'

    Write-Host '==> smoke-install-pwsh: OK'
} finally {
    if ($server) { Stop-Process -Id $server.Id -Force -ErrorAction SilentlyContinue }
    $env:PATH = $origPath
    if ($origReleases) { $env:AGENTM_RELEASES_URL = $origReleases } else { Remove-Item Env:\AGENTM_RELEASES_URL -ErrorAction SilentlyContinue }
    if ($origHome) { $env:HOME = $origHome } else { Remove-Item Env:\HOME -ErrorAction SilentlyContinue }
    if ($origPrefix) { $env:AGENTM_INSTALL_PREFIX = $origPrefix } else { Remove-Item Env:\AGENTM_INSTALL_PREFIX -ErrorAction SilentlyContinue }
    if ($origCI) { $env:CI = $origCI } else { Remove-Item Env:\CI -ErrorAction SilentlyContinue }
    Remove-Item -Recurse -Force -LiteralPath $scratch -ErrorAction SilentlyContinue
}
