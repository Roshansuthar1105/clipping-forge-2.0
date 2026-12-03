$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $root
$env:PYTHONPATH = "$root\src"

$py = Join-Path $root ".venv\Scripts\python.exe"
$memurai = Join-Path $root ".tools\memurai\SourceDir\Memurai\memurai.exe"

# Read RQ_WORKER_COUNT from .env if not already set in environment
$workerCount = 3
$envFile = Join-Path $root ".env"
if ($env:RQ_WORKER_COUNT) {
    $workerCount = [int]$env:RQ_WORKER_COUNT
} elseif (Test-Path $envFile) {
    $line = Get-Content $envFile | Where-Object { $_ -match "^RQ_WORKER_COUNT=(\d+)" } | Select-Object -First 1
    if ($line -match "^RQ_WORKER_COUNT=(\d+)") { $workerCount = [int]$Matches[1] }
}

# 1. Start portable Memurai (Redis 7-compatible) if port 6379 is not already listening
$redisUp = Test-NetConnection -ComputerName 127.0.0.1 -Port 6379 -InformationLevel Quiet
if (-not $redisUp) {
    if (Test-Path $memurai) {
        Write-Host "Starting portable Memurai Redis server..."
        Start-Process -FilePath $memurai -WindowStyle Hidden
        Start-Sleep -Seconds 2
        if (-not (Test-NetConnection -ComputerName 127.0.0.1 -Port 6379 -InformationLevel Quiet)) {
            throw "Memurai failed to listen on 127.0.0.1:6379"
        }
    } else {
        Write-Warning "Redis/Memurai not detected on 127.0.0.1:6379."
    }
}

# 2. Spawn RQ Windows SimpleWorkers
Write-Host "Starting $workerCount RQ worker processes..."
$workers = @()
for ($i = 1; $i -le $workerCount; $i++) {
    $p = Start-Process -FilePath $py -ArgumentList "-m", "clipforge.queue" -PassThru -WindowStyle Hidden
    $workers += $p
}

# 3. Start FastAPI + Uvicorn in foreground; clean up workers on exit
Write-Host "Starting ClipForge UI & API at http://127.0.0.1:8000 ..."
try {
    & $py -m uvicorn clipforge.app:app --host 127.0.0.1 --port 8000
} finally {
    foreach ($w in $workers) {
        if (-not $w.HasExited) { Stop-Process -Id $w.Id -Force -ErrorAction SilentlyContinue }
    }
}
