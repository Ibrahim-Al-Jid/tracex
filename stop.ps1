<#
Stops TraceX (PowerShell).
Usage:  .\stop.ps1                 stops and removes containers and the network. Database and uploads are KEPT.
        .\stop.ps1 -DeleteData     ALSO deletes the database and stored uploads (asks you to type DELETE first).
#>
[CmdletBinding()]
param([switch]$DeleteData)
$ErrorActionPreference = "Stop"
Push-Location -LiteralPath $PSScriptRoot
try {
  if (-not (Get-Command docker -ErrorAction SilentlyContinue)) { throw "Docker is missing from PATH." }
  docker compose version *> $null
  if ($LASTEXITCODE -ne 0) { throw "Docker Compose v2 is required." }
  if ($DeleteData) {
    $answer = Read-Host "This permanently deletes the TraceX database and uploaded data. Type DELETE to continue"
    if ($answer -cne "DELETE") { Write-Host "Cancelled. Data kept."; exit 1 }
    docker compose down --volumes --remove-orphans
  } else {
    docker compose down --remove-orphans
  }
  if ($LASTEXITCODE -ne 0) { throw "docker compose down failed." }
  if ($DeleteData) { Write-Host "Stopped. Containers, network and data volumes removed." } else { Write-Host "Stopped. Containers and network removed. Data volumes kept." }
} finally { Pop-Location }
