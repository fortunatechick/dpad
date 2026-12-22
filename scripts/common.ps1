# Functions shared by install.ps1, update.ps1, uninstall.ps1 and firewall.ps1. Dot-sourcing this changes nothing on the PC.
# Keep these files plain ASCII: Windows PowerShell 5.1 reads a file without a BOM in the PC's local code page.

# Started from PowerShell 7, this process inherits module folders whose modules do not load here. Look in our own first.
$env:PSModulePath = "$PSHOME\Modules;$env:PSModulePath"

$MinBuild = 17763                               # Windows 10 1809
$PythonVersions = '3.13', '3.12', '3.11'        # newest first; requirements.lock.txt has wheels for these
$DownloadPage = 'https://www.python.org/downloads/windows/'
$WingetId = 'Python.Python.3.13'
$RunKey = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run'

# ---- messages -------------------------------------------------------------------------------------------------
# Every failure is one plain sentence and what to do about it.
function Stop-Setup([string]$What, [string]$Fix) {
    $e = New-Object System.Exception $What
    $e.Data['fix'] = $Fix
    throw $e
}

function Write-Failure($ErrorRecord) {
    $e = $ErrorRecord.Exception
    Write-Host ''
    if ($e.Data.Contains('fix')) {
        Write-Host "PROBLEM: $($e.Message)" -ForegroundColor Red
        Write-Host "WHAT TO DO: $($e.Data['fix'])" -ForegroundColor Yellow
    } else {
        Write-Host "PROBLEM: Something unexpected went wrong: $($e.Message)" -ForegroundColor Red
        Write-Host 'WHAT TO DO: Run this again. If it happens again, report it with the text above.' -ForegroundColor Yellow
    }
}

function Write-Step([string]$Text) { Write-Host ''; Write-Host "== $Text" -ForegroundColor Cyan }
function Write-Would([string]$Text) { Write-Host "  would: $Text" }

# Only "y" or "yes" is a yes. With -Quiet, with -WhatIf, or with nobody to ask, the answer is no.
function Confirm-Yes([string]$Question) {
    if ($script:Quiet -or $script:WhatIf) { return $false }
    try { $answer = Read-Host "$Question [y/N]" } catch { return $false }
    return "$answer".Trim() -match '^(y|yes)$'
}

