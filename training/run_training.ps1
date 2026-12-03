param(
    [string]$Version = (Get-Date -Format 'yyyy-MM-dd')
)

$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$dataDir = Join-Path $PSScriptRoot 'data'
$releaseDir = Join-Path $projectRoot (Join-Path 'models/releases' $Version)
$currentDir = Join-Path $projectRoot 'models/current'

function Invoke-PythonTraining {
    param([Parameter(Mandatory)][string[]]$Arguments)
    & py -3 @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "Training command failed: py -3 $($Arguments -join ' ')"
    }
}

$required = @('claim_raw.jsonl', 'evidence_raw.jsonl', 'trust_reviews.jsonl')
foreach ($filename in $required) {
    $path = Join-Path $dataDir $filename
    if (-not (Test-Path -LiteralPath $path)) {
        throw "Missing $path. Review and export all three datasets from Model Lab first."
    }
}

New-Item -ItemType Directory -Force -Path $releaseDir | Out-Null

Invoke-PythonTraining @(
    (Join-Path $PSScriptRoot 'prepare_dataset.py'), '--task', 'claim',
    '--input', (Join-Path $dataDir 'claim_raw.jsonl'),
    '--output', (Join-Path $dataDir 'claim_clean.jsonl')
)
Invoke-PythonTraining @(
    (Join-Path $PSScriptRoot 'prepare_dataset.py'), '--task', 'evidence',
    '--input', (Join-Path $dataDir 'evidence_raw.jsonl'),
    '--output', (Join-Path $dataDir 'evidence_clean.jsonl')
)
Invoke-PythonTraining @(
    (Join-Path $PSScriptRoot 'train_models.py'), 'claim',
    '--input', (Join-Path $dataDir 'claim_clean.jsonl'),
    '--output', (Join-Path $releaseDir 'claim_model.json'), '--version', $Version
)
Invoke-PythonTraining @(
    (Join-Path $PSScriptRoot 'train_models.py'), 'evidence',
    '--input', (Join-Path $dataDir 'evidence_clean.jsonl'),
    '--output', (Join-Path $releaseDir 'evidence_model.json'), '--version', $Version
)
Invoke-PythonTraining @(
    (Join-Path $PSScriptRoot 'calibrate_trust.py'),
    '--input', (Join-Path $dataDir 'trust_reviews.jsonl'),
    '--output', (Join-Path $releaseDir 'trust_calibrator.json'), '--version', $Version
)
Invoke-PythonTraining @(
    (Join-Path $PSScriptRoot 'promote_bundle.py'),
    '--release-dir', $releaseDir, '--current-dir', $currentDir
)

Push-Location $projectRoot
try {
    & docker compose up -d --force-recreate api web
    if ($LASTEXITCODE -ne 0) {
        throw 'Docker services could not be recreated after promotion.'
    }
    & docker compose exec -T api python -c "import json,urllib.request; print(json.dumps(json.load(urllib.request.urlopen('http://127.0.0.1:8000/model-status')), indent=2))"
    if ($LASTEXITCODE -ne 0) {
        throw 'The promoted runtime status could not be read.'
    }
} finally {
    Pop-Location
}

