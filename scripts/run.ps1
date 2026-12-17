# Starts Ollama (with GPU-friendly settings) and the İlan Radar web app in the background.
# Usage: powershell -ExecutionPolicy Bypass -File scripts\run.ps1 [-Open]
param([switch]$Open)

$root = Split-Path -Parent $PSScriptRoot
$env:OLLAMA_FLASH_ATTENTION = '1'
$env:OLLAMA_KV_CACHE_TYPE = 'q8_0'

function Test-Port($port) {
    try { $c = New-Object Net.Sockets.TcpClient; $c.Connect('127.0.0.1', $port); $c.Close(); return $true } catch { return $false }
}

# 1) Ollama
if (-not (Test-Port 11434)) {
    $ollama = Join-Path $env:LOCALAPPDATA 'Programs\Ollama\ollama.exe'
    if (-not (Test-Path $ollama)) { $ollama = (Get-Command ollama -ErrorAction SilentlyContinue).Source }
    if ($ollama) {
        Start-Process -WindowStyle Hidden -FilePath $ollama -ArgumentList 'serve'
        for ($i = 0; $i -lt 20 -and -not (Test-Port 11434); $i++) { Start-Sleep 1 }
    }
}

# 2) Web app
if (-not (Test-Port 8765)) {
    $py = Join-Path $root '.venv\Scripts\pythonw.exe'
    Start-Process -WindowStyle Hidden -FilePath $py -ArgumentList '-m', 'app.server' -WorkingDirectory $root
    for ($i = 0; $i -lt 30 -and -not (Test-Port 8765); $i++) { Start-Sleep 1 }
}

if ($Open) { Start-Process 'http://127.0.0.1:8765' }
