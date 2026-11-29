# pypixelgui installer for Windows 10/11 – runs in the terminal.
#
# In PowerShell:
#   irm https://raw.githubusercontent.com/Tahtk3v/pypixelgui/main/install.ps1 | iex
#
# It asks a few questions (MQTT? broker? Home Assistant?). To answer them up front
# (e.g. for scripting), set these first; PYPIXELGUI_YES=1 takes the defaults for the rest:
#   $env:PYPIXELGUI_MQTT = "1"            # "1" with MQTT support, "0" without
#   $env:PYPIXELGUI_BROKER = "homeassistant.local"   (+ PYPIXELGUI_BROKER_PORT/_USER/_PASSWORD)
#   $env:PYPIXELGUI_HOME_ASSISTANT = "0"  # plain MQTT, no Home Assistant discovery
#   $env:PYPIXELGUI_SHORTCUT = "1"        # also add a Start menu shortcut
#   $env:PYPIXELGUI_YES = "1"
#
# Or from a clone:  powershell -ExecutionPolicy Bypass -File install.ps1 [-WithMqtt] [-NoMqtt] [-Shortcut] [-Yes]
# Afterwards start it with:  pypixelgui
# Run it again (or run "pypixelgui-update") to update. Settings are kept.
# (No param() block on purpose: "irm ... | iex" can't pass parameters.)

$ErrorActionPreference = "Stop"

function Say($text) { Write-Host "==> $text" -ForegroundColor Cyan }

$WithMqtt = if ($args -contains "-WithMqtt") { "1" } elseif ($args -contains "-NoMqtt") { "0" } else { "$env:PYPIXELGUI_MQTT" }
$Hass = "$env:PYPIXELGUI_HOME_ASSISTANT"
$Shortcut = ($args -contains "-Shortcut") -or ($env:PYPIXELGUI_SHORTCUT -eq "1")
$Broker = "$env:PYPIXELGUI_BROKER"
$BrokerPort = "$env:PYPIXELGUI_BROKER_PORT"
$BrokerUser = "$env:PYPIXELGUI_BROKER_USER"
$BrokerPass = "$env:PYPIXELGUI_BROKER_PASSWORD"
$Ask = -not (($args -contains "-Yes") -or ($env:PYPIXELGUI_YES -eq "1"))
try { if ([Console]::IsInputRedirected -or -not [Environment]::UserInteractive) { $Ask = $false } } catch { $Ask = $false }

function AskYesNo($question, [bool]$default) {
    if (-not $Ask) { return $default }
    $hint = if ($default) { "[Y/n]" } else { "[y/N]" }
    $ans = Read-Host "$question $hint"
    if (-not $ans) { return $default }
    return $ans.Trim().ToLower().StartsWith("y")
}

# --- questions -------------------------------------------------------------------
if ($Ask) { Write-Host "pypixelgui installer - press Enter to take the suggested answer." }
if (-not $WithMqtt) {
    $WithMqtt = if (AskYesNo "Also install MQTT support (Home Assistant, Node-RED, ESP32 relay)?" $false) { "1" } else { "0" }
}
if ($WithMqtt -eq "1") {
    if (-not $Broker -and $Ask) {
        $Broker = Read-Host "MQTT broker address (e.g. homeassistant.local; Enter to set it up later)"
        if ($Broker) {
            $p = Read-Host "  Port [1883]"
            if ($p) { $BrokerPort = $p }
            $BrokerUser = Read-Host "  Username (Enter for none)"
            if ($BrokerUser) {
                $secure = Read-Host "  Password" -AsSecureString
                $BrokerPass = [Runtime.InteropServices.Marshal]::PtrToStringBSTR(
                    [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure))
            }
        }
    }
    if (-not $Hass -and $Ask) {
        $Hass = if (AskYesNo "Show the displays in Home Assistant automatically (MQTT discovery)?" $true) { "1" } else { "0" }
    }
}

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
    Write-Host "Install it with:  winget install Python.Python.3.12"
    Write-Host "(or from https://www.python.org/downloads/ - tick 'Add python.exe to PATH'), then run this again."
    exit 1
}

