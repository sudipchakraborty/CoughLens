param(
    [switch]$Setup,
    [switch]$Mute,
    [string]$Audio
)

$ErrorActionPreference = 'Stop'
$environmentPython = Join-Path $PSScriptRoot '.venv/Scripts/python.exe'
if ($Audio) {
    $Audio = (Resolve-Path -LiteralPath $Audio).Path
}

Push-Location -LiteralPath $PSScriptRoot
try {
    $createEnvironment = -not (Test-Path -LiteralPath $environmentPython -PathType Leaf)
    if ($createEnvironment) {
        python -m venv .venv
        if ($LASTEXITCODE -ne 0) { throw 'Could not create the Python environment.' }
    }
    $dependencyMarker = Join-Path $PSScriptRoot '.venv/coughlens-requirements.sha256'
    $requirementsHash = (Get-FileHash -LiteralPath 'requirements.txt' -Algorithm SHA256).Hash
    $installedHash = if (Test-Path -LiteralPath $dependencyMarker) {
        Get-Content -LiteralPath $dependencyMarker -TotalCount 1
    }
    if ($Setup -or $createEnvironment -or $requirementsHash -ne $installedHash) {
        & $environmentPython -m pip install -r requirements.txt
        if ($LASTEXITCODE -ne 0) { throw 'Could not install CoughLens dependencies.' }
        [System.IO.File]::WriteAllText($dependencyMarker, $requirementsHash, [System.Text.Encoding]::ASCII)
    }
    if ($Setup -or -not (Test-Path -LiteralPath 'models/yamnet.tflite')) {
        & $environmentPython -m coughlens setup --model-only
        if ($LASTEXITCODE -ne 0) { throw 'Could not set up the YAMNet model.' }
    }
    if ($Setup -or -not (Test-Path -LiteralPath 'samples/child-cough.flac')) {
        & $environmentPython -m coughlens setup
        if ($LASTEXITCODE -ne 0) { Write-Warning 'Some public demo audio could not be downloaded.' }
    }

    $launchArguments = @('-m', 'coughlens', 'run')
    if ($Audio) { $launchArguments += @('--audio', $Audio) }
    if ($Mute) { $launchArguments += '--mute' }
    & $environmentPython @launchArguments
    if ($LASTEXITCODE -ne 0) { throw 'CoughLens exited with an error.' }
}
finally {
    Pop-Location
}
