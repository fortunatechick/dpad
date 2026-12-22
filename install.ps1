<#
Sets DPAD up in the folder this file is in, or repairs it. Start it with install.cmd. Safe to run again.
  -WhatIf     list the steps and change nothing
  -Quiet      ask nothing; do only what is essential, plus what the switches below ask for
  -Desktop    also put a shortcut on the desktop
  -Startup    start DPAD when you sign in
  -Firewall   set up the firewall rules (Windows asks for permission)
  -Hotspot    with -Firewall: also allow this PC's own Mobile Hotspot
  -NoStart    do not start DPAD at the end
Only the firewall step needs administrator rights; everything else must run without them.
#>
param([switch]$WhatIf, [switch]$Quiet, [switch]$Desktop, [switch]$Startup, [switch]$Firewall, [switch]$Hotspot, [switch]$NoStart)
$ErrorActionPreference = 'Stop'
$Root = $PSScriptRoot
. (Join-Path $Root 'scripts\common.ps1')

function Add-Log([string[]]$Lines) {
    if ($WhatIf) { return }
    try { Add-Content -LiteralPath (Join-Path $Root 'data\install.log') -Value $Lines -Encoding UTF8 } catch {}
}

function Test-Place {
    if (-not [IO.Path]::GetDirectoryName($Root)) {
        Stop-Setup 'DPAD''s files are loose at the top of a drive.' "Put them in a folder of their own, $SaferPlace, and run install.cmd there."
    }
    if (-not (Test-Path -LiteralPath (Join-Path $Root 'dpad\__main__.py')) -or -not (Test-Path -LiteralPath (Join-Path $Root 'requirements.lock.txt'))) {
        Stop-Setup 'Some of DPAD''s files are missing from this folder.' 'Download the ZIP again, use "Extract All", and run install.cmd from the extracted folder.'
    }
    if ($env:TEMP -and (Test-Inside $Root ([IO.Path]::GetFullPath($env:TEMP)))) {
        Stop-Setup 'DPAD is running from a temporary folder, probably from inside the ZIP.' 'Right-click the ZIP, choose "Extract All", and run install.cmd from the extracted folder.'
    }
    if ($Root.StartsWith('\\') -or ([IO.DriveInfo]$Root.Substring(0, 3)).DriveType -eq 'Network') {
        Stop-Setup 'DPAD is on a network drive.' 'Copy the folder to this PC, for example to %LOCALAPPDATA%\DPAD, and run install.cmd there.'
    }
    foreach ($base in $env:ProgramFiles, ${env:ProgramFiles(x86)}) {
        if ($base -and (Test-Inside $Root $base)) {
            Write-Host '  Warning: "Program Files" is protected, and DPAD saves settings in its own folder. %LOCALAPPDATA%\DPAD is a better place.' -ForegroundColor Yellow
        }
    }
    if ($Root -match '\\OneDrive') {
        Write-Host '  Warning: this folder is in OneDrive, which will try to sync thousands of files. A folder outside OneDrive is better.' -ForegroundColor Yellow
    }
    if ($Root.Length -gt 90) { Write-Host '  Warning: this folder path is long. If installing fails, move DPAD to %LOCALAPPDATA%\DPAD.' -ForegroundColor Yellow }
    if ($WhatIf) { return }
    try {
        $probe = Join-Path $Root 'data\.write-test'
        [void][IO.Directory]::CreateDirectory((Join-Path $Root 'data'))
        [IO.File]::WriteAllText($probe, 'ok')
        [IO.File]::Delete($probe)
    } catch {
        Stop-Setup 'DPAD cannot write to its own folder.' 'Move the folder to %LOCALAPPDATA%\DPAD and run install.cmd again.'
    }
}

function Find-Python {
    $python = Select-Python @(Get-PythonPaths)
    if ($python) { return $python }
    $why = 'No suitable Python was found (DPAD needs 64-bit Python 3.11, 3.12 or 3.13, not the Microsoft Store one).'
    $how = "Install Python 3.13 from $DownloadPage (leave ""tcl/tk"" ticked), then run install.cmd again."
    if ($WhatIf) { Write-Host "  $why"; Write-Would "offer to install Python with winget, or show $DownloadPage"; return $null }
    Write-Host "  $why"
    if (-not (Get-Command winget.exe -ErrorAction SilentlyContinue)) { Stop-Setup $why $how }
    Write-Host "  Windows can install it for you: winget install $WingetId (from python.org, for your account only)."
    Write-Host '  winget may ask you to accept its terms.'
    if (-not (Confirm-Yes 'Install Python now?')) { Stop-Setup $why $how }
    & winget.exe install -e --id $WingetId --source winget --scope user
    $python = Select-Python @(Get-PythonPaths)
    if (-not $python) { Stop-Setup 'Python did not get installed.' $how }
    return $python
}

