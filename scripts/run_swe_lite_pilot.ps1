# Run SWE-bench Lite pilot instances through solo (single-agent).
# Usage: .\scripts\run_swe_lite_pilot.ps1

param(
    [string]$Manifest = "benchmarks/swe_lite_pilot27.jsonl",
    [string]$Config = "config.benchmark.swe.yaml",
    [int]$CooldownSeconds = 90,
    [string[]]$Only = @(),
    [string[]]$Skip = @()
)

$ErrorActionPreference = "Continue"
$RepoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $RepoRoot
$env:PYTHONUNBUFFERED = "1"
$env:PYTHONPATH = (Join-Path $RepoRoot "src")

if (-not (Test-Path $Manifest)) {
    Write-Error "Missing manifest: $Manifest"
    exit 1
}

$ids = Get-Content $Manifest | ForEach-Object { ($_ | ConvertFrom-Json).instance_id }
if ($Only.Count -gt 0) { $ids = @($Only) }
if ($Skip.Count -gt 0) { $ids = $ids | Where-Object { $_ -notin $Skip } }

$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$log = Join-Path $RepoRoot "runs\swe_lite_solo_pilot_$stamp.log"
$summaryTsv = Join-Path $RepoRoot "runs\swe_lite_solo_pilot_summary.tsv"
$summaryMd = Join-Path $RepoRoot "runs\swe_lite_solo_pilot_summary.md"

"instance_id`ttask_id`tfinal_decision`texit_code`tfinished_at" | Set-Content $summaryTsv -Encoding utf8
@(
  "# SWE-bench Lite solo pilot",
  "",
  "- Started: $(Get-Date -Format o)",
  "- Config: $Config",
  "- Manifest: $Manifest",
  "",
  "| # | instance_id | task_id | decision | exit |",
  "|---|-------------|---------|----------|------|"
) | Set-Content $summaryMd -Encoding utf8

foreach ($envFile in @(".env", (Join-Path (Split-Path $RepoRoot -Parent) "GitMaestro\.env"))) {
    if (Test-Path $envFile) {
        Get-Content $envFile | Where-Object {
            $_ -match '^(GITHUB_TOKEN|DEEPSEEK_API_KEY)='
        } | ForEach-Object {
            $k, $v = $_ -split '=', 2
            Set-Item -Path "env:$k" -Value $v.Trim()
        }
    }
}

function Get-LatestRunForInstance([string]$InstanceId) {
    $dirs = Get-ChildItem (Join-Path $RepoRoot "runs") -Directory -ErrorAction SilentlyContinue |
      Where-Object { Test-Path (Join-Path $_.FullName "events.jsonl") } |
      Sort-Object LastWriteTime -Descending
    foreach ($dir in $dirs) {
        $metaPath = Join-Path $dir.FullName "benchmark_instance.json"
        if (Test-Path $metaPath) {
            try {
                if ((Get-Content $metaPath -Raw | ConvertFrom-Json).instance_id -eq $InstanceId) {
                    return $dir
                }
            } catch { }
        }
    }
    return $null
}

function Get-FinalDecision([string]$RunDir) {
    $eventsPath = Join-Path $RunDir "events.jsonl"
    if (-not (Test-Path $eventsPath)) { return "unknown" }
    $line = Select-String -Path $eventsPath -Pattern '"final_decision"' | Select-Object -Last 1
    if (-not $line) { return "unknown" }
    try {
        $payload = $line.Line | ConvertFrom-Json
        return [string]$payload.content.final_decision
    } catch {
        return "unknown"
    }
}

$rowNum = 0
foreach ($id in $ids) {
    $rowNum++
    Write-Host "`n=== SOLO [$rowNum/$($ids.Count)] $id $(Get-Date -Format 'HH:mm:ss') ===" -ForegroundColor Yellow
    "=== [$rowNum/$($ids.Count)] $id start $(Get-Date -Format o) ===" | Tee-Object -FilePath $log -Append

    python -m solo run `
      --benchmark-manifest $Manifest `
      --benchmark-instance $id `
      --config $Config 2>&1 | Tee-Object -FilePath $log -Append
    $exit = $LASTEXITCODE

    $runDir = Get-LatestRunForInstance $id
    $taskId = if ($runDir) { $runDir.Name } else { "" }
    $decision = if ($runDir) { Get-FinalDecision $runDir.FullName } else { "no_run_dir" }
    $finished = Get-Date -Format o

    "$id`t$taskId`t$decision`t$exit`t$finished" | Add-Content $summaryTsv -Encoding utf8
    "| $rowNum | $id | $taskId | $decision | $exit |" | Add-Content $summaryMd -Encoding utf8

    if ($id -ne $ids[-1]) {
      Write-Host "Cooldown ${CooldownSeconds}s..."
      Start-Sleep -Seconds $CooldownSeconds
    }
}

python scripts/export_benchmark_predictions.py `
  --output runs/swe_lite_solo_predictions.jsonl `
  --manifest $Manifest `
  --summary-tsv $summaryTsv 2>&1 | Tee-Object -FilePath $log -Append

Write-Host "`nSummary: $summaryTsv"
Write-Host "Predictions: runs/swe_lite_solo_predictions.jsonl"
