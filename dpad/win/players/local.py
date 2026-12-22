"""Players without a full media session, through ways that need no setup: window messages and command-line switches."""
from __future__ import annotations

import ctypes
import mmap
import re
import struct
import subprocess
import sys
from ctypes import wintypes as w

from dpad.contract import ActionError

from .. import _win32, keys
from .base import Player

_user32 = ctypes.WinDLL("user32")          # our own copy: _win32 declares SendMessageTimeout for text only
_find = _user32.FindWindowW
_find.restype, _find.argtypes = w.HWND, (w.LPCWSTR, w.LPCWSTR)
_send = _user32.SendMessageTimeoutW
_send.restype, _send.argtypes = w.LPARAM, (w.HWND, w.UINT, w.WPARAM, w.LPARAM, w.UINT, w.UINT, ctypes.POINTER(ctypes.c_size_t))

WM_COMMAND, WM_APPCOMMAND, WM_USER = 0x111, 0x319, 0x400
APPCOMMAND = {"next": 11, "previous": 12, "stop": 13, "playPause": 14}
MEDIA_KEYS = {"next": "nexttrack", "previous": "prevtrack", "playPause": "playpause"}
BASIC = frozenset(APPCOMMAND)


def find_class(name: str, exes: tuple[str, ...]) -> int | None:
    """A window by class, only if it really belongs to that program: others copy the well-known ones."""
    hwnd = _find(name, None)
    return hwnd if hwnd and _win32.window_exe(hwnd) in exes else None


def ask_window(hwnd: int, message: int, wparam: int, lparam: int) -> int:
    """The window's answer, without waiting for a hung app."""
    out = ctypes.c_size_t()
    if not _send(hwnd, message, wparam, lparam, 0x2, 500, ctypes.byref(out)):
        raise OSError("no answer")
    return ctypes.c_int32(out.value & 0xFFFFFFFF).value


def sounding(exes: tuple[str, ...]) -> bool | None:
    """Is that program making sound now? None if Windows cannot tell."""
    try:
        sys.coinit_flags = 0
        from pycaw.utils import AudioUtilities
        return any(s.State == 1 and _win32.process_exe(s.ProcessId).lower() in exes for s in AudioUtilities.GetAllSessions())
    except Exception:
        return None


def split(text: str) -> tuple[str, str]:
    """'Artist - Title' -> (title, artist)."""
    artist, dash, title = text.partition(" - ")
    return (title.strip(), artist.strip()) if dash else (text.strip(), "")


class Window(Player):
    """Any player with a window: the command goes to that window as if its own media key was pressed. One that ignores it
    hands it back to Windows, which treats it like the media key of a keyboard."""
    cmds = BASIC
    TITLES = {      # what the window title looks like while something is loaded; None: the whole text is the title
        "vlc": (re.compile(r"^(.+) - [^-]*VLC[^-]*$"), None),
        "foobar2000": (re.compile(r"^(.+?)\s+\[foobar2000[^\]]*\]$"), split),
        "musicbee": (re.compile(r"^(.+) - MusicBee$"), None),
    }

    def __init__(self, id: str, name: str, exes: tuple[str, ...]):
        super().__init__(id, name)
        self.exes = exes
        self.reads = id in self.TITLES

    def _hwnd(self) -> int | None:
        return next((h for h in _win32.app_windows() if _win32.window_exe(h) in self.exes), None)

    def _read(self) -> dict | None:
        hwnd = self._hwnd() if self.reads else None
        if hwnd is None:
            return None
        pattern, parse = self.TITLES[self.id]
        m = pattern.match(_win32.window_title(hwnd))
        if not m:
            return None
        title, artist = parse(m[1]) if parse else (m[1].strip(), "")
        heard = sounding(self.exes)
        return dict(title=re.sub(r"^\[[^\]]*\]\s*", "", title) or title, artist=artist, playing=heard is not False)

    def _control(self, cmd: str, value: float = 0) -> None:
        if cmd not in BASIC:
            return super()._control(cmd, value)
        hwnd = self._hwnd()
        if hwnd:
            _win32.check_reachable(hwnd, f"{self.name} runs as administrator; Windows blocks DPAD there")
            _win32.PostMessage(hwnd, WM_APPCOMMAND, hwnd, APPCOMMAND[cmd] << 16)
        elif cmd in MEDIA_KEYS:           # hidden in the tray
            keys.tap(MEDIA_KEYS[cmd])
        else:
            raise ActionError(f"Open the {self.name} window first")


class Foobar(Window):
    """foobar2000 takes commands as switches to its own .exe, which hands them to the copy that is running."""
    SWITCH = {"playPause": "/playpause", "next": "/next", "previous": "/prev", "stop": "/stop"}

    def _path(self) -> str:
        import psutil
        pid = next((p.pid for p in psutil.process_iter(["name"]) if (p.info["name"] or "").lower() in self.exes), 0)
        return _win32.process_path(pid) if pid else ""

    def _control(self, cmd: str, value: float = 0) -> None:
        path = self._path() if cmd in self.SWITCH else ""
        if not path:
            return super()._control(cmd, value)
        try:
            subprocess.Popen([path, self.SWITCH[cmd]], close_fds=True, creationflags=subprocess.DETACHED_PROCESS)
        except OSError:                    # the Store edition may not be started this way
            super()._control(cmd, value)


