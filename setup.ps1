param([switch]$NoBrowser, [switch]$SetupOnly, [string]$Python)
$ErrorActionPreference = "Stop"
Push-Location $PSScriptRoot
try {
    if (-not $Python) {
        if (Test-Path -LiteralPath '.venv\Scripts\python.exe' -PathType Leaf) {
            $Python = '.venv\Scripts\python.exe'
        } elseif (Get-Command py.exe -ErrorAction SilentlyContinue) {
            $versions = & py.exe -0p
            $selector = if ($versions -match '3\.13\b') { '-3.13' } else { '-3' }
            $Python = & py.exe $selector -c "import sys;print(sys.executable)"
        } else {
            $Python = 'python'
        }
    }
    if (-not $Python -or -not (Get-Command $Python -ErrorAction SilentlyContinue)) {
        throw 'Install Python 3.11 or newer, then run .\setup.ps1 -Python <path-to-python.exe>.'
    }
    $options = @()
    if ($NoBrowser) { $options += "--no-browser" }
    if ($SetupOnly) { $options += "--setup-only" }
    & $Python -m launcher.setup @options
    if ($LASTEXITCODE -ne 0) { throw "Fraud-Cascade-QML setup failed. See the diagnostic above." }
} finally {
    Pop-Location
}