function Test-Imports([string]$Exe) {
    return (Invoke-Native $Exe '-c', 'import dpad.win, dpad.server.app, pystray, tkinter, uvicorn').Code -eq 0
}

function New-Venv($Python) {
    $venv = Join-Path $Root '.venv'
    if (Test-Path -LiteralPath $venv) {
        Write-Host '  Removing the old or half-finished .venv folder.'
        try { Remove-Item -LiteralPath $venv -Recurse -Force -Confirm:$false }
        catch { Stop-Setup 'The old .venv folder could not be removed.' 'Quit DPAD, restart the PC, then run install.cmd again.' }
    }
    $r = Invoke-Native $Python.exe '-m', 'venv', $venv
    Add-Log $r.Lines
    if ($r.Code -ne 0) { Stop-Setup 'Python could not create its private folder (.venv).' 'Look at data\install.log; antivirus software may be blocking it.' }
}

function Install-Packages([string]$Exe) {
    # --require-hashes refuses altered downloads; --only-binary means nothing is ever compiled.
    $r = Invoke-Native $Exe '-m', 'pip', 'install', '--disable-pip-version-check', '--require-hashes', '--only-binary=:all:',
        '-r', 'requirements.lock.txt' -Show
    Add-Log $r.Lines
    if ($r.Code -ne 0) {
        $what, $fix = Get-PipProblem ($r.Lines -join "`n")
        Stop-Setup $what $fix
    }
}

function Unblock-Own {
    # Files from a downloaded ZIP are marked "from the internet". Only DPAD's own folders are touched.
    $files = @(Get-ChildItem -LiteralPath $Root -File -Force)
    foreach ($name in 'dpad', 'web', 'scripts', 'packs', 'extension', 'config') {
        $dir = Join-Path $Root $name
        if (Test-Path -LiteralPath $dir) { $files += @(Get-ChildItem -LiteralPath $dir -File -Recurse -Force) }
    }
    foreach ($f in $files) { Unblock-File -LiteralPath $f.FullName -ErrorAction SilentlyContinue }
}

function Add-Shortcut([string]$Folder, [string]$Where) {
    try {
        $link = Get-LinkPath $Folder $Root
        $icon = Join-Path $Root 'data\dpad.ico'
        if (-not (Test-Path -LiteralPath $icon)) { $icon = '' }
        Save-Link $link (Join-Path $Root '.venv\Scripts\pythonw.exe') '-m dpad' $Root $icon
        Write-Host "  Added a shortcut $Where."
    } catch {
        Write-Host "  Warning: the shortcut $Where could not be made ($($_.Exception.Message))." -ForegroundColor Yellow
    }
}

function Set-Startup([string]$Exe) {
    $state = Get-StartupState (Get-StartupCommand) $Root
    if ($state -eq 'this' -and -not $Startup) { Write-Host '  DPAD already starts with Windows.'; return }
    $want = [bool]$Startup
    if (-not $want) {
        $question = 'Start DPAD when you sign in to Windows?'
        if ($state -eq 'other') { $question = 'Another DPAD folder starts with Windows now. Start this one instead?' }
        $want = Confirm-Yes $question
    }
    if (-not $want) { Write-Host '  Not changed. You can turn it on later from DPAD''s icon near the clock.'; return }
    $r = Invoke-Native $Exe '-c', 'from dpad.server import startup; startup.set_enabled(True)'
    Add-Log $r.Lines
    if ($r.Code -eq 0) { Write-Host '  DPAD will start when you sign in.' }
    else { Write-Host '  Warning: that did not work. Turn it on from DPAD''s icon near the clock.' -ForegroundColor Yellow }
}

function Set-FirewallStep {
    $yes = [bool]$Firewall
    $spot = [bool]$Hotspot
    if (-not $yes) {
        Write-Host '  So the iPad can reach this PC, Windows Firewall has to let DPAD in on Private (home) networks.'
        Write-Host '  This is the only step that needs administrator permission; Windows will ask.'
        $yes = Confirm-Yes 'Set up the firewall now?'
        if ($yes -and -not $spot) { $spot = Confirm-Yes 'Will the iPad ever use this PC''s own Mobile Hotspot?' }
    }
    $later = 'Run install.cmd again when you want it.'
    if (-not $yes) { Write-Host "  Skipped. The iPad cannot connect until this is done. $later"; return }
    $result = Invoke-Firewall $Root $spot $false
    if ($result -eq 'refused') { Write-Host "  The firewall is unchanged. $later" -ForegroundColor Yellow }
    elseif ($result -eq 'denied') { Write-Host "  Permission was not given, so the firewall is unchanged. $later" -ForegroundColor Yellow }
    elseif ($result -ne 'ok') { Write-Host "  Warning: the firewall step did not finish. $later" -ForegroundColor Yellow }
    else { Write-Host '  Firewall ready.' }
}

