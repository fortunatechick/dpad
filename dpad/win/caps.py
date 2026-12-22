"""What this copy of Windows and this Python can do. The one place that knows build numbers.

Everything DPAD uses exists from Windows 10 1809 on, so there is little to branch on; what differs from PC to PC is
hardware, settings and which optional packages are installed."""
from __future__ import annotations

import ctypes
import sys
from importlib.util import find_spec

OLDEST = 17763           # Windows 10 1809: media sessions, clipboard history
LIGHT_TASKBAR = 18362    # Windows 10 1903: the taskbar has its own light and dark setting
WINDOWS_11 = 22000
MISSING = "A part of DPAD is missing. Run the installer again."

# feature -> the packages it needs
NEEDS = {
    "sound": ("comtypes", "pycaw"),
    "media": ("winrt.windows.media.control", "winrt.windows.storage.streams"),
    "bluetooth": ("winrt.windows.devices.bluetooth", "winrt.windows.devices.enumeration", "winrt.windows.devices.radios"),
    "brightness": ("screen_brightness_control",),
    "stats": ("psutil",),
    "weather": ("httpx",),
    "app list and power": ("win32api", "pythoncom"),
    "pictures": ("PIL",),
}


def build() -> int:
    return sys.getwindowsversion().build


def windows_11() -> bool:
    return build() >= WINDOWS_11


def name() -> str:
    return f"Windows {11 if windows_11() else 10} (build {build()})"


def supported() -> bool:
    return build() >= OLDEST


def light_taskbar() -> bool:
    return build() >= LIGHT_TASKBAR


def have(module: str) -> bool:
    """Is it installed? Looks without loading it."""
    try:
        return find_spec(module) is not None
    except (ImportError, ValueError):       # a parent package is missing or broken
        return False


def features() -> dict[str, bool]:
    return {f: all(map(have, modules)) for f, modules in NEEDS.items()}


def displays() -> int:
    return ctypes.windll.user32.GetSystemMetrics(80)


def can_hibernate() -> bool:
    return bool(ctypes.WinDLL("powrprof").IsPwrHibernateAllowed() & 0xFF)       # a BOOLEAN: only the low byte counts


def modern_standby() -> bool:
    """This PC sleeps by turning its screen off (S0), and has no classic sleep."""
    caps = (ctypes.c_ubyte * 128)()         # SYSTEM_POWER_CAPABILITIES: S1 to S3 at 3 to 5, AoAc at 20
    return bool(ctypes.WinDLL("powrprof").GetPwrCapabilities(caps) & 0xFF) and bool(caps[20]) and not any(caps[3:6])
