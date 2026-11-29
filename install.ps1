# pypixelgui installer for Windows 10/11.
#
# In PowerShell:
#   irm https://raw.githubusercontent.com/Tahtk3v/pypixelgui/main/install.ps1 | iex
# With MQTT / Home Assistant support:
#   $env:PYPIXELGUI_MQTT = "1"; irm https://raw.githubusercontent.com/Tahtk3v/pypixelgui/main/install.ps1 | iex
#
# Or from a clone:  powershell -ExecutionPolicy Bypass -File install.ps1 [-WithMqtt] [-NoShortcut]
# Run it again to update. Settings are kept.
# (No param() block on purpose: "irm ... | iex" can't pass parameters, so options also
#  come from environment variables.)

$ErrorActionPreference = "Stop"
$WithMqtt = ($env:PYPIXELGUI_MQTT -eq "1") -or ($args -contains "-WithMqtt")
$NoShortcut = ($env:PYPIXELGUI_NO_SHORTCUT -eq "1") -or ($args -contains "-NoShortcut")

function Say($text) { Write-Host "==> $text" -ForegroundColor Cyan }

# --- Python 3.10+ ---------------------------------------------------------------
$pythonExe = $null
$pythonArgs = @()
foreach ($candidate in @(@("py", "-3.13"), @("py", "-3.12"), @("py", "-3.11"), @("py", "-3.10"), @("python"))) {
    $exe = $candidate[0]
    $extra = @($candidate | Select-Object -Skip 1)
    try {
        & $exe @extra -c "import sys; sys.exit(sys.version_info < (3, 10))" 2>$null
        if ($LASTEXITCODE -eq 0) { $pythonExe = $exe; $pythonArgs = $extra; break }
    } catch { }
}
if (-not $pythonExe) {
    Write-Host "Python 3.10 or newer is needed." -ForegroundColor Red
    Write-Host "Install it from https://www.python.org/downloads/ (tick 'Add python.exe to PATH'), then run this again."
    exit 1
}

# --- source: this clone, or a download ------------------------------------------------
$repoZip = if ($env:PYPIXELGUI_SOURCE) { $env:PYPIXELGUI_SOURCE } else { "https://github.com/Tahtk3v/pypixelgui/archive/refs/heads/main.zip" }
$here = if ($PSScriptRoot) { $PSScriptRoot } else { "" }
if ($here -and (Test-Path (Join-Path $here "pyproject.toml")) -and -not $env:PYPIXELGUI_SOURCE) {
    $venv = Join-Path $here ".venv"
    $packages = @("-e", $here)
    if ($WithMqtt) { $packages += @("-e", (Join-Path $here "mqtt")) }
} else {
    $venv = Join-Path $env:LOCALAPPDATA "pypixelgui\venv"
    $packages = @("pypixelgui @ $repoZip")
    if ($WithMqtt) { $packages += "pypixelgui-mqtt @ $repoZip#subdirectory=mqtt" }
}

Say "Installing pypixelgui in $venv"
& $pythonExe @pythonArgs -m venv $venv
if ($LASTEXITCODE -ne 0) { throw "Creating the virtual environment failed" }
$py = Join-Path $venv "Scripts\python.exe"
& $py -m pip install --quiet --upgrade pip
& $py -m pip install --quiet --upgrade @packages
if ($LASTEXITCODE -ne 0) { throw "Installing pypixelgui failed" }
# our own packages are reinstalled so updates always land even if the version didn't change
& $py -m pip install --quiet --upgrade --force-reinstall --no-deps @packages

# --- Start menu shortcut -----------------------------------------------------------------
if (-not $NoShortcut) {
    $exe = Join-Path $venv "Scripts\pypixelgui.exe"
    $iconPng = & $py -c "import pathlib, pypixelgui.gui as g; print(pathlib.Path(g.__file__).with_name('icon.png'))"
    $iconIco = Join-Path (Split-Path $venv) "pypixelgui.ico"
    & $py -c "import sys; from PIL import Image; Image.open(sys.argv[1]).save(sys.argv[2], sizes=[(16,16),(32,32),(48,48),(256,256)])" $iconPng $iconIco
    $startMenu = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs"
    $shell = New-Object -ComObject WScript.Shell
    $link = $shell.CreateShortcut((Join-Path $startMenu "PyPixel GUI.lnk"))
    $link.TargetPath = $exe
    $link.IconLocation = $iconIco
    $link.Description = "Control Bluetooth LED displays"
    $link.Save()
    Say "Added 'PyPixel GUI' to the Start menu."
}

Say "Installed. Start 'PyPixel GUI' from the Start menu."
if ($WithMqtt) { Write-Host "MQTT / Home Assistant support is installed: see the MQTT tab." }
Write-Host "To update, run the same install command again."
