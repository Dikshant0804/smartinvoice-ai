# One-command local start (Windows PowerShell). Installs on first run, then serves the app on http://localhost:8000
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$py = "$root\backend\.venv\Scripts\python.exe"
if (-not (Test-Path $py)) {
    python -m venv "$root\backend\.venv"
    & $py -m pip install -r "$root\backend\requirements.txt"
}
if (-not (Test-Path "$root\frontend\dist\index.html")) {
    Push-Location "$root\frontend"; npm install; npm run build; Pop-Location
}
if (-not (Test-Path "$root\backend\samples\manifest.json")) {
    & $py "$root\backend\scripts\generate_samples.py"
}
Set-Location "$root\backend"
$env:PYTHONWARNINGS = "ignore"
Write-Host "SmartInvoice AI -> http://localhost:8000" -ForegroundColor Cyan
& $py -m uvicorn app.main:app --host 127.0.0.1 --port 8000
