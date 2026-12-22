"""Setup, update, uninstall and firewall scripts: parsed, dry-run and exercised with fakes. Nothing on the PC changes."""
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ["install.ps1", "update.ps1", "uninstall.ps1", "scripts/common.ps1", "scripts/firewall.ps1"]
POWERSHELL = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/WindowsPowerShell/v1.0/powershell.exe"
pytestmark = pytest.mark.skipif(not POWERSHELL.is_file(), reason="needs Windows PowerShell")


def quote(path) -> str:
    return "'" + str(path).replace("'", "''") + "'"


def run(script: Path, *args: str, env=None) -> subprocess.CompletedProcess:
    return subprocess.run([str(POWERSHELL), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(script), *args],
                          capture_output=True, text=True, errors="replace", timeout=50, env=env)


def ps(tmp_path: Path, body: str):
    """Run `body` with the shared and firewall functions loaded; it ends by writing one object as JSON."""
    script = tmp_path / "case.ps1"
    script.write_text("$ErrorActionPreference = 'Stop'\n[Console]::OutputEncoding = [Text.Encoding]::UTF8\n"
                      f". {quote(ROOT / 'scripts/firewall.ps1')}\n{body}", encoding="utf-8-sig")
    r = subprocess.run([str(POWERSHELL), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(script)],
                       capture_output=True, encoding="utf-8", errors="replace", timeout=50)
    assert r.returncode == 0, r.stdout + r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


def test_scripts_are_ascii_and_parse(tmp_path):
    for name in SCRIPTS:
        assert (ROOT / name).read_bytes().isascii(), name
    files = ",".join(quote(ROOT / n) for n in SCRIPTS)
    errors = ps(tmp_path, f"""
$found = @(foreach ($f in {files}) {{ $e = $null
    [void][Management.Automation.Language.Parser]::ParseFile($f, [ref]$null, [ref]$e); $e | ForEach-Object {{ "$f $_" }} }})
ConvertTo-Json -InputObject @{{ errors = $found }} -Compress""")
    assert errors["errors"] == []


def test_lock_files_pin_and_hash_everything():
    def key(name):
        return re.sub(r"[-_.]+", "-", name).lower()

    pins = {}
    for name in ("requirements.lock.txt", "requirements-dev.txt"):
        for block in re.split(r"\n(?=[A-Za-z])", (ROOT / name).read_text()):
            if "==" in block.split("\n")[0] and not block.startswith("#"):
                package = key(block.split("==")[0])
                assert "--hash=sha256:" in block, package
                pins[package] = name
    wanted = [x for x in (ROOT / "requirements.txt").read_text().splitlines() if x and not x.startswith("#")]
    assert wanted and [x for x in wanted if pins.get(key(x)) != "requirements.lock.txt"] == []
    assert pins["pytest"] == "requirements-dev.txt"


def test_windows_python_and_pip_checks(tmp_path):
    out = ps(tmp_path, r"""
$info = { param($v, $bits, $base) [pscustomobject]@{ version = $v; bits = $bits; base = $base; exe = "$base\python.exe"; freethreaded = $false; missing = @() } }
$fake = @{ 'C:\a\python.exe' = (& $info '3.14.0' 64 'C:\a'); 'C:\b\python.exe' = (& $info '3.11.9' 64 'C:\b')
           'C:\c\python.exe' = (& $info '3.12.4' 64 'C:\c'); 'C:\d\python.exe' = (& $info '3.13.1' 32 'C:\d')
           'C:\e\python.exe' = (& $info '3.13.1' 64 'C:\Program Files\WindowsApps\Python') }
$asked = New-Object System.Collections.Generic.List[string]
$picked = Select-Python (@($fake.Keys | Sort-Object) + 'C:\Users\x\AppData\Local\Microsoft\WindowsApps\python.exe') { param($p) $asked.Add($p); $fake[$p] }
@{ picked = $picked.version; stub = @($asked | Where-Object { $_ -match 'WindowsApps' }).Count
   old = [bool](Get-WindowsProblem 17134 $true); bit32 = [bool](Get-WindowsProblem 19045 $false); ok = [bool](Get-WindowsProblem 17763 $true)
   offline = (Get-PipProblem 'NewConnectionError: getaddrinfo failed')[0]; hash = (Get-PipProblem 'THESE PACKAGES DO NOT MATCH THE HASHES')[0] } | ConvertTo-Json -Compress""")
    assert out["picked"] == "3.12.4" and out["stub"] == 0
    assert out["old"] and out["bit32"] and not out["ok"]
    assert "could not be downloaded" in out["offline"] and "damaged" in out["hash"]


