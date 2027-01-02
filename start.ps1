<#
Starts TraceX on Docker (PowerShell, Windows 10/11 with Docker Desktop running).
Usage:  .\start.ps1
Creates .env with a random session secret the first time. Never overwrites an existing .env. Data volumes are kept.
#>
[CmdletBinding()]
param()
$ErrorActionPreference = "Stop"
Push-Location -LiteralPath $PSScriptRoot
try {
  if (-not (Get-Command docker -ErrorAction SilentlyContinue)) { throw "Docker is not installed or not on PATH." }
  docker info *> $null
  if ($LASTEXITCODE -ne 0) { throw "Docker is installed but not running. Start Docker Desktop and retry." }
  docker compose version *> $null
  if ($LASTEXITCODE -ne 0) { throw "Docker Compose v2 is missing ('docker compose')." }
  if (-not (Test-Path -LiteralPath .env) -and -not $env:TRACEX_SESSION_SECRET) {
    $bytes = New-Object byte[] 32
    $rng = [Security.Cryptography.RandomNumberGenerator]::Create()
    try { $rng.GetBytes($bytes) } finally { $rng.Dispose() }
    $secret = [BitConverter]::ToString($bytes).Replace("-", "").ToLowerInvariant()
    $file = [IO.File]::Open((Join-Path $PSScriptRoot '.env'), 'CreateNew', 'Write', 'None')
    try {
      $line = [Text.Encoding]::ASCII.GetBytes("TRACEX_SESSION_SECRET=$secret`n")
      $file.Write($line, 0, $line.Length)
    } finally { $file.Dispose() }
    Write-Host "Created .env with a new session secret."
  }
  docker compose config --quiet
  if ($LASTEXITCODE -ne 0) { throw "Invalid Compose configuration. Check .env and TRACEX_SESSION_SECRET." }
  Write-Host "Building and starting TraceX. The first start builds images and can take a few minutes."
  docker compose up --build --detach --wait
  if ($LASTEXITCODE -ne 0) { docker compose ps; throw "Start failed. See: docker compose logs" }
  Write-Host "TraceX is up: http://localhost:8080  (API health: http://localhost:8080/v1/health)"
} finally { Pop-Location }