function Show-Plan($Python) {
    if ($Python) { Write-Would "use Python $($Python.version) at $($Python.exe)" }
    Write-Would 'close DPAD if it is running from this folder'
    Write-Would 'remove the "downloaded from the internet" mark from DPAD''s own files'
    Write-Would "create or repair $Root\.venv and install the packages in requirements.lock.txt (needs internet)"
    Write-Would 'add a DPAD shortcut to the Start menu (and, if you say yes, to the desktop)'
    Write-Would 'ask whether to start DPAD when you sign in'
    Write-Would "ask before adding firewall rules for TCP port $(Get-HostPort $Root) on Private networks (administrator)"
    Write-Would 'start DPAD'
}

function Start-Setup {
    Write-Step 'Checking this PC'
    $windows = Get-WindowsProblem ([Environment]::OSVersion.Version.Build) ([Environment]::Is64BitOperatingSystem) "$($ExecutionContext.SessionState.LanguageMode)"
    if ($windows) { Stop-Setup $windows[0] $windows[1] }
    if ((Test-IsAdmin) -and -not $WhatIf) {
        Stop-Setup 'This is running as administrator.' 'Close this window and double-click install.cmd normally (not "Run as administrator").'
    }
    if ("$env:PROCESSOR_ARCHITECTURE $env:PROCESSOR_ARCHITEW6432" -match 'ARM64') {
        Write-Host '  This is an ARM64 PC. Every package DPAD needs exists for it, but DPAD has not been tested on ARM hardware.'
    }
    Test-Place
    Set-Location -LiteralPath $Root

    Write-Step 'Looking for Python'
    $python = Find-Python
    if ($python) { Write-Host "  Python $($python.version): $($python.exe)" }
    if ($WhatIf) { Write-Step 'What setup would do (nothing is changed)'; Show-Plan $python; [void](Confirm-SafeFolder $Root); return }

    Add-Log "--- install $(Get-Date -Format s), Python $($python.version) $($python.platform)"
    Stop-Dpad $Root
    Unblock-Own

    Write-Step 'Installing DPAD''s packages (a few minutes the first time)'
    $exe = Join-Path $Root '.venv\Scripts\python.exe'
    $fresh = [bool](Get-PythonProblem (Get-PythonInfo $exe))
    if ($fresh) { New-Venv $python }
    Install-Packages $exe
    if (-not (Test-Imports $exe)) {
        if (-not $fresh) { Write-Host '  Something is damaged; starting over.'; New-Venv $python; Install-Packages $exe }
        if (-not (Test-Imports $exe)) {
            Add-Log (Invoke-Native $exe '-c', 'import dpad.win, dpad.server.app, pystray, tkinter, uvicorn').Lines
            Stop-Setup 'DPAD installed but cannot start.' 'Look at the end of data\install.log and report it.'
        }
    }

    Write-Step 'Checking who can change DPAD''s files'
    [void](Confirm-SafeFolder $Root)

    Write-Step 'Shortcuts'
    [void](Invoke-Native $exe '-c', 'from dpad.server.tray import image; image().save(r''data\dpad.ico'')')
    Add-Shortcut ([Environment]::GetFolderPath('Programs')) 'to the Start menu'
    if ($Desktop -or (Confirm-Yes 'Also put a shortcut on the desktop?')) { Add-Shortcut ([Environment]::GetFolderPath('Desktop')) 'to the desktop' }

    Write-Step 'Start with Windows'
    Set-Startup $exe

    Write-Step 'Firewall'
    Set-FirewallStep

    $port = Get-HostPort $Root
    if ($NoStart) { Write-Step 'Done. Start DPAD from the Start menu.'; return }
    Write-Step 'Starting DPAD'
    $other = Get-PortOwner $port $Root
    if ($other) {
        Stop-Setup "Another program (maybe a second DPAD) is already using port $port." "Close it, or put {""port"": $($port + 1)} in config\host.json, then run install.cmd again."
    }
    Start-Detached (Join-Path $Root '.venv\Scripts\pythonw.exe') '-m dpad' $Root
    for ($i = 0; $i -lt 40; $i++) {
        Start-Sleep -Milliseconds 500
        if (Get-NetTCPConnection -State Listen -LocalPort $port -ErrorAction SilentlyContinue) {
            Write-Host '  DPAD is running. Its icon is near the clock (maybe behind the ^ arrow).'
            Write-Host "  On the iPad, open http://dpad.local:$port in Safari and enter the code DPAD shows."
            return
        }
    }
    Stop-Setup 'DPAD was started but is not answering.' 'Look at data\logs\dpad.log, then start DPAD from the Start menu.'
}

if ($MyInvocation.InvocationName -eq '.') { return }    # dot-sourced by tests: define the functions only
try { Start-Setup } catch {
    Write-Failure $_
    Add-Log "PROBLEM: $($_.Exception.Message)", "$($_.ScriptStackTrace)"
    exit 1
}
exit 0
