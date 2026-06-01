$ErrorActionPreference = "Stop"

if (-not (Test-Path ".\.venv\Scripts\python.exe")) {
    python -m venv .venv
}

function Get-EnvValue {
    param(
        [string]$Name,
        [string]$DefaultValue
    )

    if (Test-Path ".env") {
        $line = Get-Content ".env" | Where-Object { $_ -match "^$Name=" } | Select-Object -First 1
        if ($line) {
            return ($line -replace "^$Name=", "").Trim()
        }
    }

    return $DefaultValue
}

$hostName = Get-EnvValue -Name "SERVER_HOST" -DefaultValue "0.0.0.0"
$port = Get-EnvValue -Name "SERVER_PORT" -DefaultValue "8000"

.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host $hostName --port $port
