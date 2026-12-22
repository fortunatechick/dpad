<#
Removes what setup added for this DPAD folder: shortcuts, start with Windows, firewall rules and .venv.
Your layouts and paired iPads are only deleted if you say so. Other DPAD folders are not touched.
  -WhatIf           list the steps and change nothing
  -Quiet            ask nothing (keeps your settings)
  -RemoveUserData   also delete config\ and data\
#>
param([switch]$WhatIf, [switch]$Quiet, [switch]$RemoveUserData)
$ErrorActionPreference = 'Stop'
$Root = $PSScriptRoot
. (Join-Path $Root 'scripts\common.ps1')

# Delete a folder that is directly inside this install, and never one that only links elsewhere.
function Remove-OwnFolder([string]$Name) {
    $path = Join-Path $Root $Name
    if (-not (Test-Path -LiteralPath $path)) { return }
    if ((Get-Item -LiteralPath $path -Force).LinkType) { Write-Host "  $path is a link to another place, so it is left alone."; return }
    if ($WhatIf) { Write-Would "delete $path"; return }
    Remove-Item -LiteralPath $path -Recurse -Force -Confirm:$false
    Write-Host "  Deleted $path"
}

function Remove-Shortcuts([string[]]$Folders) {
    foreach ($link in @(Get-OwnLinks $Folders $Root)) {
        if ($WhatIf) { Write-Would "delete the shortcut $link"; continue }
        Remove-Item -LiteralPath $link -Force -Confirm:$false
        Write-Host "  Deleted the shortcut $link"
    }
}

function Remove-Startup {
    if ((Get-StartupState (Get-StartupCommand) $Root) -ne 'this') { return }
    if ($WhatIf) { Write-Would 'turn off "Start with Windows"'; return }
    Remove-ItemProperty -LiteralPath $RunKey -Name 'DPAD' -Confirm:$false
    Write-Host '  "Start with Windows" is off.'
}

function Remove-Firewall {
    if (-not @(Get-OwnRules $Root).Count) { return }
    if ($WhatIf) { Write-Would 'remove this DPAD''s firewall rules (Windows asks for permission)'; return }
    Write-Host '  Removing the firewall rules needs administrator permission; Windows will ask.'
    if ((Invoke-Firewall $Root $false $true) -eq 'ok') { Write-Host '  Firewall rules removed.' }
    else { Write-Host "  The firewall rules are still there. Run uninstall.cmd again, or delete the group $(Get-RulePrefix $Root) in wf.msc." -ForegroundColor Yellow }
}

if ($MyInvocation.InvocationName -eq '.') { return }    # dot-sourced by tests: define the functions only
try {
    if ((Test-IsAdmin) -and -not $WhatIf) { Stop-Setup 'This is running as administrator.' 'Run uninstall.cmd normally.' }
    if (-not (Test-Path -LiteralPath (Join-Path $Root 'dpad\__main__.py'))) {
        Stop-Setup 'This does not look like a DPAD folder.' 'Run uninstall.cmd from the DPAD folder.'
    }
    Write-Step "Removing DPAD from $Root"
    if (-not $Quiet -and -not $WhatIf -and -not (Confirm-Yes 'Remove DPAD''s shortcuts, startup entry, firewall rules and packages?')) {
        Write-Host '  Nothing was changed.'
        exit 0
    }
    Set-Location -LiteralPath $Root
    if ($WhatIf) { Write-Would 'close DPAD if it is running from this folder' } else { Stop-Dpad $Root }
    Remove-Startup
    Remove-Shortcuts ([Environment]::GetFolderPath('Programs')), ([Environment]::GetFolderPath('Desktop'))
    Remove-Firewall
    Remove-OwnFolder '.venv'
    if ($RemoveUserData -or (Confirm-Yes 'Also delete your layouts, settings and paired iPads (config and data)? This cannot be undone.')) {
        Remove-OwnFolder 'config'
        Remove-OwnFolder 'data'
    } else { Write-Host '  Your layouts and pairings are kept in config and data.' }
    Write-Step 'Done'
    Write-Host '  You can now delete this folder. If you loaded the browser extension, remove it on the browser''s extensions page.'
} catch {
    Write-Failure $_
    exit 1
}
exit 0
