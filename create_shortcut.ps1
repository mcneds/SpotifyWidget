$ErrorActionPreference = "Stop"

$launcher = Join-Path $PSScriptRoot "MediaWidget.bat"
$icon = Join-Path $PSScriptRoot "MediaWidget.ico"
foreach ($item in @($launcher, $icon)) {
    if (-not (Test-Path -LiteralPath $item -PathType Leaf)) {
        throw "Missing shortcut resource $item"
    }
}

$shell = New-Object -ComObject WScript.Shell
$shortcut = $shell.CreateShortcut((Join-Path $PSScriptRoot "MediaWidget.lnk"))
$shortcut.TargetPath = $launcher
$shortcut.Arguments = ""
$shortcut.WorkingDirectory = $PSScriptRoot
$shortcut.IconLocation = "$icon,0"
$shortcut.Description = "Open SpotifyWidget"
$shortcut.WindowStyle = 7
$shortcut.Save()
