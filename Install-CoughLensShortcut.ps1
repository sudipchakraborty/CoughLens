param(
    [string]$ExecutablePath = (Join-Path $PSScriptRoot 'dist/CoughLens/CoughLens.exe'),
    [string]$DataDirectory = $PSScriptRoot,
    [string]$DesktopDirectory = [Environment]::GetFolderPath('DesktopDirectory')
)

$ErrorActionPreference = 'Stop'
if (-not (Test-Path -LiteralPath $ExecutablePath -PathType Leaf)) {
    throw 'Build CoughLens first with Build-CoughLens.ps1.'
}
if (-not $DesktopDirectory -or -not (Test-Path -LiteralPath $DesktopDirectory -PathType Container)) {
    throw 'The Windows desktop folder could not be found.'
}

$applicationPath = (Resolve-Path -LiteralPath $ExecutablePath).ProviderPath
$desktopPath = (Resolve-Path -LiteralPath $DesktopDirectory).ProviderPath
$dataPath = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($DataDirectory)
if ($dataPath.EndsWith('\')) {
    $dataPath += '.'
}

$shortcutPath = Join-Path $desktopPath 'CoughLens.lnk'
$shell = New-Object -ComObject WScript.Shell
$shortcut = $shell.CreateShortcut($shortcutPath)
$shortcut.TargetPath = $applicationPath
$shortcut.Arguments = '--data-dir "{0}"' -f $dataPath
$shortcut.WorkingDirectory = Split-Path -Parent $applicationPath
$shortcut.IconLocation = '{0},0' -f $applicationPath
$shortcut.Description = 'Open the CoughLens desktop app'
$shortcut.Save()
$shortcutPath
