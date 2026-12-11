#!/usr/bin/env pwsh
# Build, package and anchor the Tbrowser helper (Windows counterpart of
# scripts/tbrowser-build.sh).
#
# Keep this file ASCII-only. Windows PowerShell 5.1 decodes a BOM-less .ps1 with
# the active ANSI code page, so non-ASCII text here breaks parsing outright with
# misleading "unexpected token" errors. ASCII survives every code page.
#
# Why this script exists: the bundle under experiments/cef-browser/target/ is
# git-ignored and is erased by `cargo clean` or disk cleanup. When the main app
# cannot find it, it falls back to a stable copy under the data root -- and that
# copy silently lags behind. A stale copy is exactly what makes a shipped fix
# look like a regression (a build older than the commit that added a feature).
# So every build refreshes that copy and records which revision it came from.
#
# Usage (from anywhere):
#   pwsh -File scripts/tbrowser-build.ps1
#   powershell -ExecutionPolicy Bypass -File scripts/tbrowser-build.ps1
#
# Prerequisites: CMake >= 3.21 and Ninja on PATH (cef-dll-sys generates the CEF
# wrapper with `cmake -G Ninja`). Portable copies under <data-root>/tools are
# picked up automatically.

$ErrorActionPreference = 'Stop'

$repoRoot = Split-Path -Parent $PSScriptRoot
$crateDir = Join-Path $repoRoot 'experiments\cef-browser'
$dataRoot = if ($env:TLB_DATA_ROOT) { $env:TLB_DATA_ROOT } else { Join-Path $env:USERPROFILE '.trilobite-dev' }
$anchorRoot = Join-Path $dataRoot 'browser-cef'
$bundle = Join-Path $crateDir 'target\c0-bundle'
$anchor = Join-Path $anchorRoot 'trilobite-cef-c0'

if (-not (Test-Path (Join-Path $crateDir 'Cargo.toml'))) {
    throw "Missing $crateDir\Cargo.toml"
}

# The main app may be running the helper right now. Replacing its files would
# fail halfway and leave a mixed install of old and new runtime pieces.
$running = @(Get-Process trilobite-cef-c0 -ErrorAction SilentlyContinue)
if ($running.Count -gt 0) {
    $pids = ($running | ForEach-Object { $_.Id }) -join ', '
    throw "Tbrowser is running (PID: $pids). Close the browser window first, then rerun; runtime files are locked while it runs."
}

# Portable toolchain: this machine keeps CMake and Ninja outside PATH.
$tools = Join-Path $dataRoot 'tools'
$extraPaths = @()
if (Test-Path (Join-Path $tools 'ninja')) {
    $extraPaths += (Join-Path $tools 'ninja')
}
if (Test-Path (Join-Path $tools 'cmake')) {
    $cmakeBin = Get-ChildItem -Path (Join-Path $tools 'cmake') -Directory -ErrorAction SilentlyContinue |
        ForEach-Object { Join-Path $_.FullName 'bin' } |
        Where-Object { Test-Path (Join-Path $_ 'cmake.exe') } |
        Select-Object -First 1
    if ($cmakeBin) { $extraPaths += $cmakeBin }
}
if ($extraPaths.Count -gt 0) {
    $env:PATH = (($extraPaths + $env:PATH) -join ';')
}

foreach ($tool in @('cmake', 'ninja')) {
    if (-not (Get-Command $tool -ErrorAction SilentlyContinue)) {
        throw "Missing $tool. cef-dll-sys needs CMake >= 3.21 and Ninja; put portable copies under $tools or add them to PATH."
    }
}

Push-Location $crateDir
try {
    Write-Host '== Building all binaries (skipping this packs a stale browser) =='
    & cargo build --locked --bins
    if ($LASTEXITCODE -ne 0) { throw "cargo build failed (exit $LASTEXITCODE)" }

    Write-Host '== Assembling the install folder =='
    & cargo run --locked --bin cef-c0-bundle
    if ($LASTEXITCODE -ne 0) { throw "cef-c0-bundle failed (exit $LASTEXITCODE)" }
}
finally {
    Pop-Location
}

$exe = Join-Path $bundle 'trilobite-cef-c0.exe'
if (-not (Test-Path $exe)) {
    throw "Bundle is missing trilobite-cef-c0.exe: $bundle"
}

Write-Host '== Syncing the stable copy into the data root =='
New-Item -ItemType Directory -Force -Path $anchorRoot | Out-Null
# /MIR mirrors the folder so files left over from an older build do not survive.
# Robocopy returns 0-7 on success and >= 8 on failure.
& robocopy $bundle $anchor /MIR /NFL /NDL /NJH /NJS /NP | Out-Null
if ($LASTEXITCODE -ge 8) { throw "robocopy failed (exit $LASTEXITCODE)" }

$revision = (& git -C $repoRoot rev-parse HEAD 2>$null)
if (-not $revision) { $revision = 'unknown' }
Set-Content -Path (Join-Path $anchorRoot 'BUILD_REVISION') -Value $revision -Encoding ASCII

Write-Host ''
Write-Host 'Done'
Write-Host "  bundle:   $bundle"
Write-Host "  anchored: $anchor"
Write-Host "  revision: $revision"
Write-Host 'The main app prefers a dev build; the anchored copy is the fallback once that is cleaned.'
