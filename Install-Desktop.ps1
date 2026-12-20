$ErrorActionPreference = "Stop"
$python = (Get-Command python.exe).Source
$windowless = Join-Path (Split-Path $python) 'pythonw.exe'
if (!(Test-Path $windowless)) { throw 'Install Python with pythonw.exe first.' }
$desktop = [Environment]::GetFolderPath('Desktop')
$cardIcon = Join-Path $PSScriptRoot 'launcher\visa-classic.ico'
$shell = New-Object -ComObject WScript.Shell
$launcher = '"' + (Join-Path $PSScriptRoot 'run_desktop.py') + '"'
$linkPath = Join-Path $desktop 'Fraud-Cascade-QML start.lnk'
$link = $shell.CreateShortcut($linkPath)
$link.TargetPath = $windowless
$link.Arguments = "$launcher start"
$link.WorkingDirectory = $PSScriptRoot
$link.IconLocation = "$cardIcon,0"
$link.Description = "Fraud-Cascade-QML research portal"
$link.Save()

# Only retire other launcher links pointing to this installation, including old names.
Get-ChildItem -LiteralPath $desktop -Filter '*.lnk' -File | Where-Object { $_.FullName -ne $linkPath } | ForEach-Object {
    $existing = $shell.CreateShortcut($_.FullName)
    if ($existing.WorkingDirectory -eq $PSScriptRoot -and $existing.Arguments -in @("$launcher start", "$launcher stop")) {
        Remove-Item -LiteralPath $_.FullName
    }
}
