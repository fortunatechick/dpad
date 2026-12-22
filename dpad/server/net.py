"""This PC's LAN addresses, best first, and the <name>.local advertisement."""
import asyncio
import ipaddress
import re
import socket
import time
from typing import NamedTuple

import psutil

from dpad.server.logs import failure, log

CHECK_EVERY = 5.0
HOTSPOT_IP = "192.168.137.1"     # fixed by Windows
ASLEEP = 30.0                    # s; a longer gap between two checks means the PC slept
ADAPTERS = r"SYSTEM\CurrentControlSet\Control\Network\{4D36E972-E325-11CE-BFC1-08002BE10318}"
BUSES = ("PCI\\", "USB\\", "SD\\", "PCMCIA\\", "ACPI\\", "VMBUS\\")     # a card, a dongle, or the network card of a PC that is itself virtual
VIRTUAL = re.compile(r"vethernet|virtual|vmware|vbox|hyper-v|wsl|docker|vpn|tap|tun\b|tunnel|wireguard|tailscale|zerotier|hamachi|radmin|"
                     r"nordlynx|openvpn|warp|loopback|bluetooth", re.I)
_cache: tuple[float, list["Address"]] = (float("-inf"), [])


class Address(NamedTuple):
    ip: str
    adapter: str        # as Windows names it, such as "Wi-Fi"
    real: bool          # a network card, not a VPN, a virtual machine or WSL


def _primary() -> str | None:
    """Address of the default route. Connecting a UDP socket sends nothing."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))
            return s.getsockname()[0]
    except OSError:
        return None


def _hardware() -> dict[str, bool]:
    """Adapter name -> True for a real card, from how Windows attached it. Names alone can be translated or changed by the user."""
    import winreg
    out = {}
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, ADAPTERS) as top:
            for i in range(winreg.QueryInfoKey(top)[0]):
                try:
                    with winreg.OpenKey(top, winreg.EnumKey(top, i) + r"\Connection") as k:
                        name = winreg.QueryValueEx(k, "Name")[0]
                        out[name] = str(winreg.QueryValueEx(k, "PnpInstanceID")[0]).upper().startswith(BUSES)
                except OSError:
                    continue
    except OSError:
        pass
    return out


def rank(found: list[tuple[str, str]], primary: str | None, hardware: dict[str, bool]) -> list[Address]:
    """(ip, adapter) pairs, best first: real cards before virtual ones, then the default route, then home addresses. A VPN often
    takes over the default route, and an iPad cannot reach its address. A virtual switch that carries it still comes before the other virtual ones."""
    out = [Address(ip, name, hardware.get(name, not VIRTUAL.search(name)) and ip != HOTSPOT_IP) for ip, name in found]
    return sorted(out, key=lambda a: (not a.real, a.ip != primary, not ipaddress.ip_address(a.ip).is_private, a.ip))


def scan() -> list[Address]:
    """IPv4 addresses of adapters that are up."""
    stats = psutil.net_if_stats()
    found = []
    for name, addrs in psutil.net_if_addrs().items():
        if name in stats and stats[name].isup:
            for a in addrs:
                if a.family == socket.AF_INET:
                    ip = ipaddress.ip_address(a.address)
                    if not (ip.is_loopback or ip.is_link_local or ip.is_unspecified):
                        found.append((a.address, name))
    return rank(found, _primary(), _hardware())


def addresses() -> list[Address]:
    global _cache
    now = time.monotonic()
    if now - _cache[0] >= CHECK_EVERY:
        try:
            _cache = (now, scan())
        except OSError as e:
            _cache = (now, _cache[1])
            failure("Reading network addresses", e)
    return _cache[1]


def lan_ips() -> list[str]:
    return [a.ip for a in addresses()]


def urls(name: str, port: int, ips: list[str] | None = None) -> list[str]:
    """What to open on the iPad, the best first. The name keeps working when the address changes."""
    return [f"http://{host}:{port}" for host in (f"{name}.local", *(lan_ips() if ips is None else ips)[:5])]


def port_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            s.bind(("0.0.0.0", port))
            return True
        except OSError:
            return False


def reachable() -> list[str]:
    """Where to answer for the .local name: every real network, else the best guess, plus the Windows Mobile Hotspot when it is on."""
    all = addresses()
    main = [a.ip for a in all if a.real][:4] or [a.ip for a in all if a.ip != HOTSPOT_IP][:1]
    return main + [a.ip for a in all if a.ip == HOTSPOT_IP]


def _zeroconf(ip: str):
    from zeroconf.asyncio import AsyncZeroconf
    return AsyncZeroconf(interfaces=[ip])


class Advertiser:
    """One responder per network, so a pad is only told the address it can reach: on the home
    Wi-Fi the hotspot address leads nowhere, and Safari may try it first."""

    def __init__(self, port: int, name: str = "dpad", ips=reachable, factory=_zeroconf):
        self.port, self.name, self.ips, self.factory = port, name + ".local", ips, factory
        self.zcs: list = []
        self.current: list[str] = []

    async def update(self) -> None:
        """Register again when the address changes."""
        want = self.ips()
        if want == self.current:
            return
        await self.close()
        if not want:
            return
        from zeroconf import ServiceInfo
        try:
            for ip in want:
                info = ServiceInfo("_http._tcp.local.", f"DPAD ({self.name[:-6]})._http._tcp.local.", port=self.port,
                                   addresses=[socket.inet_aton(ip)], server=self.name + ".")
                self.zcs.append(self.factory(ip))
                await (await self.zcs[-1].async_register_service(info, allow_name_change=True))
        except Exception:
            await self.close()
            raise
        self.current = want
        log.info("Advertising the .local name on %d network(s)", len(want))

    async def close(self) -> None:
        zcs, self.zcs, self.current = self.zcs, [], []
        for zc in zcs:
            try:
                await zc.async_unregister_all_services()
                await zc.async_close()
            except Exception as e:
                failure("Closing mDNS", e)

    async def run(self) -> None:
        last = time.monotonic()
        try:
            while True:
                try:
                    if time.monotonic() - last > ASLEEP:    # the sockets may not have survived, even if the address did
                        await self.close()
                    last = time.monotonic()
                    await self.update()
                except Exception as e:
                    failure("Advertising the .local name", e)
                await asyncio.sleep(CHECK_EVERY)
        finally:
            await self.close()
