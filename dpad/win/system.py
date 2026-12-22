"""Brightness, dark mode, keep awake, lock and power."""
from __future__ import annotations

import asyncio
import ctypes
import winreg

from dpad.contract import ActionError

from . import _win32, caps
from .base import LoopThread, Poller, dry, log

THEME_KEY = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
ES_CONTINUOUS, ES_AWAKE = 0x80000000, 0x1 | 0x2      # system and display required
PANEL_EVERY, MONITOR_EVERY, NONE_EVERY = 5.0, 30.0, 60.0      # s; external monitors answer slowly


# ---------------------------------------------------------------- brightness
class Brightness(Poller):
    """The built-in panel, or an external monitor if there is no panel. Monitors are slow, so while one
    change is being applied newer values replace each other and only the latest is sent."""

    def __init__(self):
        self.worker = LoopThread("dpad-brightness")
        self._method: str | None = None
        self._wanted: float | None = None
        self._busy = False

    @staticmethod
    def _backend(method: str):
        """The library's own classes: its top-level functions re-identify every monitor on each call."""
        from screen_brightness_control import windows
        return {"wmi": windows.WMI, "vcp": windows.VCP}[method]

    def _read(self) -> float | None:
        for method in ([self._method] if self._method else ["wmi", "vcp"]):
            try:
                values = [v for v in self._backend(method).get_brightness() if v is not None]
            except Exception:
                values = []
            if values:
                self._method = method
                return min(100, max(0, values[0])) / 100
        self._method = None      # look again next time: a monitor may have been plugged in
        return None

    def _write(self, value: float) -> None:
        if self._method is None and self._read() is None:
            raise ActionError("No display here has adjustable brightness")
        try:
            self._backend(self._method).set_brightness(round(value * 100))
        except Exception as e:
            log.info("brightness: %s", e)
            self._method = None
            raise ActionError("The display did not accept that brightness") from None

    async def _sync(self) -> None:
        try:
            v = await self.worker.call(self._read)
        except ActionError:
            return
        if v is not None and not self._busy:
            self._emit({"display.brightness": v})

    async def set(self, value: float) -> None:
        if dry(f"brightness {value:.2f}"):
            return
        self._wanted = value
        if self._busy:
            return
        self._busy = True
        try:
            while (v := self._wanted) is not None:
                self._wanted = None
                await self.worker.call(self._write, v)
                self._emit({"display.brightness": round(v, 2)})
        finally:
            self._busy = False
            self._wanted = None

    async def poll(self) -> float:
        await self._sync()
        return {"wmi": PANEL_EVERY, "vcp": MONITOR_EVERY}.get(self._method, NONE_EVERY)

    async def start(self, publish) -> None:
        self._begin(publish)
        self.worker.start()
        self._first = asyncio.create_task(self._sync())      # reading monitors can take a second

    async def stop(self) -> None:
        await super().stop()
        await self.worker.stop()


# ---------------------------------------------------------------- dark mode and keep awake
def read_dark() -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, THEME_KEY) as k:
            return winreg.QueryValueEx(k, "AppsUseLightTheme")[0] == 0
    except OSError:
        return False


def write_dark(dark: bool) -> None:
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, THEME_KEY, 0, winreg.KEY_SET_VALUE) as k:
        for name in ("AppsUseLightTheme", "SystemUsesLightTheme")[:2 if caps.light_taskbar() else 1]:
            winreg.SetValueEx(k, name, 0, winreg.REG_DWORD, 0 if dark else 1)
    _win32.SendMessageTimeout(0xFFFF, 0x1A, 0, "ImmersiveColorSet", 0x2, 200, None)     # WM_SETTINGCHANGE


