param(
    [switch]$WithDocker,
    [switch]$WithWorker,
    [switch]$WithWeb,
    [int]$Port = 8000
)

$ErrorActionPreference = "Stop"
$env:PATH = "$PSScriptRoot\.venv\Scripts;$env:APPDATA\Python\Python314\Scripts;$env:USERPROFILE\.local\bin;$env:PATH"

if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    Write-Host "Created .env from .env.example"
}

$useUv = [bool](Get-Command uv -ErrorAction SilentlyContinue)
$pythonExe = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
$uvicornExe = Join-Path $PSScriptRoot ".venv\Scripts\uvicorn.exe"

if ($WithDocker) {
    Write-Host "Starting MongoDB and Redis via Docker Compose..."
    docker compose up -d mongodb redis
}

$jobs = @()
try {
    if ($WithWorker) {
        Write-Host "Starting Taskiq background worker..."
        $jobs += Start-Job -ScriptBlock {
            param($root, $pathVal, $hasUv)
            $env:PATH = $pathVal
            Set-Location $root
            if ($hasUv) {
                uv run taskiq worker kora_worker.broker:broker
            } else {
                & "$root\.venv\Scripts\taskiq.exe" worker kora_worker.broker:broker
            }
        } -ArgumentList (Get-Location).Path, $env:PATH, $useUv
    }

    if ($WithWeb) {
        Write-Host "Starting Vite React dev server on http://localhost:5173..."
        $jobs += Start-Job -ScriptBlock {
            param($root)
            Set-Location "$root\web"
            npm run dev
        } -ArgumentList (Get-Location).Path
    }

    Write-Host "Starting FastAPI (single-worker uvicorn for Windows local dev) on http://localhost:$Port"
    if ($useUv) {
        uv run uvicorn kora_api.main:app --host 127.0.0.1 --port $Port --reload --app-dir apps/api/src
    } elseif (Test-Path $uvicornExe) {
        & $uvicornExe kora_api.main:app --host 127.0.0.1 --port $Port --reload --app-dir apps/api/src
    } else {
        & $pythonExe -m uvicorn kora_api.main:app --host 127.0.0.1 --port $Port --reload --app-dir apps/api/src
    }
} finally {
    foreach ($j in $jobs) {
        Stop-Job $j -ErrorAction SilentlyContinue
        Remove-Job $j -ErrorAction SilentlyContinue
    }
}

