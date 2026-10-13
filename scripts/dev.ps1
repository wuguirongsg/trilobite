<#
.SYNOPSIS
    Repair the known host-sandbox artefacts and start the Trilobite dev build.

.DESCRIPTION
    A confined agent session (DSH/Codex) labels its workspace with an inheritable
    Low mandatory integrity label, and Windows propagates that label to everything
    already inside the tree -- including sidecar\.venv\Scripts\python.exe and any
    binary previously built into target\. Windows starts a process from a
    Low-labelled image at Low integrity, so the app and its sidecar cannot write
    normal user objects such as the data root (~/.trilobite-dev). Symptoms:
    "attempt to write a readonly database" during setup, and a sidecar that never
    becomes healthy.

    This script performs the whole repair in one run, then launches the app:
      1. builds outside the repository, so new artefacts never inherit the label;
      2. relabels the sidecar launcher .exe files Low -> Medium (idempotent);
      3. checks that the sidecar source still imports cleanly, so a code error is
         told apart from a label problem before the app starts;
      4. starts `tauri dev`;
      5. after exit, prints the sidecar log tail so the next step needs no digging.

    ASCII-only on purpose: Windows PowerShell 5.1 reads a BOM-less .ps1 file with
    the system ANSI code page (cp936 here), which corrupts non-ASCII literals and
    can even break parsing.

.PARAMETER TargetDir
    Cargo output directory. Must be outside the repository. Defaults to
    %LOCALAPPDATA%\trilobite-cargo-target.

.PARAMETER Watch
    Use plain `tauri dev` instead of the no-watch command recorded in
    scripts/<startup-command>.txt.

.PARAMETER NoRepair
    Skip step 2 (integrity label repair) and only build, check and launch.

.EXAMPLE
    powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\dev.ps1
.EXAMPLE
    .\scripts\dev.ps1 -Watch
.EXAMPLE
    .\scripts\dev.ps1 -NoRepair
#>
[CmdletBinding()]
param(
    [string]$TargetDir = (Join-Path $env:LOCALAPPDATA 'trilobite-cargo-target'),
    [switch]$Watch,
    [switch]$NoRepair
)

$ErrorActionPreference = 'Stop'

function Write-Step {
    param([string]$Text)
    Write-Host ''
    Write-Host "== $Text" -ForegroundColor Cyan
}

# --- 1. locate the repository ------------------------------------------------
$repo = Split-Path -Parent $PSScriptRoot
if (-not $repo) { throw 'Cannot locate the repository root.' }
$repoFull = [System.IO.Path]::GetFullPath($repo)

# --- 2. keep Cargo output outside the labelled tree --------------------------
Write-Step 'Cargo output location'
$targetFull = [System.IO.Path]::GetFullPath($TargetDir)
$repoPrefix = $repoFull + [System.IO.Path]::DirectorySeparatorChar
if ($targetFull.StartsWith($repoPrefix, [System.StringComparison]::OrdinalIgnoreCase)) {
    throw "TargetDir must be outside the repository: $TargetDir"
}

New-Item -ItemType Directory -Force -Path $TargetDir | Out-Null
$writeProbe = Join-Path $TargetDir '.write-probe'
try {
    Set-Content -Path $writeProbe -Value 'ok' -ErrorAction Stop
    Remove-Item -Path $writeProbe -Force -ErrorAction Stop
} catch {
    $message = "Cannot write to $TargetDir`n$($_.Exception.Message)`n" +
        'If you are running this from a confined agent session, use a normal (or elevated) terminal instead.'
    throw $message
}
$env:CARGO_TARGET_DIR = $TargetDir
Write-Host "CARGO_TARGET_DIR=$TargetDir"

# --- 3. the sidecar interpreter must not be Low-labelled ---------------------
$venvScripts = Join-Path $repo 'sidecar\.venv\Scripts'
$python = Join-Path $venvScripts 'python.exe'