def test_only_this_install_is_touched(tmp_path):
    out = ps(tmp_path, r"""
$root = 'C:\Tools\DPAD [1]'
function Get-AllProcesses {
    $p = { param($id, $name, $exe, $line) [pscustomobject]@{ ProcessId = $id; Name = $name; ExecutablePath = $exe; CommandLine = $line } }
    & $p 1 'pythonw.exe' "$root\.venv\Scripts\pythonw.exe" 'pythonw -m dpad'
    & $p 2 'pythonw.exe' 'C:\Python\pythonw.exe' "`"$root\.venv\Scripts\pythonw.exe`" -m dpad"
    & $p 3 'pythonw.exe' 'C:\Tools\DPAD [1] copy\.venv\Scripts\pythonw.exe' 'pythonw -m dpad'
    & $p 4 'python.exe' 'C:\Python\python.exe' 'python -m dpad'
    & $p 5 'notepad.exe' 'C:\Windows\notepad.exe' "notepad `"$root\.venv\x`""
}
$links = Join-Path $PSScriptRoot 'links'
New-Item -ItemType Directory $links | Out-Null
'DPAD.lnk', 'DPAD (other).lnk' | ForEach-Object { New-Item -ItemType File (Join-Path $links $_) | Out-Null }
function Get-LinkTarget($link) { if ($link -like '*other*') { "$root\.venv\Scripts\pythonw.exe" } else { 'D:\Else\DPAD\pythonw.exe' } }
@{ pids = @(Get-DpadProcesses $root | ForEach-Object ProcessId)
   mine = @(Get-OwnLinks @($links) $root | Split-Path -Leaf)
   new = Split-Path -Leaf (Get-LinkPath $links $root)
   hash = Get-InstallHash $root; same = Get-InstallHash 'c:\tools\dpad [1]\'
   startup = @((Get-StartupState $null $root), (Get-StartupState "`"$root\.venv\Scripts\pythonw.exe`" x" $root),
               (Get-StartupState '"D:\Else\pythonw.exe" "D:\Else\dpad\__main__.py"' $root)) } | ConvertTo-Json -Compress""")
    assert out["pids"] == [1, 2]
    assert out["mine"] == ["DPAD (other).lnk"]
    assert out["new"] == f"DPAD ({out['hash']}).lnk" and out["hash"] == out["same"]
    assert out["startup"] == ["off", "this", "other"]


