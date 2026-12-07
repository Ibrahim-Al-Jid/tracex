<#
Starts TraceX on Docker (PowerShell, Windows 10/11 with Docker Desktop running).
Usage:  .\start.ps1
Creates .env with a random session secret the first time. Never overwrites an existing .env. Data volumes are kept.
#>
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
if (-not (Get-Command docker -ErrorAction SilentlyContinue)) { throw "Docker is not installed or not on PATH." }
docker info *> $null
if ($LASTEXITCODE -ne 0) { throw "Docker is installed but not running. Start Docker Desktop and retry." }
docker compose version *> $null
if ($LASTEXITCODE -ne 0) { throw "Docker Compose v2 is missing ('docker compose')." }
if (-not (Test-Path .env)) {
  $bytes = New-Object byte[] 48
  [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
  $secret = [Convert]::ToBase64String($bytes) -replace '[^A-Za-z0-9]', 'x'
  Set-Content -Path .env -Value "TRACEX_SESSION_SECRET=$secret" -Encoding ascii
  Write-Host "Created .env with a new session secret."
}
Write-Host "Building and starting TraceX. The first start builds images and can take a few minutes."
docker compose up --build --detach --wait
if ($LASTEXITCODE -ne 0) { docker compose ps; throw "Start failed. See: docker compose logs" }
Write-Host "TraceX is up: http://localhost:8080  (API health: http://localhost:8080/v1/health)"
