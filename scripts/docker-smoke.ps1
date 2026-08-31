param(
    [string]$ImageTag = "pdf-to-audio:smoke",
    [int]$Port = 18000
)

$ErrorActionPreference = "Stop"

$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$container = "pdf-audio-smoke-$PID"
$smokeData = Join-Path ([IO.Path]::GetTempPath()) $container
$smokeEnv = Join-Path $smokeData "smoke.env"
$containerId = $null
$envFile = Join-Path $repoRoot ".env"

New-Item -ItemType Directory -Force -Path $smokeData | Out-Null

try {
    if (-not (Test-Path $envFile)) {
        @"
AZURE_DOCUMENT_INTELLIGENCE_ENDPOINT=https://fake-di
AZURE_DOCUMENT_INTELLIGENCE_KEY=fake-di-key
AZURE_SPEECH_RESOURCE_NAME=fake-speech
AZURE_SPEECH_KEY=fake-speech-key
AZURE_STORAGE_CONNECTION_STRING=DefaultEndpointsProtocol=https
AZURE_STORAGE_CONTAINER=audio
"@ | Set-Content -Path $smokeEnv -Encoding ascii -NoNewline
        $envFile = $smokeEnv
    }

    & docker build --tag $ImageTag $repoRoot
    if ($LASTEXITCODE -ne 0) {
        throw "Docker image build failed."
    }

    $containerId = & docker run --detach `
        --name $container `
        --env-file $envFile `
        --publish "127.0.0.1:${Port}:8000" `
        --volume "${smokeData}:/app/data" `
        $ImageTag
    if ($LASTEXITCODE -ne 0) {
        throw "Docker smoke container failed to start."
    }

    $response = $null
    for ($attempt = 0; $attempt -lt 30; $attempt++) {
        try {
            $response = Invoke-WebRequest -UseBasicParsing `
                -Uri "http://127.0.0.1:${Port}/" -TimeoutSec 2
            break
        } catch {
            Start-Sleep -Seconds 1
        }
    }
    if (-not $response -or $response.StatusCode -ne 200) {
        & docker logs $container
        throw "Docker container did not serve the application on localhost."
    }

    & docker exec $container sh -c "printf smoke > /app/data/smoke.txt"
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path (Join-Path $smokeData "smoke.txt"))) {
        throw "Docker data mount is not writable from the application container."
    }

    & docker run --rm --entrypoint sh $ImageTag -c `
        "test -f /app/main.py && test -f /app/static/index.html && test ! -e /app/.env"
    if ($LASTEXITCODE -ne 0) {
        throw "Docker image contains unexpected or missing runtime files."
    }

    $imageEnv = & docker inspect --format '{{json .Config.Env}}' $ImageTag
    if ($imageEnv -match "AZURE_") {
        throw "Azure credentials are embedded in the Docker image."
    }

    Write-Output "Docker smoke passed: HTTP $($response.StatusCode), localhost binding 127.0.0.1:${Port}"
} finally {
    if ($containerId) {
        & docker rm --force $container *> $null
    }
    if (Test-Path $smokeData) {
        Remove-Item -LiteralPath $smokeData -Recurse -Force
    }
}
