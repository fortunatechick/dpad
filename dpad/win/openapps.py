"""Which app tiles belong to an app that has a window, and which app is in front, while a pad is connected."""
from __future__ import annotations

import asyncio

from dpad.contract import AppRef

from . import _win32
from .base import Poller
from .windows import _exe_of


class OpenApps(Poller):
    EVERY = 1.5

    def __init__(self):
        self.refs: dict[str, AppRef] = {}

    def watch(self, refs: dict[str, AppRef]) -> None:
        self.refs = dict(refs)
        if self.active and self._loop:
            self._restart()

    def read(self) -> list[str]:
        refs, exes, aumids = self.refs, set(), set()
        packaged = any(_exe_of(r) is None and r.kind == "app" for r in refs.values())
        for hwnd in _win32.app_windows() if refs else []:
            exes.add(_win32.window_exe(hwnd))
            if packaged:
                aumids.add(_win32.process_aumid(_win32.app_pid(hwnd)).lower())
        return sorted(i for i, r in refs.items()
                      if (_exe_of(r) in exes if _exe_of(r) else r.kind == "app" and r.target.lower() in aumids))

    async def poll(self) -> None:
        self._emit({"apps.open": await asyncio.to_thread(self.read)})

    async def start(self, publish) -> None:
        self._begin(publish)
        self._emit({"apps.open": []})
        if self.refs:
            await self.poll()


class Focus(Poller):
    """Process name of the app in front, never its title. Two cheap calls per look, unless the window changed."""

    EVERY = 0.35

    def __init__(self):
        self._seen: int | None = None
        self._exe: str | None = None

    def read(self) -> str | None:
        hwnd = _win32.GetForegroundWindow()
        if not hwnd:                    # between two windows, or the lock screen: keep the last answer
            return self._exe
        if hwnd != self._seen:
            pid = _win32.app_pid(hwnd)
            exe = _win32.process_exe(pid)
            # A Store app's frame comes up before the app is inside it: look again next time.
            self._seen = None if exe.lower() == "applicationframehost.exe" else hwnd
            if self._seen:
                self._exe = None if not exe or _win32.is_shell(hwnd) else exe
        return self._exe

    async def poll(self) -> None:
        self._emit({"app.focused": self.read()})

    async def start(self, publish) -> None:
        self._begin(publish)
        self._emit({"app.focused": None})


provider, focus = OpenApps(), Focus()
