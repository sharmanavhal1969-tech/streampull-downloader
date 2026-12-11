$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
Write-Host "Starting StreamPull at http://127.0.0.1:8765 ..." -ForegroundColor Cyan
python server.py