# ---- this install ---------------------------------------------------------------------------------------------
function Get-InstallHash([string]$Root) {
    $sha = [Security.Cryptography.SHA256]::Create()
    $bytes = $sha.ComputeHash([Text.Encoding]::UTF8.GetBytes($Root.TrimEnd('\').ToLowerInvariant()))
    return -join ($bytes[0..3] | ForEach-Object { $_.ToString('x2') })
}

# True when $Path is inside this install. "C:\DPAD 2\x" is not inside "C:\DPAD".
function Test-Inside([string]$Path, [string]$Root) {
    if (-not $Path) { return $false }
    return $Path.StartsWith($Root.TrimEnd('\') + '\', [StringComparison]::OrdinalIgnoreCase)
}

# True when a command line names a file of this install.
function Test-Mentions([string]$Text, [string]$Root) {
    if (-not $Text) { return $false }
    return $Text.IndexOf($Root.TrimEnd('\') + '\', [StringComparison]::OrdinalIgnoreCase) -ge 0
}

function Test-IsAdmin {
    $me = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
    return $me.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
}

function Get-HostPort([string]$Root) {
    $file = Join-Path $Root 'config\host.json'
    if (Test-Path -LiteralPath $file) {
        try {
            $port = (Get-Content -LiteralPath $file -Raw -Encoding UTF8 | ConvertFrom-Json).port
            if ("$port" -match '^\d+$' -and [int]$port -ge 1024 -and [int]$port -le 65535) { return [int]$port }
        } catch { Write-Host "  config\host.json could not be read, so the usual port 7420 is used." -ForegroundColor Yellow }
    }
    return 7420
}

# ---- Windows and Python ---------------------------------------------------------------------------------------
function Get-WindowsProblem([int]$Build, [bool]$Is64Bit, [string]$LanguageMode = 'FullLanguage') {
    if ($Build -lt $MinBuild) { return 'This version of Windows is too old.', 'Update to Windows 10 version 1809 or later, or Windows 11.' }
    if (-not $Is64Bit) { return 'This PC runs 32-bit Windows, which DPAD does not support.', 'Use a PC with 64-bit Windows 10 or 11.' }
    if ($LanguageMode -ne 'FullLanguage') { return 'A company policy limits PowerShell on this PC.', 'Ask your IT department, or use your own PC.' }
    return $null
}

# Run a program; its stderr must not stop the script. Returns the exit code and the lines it printed.
function Invoke-Native([string]$Exe, [string[]]$Arguments, [switch]$Show) {
    $ErrorActionPreference = 'Continue'
    $lines = New-Object System.Collections.Generic.List[string]
    try {
        & $Exe @Arguments 2>&1 | ForEach-Object { $lines.Add("$_"); if ($Show) { Write-Host "  $_" } }
        $code = $LASTEXITCODE
    } catch {
        $lines.Add($_.Exception.Message)
        $code = -1
    }
    return New-Object psobject -Property @{ Code = $code; Lines = $lines.ToArray() }
}

# The Microsoft Store's "python.exe" is a stub or a sandboxed build: startup entries and settings do not work there.
function Test-StorePath([string]$Path) { return $Path -match '\\WindowsApps\\' }

# No double quotes in here: Windows PowerShell 5.1 loses them when it passes arguments on.
$PythonProbe = "import sys,json,struct,sysconfig,importlib.util as u; print(json.dumps({'version':'%d.%d.%d'%sys.version_info[:3]," +
    "'bits':struct.calcsize('P')*8,'exe':sys.executable,'base':sys.base_prefix,'platform':sysconfig.get_platform()," +
    "'freethreaded':bool(sysconfig.get_config_var('Py_GIL_DISABLED'))," +
    "'missing':[n for n in ('tkinter','_tkinter','venv','ensurepip') if u.find_spec(n) is None]}))"

function Get-PythonInfo([string]$Exe) {
    if (-not $Exe -or (Test-StorePath $Exe) -or -not (Test-Path -LiteralPath $Exe -PathType Leaf)) { return $null }
    $old = $env:PYTHONIOENCODING
    $env:PYTHONIOENCODING = 'utf-8'
    try { [Console]::OutputEncoding = New-Object Text.UTF8Encoding $false } catch {}
    $r = Invoke-Native $Exe '-I', '-c', $PythonProbe
    $env:PYTHONIOENCODING = $old
    if ($r.Code -ne 0) { return $null }
    try { return $r.Lines[-1] | ConvertFrom-Json } catch { return $null }
}

# Why DPAD cannot use this Python, or $null when it can.
function Get-PythonProblem($Info) {
    if (-not $Info) { return 'does not run' }
    $minor = ($Info.version -split '\.')[0..1] -join '.'
    if ($PythonVersions -notcontains $minor) { return "is version $($Info.version)" }
    if ($Info.bits -ne 64) { return 'is 32-bit' }
    if ((Test-StorePath $Info.base) -or (Test-StorePath $Info.exe)) { return 'is the Microsoft Store version' }
    if ($Info.freethreaded) { return 'is the experimental free-threaded build' }
    if (@($Info.missing).Count) { return "lacks parts DPAD needs ($(@($Info.missing) -join ', '))" }
    return $null
}

# Where Python might be, best first: what python.org and winget register, then the py launcher, then PATH.
function Get-PythonPaths {
    foreach ($hive in 'HKCU:\Software\Python\PythonCore', 'HKLM:\Software\Python\PythonCore') {
        foreach ($key in @(Get-ChildItem -Path $hive -ErrorAction SilentlyContinue)) {
            $at = Get-ItemProperty -LiteralPath "$($key.PSPath)\InstallPath" -ErrorAction SilentlyContinue
            if ($at.ExecutablePath) { $at.ExecutablePath }
            elseif ($at.'(default)') { Join-Path $at.'(default)' 'python.exe' }
        }
    }
    foreach ($v in $PythonVersions) { Join-Path $env:LOCALAPPDATA "Programs\Python\Python$($v -replace '\.')\python.exe" }
    if (Get-Command py.exe -ErrorAction SilentlyContinue) {
        foreach ($line in (Invoke-Native 'py.exe' '-0p').Lines) { if ($line -match '([A-Za-z]:\\.*python\.exe)\s*$') { $Matches[1] } }
    }
    foreach ($c in @(Get-Command python.exe -All -ErrorAction SilentlyContinue)) { $c.Source }
}

# The newest usable Python among $Paths; among equal versions the one listed first. $Probe is replaced in tests.
function Select-Python([string[]]$Paths, [scriptblock]$Probe = { param($p) Get-PythonInfo $p }) {
    $best = $null
    foreach ($path in @($Paths | Where-Object { $_ } | Select-Object -Unique)) {
        if (Test-StorePath $path) { continue }
        $info = & $Probe $path
        if (Get-PythonProblem $info) { continue }
        if (-not $best -or [version]$info.version -gt [version]$best.version) { $best = $info }
    }
    return $best
}

# ---- packages -------------------------------------------------------------------------------------------------
# Turn pip's output into one sentence and what to do.
function Get-PipProblem([string]$Text) {
    if ($Text -match 'DO NOT MATCH THE HASHES') {
        return 'A downloaded file was damaged or altered on the way.', 'Run install.cmd again; on a work or school network, try another network.'
    }
    if ($Text -match 'CERTIFICATE_VERIFY_FAILED|SSLError') {
        return 'The secure connection to the download site (pypi.org) failed.',
            'Check the date and time on this PC; antivirus or a work network may be reading the traffic, so try another network.'
    }
    if ($Text -match 'ProxyError|Proxy Authentication|407 ') {
        return 'The network proxy refused the download.', 'Set the HTTPS_PROXY environment variable to your proxy address, or use another network.'
    }
    if ($Text -match 'NewConnectionError|getaddrinfo|ConnectionError|Connection to .* timed out|Read timed out|Network is unreachable|from versions: none') {
        return 'The packages could not be downloaded.', 'Check the internet connection (and proxy, if you use one), then run install.cmd again.'
    }
    if ($Text -match 'No space left|not enough space') { return 'The disk is full.', 'Free about 300 MB and run install.cmd again.' }
    if ($Text -match 'WinError 5\b|Access is denied|Permission denied|WinError 32\b') {
        return 'A file could not be replaced because something is using or guarding it.', 'Quit DPAD, pause your antivirus if it blocked Python, then run install.cmd again.'
    }
    if ($Text -match 'WinError 206|filename or extension is too long|enable-long-paths') {
        return 'The folder path is too long for Windows.', 'Move the DPAD folder somewhere shorter, such as %LOCALAPPDATA%\DPAD, and run install.cmd again.'
    }
    return 'The packages could not be installed.', 'Look at the end of data\install.log, then run install.cmd again.'
}

# ---- running DPAD ---------------------------------------------------------------------------------------------
function Get-AllProcesses { Get-CimInstance Win32_Process -ErrorAction SilentlyContinue }

# Processes started from this install's .venv. The venv's python.exe starts the real Python as a child
# with the same command line, so both show up here. Another DPAD on this PC never does.
function Get-DpadProcesses([string]$Root) {
    $venv = Join-Path $Root '.venv'
    @(Get-AllProcesses | Where-Object {
        $_.ProcessId -ne $PID -and $_.Name -match '^pythonw?\.exe$' -and
        ((Test-Inside $_.ExecutablePath $venv) -or (Test-Mentions $_.CommandLine $venv) -or
         (Test-Mentions $_.CommandLine (Join-Path $Root 'dpad')))
    })
}

function Stop-Dpad([string]$Root) {
    $running = @(Get-DpadProcesses $Root)
    if (-not $running.Count) { return }
    Write-Host '  DPAD is running; closing it so its files can be replaced.'
    foreach ($p in $running) { Stop-Process -Id $p.ProcessId -Force -Confirm:$false -ErrorAction SilentlyContinue }
    for ($i = 0; $i -lt 20 -and @(Get-DpadProcesses $Root).Count; $i++) { Start-Sleep -Milliseconds 250 }
}

# The process listening on a port, unless it is this install.
function Get-PortOwner([int]$Port, [string]$Root) {
    $mine = @(Get-DpadProcesses $Root | ForEach-Object { $_.ProcessId })
    $c = Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue |
        Where-Object { $mine -notcontains $_.OwningProcess } | Select-Object -First 1
    if ($c) { return $c.OwningProcess }
    return $null
}

# Start a program that lives on after this window closes. Start-Process is avoided: it misreads [ ] in folder names.
function Start-Detached([string]$Exe, [string]$Arguments, [string]$Folder) {
    $info = New-Object Diagnostics.ProcessStartInfo $Exe, $Arguments
    $info.WorkingDirectory = $Folder
    $info.UseShellExecute = $true
    [void][Diagnostics.Process]::Start($info)
}

# Run a command as administrator (Windows asks first). It is passed whole, so no file that could be swapped runs with
# those rights. Returns the exit code, or $null if refused.
function Invoke-Elevated([string]$Command) {
    $info = New-Object Diagnostics.ProcessStartInfo (Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe')
    $info.Arguments = '-NoProfile -EncodedCommand ' + [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($Command))
    $info.Verb = 'runas'
    $info.UseShellExecute = $true
    $info.WorkingDirectory = $env:SystemRoot
    try { $p = [Diagnostics.Process]::Start($info) } catch [System.ComponentModel.Win32Exception] { return $null }
    $p.WaitForExit()
    return $p.ExitCode
}

# ---- shortcuts ------------------------------------------------------------------------------------------------
# The usual WScript.Shell mangles folder names outside the PC's code page, so this uses the Unicode shell interface.
function Initialize-ShellLink {
    if ('Dpad.ShellLink' -as [type]) { return }
    Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
using System.Runtime.InteropServices.ComTypes;
using System.Text;
namespace Dpad {
    [ComImport, Guid("00021401-0000-0000-C000-000000000046")] class CShellLink {}
    [ComImport, Guid("000214F9-0000-0000-C000-000000000046"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface IShellLinkW {
        void GetPath([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder file, int max, IntPtr find, uint flags);
        void GetIDList(out IntPtr list);
        void SetIDList(IntPtr list);
        void GetDescription([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder name, int max);
        void SetDescription([MarshalAs(UnmanagedType.LPWStr)] string name);
        void GetWorkingDirectory([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder dir, int max);
        void SetWorkingDirectory([MarshalAs(UnmanagedType.LPWStr)] string dir);
        void GetArguments([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder args, int max);
        void SetArguments([MarshalAs(UnmanagedType.LPWStr)] string args);
        void GetHotkey(out short key);
        void SetHotkey(short key);
        void GetShowCmd(out int show);
        void SetShowCmd(int show);
        void GetIconLocation([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder icon, int max, out int index);
        void SetIconLocation([MarshalAs(UnmanagedType.LPWStr)] string icon, int index);
        void SetRelativePath([MarshalAs(UnmanagedType.LPWStr)] string path, uint reserved);
        void Resolve(IntPtr window, uint flags);
        void SetPath([MarshalAs(UnmanagedType.LPWStr)] string file);
    }
    public static class ShellLink {
        public static void Save(string link, string target, string args, string folder, string icon) {
            IShellLinkW s = (IShellLinkW)new CShellLink();
            s.SetPath(target);
            s.SetArguments(args);
            s.SetWorkingDirectory(folder);
            s.SetDescription("DPAD");
            if (!String.IsNullOrEmpty(icon)) s.SetIconLocation(icon, 0);
            ((IPersistFile)s).Save(link, true);
        }
        public static string Target(string link) {
            IShellLinkW s = (IShellLinkW)new CShellLink();
            ((IPersistFile)s).Load(link, 0);
            StringBuilder path = new StringBuilder(1024);
            s.GetPath(path, path.Capacity, IntPtr.Zero, 4);
            return path.ToString();
        }
    }
}
'@
}

function Save-Link([string]$Link, [string]$Target, [string]$Arguments, [string]$Folder, [string]$Icon) {
    Initialize-ShellLink
    [Dpad.ShellLink]::Save($Link, $Target, $Arguments, $Folder, $Icon)
}

function Get-LinkTarget([string]$Link) {
    try { Initialize-ShellLink; return [Dpad.ShellLink]::Target($Link) } catch { return $null }
}

# "DPAD.lnk", unless that name already belongs to something else, such as a second DPAD folder.
function Get-LinkPath([string]$Folder, [string]$Root) {
    $plain = Join-Path $Folder 'DPAD.lnk'
    if (-not (Test-Path -LiteralPath $plain) -or (Test-Inside (Get-LinkTarget $plain) $Root)) { return $plain }
    return Join-Path $Folder "DPAD ($(Get-InstallHash $Root)).lnk"
}

# Shortcuts in $Folders that open this install, and no others.
function Get-OwnLinks([string[]]$Folders, [string]$Root) {
    foreach ($folder in $Folders) {
        if (-not $folder) { continue }
        foreach ($link in @(Get-ChildItem -LiteralPath $folder -Filter 'DPAD*.lnk' -File -ErrorAction SilentlyContinue)) {
            if (Test-Inside (Get-LinkTarget $link.FullName) $Root) { $link.FullName }
        }
    }
}

# ---- start with Windows ---------------------------------------------------------------------------------------
function Get-StartupCommand { return (Get-ItemProperty -LiteralPath $RunKey -Name 'DPAD' -ErrorAction SilentlyContinue).DPAD }

# 'off', 'this' install, or 'other' DPAD folder.
function Get-StartupState([string]$Command, [string]$Root) {
    if (-not $Command) { return 'off' }
    if (Test-Mentions $Command $Root) { return 'this' }
    return 'other'
}

# ---- firewall -------------------------------------------------------------------------------------------------
# Rule names carry a fingerprint of the install folder, so two DPADs on one PC never touch each other's rules.
function Get-RulePrefix([string]$Root) { return "DPAD-$(Get-InstallHash $Root)" }

# Only rules whose name starts with this install's prefix.
function Get-OwnRules([string]$Root) { @(Get-NetFirewallRule -Name "$(Get-RulePrefix $Root)-*" -ErrorAction SilentlyContinue) }
function Remove-OwnRules([string]$Root) { foreach ($r in Get-OwnRules $Root) { Remove-NetFirewallRule -Name $r.Name -Confirm:$false } }

# A venv's python.exe only starts the real Python named in pyvenv.cfg, and the firewall sees the real one.
function Get-DpadPrograms([string]$Root) {
    $dirs = @(Join-Path $Root '.venv\Scripts')
    $cfg = Join-Path $Root '.venv\pyvenv.cfg'
    if (Test-Path -LiteralPath $cfg) {
        foreach ($line in Get-Content -LiteralPath $cfg -Encoding UTF8) { if ($line -match '^\s*home\s*=\s*(.+?)\s*$') { $dirs += $Matches[1] } }
    }
    foreach ($dir in $dirs) {
        foreach ($name in 'python.exe', 'pythonw.exe') {
            $exe = Join-Path $dir $name
            if (Test-Path -LiteralPath $exe -PathType Leaf) { $exe }
        }
    }
}

# The rules as data, one hashtable of New-NetFirewallRule arguments each.
function Get-RulePlan([string]$Root, [int]$Port, [string[]]$Programs, [bool]$Hotspot) {
    $prefix = Get-RulePrefix $Root
    $hash = Get-InstallHash $Root
    $n = 0
    foreach ($program in $Programs) {
        $n++
        $rule = {
            param($Id, $Title, $More)
            $r = @{ Name = "$prefix-$Id-$n"; DisplayName = "DPAD $hash - $Title"; Group = $prefix; Direction = 'Inbound'; Program = $program
                    Description = "DPAD in $Root" }
            foreach ($k in $More.Keys) { $r[$k] = $More[$k] }
            $r
        }
        & $rule 'tcp' "TCP $Port, private networks" @{ Protocol = 'TCP'; LocalPort = $Port; Action = 'Allow'; Profile = 'Private' }
        & $rule 'mdns' 'mDNS, private networks' @{ Protocol = 'UDP'; LocalPort = 5353; Action = 'Allow'; Profile = 'Private' }
        $block = @{ Protocol = 'TCP'; LocalPort = $Port; Action = 'Block'; Profile = 'Public' }
        if ($Hotspot) {
            # A block always beats an allow, so the block has to leave the hotspot address out.
            $block.LocalAddress = '0.0.0.0-192.168.137.0', '192.168.137.2-255.255.255.255'
            $from = @{ RemoteAddress = '192.168.137.0/24'; Profile = 'Public'; Action = 'Allow' }
            & $rule 'hotspot-tcp' "TCP $Port, own hotspot" ($from + @{ Protocol = 'TCP'; LocalPort = $Port; LocalAddress = '192.168.137.1' })
            & $rule 'hotspot-mdns' 'mDNS, own hotspot' ($from + @{ Protocol = 'UDP'; LocalPort = 5353 })
        }
        & $rule 'block' "block TCP $Port, public networks" $block
    }
}

# The whole of what runs as administrator: the functions above as they are in memory, and the values as data.
function Get-FirewallCommand([string]$Root, [int]$Port, [string[]]$Programs, [bool]$Hotspot, [bool]$Remove) {
    $json = @{ root = $Root; port = $Port; programs = @($Programs); hotspot = $Hotspot; remove = $Remove } | ConvertTo-Json -Compress
    $data = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($json))
    $functions = foreach ($name in 'Get-InstallHash', 'Get-RulePrefix', 'Get-OwnRules', 'Remove-OwnRules', 'Get-RulePlan') {
        "function $name {$((Get-Command $name).Definition)}"
    }
    $body = @'
try {
    $d = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('DATA')) | ConvertFrom-Json
    $plan = @(); if (-not $d.remove) { $plan = @(Get-RulePlan $d.root $d.port @($d.programs) $d.hotspot) }
    Remove-OwnRules $d.root
    foreach ($rule in $plan) { New-NetFirewallRule @rule | Out-Null }
} catch { Write-Host "PROBLEM: the firewall was not set up: $($_.Exception.Message)"; [void](Read-Host 'Press Enter to close this window'); exit 1 }
'@
    # Only Windows' own modules: a per-user module folder must not supply commands to an administrator.
    return (@("`$ErrorActionPreference = 'Stop'", '$env:PSModulePath = "$PSHOME\Modules"') + $functions + $body.Replace('DATA', $data)) -join "`n"
}

# The only way anything here becomes administrator. Returns 'ok', 'refused' (folder not safe), 'denied' or 'failed'.
function Invoke-Firewall([string]$Root, [bool]$Hotspot, [bool]$Remove) {
    $programs = @(Get-DpadPrograms $Root)
    if (-not $Remove -and -not $programs.Count) { Stop-Setup 'DPAD is not installed in this folder yet.' 'Run install.cmd first.' }
    if (-not (Confirm-SafeFolder $Root)) { return 'refused' }
    $code = Invoke-Elevated (Get-FirewallCommand $Root (Get-HostPort $Root) $programs $Hotspot $Remove)
    if ($null -eq $code) { return 'denied' }
    if ($code -ne 0) { return 'failed' }
    return 'ok'
}

# ---- who can change this folder -------------------------------------------------------------------------------
# A folder made at the top of a drive lets every user of the PC change it. Compared by SID, so any language works.
$TrustedSids = 'S-1-5-32-544', 'S-1-5-18', 'S-1-5-80-956008885-3418522649-1831038044-1853292631-2271478464'    # Administrators, SYSTEM, TrustedInstaller
$SaferPlace = '%LOCALAPPDATA%\DPAD'

function Get-MySid { return [Security.Principal.WindowsIdentity]::GetCurrent().User.Value }

function Get-AclEntries([string]$Path) {
    $acl = Get-Acl -LiteralPath $Path
    $sid = [Security.Principal.SecurityIdentifier]
    return @{ Owner = $acl.GetOwner($sid).Value; Rules = @($acl.GetAccessRules($true, $true, $sid) | ForEach-Object {
        @{ Sid = $_.IdentityReference.Value; Rights = [int]$_.FileSystemRights; Allow = "$($_.AccessControlType)" -eq 'Allow'
           InheritOnly = [bool]([int]$_.PropagationFlags -band 2) } }) }
}

# SIDs other than the trusted ones that hold any of $Mask on $Path. CREATOR OWNER only ever means whoever made the file.
# App container SIDs (S-1-15) only narrow what a sandboxed app may do; they give no other user access.
function Get-Writers([string]$Path, [int]$Mask, [bool]$CountInheritOnly) {
    $trusted = @($TrustedSids) + (Get-MySid)
    $acl = Get-AclEntries $Path
    if ($trusted -notcontains $acl.Owner) { $acl.Owner }
    foreach ($r in $acl.Rules) {
        if (-not $r.Allow -or -not ($r.Rights -band $Mask) -or $trusted -contains $r.Sid -or $r.Sid -eq 'S-1-3-0' -or $r.Sid -eq 'S-1-3-4' -or $r.Sid -like 'S-1-15-*') { continue }
        if ($r.InheritOnly -and -not $CountInheritOnly) { continue }
        $r.Sid
    }
}

# $null when only trusted accounts can change the install. Otherwise where the trouble is: 'parent' (a folder above
# lets others swap this one out), 'inside' (this folder or something in it) or 'unknown' (it could not be read).
function Get-FolderProblem([string]$Root) {
    $write = 0x500D0156      # write, create, delete, change permissions or owner, and the generic forms of those
    $swap = 0x100D0040       # delete or rename it or what it holds, change permissions or owner
    try {
        $up = [IO.Path]::GetDirectoryName($Root)
        while ($up) {
            $mask = $swap
            if (-not [IO.Path]::GetDirectoryName($up)) { $mask = $swap -band -bnot 0x10000 }    # a drive cannot be renamed
            $who = @(Get-Writers $up $mask $false)
            if ($who.Count) { return @{ Where = 'parent'; Path = $up; Sids = $who } }
            $up = [IO.Path]::GetDirectoryName($up)
        }
        $todo = New-Object System.Collections.Generic.Stack[string]
        $todo.Push($Root)
        while ($todo.Count) {
            $path = $todo.Pop()
            $who = @(Get-Writers $path $write ($path -eq $Root))
            if ($who.Count) { return @{ Where = 'inside'; Path = $path; Sids = $who } }
            $attributes = [IO.File]::GetAttributes($path)
            if (($attributes -band [IO.FileAttributes]::Directory) -and ($path -eq $Root -or -not ($attributes -band [IO.FileAttributes]::ReparsePoint))) {
                foreach ($child in [IO.Directory]::GetFileSystemEntries($path)) { $todo.Push($child) }
            }
        }
    } catch { return @{ Where = 'unknown'; Path = $Root; Sids = @() } }
    return $null
}

# Leave only this user, administrators and Windows able to change the install folder. Nothing outside it is changed.
function Protect-Folder([string]$Root) {
    if (-not [IO.Path]::GetDirectoryName($Root) -or -not (Test-Path -LiteralPath (Join-Path $Root 'dpad\__main__.py'))) { return }
    $me = Get-MySid
    $grant = @($me, 'S-1-5-32-544', 'S-1-5-18' | ForEach-Object { "*$($_):(OI)(CI)F" })
    [void](Invoke-Native 'icacls.exe' (@($Root, '/inheritance:r', '/grant:r') + $grant))
    foreach ($sid in @(Get-Writers $Root 0x500D0156 $true | Select-Object -Unique)) { [void](Invoke-Native 'icacls.exe' $Root, '/remove:g', "*$sid") }
    # What is inside goes back to inheriting from the folder. /L: a link is changed itself, never what it points to.
    [void](Invoke-Native 'icacls.exe' "$Root\*", '/reset', '/T', '/C', '/Q', '/L')
}

# True when the folder is safe, after offering to make it so. With -WhatIf it only says what it would do.
function Confirm-SafeFolder([string]$Root) {
    $problem = Get-FolderProblem $Root
    if (-not $problem) { return $true }
    $move = "Move the DPAD folder to $SaferPlace (paste that into the address bar of File Explorer) and run install.cmd there."
    Write-Host "  Other users of this PC could change DPAD's files here ($($problem.Path))." -ForegroundColor Yellow
    if ($problem.Where -ne 'inside') { Write-Host "  $move"; return $false }
    if ($script:WhatIf) { Write-Would "offer to restrict $Root to you, administrators and Windows (icacls)"; return $false }
    if (Confirm-Yes "Restrict this folder, $Root, so only you, administrators and Windows can change it?") {
        Protect-Folder $Root
        if (-not (Get-FolderProblem $Root)) { Write-Host '  Done.'; return $true }
        Write-Host '  That was not enough.' -ForegroundColor Yellow
    }
    Write-Host "  $move"
    return $false
}
