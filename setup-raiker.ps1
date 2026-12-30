# SPDX-License-Identifier: Apache-2.0
# Set up Raiker from a source checkout on Windows.
#
#   .\setup-raiker.ps1            install, or update after `git pull`
#   .\setup-raiker.ps1 --help     the options
#
# This file fetches the uv version named in scripts\toolchain-lock.json, checks
# its SHA-256, and uses it to get Python; scripts\setup_raiker.py does
# everything after that. If PowerShell refuses to run scripts, use:
#   powershell -ExecutionPolicy Bypass -File .\setup-raiker.ps1
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

$root = $PSScriptRoot
$tools = Join-Path $root '.tools'
$lock = Get-Content -Raw -Encoding UTF8 (Join-Path $root 'scripts\toolchain-lock.json') | ConvertFrom-Json

# The registry, not the environment: an emulated x64 shell on ARM reports AMD64.
$machine = (Get-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Control\Session Manager\Environment').PROCESSOR_ARCHITECTURE
if ($machine -eq 'ARM64') { $target = 'win32-arm64'; $triple = 'aarch64' }
else { $target = 'win32-x64'; $triple = 'x86_64' }

$version = $lock.uv.version
$entry = Join-Path $tools "uv-$version-$target"
$uv = Join-Path $entry 'uv.exe'

if (-not (Test-Path -LiteralPath $uv)) {
    $artifact = $lock.uv.artifacts.$target
    Write-Host "Downloading uv $version"
    New-Item -ItemType Directory -Force -Path $tools | Out-Null
    $staging = Join-Path $tools ('.staging-' + [guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Path $staging | Out-Null
    try {
        [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
        $archive = Join-Path $staging 'uv.zip'
        Invoke-WebRequest -UseBasicParsing -Uri $artifact.url -OutFile $archive
        $actual = (Get-FileHash -Algorithm SHA256 -LiteralPath $archive).Hash.ToLowerInvariant()
        if ($actual -ne $artifact.sha256) {
            throw "The uv download does not match its pinned checksum (got $actual). Nothing was installed."
        }
        $tree = Join-Path $staging 'tree'
        Expand-Archive -LiteralPath $archive -DestinationPath $tree
        if (Test-Path -LiteralPath $entry) { Remove-Item -Recurse -Force -LiteralPath $entry }
        Move-Item -LiteralPath $tree -Destination $entry
    } finally {
        Remove-Item -Recurse -Force -LiteralPath $staging -ErrorAction SilentlyContinue
    }
}

# A uv.toml from another folder must not steer this.
$env:UV_NO_CONFIG = '1'
# The full name, or uv may pick an emulated x64 Python on ARM.
$pythonWanted = "cpython-$($lock.python)-windows-$triple-none"
Write-Host "Getting Python $($lock.python)"
& $uv python install --no-bin --no-registry --quiet $pythonWanted
if ($LASTEXITCODE -ne 0) { throw "Could not install Python $($lock.python)." }
$python = & $uv python find --managed-python --no-project $pythonWanted
if ($LASTEXITCODE -ne 0) { throw "Could not find Python $($lock.python) after installing it." }
& $python -I (Join-Path $root 'scripts\setup_raiker.py') --uv $uv @args
exit $LASTEXITCODE
