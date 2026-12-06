param(
    [int]$Repeats = 3,
    [int]$MemoryMB = 2048,
    [int]$Segments = 50,
    [int]$PartRows = 10000000,
    [int]$Threads = 4
)

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$sizes = @{
    small  = @{ rows = 200000000;  gib = 1 }
    medium = @{ rows = 800000000;  gib = 4 }
    large  = @{ rows = 1600000000; gib = 8 }
}

$freeGB = [math]::Round((Get-PSDrive C).Free / 1GB, 1)
Write-Output "Free disk on C: $freeGB GB"
if ($freeGB -lt 20) { Write-Warning "Low disk space (< 20 GB): datasets take ~8-10 GB of Parquet." }

$exists = docker images streaming-bayes-polars --format "{{.Repository}}"
if ($exists -notcontains "streaming-bayes-polars") {
    docker build -t streaming-bayes-polars .
    if ($LASTEXITCODE -ne 0) { throw "image build failed" }
}

$VOLUME = "streaming-bayes-polars-data"
$vol = docker volume ls --format "{{.Name}}" | Select-String -SimpleMatch $VOLUME
if (-not $vol) { docker volume create $VOLUME | Out-Null }

function New-Meta {
    param($Label, $Size, $Mode, $Rep, $Status, $ExitCode, $Oom, $WallS, $Rows)
    $meta = @{
        label       = $Label
        size        = $Size
        mode        = $Mode
        repeat      = $Rep
        status      = $Status
        exit_code   = $ExitCode
        oom_killed  = $Oom
        wall_s_host = [math]::Round($WallS, 2)
        rows        = $Rows
        memory_mb   = $MemoryMB
        threads     = $Threads
        started_at  = (Get-Date).ToString("yyyy-MM-dd HH:mm:ss")
    }
    $metaPath = Join-Path $PSScriptRoot "results\meta\$Label.json"
    $meta | ConvertTo-Json | Set-Content -Path $metaPath -Encoding UTF8
    Write-Output ("{0}: {1} (exit {2}, {3} s)" -f $Label, $Status, $ExitCode, $meta.wall_s_host)
}

function Invoke-Run {
    param($Size, $Mode, $Rep)
    $label = "${size}_${mode}_r${rep}"
    $name = "sbp-$label"
    $dataDir = "/data/$size"
    $sw = [Diagnostics.Stopwatch]::StartNew()

    docker run --name $name `
        --memory="$MemoryMB"m --memory-swap="$MemoryMB"m `
        --cpus="$Threads" -e POLARS_MAX_THREADS=$Threads `
        -v "${PSScriptRoot}:/work" -v "streaming-bayes-polars-data:/data" `
        streaming-bayes-polars python /work/src/run_one.py `
        --mode $Mode --data $dataDir --label $label --segments $Segments `
        --out /work/results/raw *> $null
    $code = $LASTEXITCODE
    $sw.Stop()

    $oom = $false
    $exitCode = $code
    if ($code -ne 0) {
        $inspect = docker inspect $name --format "{{.State.OOMKilled}} {{.State.ExitCode}}" 2>$null
        if ($inspect) {
            $parts = $inspect.Trim() -split '\s+'
            $oom = ($parts[0] -eq "true")
            $exitCode = [int]$parts[1]
        }
    }
    docker rm $name *> $null

    $status = switch ($true) {
        ($code -eq 0) { "ok"; break }
        $oom { "oom"; break }
        default { "error" }
    }
    New-Meta -Label $label -Size $Size -Mode $Mode -Rep $Rep `
        -Status $status -ExitCode $exitCode -Oom $oom `
        -WallS $sw.Elapsed.TotalSeconds -Rows $sizes[$size].rows
}

foreach ($size in @("small", "medium", "large")) {
    docker run --rm -v "streaming-bayes-polars-data:/data" streaming-bayes-polars `
        sh -c "test -f /data/$size/manifest.json"
    $manifestExists = ($LASTEXITCODE -eq 0)
    if (-not $manifestExists) {
        Write-Output "=== Generating dataset $size ($($sizes[$size].rows) rows) ==="
        docker run --rm -v "${PSScriptRoot}:/work" -v "streaming-bayes-polars-data:/data" streaming-bayes-polars `
            python /work/src/generator.py `
            --out "/data/$size" --rows "$($sizes[$size].rows)" `
            --part $PartRows --segments $Segments
        if ($LASTEXITCODE -ne 0) { throw "generation of $size failed" }
    } else {
        Write-Output "=== Dataset $size already exists, skipping generation ==="
    }
}

New-Item -ItemType Directory -Force -Path (Join-Path $PSScriptRoot "results\meta") | Out-Null
New-Item -ItemType Directory -Force -Path (Join-Path $PSScriptRoot "results\raw") | Out-Null

$started = Get-Date
foreach ($size in @("small", "medium", "large")) {
    Write-Output "`n=== Warm-up of dataset $size ==="
    docker run --rm -v "${PSScriptRoot}:/work" -v "streaming-bayes-polars-data:/data" streaming-bayes-polars `
        python /work/src/warmup.py --data "/data/$size"
    if ($LASTEXITCODE -ne 0) { throw "warm-up of $size failed" }

    foreach ($mode in @("stream", "full")) {
        for ($rep = 1; $rep -le $Repeats; $rep++) {
            Write-Output "`n=== $size / $mode / repeat $rep ==="
            Invoke-Run -Size $size -Mode $mode -Rep $rep
        }
    }
}
$total = [math]::Round(((Get-Date) - $started).TotalMinutes, 1)
Write-Output "`nSeries finished in $total min. Results: results\meta, results\raw."
Write-Output "Plots: docker run --rm -v `"${PSScriptRoot}:/work`" streaming-bayes-polars python /work/src/plots.py"
