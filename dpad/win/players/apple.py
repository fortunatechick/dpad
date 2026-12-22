"""Apple Music's playlists, tracks, shuffle, repeat and seeking, through UI Automation. Everything else uses its media session.

Playlist and track names go to the pad only; they are never logged."""
from __future__ import annotations

import hashlib
import re
import sys
import time
from contextlib import contextmanager

from dpad.contract import ActionError

from .. import _win32, windows
from .base import CLOSED, Player

EXE = "applemusic.exe"
MAX_TRACKS, READ_FOR = 300, 3.0      # rows, seconds
LIST, ITEM, TEXT = 50008, 50007, 50020
NAME, AUTOMATION_ID, TYPE, POSITION, SIZE = 30005, 30011, 30003, 30152, 30153
COUNT = re.compile(r"^[\d,.]+ (items?|songs?)\b", re.I)
LENGTH = re.compile(r"^\d+(:\d\d)+$")


def key(automation_id: str) -> str:
    return hashlib.sha256(automation_id.encode()).hexdigest()[:12]


def track(texts: list[str]) -> dict:
    """A row's text cells: title, artist, album, sometimes who added it, time."""
    texts = [t for t in texts if t]
    length = next((t for t in reversed(texts) if LENGTH.match(t)), "")
    rest = [t for t in texts if t != length]
    return dict(title=rest[0] if rest else "", artist=rest[1] if len(rest) > 1 else "", time=length)


