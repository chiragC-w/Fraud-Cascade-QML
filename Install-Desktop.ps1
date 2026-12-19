$ErrorActionPreference = "Stop"
$python = (Get-Command python.exe).Source
$windowless = Join-Path (Split-Path $python) 'pythonw.exe'
if (!(Test-Path $windowless)) { throw 'Install Python with pythonw.exe first.' }
$desktop = [Environment]::GetFolderPath('Desktop')
$cardIcon = Join-Path $PSScriptRoot 'launcher\visa-classic.ico'
$shell = New-Object -ComObject WScript.Shell
$launcher = '"' + (Join-Path $PSScriptRoot 'run_desktop.py') + '"'
$link = $shell.CreateShortcut((Join-Path $desktop 'CodeRed start.lnk'))
$link.TargetPath = $windowless
$link.Arguments = "$launcher start"
$link.WorkingDirectory = $PSScriptRoot
$link.IconLocation = "$cardIcon,0"
$link.Description = "credit card fraud detection run"
$link.Save()

# Only retire the legacy stop link pointing to this installation.
$legacyPath = Join-Path $desktop 'CodeRed stop.lnk'
if (Test-Path -LiteralPath $legacyPath -PathType Leaf) {
    $legacy = $shell.CreateShortcut($legacyPath)
    if ($legacy.Arguments -eq "$launcher stop" -and $legacy.WorkingDirectory -eq $PSScriptRoot) {
        Remove-Item -LiteralPath $legacyPath
    }
}