def test_firewall_rules(tmp_path):
    root = tmp_path / "DPAD é [2]"
    (root / "config").mkdir(parents=True)
    (root / "config/host.json").write_text('{"port": 7555}')
    for folder in (root / ".venv/Scripts", tmp_path / "Python"):
        folder.mkdir(parents=True)
        (folder / "pythonw.exe").write_bytes(b"")
    (root / ".venv/pyvenv.cfg").write_text(f"home = {tmp_path / 'Python'}\n", encoding="utf-8")
    out = ps(tmp_path, f"""
$root = {quote(root)}
$prefix = Get-RulePrefix $root
$store = New-Object System.Collections.ArrayList
foreach ($n in 'DPAD (TCP 7420, private networks)', 'DPAD-00000000-tcp-1', "$prefix-old-9") {{ [void]$store.Add(@{{ Name = $n }}) }}
function Get-NetFirewallRule {{ param($Name, $ErrorAction) $store | Where-Object {{ $_.Name -like $Name }} | ForEach-Object {{ [pscustomobject]$_ }} }}
function Remove-NetFirewallRule {{ param($Name, [switch]$Confirm) foreach ($r in @($store | Where-Object {{ $_.Name -eq $Name }})) {{ $store.Remove($r) }} }}
function New-NetFirewallRule {{ param($Name, $DisplayName, $Group, $Direction, $Program, $Description, $Protocol, $LocalPort, $Action, $Profile,
    $LocalAddress, $RemoteAddress) [void]$store.Add($PSBoundParameters) }}
function Apply($hotspot, $remove) {{
    & ([scriptblock]::Create((Get-FirewallCommand $root (Get-HostPort $root) @(Get-DpadPrograms $root) $hotspot $remove))) }}
Apply $false $false
$plain = $store.Count
Apply $true $false
$mine = @($store | Where-Object {{ $_.Name -like "$prefix-*" }})
Apply $false $true
$length = [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes((Get-FirewallCommand $root 7555 @(Get-DpadPrograms $root) $true $false))).Length
@{{ length = $length; plain = $plain; hotspot = $mine.Count; left = @($store | ForEach-Object {{ $_.Name }}); programs = @($mine | ForEach-Object {{ $_.Program }} | Select-Object -Unique)
   ports = @($mine | Where-Object {{ $_.Protocol -eq 'TCP' }} | ForEach-Object {{ $_.LocalPort }} | Select-Object -Unique)
   public = @($mine | Where-Object {{ $_.Profile -eq 'Public' -and $_.Action -eq 'Allow' }} | ForEach-Object {{ $_.RemoteAddress }} | Select-Object -Unique)
   names = @($mine | ForEach-Object {{ $_.Name }} | Select-Object -Unique).Count }} | ConvertTo-Json -Compress""")
    assert out["length"] < 20000                                                            # fits a command line
    assert out["left"] == ["DPAD (TCP 7420, private networks)", "DPAD-00000000-tcp-1"]      # never another install's
    assert out["plain"] == 2 + 2 * 3 and out["hotspot"] == out["names"] == 2 * 5
    assert len(out["programs"]) == 2 and out["ports"] == [7555] and out["public"] == ["192.168.137.0/24"]


def test_elevation_needs_a_folder_others_cannot_change(tmp_path):
    out = ps(tmp_path, r"""
$me = Get-MySid; $users = 'S-1-5-11'
$entry = { param($sid, $rights, $inheritOnly) @{ Sid = $sid; Rights = $rights; Allow = $true; InheritOnly = $inheritOnly } }
$script:acl = @{}
function Get-AclEntries($path) { if ($script:acl[$path]) { $script:acl[$path] } else { @{ Owner = $me; Rules = @(& $entry $me 0x1F01FF $false) } } }
$root = Join-Path $PSScriptRoot 'app'
New-Item -ItemType Directory (Join-Path $root 'dpad') | Out-Null
$drive = [IO.Path]::GetPathRoot($root)
$script:acl[$drive] = @{ Owner = 'S-1-5-18'; Rules = @((& $entry $users 4 $false), (& $entry $users 0x1301BF $true)) }   # as C:\ is
$fine = Get-FolderProblem $root
$script:acl[$root] = @{ Owner = $me; Rules = @(& $entry $users 0x1301BF $false) }
$open = (Get-FolderProblem $root).Where
$script:WhatIf = $false; $script:Quiet = $true
$script:elevated = 0
function Invoke-Elevated($c) { $script:elevated++; 0 }
$refused = Invoke-Firewall $root $false $true
$script:acl.Remove($root)
$script:acl[$PSScriptRoot] = @{ Owner = $users; Rules = @() }
$parent = (Get-FolderProblem $root).Where
$script:acl.Remove($PSScriptRoot)
$allowed = Invoke-Firewall $root $false $true
@{ fine = $null -eq $fine; open = $open; parent = $parent; refused = $refused; allowed = $allowed; elevated = $script:elevated } | ConvertTo-Json -Compress""")
    assert out == {"fine": True, "open": "inside", "parent": "parent", "refused": "refused", "allowed": "ok", "elevated": 1}


def test_restricting_a_real_folder(tmp_path):
    """Real permissions, on a folder made here."""
    out = ps(tmp_path, r"""
$root = Join-Path $PSScriptRoot 'open [1]'
New-Item -ItemType Directory (Join-Path $PSScriptRoot 'open [1]\dpad') | Out-Null
[IO.File]::WriteAllText("$root\dpad\__main__.py", '')
[void](Invoke-Native 'icacls.exe' $root, '/grant', '*S-1-5-11:(OI)(CI)M')
[void](Invoke-Native 'icacls.exe' "$root\dpad\__main__.py", '/grant', '*S-1-1-0:M')
$before = (Get-FolderProblem $root).Where
Protect-Folder $root
$after = Get-FolderProblem $root
@{ before = $before; after = "$($after.Where) $($after.Path) $($after.Sids)".Trim() } | ConvertTo-Json -Compress""")
    assert out == {"before": "inside", "after": ""}


