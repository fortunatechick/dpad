"""Health checks for the setup wizard. They only look, they run in threads, and an answer that does not come in time is None ("unknown")."""
import asyncio
import ctypes
import os
import re
import struct
import sys
import time
from pathlib import Path
from typing import Any, Callable

from dpad import contract as C
from dpad.server import files, net
from dpad.server.logs import failure

FIREWALL = r"SYSTEM\CurrentControlSet\Services\SharedAccess\Parameters\FirewallPolicy"
FRESH = 5.0         # s an answer is reused for; the wizard asks again and again while the user fixes something
PATIENCE = 3.0      # s one request waits for a slow check


def version() -> str:
    try:
        return (C.ROOT / "VERSION").read_text("utf-8").strip()[:20] or "unknown"
    except OSError:
        return "unknown"


def windows() -> str:
    build = sys.getwindowsversion().build
    return f"Windows {11 if build >= 22000 else 10} (build {build})"


def elevated() -> bool:
    return bool(ctypes.windll.shell32.IsUserAnAdmin())


def programs() -> set[str]:
    """This Python as the firewall sees it: a virtual environment's python.exe only starts the real one."""
    out = set()
    for exe in (sys.executable, getattr(sys, "_base_executable", None)):
        if exe:
            out |= {str(Path(exe).with_name(n)).lower() for n in ("python.exe", "pythonw.exe")}
    return out


# ---------------------------------------------------------------- firewall and network
def parse_rule(text: str) -> dict[str, list[str]]:
    """'v2.31|Action=Allow|Active=TRUE|Dir=In|...' -> {'action': ['allow'], ...}"""
    out: dict[str, list[str]] = {}
    for part in text.split("|"):
        key, eq, value = part.partition("=")
        if eq:
            out.setdefault(key.lower(), []).append(value.lower())
    return out


def _covers(rule: dict[str, list[str]], port: int, apps: set[str], profile: str) -> bool:
    if rule.get("dir") != ["in"] or rule.get("active") != ["true"] or profile not in rule.get("profile", [profile]):
        return False
    if rule.get("protocol", ["6"]) != ["6"]:
        return False
    if any(k in rule for k in ("svc", "apppkgid", "luauth", "luown")):       # a service's or a Store app's own rule
        return False
    if "app" in rule and os.path.expandvars(rule["app"][0]).lower() not in apps:
        return False
    ports = rule.get("lport", []) + rule.get("lport2_10", [])
    return not ports or any(int(a) <= port <= int(b or a) for a, b in re.findall(r"^(\d+)(?:-(\d+))?$", "\n".join(ports), re.M))


def judge(rules: list[str], port: int, apps: set[str], profile: str = "private") -> bool:
    """Whether the rules let an iPad in. A block always beats an allow."""
    hits = [r for r in map(parse_rule, rules) if _covers(r, port, apps, profile)]
    allow = [r for r in hits if r.get("action") == ["allow"] and ("lport" in r or "lport2_10" in r or "app" in r)]
    return bool(allow) and not any(r.get("action") == ["block"] for r in hits)


def firewall(port: int) -> bool | None:
    import winreg
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, FIREWALL + r"\StandardProfile") as k:
        if not winreg.QueryValueEx(k, "EnableFirewall")[0]:
            return True
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, FIREWALL + r"\FirewallRules") as k:
        rules = [winreg.EnumValue(k, i)[1] for i in range(winreg.QueryInfoKey(k)[1])]
    return judge([r for r in rules if isinstance(r, str)], port, programs())


def _categories() -> dict[str, int]:
    """{adapter id: 0 Public, 1 Private, 2 Domain} from the Network List Manager. Adapter ids do not pass through its scripting
    interface, so the few calls needed are described here."""
    from ctypes import POINTER, c_ulong
    from comtypes import COMMETHOD, GUID, HRESULT, CoCreateInstance
    from comtypes.automation import IDispatch

    def interface(name: str, iid: str, methods: dict[int, tuple]) -> type:
        """methods: slot after IDispatch -> COMMETHOD arguments; the slots between are only counted."""
        table = [COMMETHOD([], HRESULT, *methods.get(i, (f"_unused{i}",))) for i in range(max(methods) + 1)]
        return type(name, (IDispatch,), {"_iid_": GUID(iid), "_methods_": table})

    out = lambda kind, name: (["out"], POINTER(kind), name)
    Network = interface("INetwork", "{DCB00002-570F-4A9B-8D69-199FDBA5723B}", {11: ("GetCategory", out(c_ulong, "category"))})
    Connection = interface("INetworkConnection", "{DCB00005-570F-4A9B-8D69-199FDBA5723B}", {
        0: ("GetNetwork", out(POINTER(Network), "network")), 5: ("GetAdapterId", out(GUID, "id"))})
    Connections = interface("IEnumNetworkConnections", "{DCB00006-570F-4A9B-8D69-199FDBA5723B}", {
        1: ("Next", (["in"], c_ulong, "count"), out(POINTER(Connection), "item"), out(c_ulong, "fetched"))})
    Manager = interface("INetworkListManager", "{DCB00000-570F-4A9B-8D69-199FDBA5723B}", {
        2: ("GetNetworkConnections", out(POINTER(Connections), "all"))})
    found, all = {}, CoCreateInstance(GUID("{DCB00C01-570F-4A9B-8D69-199FDBA5723B}"), interface=Manager).GetNetworkConnections()
    while True:
        item, count = all.Next(1)
        if not count:
            return found
        found[str(item.GetAdapterId()).upper()] = item.GetNetwork().GetCategory()


