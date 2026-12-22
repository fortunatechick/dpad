<#
Updates this DPAD. Your layouts, settings and paired iPads (config\ and data\) are kept.
A folder made with "git clone" is updated with git. A folder from a ZIP needs the new ZIP:
download it from the project's page (Code > Download ZIP), then run  update.cmd -Zip "C:\path\to\the.zip"
  -WhatIf   list the steps and change nothing
  -Quiet    ask nothing
  -Yes      with -Zip: replace the files without asking
#>
param([string]$Zip, [switch]$WhatIf, [switch]$Quiet, [switch]$Yes)
$ErrorActionPreference = 'Stop'
$Root = $PSScriptRoot
. (Join-Path $Root 'scripts\common.ps1')
$Keep = 'config', 'data', '.venv', '.git'      # never overwritten by an update

function Backup-Settings {
    $from = Join-Path $Root 'config'
    if (-not (Test-Path -LiteralPath $from)) { return }
    $to = Join-Path $Root "data\backup\$(Get-Date -Format 'yyyyMMdd-HHmmss')"
    [void][IO.Directory]::CreateDirectory($to)
    foreach ($f in @(Get-ChildItem -LiteralPath $from -File)) { Copy-Item -LiteralPath $f.FullName -Destination $to }
    Write-Host "  A copy of your settings is in $to"
}

# Unpack a downloaded ZIP into $Work and return the folder in it that holds DPAD.
function Expand-Download([string]$File, [string]$Work) {
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    try { [IO.Compression.ZipFile]::ExtractToDirectory($File, $Work) }
    catch { Stop-Setup 'That ZIP file could not be opened.' 'Download it again and use the new file.' }
    $found = @(@(Get-Item -LiteralPath $Work) + @(Get-ChildItem -LiteralPath $Work -Directory) | Where-Object {
        (Test-Path -LiteralPath (Join-Path $_.FullName 'dpad\__main__.py')) -and (Test-Path -LiteralPath (Join-Path $_.FullName 'requirements.lock.txt'))
    })
    if (-not $found.Count) { Stop-Setup 'That ZIP does not contain DPAD.' 'Download the ZIP from DPAD''s project page.' }
    return $found[0].FullName
}

# Copy the new files over the old ones, leaving the user's folders alone. Nothing is deleted.
function Copy-Update([string]$From, [string]$To) {
    foreach ($item in @(Get-ChildItem -LiteralPath $From -Force)) {
        if ($Keep -contains $item.Name) { continue }
        $target = Join-Path $To $item.Name
        if ($item.PSIsContainer) {
            [void][IO.Directory]::CreateDirectory($target)
            foreach ($child in @(Get-ChildItem -LiteralPath $item.FullName -Force)) {
                Copy-Item -LiteralPath $child.FullName -Destination $target -Recurse -Force
            }
        } else { Copy-Item -LiteralPath $item.FullName -Destination $target -Force }
    }
}

function Update-FromGit {
    if (-not (Get-Command git.exe -ErrorAction SilentlyContinue)) {
        Stop-Setup 'This folder was cloned with git, but git was not found.' 'Install Git for Windows, or download the ZIP and run update.cmd -Zip with it.'
    }
    if ($WhatIf) { Write-Would 'run git pull --ff-only'; return }
    Stop-Dpad $Root
    Backup-Settings
    $r = Invoke-Native 'git.exe' '-C', $Root, 'pull', '--ff-only' -Show
    if ($r.Code -ne 0) {
        Stop-Setup 'git could not update this folder.' 'Check the internet connection; if you changed DPAD''s own files, run "git stash" first, then update again.'
    }
}

function Update-FromZip {
    if (-not $Zip -and -not $Quiet -and -not $WhatIf) {
        Write-Host '  This folder came from a ZIP. Download the new ZIP from DPAD''s project page (Code > Download ZIP).'
        try { $script:Zip = "$(Read-Host '  Drag the downloaded ZIP onto this window and press Enter (or just press Enter to stop)')".Trim().Trim('"') } catch {}
    }
    if (-not $Zip) {
        Write-Host '  Nothing was changed. To update: download the ZIP, then run  update.cmd -Zip "C:\path\to\the.zip"'
        exit 0
    }
    if (-not (Test-Path -LiteralPath $Zip -PathType Leaf)) { Stop-Setup 'That ZIP file was not found.' 'Check the path and try again.' }
    if ($WhatIf) { Write-Would "replace DPAD's program files with those in $Zip, keeping config\ and data\"; return }
    $work = Join-Path ([IO.Path]::GetTempPath()) "dpad-update-$([guid]::NewGuid().ToString('n'))"
    try {
        $new = Expand-Download (Get-Item -LiteralPath $Zip).FullName $work
        if (-not $Yes -and -not (Confirm-Yes "Replace the program files in $Root with this ZIP? Your settings are kept.")) {
            Write-Host '  Nothing was changed.'
            exit 0
        }
        Stop-Dpad $Root
        Backup-Settings
        Copy-Update $new $Root
    } finally {
        if (Test-Path -LiteralPath $work) { Remove-Item -LiteralPath $work -Recurse -Force -Confirm:$false -ErrorAction SilentlyContinue }
    }
}

if ($MyInvocation.InvocationName -eq '.') { return }    # dot-sourced by tests: define the functions only
try {
    if ((Test-IsAdmin) -and -not $WhatIf) { Stop-Setup 'This is running as administrator.' 'Run update.cmd normally.' }
    Write-Step 'Updating DPAD'
    [void](Confirm-SafeFolder $Root)
    if (Test-Path -LiteralPath (Join-Path $Root '.git')) { Update-FromGit } else { Update-FromZip }
    if ($WhatIf) { Write-Would 'run install.ps1 again to update the packages and start DPAD'; exit 0 }
    # A new process, so that the updated install.ps1 and its functions are the ones that run.
    Set-Location -LiteralPath $Root
    & (Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe') -NoProfile -ExecutionPolicy Bypass -File (Join-Path $Root 'install.ps1') -Quiet
    if ($LASTEXITCODE -ne 0) { exit 1 }
    Write-Host 'DPAD is up to date. If the iPad cannot connect any more, run install.cmd and say yes to the firewall step.'
} catch {
    Write-Failure $_
    exit 1
}
exit 0