Write-Step 'Sidecar interpreter integrity label'
if (-not (Test-Path -Path $python)) {
    Write-Warning "Not found: $python (the app will fall back to another interpreter)"
} elseif ($NoRepair) {
    Write-Host 'Skipped (-NoRepair).'
} else {
    # The launcher .exe files plus the browser drivers the sidecar spawns itself.
    $candidates = @()
    $candidates += @(Get-ChildItem -Path $venvScripts -Filter '*.exe' -ErrorAction SilentlyContinue)
    foreach ($driver in 'playwright\driver\node.exe', 'patchright\driver\node.exe') {
        $candidate = Join-Path $repo ("sidecar\.venv\Lib\site-packages\" + $driver)
        if (Test-Path -Path $candidate) { $candidates += @(Get-Item -Path $candidate) }
    }

    if ($candidates.Count -eq 0) { Write-Host "No executable found under $venvScripts" }
    foreach ($exe in $candidates) {
        $before = (& icacls $exe.FullName 2>&1 | Out-String)
        if ($before -notmatch 'Low Mandatory Level') {
            Write-Host ("OK       {0}" -f $exe.Name)
            continue
        }
        Write-Host ("RELABEL  {0}  Low -> Medium" -f $exe.Name)
        & icacls $exe.FullName /setintegritylevel Medium | Out-Null
        if ($LASTEXITCODE -ne 0) {
            Write-Warning ("icacls failed for {0}; changing an integrity label needs an elevated window." -f $exe.Name)
            continue
        }
        $after = (& icacls $exe.FullName 2>&1 | Out-String)
        if ($after -match 'Low Mandatory Level') {
            Write-Warning ("Still Low after relabel: {0}" -f $exe.Name)
        } else {
            Write-Host ("VERIFIED {0}" -f $exe.Name)
        }
    }
}

# --- 4. the sidecar source must import cleanly -------------------------------
Write-Step 'Sidecar import check'
if (-not (Test-Path -Path $python)) {
    Write-Host 'Skipped: interpreter not found.'
} else {
    $probeCode = 'import tlb_agent.tools.advanced, tlb_agent.agents.research_agent, ' +
        'tlb_agent.tools.project_tools, tlb_agent.core.workspace_context; print("imports ok")'
    Push-Location (Join-Path $repo 'sidecar')
    try {
        $importOut = (& $python -c $probeCode 2>&1 | Out-String)
        $importOk = ($LASTEXITCODE -eq 0)
    } finally {
        Pop-Location
    }
    if ($importOk) {
        Write-Host 'imports ok'
    } else {
        Write-Host $importOut
        throw 'The sidecar source failed to import. Fix the traceback above before starting the app.'
    }
}

# --- 5. launch ---------------------------------------------------------------
Write-Step 'Starting the app'
$tauriArgs = @('tauri', 'dev')
if ($Watch) {
    Write-Host 'Mode: tauri dev'
} else {
    $tauriArgs += @('--no-watch', '--config', 'src-tauri/tauri.no-watch.conf.json')
    Write-Host 'Mode: tauri dev --no-watch --config src-tauri/tauri.no-watch.conf.json'
}

Push-Location $repo
try {
    & pnpm @tauriArgs
} finally {
    Pop-Location
}

# --- 6. leave the sidecar log on screen --------------------------------------
if ($env:TRILOBITE_DATA_DIR) {
    $dataRoot = $env:TRILOBITE_DATA_DIR
} else {
    $dataRoot = Join-Path $env:USERPROFILE '.trilobite-dev'
}

Write-Step 'Sidecar log tail'
$sidecarLog = Join-Path $dataRoot 'logs\sidecar\process.log'
if (Test-Path -Path $sidecarLog) {
    Write-Host $sidecarLog
    Get-Content -Path $sidecarLog -Tail 40
} else {
    Write-Host "Not found: $sidecarLog"
    Write-Host 'The sidecar could not even create its log file; that points at the data root being unwritable.'
}
Write-Host ''
Write-Host ("Host logs: {0}" -f (Join-Path $dataRoot 'logs\host'))
