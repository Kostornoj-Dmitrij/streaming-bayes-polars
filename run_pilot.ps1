param(
    [ValidateSet("tests", "data", "run", "all")]
    [string]$Stage = "all",
    [int]$PilotRows = 20000000,
    [int]$PilotPart = 5000000,
    [int]$Segments = 50,
    [int]$MemoryMB = 512
)

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

function Invoke-Container {
    param([string[]]$Args_)
    docker run --rm --memory="$MemoryMB"m --memory-swap="$MemoryMB"m `
        -e POLARS_MAX_THREADS=4 `
        -v "${PSScriptRoot}:/work" -v "streaming-bayes-polars-data:/data" `
        streaming-bayes-polars @Args_
    if ($LASTEXITCODE -ne 0) { throw "container exited with code $LASTEXITCODE" }
}

$freeGB = [math]::Round((Get-PSDrive C).Free / 1GB, 1)
Write-Output "Free disk on C: $freeGB GB"
if ($freeGB -lt 15) { Write-Warning "Low disk space (< 15 GB)." }

$exists = docker images streaming-bayes-polars --format "{{.Repository}}"
if ($exists -notcontains "streaming-bayes-polars") {
    Write-Output "Building image streaming-bayes-polars..."
    docker build -t streaming-bayes-polars .
    if ($LASTEXITCODE -ne 0) { throw "image build failed" }
}

$vol = docker volume ls --format "{{.Name}}" | Select-String -SimpleMatch "streaming-bayes-polars-data"
if (-not $vol) { docker volume create streaming-bayes-polars-data | Out-Null }

if ($Stage -in "tests", "all") {
    Write-Output "`n=== Correctness tests ==="
    Invoke-Container @("python", "/work/src/tests_model.py")
}

if ($Stage -in "data", "all") {
    Write-Output "`n=== Pilot dataset generation ($PilotRows rows) ==="
    Invoke-Container @("python", "/work/src/generator.py",
        "--out", "/data/pilot",
        "--rows", "$PilotRows", "--part", "$PilotPart",
        "--segments", "$Segments")
}

if ($Stage -in "run", "all") {
    Write-Output "`n=== Reference check on pilot dataset ==="
    Invoke-Container @("python", "/work/src/pipeline.py",
        "--data", "/data/pilot", "--mode", "verify", "--segments", "$Segments")

    Write-Output "`n=== Pilot runs (limit $MemoryMB MiB) ==="
    foreach ($mode in @("stream", "full")) {
        Write-Output "--- mode $mode ---"
        Invoke-Container @("python", "/work/src/run_one.py",
            "--mode", $mode, "--data", "/data/pilot",
            "--label", "pilot_${mode}_r1", "--segments", "$Segments",
            "--out", "/work/results/raw")
    }
}

Write-Output "`nPilot finished."