class Desk(Poller):
    """Dark mode follows the registry, whoever changes it. Keep awake lasts until DPAD stops."""

    EVERY = 2.0

    def __init__(self):
        self.awake = False

    async def poll(self) -> None:
        self._emit({"system.darkMode": read_dark()})

    async def start(self, publish) -> None:
        self._begin(publish)
        self._emit({"system.darkMode": read_dark(), "system.keepAwake": self.awake})

    def keep_awake(self, on: bool) -> None:
        # Tied to the calling thread: always the host's event loop thread.
        if not _win32.SetThreadExecutionState(ES_CONTINUOUS | (ES_AWAKE if on else 0)):
            raise ActionError("Windows refused to change keep awake")
        self.awake = on
        self._emit({"system.keepAwake": on})

    async def stop(self) -> None:
        if self.awake:
            self.keep_awake(False)
        await super().stop()


brightness, desk = Brightness(), Desk()


async def _dark(a, phase):
    if not dry("toggle dark mode"):
        try:
            await asyncio.to_thread(write_dark, not read_dark())
        except OSError:
            raise ActionError("Windows did not let DPAD change dark mode") from None
        await desk.poll()


async def _awake(a, phase):
    if not dry("toggle keep awake"):
        desk.keep_awake(not desk.awake)


# ---------------------------------------------------------------- lock and power
def _lock() -> None:
    if not _win32.LockWorkStation():
        raise ActionError("Windows refused to lock")


def _display_off() -> None:
    _win32.PostMessage(0xFFFF, 0x112, 0xF170, 2)      # WM_SYSCOMMAND, SC_MONITORPOWER, off


def _shutdown_privilege() -> None:
    import win32api
    import win32security as s
    token = s.OpenProcessToken(win32api.GetCurrentProcess(), s.TOKEN_ADJUST_PRIVILEGES | s.TOKEN_QUERY)
    s.AdjustTokenPrivileges(token, False, [(s.LookupPrivilegeValue(None, s.SE_SHUTDOWN_NAME), s.SE_PRIVILEGE_ENABLED)])


def _suspend(hibernate: bool) -> bool:
    return bool(ctypes.WinDLL("powrprof").SetSuspendState(int(hibernate), 0, 0) & 0xFF)      # returns after waking


def _sleep() -> None:
    if not _suspend(False):
        if not caps.modern_standby():
            raise OSError("SetSuspendState failed")
        _display_off()          # that is how these PCs go to sleep


def _hibernate() -> None:
    if not _suspend(True):
        raise OSError("SetSuspendState failed")


def _hibernate_ready() -> None:
    if not caps.can_hibernate():
        raise ActionError("Hibernate is turned off on this PC")


def _exit_windows(flags: int) -> None:
    import win32api
    win32api.ExitWindowsEx(flags, 0x80000000)      # planned; apps may still ask to save


def _power(name: str, fn, *args, ready=None, privilege: bool = True, delay: float = 0.4):
    """Runs just after the reply, so the pad hears back before the PC goes away. What can be refused is asked first."""
    async def later():
        await asyncio.sleep(delay)
        try:
            await asyncio.to_thread(fn, *args)
        except Exception as e:
            log.error("%s failed: %s", name, e)

    async def run(a, phase):
        if dry(name):
            return
        if ready:
            ready()
        try:
            if privilege:
                _shutdown_privilege()
        except ImportError:
            raise
        except Exception:
            raise ActionError(f"Windows does not let this account {name} the PC") from None
        from .windows import _tasks
        task = asyncio.create_task(later())
        _tasks.add(task)
        task.add_done_callback(_tasks.discard)
    return run


async def _lock_action(a, phase):
    if not dry("lock"):
        _lock()


async def _display_action(a, phase):
    if not dry("display off"):
        _display_off()


ACTIONS = {
    "system.darkMode.toggle": _dark, "system.keepAwake.toggle": _awake,
    "system.lock": _lock_action, "system.displayOff": _display_action,
    "system.sleep": _power("sleep", _sleep),
    "system.hibernate": _power("hibernate", _hibernate, ready=_hibernate_ready),
    "system.signOut": _power("sign out of", _exit_windows, 0x0, privilege=False),
    "system.restart": _power("restart", _exit_windows, 0x2),
    "system.shutdown": _power("shut down", _exit_windows, 0x8 | 0x400000),      # power off, fast startup
}
SETTERS = {"display.brightness": brightness.set}