def test_started_from_powershell_7(tmp_path, monkeypatch):
    """PowerShell 7 hands down its own module folders, and its modules do not load in Windows PowerShell."""
    module = tmp_path / "seven" / "Microsoft.PowerShell.Security"
    module.mkdir(parents=True)
    (module / "Microsoft.PowerShell.Security.psd1").write_text(
        "@{ ModuleVersion = '7.0.0.0'; CompatiblePSEditions = @('Core'); PowerShellVersion = '7.0'; CmdletsToExport = @('Get-Acl') }")
    inherited = os.environ.get("PSModulePath", "")
    monkeypatch.setenv("PSModulePath", f"{module.parent};{inherited}")
    out = ps(tmp_path, "@{ owner = [bool](Get-Acl -LiteralPath $PSScriptRoot).Owner } | ConvertTo-Json -Compress")
    assert out == {"owner": True}


def test_shortcut_keeps_unicode_paths(tmp_path):
    """Saved to a .dat file, so no real shortcut is made."""
    out = ps(tmp_path, r"""
$folder = Join-Path $PSScriptRoot ([string][char]0x65E5 + ' [x]')
[void][IO.Directory]::CreateDirectory($folder)
$target = Join-Path $folder 'pythonw.exe'
[IO.File]::WriteAllText($target, '')
$file = Join-Path $folder 'link.dat'
Save-Link $file $target '-m dpad' $folder ''
@{ target = $target; back = Get-LinkTarget $file } | ConvertTo-Json -Compress""")
    assert out["back"] == out["target"]


def test_zip_update_keeps_the_users_files(tmp_path):
    for base, text in ((tmp_path / "new", "new"), (tmp_path / "old [1]", "old")):
        for name in ("dpad/a.py", "config/layout.json", "data/tokens.json", "README.md"):
            (base / name).parent.mkdir(parents=True, exist_ok=True)
            (base / name).write_text(text)
    ps(tmp_path, f". {quote(ROOT / 'update.ps1')}\nCopy-Update {quote(tmp_path / 'new')} {quote(tmp_path / 'old [1]')}\n'{{}}'")
    old = tmp_path / "old [1]"
    assert [(old / n).read_text() for n in ("dpad/a.py", "README.md", "config/layout.json", "data/tokens.json")] == ["new", "new", "old", "old"]
    assert not (old / "dpad/dpad").exists()


def test_dry_runs_change_nothing(tmp_path):
    root = tmp_path / "My Tools (x86) [beta] é" / "DPAD"
    for name in ("dpad", "scripts"):
        shutil.copytree(ROOT / name, root / name, ignore=shutil.ignore_patterns("__pycache__"))
    for name in ("install.ps1", "update.ps1", "uninstall.ps1", "install.cmd", "requirements.lock.txt"):
        shutil.copy(ROOT / name, root / name)
    before = sorted((p, p.stat().st_mtime_ns) for p in root.rglob("*"))
    (tmp_path / "temp").mkdir()
    env = {**os.environ, "TEMP": str(tmp_path / "temp")}       # pytest's own folder is inside the real TEMP
    for script, says in (("install.ps1", "would: add a DPAD shortcut"), ("update.ps1", "Nothing was changed"),
                         ("uninstall.ps1", "Removing DPAD from"), ("scripts/firewall.ps1", "would: Allow TCP 7420 Private")):
        r = run(root / script, "-WhatIf", env=env)
        assert r.returncode == 0 and says in r.stdout, f"{script}: {r.stdout}{r.stderr}"
    assert sorted((p, p.stat().st_mtime_ns) for p in root.rglob("*")) == before
    r = run(root / "install.ps1", "-WhatIf")                    # from a temporary folder, as if run inside the ZIP
    assert r.returncode == 1 and "Extract All" in r.stdout