class Winamp(Player):
    """The classic message interface, which WACUP keeps."""
    reads = True
    cmds = BASIC | {"seek", "shuffle", "repeat"}
    BUTTON = {"previous": 40044, "next": 40048, "stop": 40047}
    PLAY, PAUSE = 40045, 40046
    PLAYING, TIME, JUMP, GET_SHUFFLE, GET_REPEAT, SET_SHUFFLE, SET_REPEAT = 104, 105, 106, 250, 251, 252, 253
    TITLE = re.compile(r"^(?:\d+\. )?(.+?) - Winamp\b")

    def __init__(self, id: str, name: str, exes: tuple[str, ...]):
        super().__init__(id, name)
        self.exes = exes

    def _hwnd(self) -> int:
        hwnd = find_class("Winamp v1.x", self.exes)
        if not hwnd:
            raise ActionError(f"Open {self.name} first")
        return hwnd

    def _read(self) -> dict | None:
        try:
            hwnd = self._hwnd()
        except ActionError:
            return None
        ipc = lambda id, data=0: ask_window(hwnd, WM_USER, data, id)
        state = ipc(self.PLAYING)          # 0 stopped, 1 playing, 3 paused
        m = self.TITLE.match(_win32.window_title(hwnd))
        if not state or not m:
            return None
        title, artist = split(m[1])
        length = max(0, ipc(self.TIME, 1))
        return dict(title=title, artist=artist, playing=state == 1, position=max(0, ipc(self.TIME)) / 1000, duration=length,
                    shuffle=bool(ipc(self.GET_SHUFFLE)), repeat="all" if ipc(self.GET_REPEAT) else "off", canSeek=length > 0)

    def _control(self, cmd: str, value: float = 0) -> None:
        hwnd = self._hwnd()
        _win32.check_reachable(hwnd, f"{self.name} runs as administrator; Windows blocks DPAD there")
        ipc = lambda id, data=0: ask_window(hwnd, WM_USER, data, id)
        if cmd == "playPause":
            _win32.PostMessage(hwnd, WM_COMMAND, self.PAUSE if ipc(self.PLAYING) else self.PLAY, 0)
        elif cmd in self.BUTTON:
            _win32.PostMessage(hwnd, WM_COMMAND, self.BUTTON[cmd], 0)
        elif cmd == "seek":
            ipc(self.JUMP, int(value * 1000))
        elif cmd == "shuffle":
            ipc(self.SET_SHUFFLE, 0 if ipc(self.GET_SHUFFLE) else 1)
        else:
            ipc(self.SET_REPEAT, 0 if ipc(self.GET_REPEAT) else 1)


class Aimp(Player):
    """AIMP's remote access: a hidden window that answers messages, and a block of shared memory with the track."""
    reads = True
    cmds = BASIC | {"seek", "shuffle", "repeat"}
    NAME, SIZE = "AIMP2_RemoteInfo", 2048
    COMMAND, PROPERTY = WM_USER + 0x75, WM_USER + 0x77
    BUTTON = {"playPause": 14, "stop": 16, "next": 17, "previous": 18}
    POSITION, DURATION, STATE, REPEAT, SHUFFLE = 0x20, 0x30, 0x40, 0x70, 0x80      # +1 sets instead of reads

    def __init__(self, id: str, name: str, exes: tuple[str, ...]):
        super().__init__(id, name)
        self.exes = exes

    def _hwnd(self) -> int:
        hwnd = find_class(self.NAME, self.exes)
        if not hwnd:
            raise ActionError(f"Open {self.name} first")
        return hwnd

    def _memory(self) -> bytes:
        with mmap.mmap(-1, self.SIZE, self.NAME, access=mmap.ACCESS_READ) as m:
            return m[:]

    @staticmethod
    def parse(raw: bytes) -> tuple[str, str]:
        """(title, artist). 21 numbers, of which the last six are the lengths of the texts that follow."""
        lengths = struct.unpack_from("<6L", raw, 60)       # album, artist, date, file, genre, title
        text = raw[84:].decode("utf-16-le", "ignore").replace("\0", "")
        out, at = [], 0
        for n in lengths:
            out.append(text[at:at + n].strip())
            at += n
        return out[5], out[1]

    def _read(self) -> dict | None:
        try:
            hwnd = self._hwnd()
        except ActionError:
            return None
        prop = lambda id: ask_window(hwnd, self.PROPERTY, id, 0)
        state = prop(self.STATE)           # 0 stopped, 1 paused, 2 playing
        if not state:
            return None
        title, artist = self.parse(self._memory())
        length = max(0, prop(self.DURATION)) / 1000
        return dict(title=title, artist=artist, playing=state == 2, position=max(0, prop(self.POSITION)) / 1000, duration=length,
                    shuffle=bool(prop(self.SHUFFLE)), repeat="one" if prop(self.REPEAT) else "off", canSeek=length > 0)

    def _control(self, cmd: str, value: float = 0) -> None:
        hwnd = self._hwnd()
        _win32.check_reachable(hwnd, f"{self.name} runs as administrator; Windows blocks DPAD there")
        if cmd in self.BUTTON:
            _win32.PostMessage(hwnd, self.COMMAND, self.BUTTON[cmd], 0)
        elif cmd == "seek":
            ask_window(hwnd, self.PROPERTY, self.POSITION + 1, int(value * 1000))
        else:
            prop = self.SHUFFLE if cmd == "shuffle" else self.REPEAT
            ask_window(hwnd, self.PROPERTY, prop + 1, 0 if ask_window(hwnd, self.PROPERTY, prop, 0) else 1)
