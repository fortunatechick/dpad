# Lets the iPad reach this DPAD on Private networks only. Needs administrator rights, and asks Windows for them.
# Nothing from this folder runs with them: the command is passed whole (see Get-FirewallCommand in common.ps1).
#   allow  TCP <port>  Private   the pad page and its socket
#   allow  UDP 5353    Private   mDNS, so the iPad can find dpad.local
#   block  TCP <port>  Public    existing Python rules may allow every port on Public networks; this wins
# <port> comes from config\host.json (7420 unless changed). The rules apply only to the Python this DPAD runs on.
# -Hotspot also allows this PC's own Mobile Hotspot (always 192.168.137.x), which Windows usually treats as
#   Public. Other Public networks stay blocked. Run again without -Hotspot to undo it.
# -Remove takes this install's rules away. -WhatIf shows the rules and changes nothing.
# It does not turn the firewall on or off, touch any rule it did not create, or change any network's profile.
param([switch]$Hotspot, [switch]$Remove, [switch]$WhatIf, [switch]$NoPause)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'common.ps1')

# Windows adds "block" rules itself if someone presses Cancel on its firewall question, and a block always wins.
function Show-Warnings([string]$Root) {
    $prefix = Get-RulePrefix $Root
    $blocking = @(foreach ($program in Get-DpadPrograms $Root) {
        Get-NetFirewallApplicationFilter -Program $program -ErrorAction SilentlyContinue | Get-NetFirewallRule -ErrorAction SilentlyContinue |
            Where-Object { $_.Direction -eq 'Inbound' -and $_.Action -eq 'Block' -and $_.Enabled -eq 'True' -and
                           $_.Name -notlike "$prefix-*" -and "$($_.Profile)" -match 'Private|Any' }
    })
    if ($blocking.Count) {
        Write-Host "Warning: other rules block Python on Private networks, so the iPad may not connect: $(($blocking | ForEach-Object DisplayName | Select-Object -Unique) -join ', ')" -ForegroundColor Yellow
        Write-Host 'To fix: press Win+R, run wf.msc, open Inbound Rules, and delete or disable those blocking rules.'
    }
    if (@(Get-NetFirewallProfile -ErrorAction SilentlyContinue | Where-Object { "$($_.Enabled)" -ne 'True' }).Count) {
        Write-Host 'Note: Windows Firewall is off for some networks. DPAD leaves it as it is.'
    }
    foreach ($net in @(Get-NetConnectionProfile -ErrorAction SilentlyContinue)) {
        Write-Host "Network ""$($net.Name)"" is $($net.NetworkCategory)."
        if ("$($net.NetworkCategory)" -eq 'Public') {
            Write-Host '  DPAD is blocked on Public networks. If this is your own home network, make it Private:'
            Write-Host '  Settings > Network & internet > (your Wi-Fi or Ethernet) > Network profile: Private.'
        }
    }
}

if ($MyInvocation.InvocationName -eq '.') { return }    # dot-sourced by tests: define the functions only
$Root = Split-Path -Parent $PSScriptRoot
$code = 0
try {
    $port = Get-HostPort $Root
    if ($WhatIf) {
        if ($Remove) { Write-Would "remove the firewall rules named $(Get-RulePrefix $Root)-*" }
        else {
            $programs = @(Get-DpadPrograms $Root)
            if (-not $programs.Count) { $programs = @(Join-Path $Root '.venv\Scripts\pythonw.exe') }
            foreach ($r in Get-RulePlan $Root $port $programs $Hotspot) { Write-Would "$($r.Action) $($r.Protocol) $($r.LocalPort) $($r.Profile) for $($r.Program)" }
        }
    } else {
        if (Test-IsAdmin) { Stop-Setup 'This is running as administrator.' 'Run it normally; Windows asks for permission when it is needed.' }
        $result = Invoke-Firewall $Root ([bool]$Hotspot) ([bool]$Remove)
        if ($result -eq 'refused') { Stop-Setup 'The firewall was not changed, because this folder is not safe yet.' 'Follow the advice above.' }
        if ($result -eq 'denied') { Stop-Setup 'Permission was not given, so the firewall is unchanged.' 'Run this again and answer Yes.' }
        if ($result -eq 'failed') { Stop-Setup 'The firewall rules were not set up.' 'Run this again; a company policy may forbid firewall changes.' }
        if ($Remove) { Write-Host 'This DPAD''s firewall rules are removed.' }
        else {
            Get-OwnRules $Root | Format-Table DisplayName, Action, Profile, Enabled -AutoSize | Out-Host
            Show-Warnings $Root
        }
    }
} catch {
    Write-Failure $_
    $code = 1
}
if (-not $NoPause -and -not $WhatIf) { try { [void](Read-Host 'Press Enter to close this window') } catch {} }
exit $code
