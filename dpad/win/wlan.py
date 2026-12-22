"""Wi-Fi through Windows' own wlanapi: the current network, nearby saved ones, and switching between them."""
from __future__ import annotations

import ctypes as c
from ctypes import wintypes as w

CURRENT = 7                   # wlan_intf_opcode_current_connection
CONNECTED = 1                 # wlan_interface_state_connected
SAVED = 2                     # WLAN_AVAILABLE_NETWORK_HAS_PROFILE
NOT_NOW = 5023                # ERROR_INVALID_STATE
DENIED = 5                    # Windows keeps network names back while Location is off


class GUID(c.Structure):
    _fields_ = [("a", w.DWORD), ("b", w.WORD), ("c", w.WORD), ("d", c.c_ubyte * 8)]


class Interface(c.Structure):
    _fields_ = [("guid", GUID), ("desc", w.WCHAR * 256), ("state", c.c_int)]


class Interfaces(c.Structure):
    _fields_ = [("count", w.DWORD), ("index", w.DWORD), ("items", Interface * 1)]


class Ssid(c.Structure):
    _fields_ = [("length", w.ULONG), ("raw", c.c_ubyte * 32)]

    def text(self) -> str:
        return bytes(self.raw[:min(self.length, 32)]).decode("utf-8", "replace").replace("\0", "")


class Network(c.Structure):
    _fields_ = [("profile", w.WCHAR * 256), ("ssid", Ssid), ("bss", c.c_int), ("bssids", w.ULONG), ("connectable", w.BOOL),
                ("reason", w.DWORD), ("phys", w.ULONG), ("phy", c.c_int * 8), ("more", w.BOOL), ("quality", w.ULONG),
                ("secure", w.BOOL), ("auth", c.c_int), ("cipher", c.c_int), ("flags", w.DWORD), ("reserved", w.DWORD)]


class Networks(c.Structure):
    _fields_ = [("count", w.DWORD), ("index", w.DWORD), ("items", Network * 1)]


class Connection(c.Structure):
    _fields_ = [("state", c.c_int), ("mode", c.c_int), ("profile", w.WCHAR * 256), ("ssid", Ssid), ("bss", c.c_int),
                ("bssid", c.c_ubyte * 6), ("phy", c.c_int), ("phy_index", w.ULONG), ("quality", w.ULONG),
                ("rx", w.ULONG), ("tx", w.ULONG), ("secure", w.BOOL), ("one_x", w.BOOL), ("auth", c.c_int), ("cipher", c.c_int)]


class Parameters(c.Structure):
    _fields_ = [("mode", c.c_int), ("profile", w.LPCWSTR), ("ssid", c.c_void_p), ("bssids", c.c_void_p), ("bss", c.c_int),
                ("flags", w.DWORD)]


class Refused(Exception):
    def __init__(self, code: int):
        super().__init__(f"wlan error {code}")
        self.code = code


class Wlan:
    """Use from one thread."""

    def __init__(self):
        self.api = api = c.WinDLL("wlanapi")
        ptr, guid = c.c_void_p, c.POINTER(GUID)
        for name, args in {
            "WlanOpenHandle": [w.DWORD, ptr, c.POINTER(w.DWORD), c.POINTER(w.HANDLE)],
            "WlanCloseHandle": [w.HANDLE, ptr],
            "WlanEnumInterfaces": [w.HANDLE, ptr, c.POINTER(c.POINTER(Interfaces))],
            "WlanQueryInterface": [w.HANDLE, guid, c.c_int, ptr, c.POINTER(w.DWORD), c.POINTER(c.POINTER(Connection)), ptr],
            "WlanGetAvailableNetworkList": [w.HANDLE, guid, w.DWORD, ptr, c.POINTER(c.POINTER(Networks))],
            "WlanScan": [w.HANDLE, guid, ptr, ptr, ptr],
            "WlanConnect": [w.HANDLE, guid, c.POINTER(Parameters), ptr],
        }.items():
            fn = getattr(api, name)
            fn.argtypes, fn.restype = args, w.DWORD
        api.WlanFreeMemory.argtypes, api.WlanFreeMemory.restype = [ptr], None
        self.handle = w.HANDLE()
        self._ok(api.WlanOpenHandle(2, None, c.byref(w.DWORD()), c.byref(self.handle)))

    @staticmethod
    def _ok(code: int) -> None:
        if code:
            raise Refused(code)

    def close(self) -> None:
        self.api.WlanCloseHandle(self.handle, None)

    def _adapter(self) -> tuple[GUID, int] | None:
        found = c.POINTER(Interfaces)()
        self._ok(self.api.WlanEnumInterfaces(self.handle, None, c.byref(found)))
        try:
            if not found.contents.count:
                return None
            items = c.cast(c.addressof(found.contents) + Interfaces.items.offset, c.POINTER(Interface))
            every = [items[i] for i in range(found.contents.count)]
            best = next((x for x in every if x.state == CONNECTED), every[0])       # a PC can have a second, unused adapter
            return GUID.from_buffer_copy(best.guid), best.state
        finally:
            self.api.WlanFreeMemory(found)

    def read(self) -> dict | None:
        """{current: (name, quality) or None, saved: {profile: (name, quality, secure)}}; None without a Wi-Fi adapter."""
        adapter = self._adapter()
        if adapter is None:
            return None
        guid, state = adapter
        current = None
        if state == CONNECTED:
            size, info = w.DWORD(), c.POINTER(Connection)()
            code = self.api.WlanQueryInterface(self.handle, c.byref(guid), CURRENT, None, c.byref(size), c.byref(info), None)
            if code != NOT_NOW:              # it dropped the network just now
                self._ok(code)
                current = info.contents.ssid.text(), info.contents.quality
                self.api.WlanFreeMemory(info)
        nets, saved = c.POINTER(Networks)(), {}
        self._ok(self.api.WlanGetAvailableNetworkList(self.handle, c.byref(guid), 0, None, c.byref(nets)))
        try:
            items = c.cast(c.addressof(nets.contents) + Networks.items.offset, c.POINTER(Network))
            for i in range(nets.contents.count):
                x = items[i]
                if x.flags & SAVED and x.profile and x.ssid.text():
                    saved[x.profile] = x.ssid.text(), x.quality, bool(x.secure)
        finally:
            self.api.WlanFreeMemory(nets)
        return dict(current=current, saved=saved)

    def scan(self) -> None:
        if adapter := self._adapter():
            self._ok(self.api.WlanScan(self.handle, c.byref(adapter[0]), None, None, None))

    def connect(self, profile: str) -> None:
        """Start joining a network this PC has already saved."""
        if adapter := self._adapter():
            p = Parameters(mode=0, profile=profile, bss=3)
            self._ok(self.api.WlanConnect(self.handle, c.byref(adapter[0]), c.byref(p), None))
