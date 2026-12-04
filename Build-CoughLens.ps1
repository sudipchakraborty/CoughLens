$ErrorActionPreference = 'Stop'
$environmentPython = Join-Path $PSScriptRoot '.venv/Scripts/python.exe'

Push-Location -LiteralPath $PSScriptRoot
try {
    if (-not (Test-Path -LiteralPath $environmentPython -PathType Leaf)) {
        python -m venv .venv
        if ($LASTEXITCODE -ne 0) { throw 'Could not create the Python environment.' }
    }

    & $environmentPython -m pip install -r requirements.txt -r requirements-build.txt
    if ($LASTEXITCODE -ne 0) { throw 'Could not install the Windows build dependencies.' }

    # Setup verifies the SHA-256 and size of the model and every public demo clip.
    & $environmentPython -m coughlens setup
    if ($LASTEXITCODE -ne 0) { throw 'Could not verify the CoughLens model and demo audio.' }

    & $environmentPython -m PyInstaller --noconfirm --clean --workpath 'build' --distpath 'dist' 'packaging/CoughLens.spec'
    if ($LASTEXITCODE -ne 0) { throw 'Could not build CoughLens.exe.' }

    $executable = Join-Path $PSScriptRoot 'dist/CoughLens/CoughLens.exe'
    Write-Host "Built $executable"
}
finally {
    Pop-Location
}