class AppleMusic(Player):
    cmds = frozenset(("shuffle", "repeat", "seek"))
    first = True

    def __init__(self, id: str = "apple-music", name: str = "Apple Music"):
        super().__init__(id, name)
        self.uia = self.U = None
        self.ids: dict[str, str] = {}        # our id -> Apple Music's id

    def _forget(self) -> None:
        self.uia = None

    def _hwnd(self) -> int | None:
        return next((h for h in _win32.app_windows() if _win32.window_exe(h) == EXE), None)

    def _check(self) -> None:
        hwnd = self._hwnd()
        if hwnd is None:
            if self.library["open"]:
                self.library = dict(CLOSED)
                self._set()
            return
        root = self._root(hwnd)
        self._set(open=True, **self._modes(root))
        if not self.library["playlists"] and not _win32.is_iconic(hwnd):
            self._playlists(root)

    def _root(self, hwnd: int):
        if self.uia is None:
            sys.coinit_flags = 0
            import comtypes.client
            comtypes.client.GetModule("UIAutomationCore.dll")
            from comtypes.gen import UIAutomationClient as U
            self.U, self.uia = U, comtypes.client.CreateObject(U.CUIAutomation8, interface=U.IUIAutomation)
        return self.uia.ElementFromHandle(hwnd)

    @contextmanager
    def _window(self):
        """The app's root element. A minimised window builds no lists, so show it behind the others meanwhile.
        Choosing a playlist pulls Apple Music to the front, so the window that was there gets the focus back."""
        hwnd = self._hwnd()
        if hwnd is None:
            raise ActionError("Open Apple Music first")
        hidden, before = _win32.is_iconic(hwnd), _win32.GetForegroundWindow()
        if hidden:
            _win32.show_behind(hwnd)
            time.sleep(0.6)
        try:
            yield self._root(hwnd)
        finally:
            if hidden:
                _win32.ShowWindowAsync(hwnd, 7)      # minimised again, without taking the focus
            if before and before != hwnd and _win32.GetForegroundWindow() in (hwnd, None, 0):
                windows._nudge()
                _win32.SetForegroundWindow(before)

    def _is(self, prop: int, value):
        return self.uia.CreatePropertyCondition(prop, value)

    def _find(self, root, automation_id: str):
        return root.FindFirst(self.U.TreeScope_Descendants, self._is(AUTOMATION_ID, automation_id))

    def _cache(self, scope: int):
        c = self.uia.CreateCacheRequest()
        for p in (NAME, AUTOMATION_ID, TYPE, POSITION, SIZE):
            c.AddProperty(p)
        c.TreeScope = scope
        return c

    @staticmethod
    def _each(found):
        return [found.GetElement(i) for i in range(found.Length)] if found else []

    def _bar(self, root, automation_id: str, pattern: int):
        """A button of the playback bar. Playlist headers have a ShuffleButton too, but it cannot toggle."""
        for e in self._each(root.FindAll(self.U.TreeScope_Descendants, self._is(AUTOMATION_ID, automation_id))):
            if p := e.GetCurrentPattern(pattern):
                return e, p
        raise ActionError("Start a playlist first")

    def _modes(self, root) -> dict:
        out = dict(shuffle=None, repeat=None)
        try:
            p = self._bar(root, "ShuffleButton", 10015)[1]
            out["shuffle"] = bool(p.QueryInterface(self.U.IUIAutomationTogglePattern).CurrentToggleState)
            name = self._bar(root, "RepeatButton", 10000)[0].CurrentName.lower()
            out["repeat"] = "off" if "not" in name or "off" in name else "one" if "one" in name or "song" in name else "all"
        except ActionError:
            pass
        return out

    def _control(self, cmd: str, value: float = 0) -> None:
        """What Apple Music does not offer through its media session. Works while minimised."""
        hwnd = self._hwnd()
        if hwnd is None:
            raise ActionError("Open Apple Music first")
        root = self._root(hwnd)
        if cmd == "shuffle":
            self._bar(root, "ShuffleButton", 10015)[1].QueryInterface(self.U.IUIAutomationTogglePattern).Toggle()
        elif cmd == "repeat":
            self._press(self._bar(root, "RepeatButton", 10000)[0])
        else:
            bar = self._bar(root, "LCDScrubber", 10003)[1].QueryInterface(self.U.IUIAutomationRangeValuePattern)
            bar.SetValue(min(max(value, bar.CurrentMinimum), bar.CurrentMaximum))
            return
        time.sleep(0.15)
        self._set(**self._modes(root))

    def _press(self, element) -> None:
        element.GetCurrentPattern(10000).QueryInterface(self.U.IUIAutomationInvokePattern).Invoke()

    def _playlists(self, root) -> None:
        rows = root.FindAllBuildCache(self.U.TreeScope_Descendants, self._is(TYPE, ITEM), self._cache(self.U.TreeScope_Element))
        found, ids = [], {}
        for r in self._each(rows):
            if "IKIND:ePlaylist" in r.CachedAutomationId and key(r.CachedAutomationId) not in ids:
                ids[key(r.CachedAutomationId)] = r.CachedAutomationId
                found.append(dict(id=key(r.CachedAutomationId), name=r.CachedName or "Untitled"))
        if found:         # a narrow window hides the sidebar: keep the last list
            self.ids = ids
            self._set(playlists=found)

    def _refresh(self) -> None:
        self._check()
        if self.library["open"]:
            with self._window() as root:
                self._playlists(root)

    def _list(self, root):
        """The open playlist's list: the one with a Play button in its header."""
        for e in self._each(root.FindAll(self.U.TreeScope_Descendants, self._is(TYPE, LIST))):
            if e.CurrentAutomationId != "PlayQueueListView" and self._find(e, "PlayButton"):
                return e
        return None

    def _tell(self, id: str, name: str, lst) -> None:
        """Publish the tracks. A long list only holds the rows on screen, so page through it for the rest."""
        now, rows = self._read(id, name, lst)
        self._set(open=True, current=now)
        scroll = lst.GetCurrentPattern(10004)
        if len(rows) >= min(now["total"], MAX_TRACKS) or not scroll:
            return
        scroll = scroll.QueryInterface(self.U.IUIAutomationScrollPattern)
        end = time.monotonic() + READ_FOR
        while time.monotonic() < end and len(rows) < min(now["total"], MAX_TRACKS) and scroll.CurrentVerticalScrollPercent < 99.9:
            scroll.Scroll(2, 3)           # no sideways move, one page down
            time.sleep(0.1)
            rows |= self._read(id, name, lst)[1]
        scroll.SetScrollPercent(-1, 0)
        self._set(current={**now, "tracks": [rows[i] for i in sorted(rows)][:MAX_TRACKS]})

    def _read(self, id: str, name: str, lst) -> tuple[dict, dict[int, dict]]:
        """What the list shows now, and its rows by position."""
        tree = lst.BuildUpdatedCache(self._cache(self.U.TreeScope_Subtree))
        rows, header, total = {}, [], 0

        def texts(e, out):
            for c in self._each(e.GetCachedChildren()):
                if c.CachedControlType == TEXT and c.CachedName:
                    out.append(c.CachedName.strip())
                texts(c, out)
            return out
        for c in self._each(tree.GetCachedChildren()):
            if c.CachedControlType == ITEM:
                t = track(texts(c, []))
                if t["title"]:
                    rows[c.GetCachedPropertyValue(POSITION)] = t
                    total = max(total, c.GetCachedPropertyValue(SIZE) or 0)
            else:
                texts(c, header)
        detail = next((t for t in header if COUNT.match(t)), "")
        if detail:
            total = int(re.sub(r"\D", "", detail.split(" ")[0]))
        return dict(id=id, name=name, detail=detail.replace(" · ", ", "),
                    tracks=[rows[i] for i in sorted(rows)], total=max(total, len(rows))), rows

    def _titled(self, lst, name: str) -> bool:
        """Compared here because UI Automation's own search misses names with emoji."""
        found = lst.FindFirst(self.U.TreeScope_Children, self.uia.CreateNotCondition(self._is(TYPE, ITEM)))
        texts = self._each(found.FindAll(self.U.TreeScope_Descendants, self._is(TYPE, TEXT))) if found else []
        return any((t.CurrentName or "").strip() == name.strip() for t in texts[:3])

    def _show(self, root, id: str):
        item = self._find(root, self.ids[id])
        if item is None:
            raise ActionError("Make the Apple Music window wider so its sidebar shows")
        name = item.CurrentName
        item.GetCurrentPattern(10010).QueryInterface(self.U.IUIAutomationSelectionItemPattern).Select()
        end = time.monotonic() + 6
        while time.monotonic() < end:
            time.sleep(0.15)
            lst = self._list(root)
            if lst and self._titled(lst, name):
                time.sleep(0.25)       # rows arrive just after the header
                return lst, name
        raise ActionError("Apple Music did not open that playlist")

    def _known(self, id: str) -> None:
        if id not in self.ids:
            raise ActionError("That playlist is no longer in the sidebar")

    def _open(self, id: str) -> None:
        self._known(id)
        with self._window() as root:
            lst, name = self._show(root, id)
            self._tell(id, name, lst)

    def _play(self, id: str, shuffle: bool) -> None:
        self._known(id)
        with self._window() as root:
            lst, name = self._show(root, id)
            button = self._find(lst, "ShuffleButton" if shuffle else "PlayButton")
            if button is None:
                raise ActionError("Apple Music has no such button for this playlist")
            self._press(button)
            self._tell(id, name, lst)