def network_private() -> bool | None:
    """Whether Windows treats the network the iPad would use as Private. None if there is no telling."""
    import winreg
    import comtypes     # noqa: F401  before CoInitializeEx: it sets up COM for the thread that imports it
    best = next((a.adapter for a in net.addresses() if a.real), None)
    if best is None:
        return None
    ole = ctypes.WinDLL("ole32")
    started = ole.CoInitializeEx(None, 0) >= 0
    try:
        found = _categories()
    finally:
        if started:
            ole.CoUninitialize()
    for id, category in found.items():
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, rf"{net.ADAPTERS}\{id}\Connection") as k:
                if winreg.QueryValueEx(k, "Name")[0] == best:
                    return category != 0
        except OSError:
            continue
    return None


# ---------------------------------------------------------------- the list
class Checks:
    """Each slow look runs on its own and only once at a time, however often the page asks."""

    def __init__(self, port: int, looks: dict[str, Callable[[], bool | None]] | None = None):
        self.port = port
        self.looks = looks or {
            "network": network_private, "firewall": lambda: firewall(port),
            "folder": lambda: files.writable(C.data_dir()) and files.writable(C.config_dir())}
        self.known: dict[str, tuple[float, bool | None]] = {}
        self.running: dict[str, asyncio.Task] = {}

    async def _look(self, name: str) -> None:
        try:
            ok = await asyncio.to_thread(self.looks[name])
        except Exception as e:
            failure(f"Checking the {name}", e)
            ok = None
        self.known[name] = time.monotonic(), ok

    async def _all(self) -> dict[str, bool | None]:
        now = time.monotonic()
        for name in self.looks:
            if now - self.known.get(name, (float("-inf"),))[0] >= FRESH and (name not in self.running or self.running[name].done()):
                self.running[name] = asyncio.create_task(self._look(name))
        if waiting := [t for t in self.running.values() if not t.done()]:
            await asyncio.wait(waiting, timeout=PATIENCE)
        return {name: self.known.get(name, (0, None))[1] for name in self.looks}

    async def list(self, notices: list[str | None], extension: bool) -> list[dict[str, Any]]:
        seen = await self._all()
        build, py = sys.getwindowsversion().build, sys.version_info
        store = "windowsapps" in (sys.base_prefix + sys.executable).lower()
        good = (3, 11) <= py[:2] <= (3, 13) and struct.calcsize("P") == 8 and not store

        def item(id: str, ok: bool | None, title: str, fix: str) -> dict[str, Any]:
            return {"id": id, "ok": ok, "title": title, "fix": "" if ok else fix}
        out = [
            item("port", True, f"DPAD answers on port {self.port}", ""),
            item("lan", bool(net.lan_ips()), "This PC is on a network", "Connect this PC to the same Wi-Fi or router as the iPad."),
            item("network", seen["network"], "Windows trusts this network",
                 "In Windows Settings, under Network & internet, open the network you are on and choose Private."),
            item("firewall", seen["firewall"], "Windows Firewall lets the iPad in",
                 "Right-click scripts\\firewall.ps1 in the DPAD folder, choose Run with PowerShell, and answer Yes."),
            item("admin", not elevated(), "DPAD runs without administrator rights", "Quit DPAD and start it normally, not as administrator."),
            item("python", good, "Python fits", "Install 64-bit Python 3.12 from python.org, not from the Microsoft Store, then run install.ps1 again."),
            item("windows", build >= 17763, "Windows is recent enough", "Update Windows 10 to version 1809 or later."),
            item("folder", seen["folder"], "DPAD can save its files", "Move the DPAD folder to a place you own, such as Documents."),
            item("extension", True if extension else None, "Browser extension connected",
                 "Add the DPAD extension to your browser if you want its tabs on the iPad."),
        ]
        return out + [item(f"file{n}", False, "A settings file has a problem", text) for n, text in enumerate(t for t in notices if t)]
