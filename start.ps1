# Start callclerk on Windows (Docker Desktop). Run:  powershell -ExecutionPolicy Bypass -File .\start.ps1
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
New-Item -ItemType Directory -Force -Path data | Out-Null
docker compose up -d --build
Write-Host ""
$port = if ($env:CONSOLE_PORT) { $env:CONSOLE_PORT } else { "8088" }
Write-Host "callclerk is starting. Open: http://localhost:$port"
Start-Sleep -Seconds 8
if (Test-Path data\setup-code.txt) { Write-Host ("First-time setup code: " + (Get-Content data\setup-code.txt)) }