# --- source: this clone, or a download ------------------------------------------------
$repoZip = if ($env:PYPIXELGUI_SOURCE) { $env:PYPIXELGUI_SOURCE } else { "https://github.com/Tahtk3v/pypixelgui/archive/refs/heads/main.zip" }
$here = if ($PSScriptRoot) { $PSScriptRoot } else { "" }
$home_ = Join-Path $env:LOCALAPPDATA "pypixelgui"
if ($here -and (Test-Path (Join-Path $here "pyproject.toml")) -and -not $env:PYPIXELGUI_SOURCE) {
    $venv = Join-Path $here ".venv"
    $packages = @("-e", $here)
    if ($WithMqtt -eq "1") { $packages += @("-e", (Join-Path $here "mqtt")) }
} else {
    $venv = Join-Path $home_ "venv"
    $packages = @("pypixelgui @ $repoZip")
    if ($WithMqtt -eq "1") { $packages += "pypixelgui-mqtt @ $repoZip#subdirectory=mqtt" }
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

# --- terminal commands: pypixelgui, pypixelgui-update (and pypixelgui-bridge) ---------------
$bin = Join-Path $home_ "bin"
New-Item -ItemType Directory -Force -Path $bin | Out-Null
$scripts = Join-Path $venv "Scripts"
$commands = @("pypixelgui")
if ($WithMqtt -eq "1") { $commands += "pypixelgui-bridge" }
foreach ($c in $commands) {
    Set-Content -Path (Join-Path $bin "$c.cmd") -Encoding ASCII -Value "@`"$scripts\$c.exe`" %*"
}
$updateFlags = "`$env:PYPIXELGUI_YES='1'; `$env:PYPIXELGUI_MQTT='$WithMqtt'; `$env:PYPIXELGUI_SHORTCUT='$(if ($Shortcut) {'1'} else {'0'})'"
if ($here -and $venv.StartsWith($here)) {
    $updateCmd = "$updateFlags; if (Test-Path '$here\.git') { git -C '$here' pull --ff-only }; & '$here\install.ps1'"
} else {
    $updateCmd = "$updateFlags; irm https://raw.githubusercontent.com/Tahtk3v/pypixelgui/main/install.ps1 | iex"
}
Set-Content -Path (Join-Path $bin "pypixelgui-update.cmd") -Encoding ASCII `
    -Value "@powershell -NoProfile -ExecutionPolicy Bypass -Command `"$($updateCmd.Replace('"', '\"'))`""

$userPath = [Environment]::GetEnvironmentVariable("Path", "User")
if (-not $userPath) { $userPath = "" }
if (($userPath -split ";") -notcontains $bin) {
    [Environment]::SetEnvironmentVariable("Path", (($userPath.TrimEnd(";") + ";" + $bin).TrimStart(";")), "User")
    Say "Added $bin to your PATH (open a new terminal window to use it)."
}
$env:Path = "$bin;$env:Path"

# --- MQTT answers into the settings ------------------------------------------------------
if ($WithMqtt -eq "1") {
    $mqttArgs = @()
    if ($Broker) { $mqttArgs += @("--host", $Broker) }
    if ($BrokerPort) { $mqttArgs += @("--port", $BrokerPort) }
    if ($BrokerUser) { $mqttArgs += @("--username", $BrokerUser) }
    if ($BrokerPass) { $mqttArgs += @("--password", $BrokerPass) }
    if ($Hass -eq "0") { $mqttArgs += "--no-ha-discovery" }
    if ($Hass -eq "1") { $mqttArgs += "--ha-discovery" }
    if ($mqttArgs.Count -gt 0) {
        & (Join-Path $scripts "pypixelgui-bridge.exe") mqtt @mqttArgs | Out-Null
        if ($LASTEXITCODE -eq 0) { Say "MQTT settings saved." }
    }
}

# --- optional Start menu shortcut ----------------------------------------------------------
if ($Shortcut) {
    $exe = Join-Path $scripts "pypixelgui.exe"
    $iconPng = & $py -c "import pathlib, pypixelgui.gui as g; print(pathlib.Path(g.__file__).with_name('icon.png'))"
    $iconIco = Join-Path $home_ "pypixelgui.ico"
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

Say "Installed. Start it with:  pypixelgui"
if ($WithMqtt -eq "1") {
    if ($Broker) { Write-Host "MQTT connects to $Broker when the app starts (see the MQTT tab)." }
    else { Write-Host "MQTT support is installed: fill in your broker on the MQTT tab." }
    if ($Hass -eq "0") { Write-Host "Home Assistant discovery is off - plain MQTT topics only." }
}
Write-Host "Update later with:  pypixelgui-update"
