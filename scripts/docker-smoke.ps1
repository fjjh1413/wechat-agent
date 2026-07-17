$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent $PSScriptRoot
$PreviousComposeProjectName = $env:COMPOSE_PROJECT_NAME
$PreviousPostgresPort = $env:POSTGRES_PORT
$PreviousRedisPort = $env:REDIS_PORT
$PreviousApiPort = $env:API_PORT
$PreviousFrontendPort = $env:FRONTEND_PORT
$env:COMPOSE_PROJECT_NAME = "wechat-agent-smoke"
$env:POSTGRES_PORT = "15432"
$env:REDIS_PORT = "16379"
$env:API_PORT = "18000"
$env:FRONTEND_PORT = "15173"
$StackStarted = $false

function Wait-HttpOk {
    param(
        [Parameter(Mandatory = $true)]
        [string]$Uri,
        [int]$Attempts = 60,
        [int]$DelaySeconds = 2
    )

    for ($i = 1; $i -le $Attempts; $i++) {
        try {
            $response = Invoke-WebRequest -Uri $Uri -UseBasicParsing -TimeoutSec 5
            if ($response.StatusCode -ge 200 -and $response.StatusCode -lt 400) {
                return
            }
        }
        catch {
            if ($i -eq $Attempts) {
                throw
            }
        }
        Start-Sleep -Seconds $DelaySeconds
    }

    throw "Timed out waiting for $Uri"
}

function Assert-DockerAvailable {
    $job = Start-Job -ScriptBlock {
        docker info *> $null
        if ($LASTEXITCODE -ne 0) {
            throw "docker info failed with exit code $LASTEXITCODE"
        }
    }

    try {
        if (-not (Wait-Job -Job $job -Timeout 15)) {
            Stop-Job -Job $job
            throw "Docker daemon check timed out after 15 seconds."
        }
        Receive-Job -Job $job -ErrorAction Stop | Out-Null
    }
    catch {
        throw "Docker daemon is not running or is not reachable. Start Docker Desktop, then rerun scripts\docker-smoke.ps1."
    }
    finally {
        Remove-Job -Job $job -Force
    }
}

Push-Location $RepoRoot
try {
    Assert-DockerAvailable
    docker compose up --build -d
    $StackStarted = $true
    Wait-HttpOk -Uri "http://127.0.0.1:$env:API_PORT/health"
    Wait-HttpOk -Uri "http://127.0.0.1:$env:FRONTEND_PORT/"
    docker compose exec -T api python -m wechat_agent.smoke config
    docker compose exec -T api python -m wechat_agent.smoke wechat-api --mode mock
}
finally {
    if ($StackStarted) {
        docker compose down -v
    }
    if ($null -eq $PreviousComposeProjectName) {
        Remove-Item Env:\COMPOSE_PROJECT_NAME -ErrorAction SilentlyContinue
    }
    else {
        $env:COMPOSE_PROJECT_NAME = $PreviousComposeProjectName
    }
    if ($null -eq $PreviousPostgresPort) {
        Remove-Item Env:\POSTGRES_PORT -ErrorAction SilentlyContinue
    }
    else {
        $env:POSTGRES_PORT = $PreviousPostgresPort
    }
    if ($null -eq $PreviousRedisPort) {
        Remove-Item Env:\REDIS_PORT -ErrorAction SilentlyContinue
    }
    else {
        $env:REDIS_PORT = $PreviousRedisPort
    }
    if ($null -eq $PreviousApiPort) {
        Remove-Item Env:\API_PORT -ErrorAction SilentlyContinue
    }
    else {
        $env:API_PORT = $PreviousApiPort
    }
    if ($null -eq $PreviousFrontendPort) {
        Remove-Item Env:\FRONTEND_PORT -ErrorAction SilentlyContinue
    }
    else {
        $env:FRONTEND_PORT = $PreviousFrontendPort
    }
    Pop-Location
}
