"""Keyboard: shortcuts, snippets, numpad."""
from __future__ import annotations

import asyncio
import threading
import time

from dpad.contract import KEYS, MODIFIERS, ActionError, dry_run, parse_shortcut

from . import _win32
from .base import dry, log

UP, UNICODE, EXTENDED = 0x2, 0x4, 0x1
_EXT = {KEYS[k] for k in (
    "win", "delete", "insert", "home", "end", "pageup", "pagedown", "left", "up", "right", "down", "printscreen",
    "numlock", "menu", "numdiv", "volumeup", "volumedown", "volumemute", "playpause", "nexttrack", "prevtrack")}
_NUMPAD = {**{str(i): f"num{i}" for i in range(10)}, ".": "numdecimal", "+": "numadd", "-": "numsub",
           "*": "nummul", "/": "numdiv", "enter": "enter", "backspace": "backspace"}
HOLD_MIN = 0.06     # seconds; a quicker tap could be missed by the app listening for the keys
CHUNK = 40          # characters per SendInput call when typing

# A real keyboard sends the left-hand key; apps that listen for held keys may look for exactly that.
_LEFT = {KEYS["shift"]: 0xA0, KEYS["ctrl"]: 0xA2, KEYS["alt"]: 0xA4}

_lock = threading.RLock()
_held: set[int] = set()   # virtual keys we pressed and have not released

Event = tuple[int, int, int]   # vk, scan code or UTF-16 unit, flags


def _scan(vk: int) -> int:
    """Where the key sits on the layout of the window in front; each window can have its own. 0: it has no such key."""
    layout = _win32.GetKeyboardLayout(_win32.window_thread(_win32.GetForegroundWindow()))
    return _win32.MapVirtualKey(vk, 0, layout)


def _codes(names: list[str]) -> list[int]:
    """Virtual keys. Some layouts, such as Swiss ones, have no plus key of their own; the number pad always has."""
    spare = {"plus": "numadd", "minus": "numsub"}
    return [KEYS[spare[k] if k in spare and not _scan(KEYS[k]) else k] for k in names]


def key_event(vk: int, up: bool = False) -> Event:
    scan = 0 if vk == KEYS["pause"] else _scan(vk)
    return vk, scan, (EXTENDED if vk in _EXT else 0) | (UP if up else 0)


def text_events(text: str) -> list[Event]:
    out: list[Event] = []
    for ch in text:
        if ch in "\n\t":
            vk = KEYS["enter" if ch == "\n" else "tab"]
            out += [key_event(vk), key_event(vk, True)]
            continue
        raw = ch.encode("utf-16-le", "surrogatepass")
        units = [int.from_bytes(raw[i:i + 2], "little") for i in range(0, len(raw), 2)]
        out += [(0, u, UNICODE) for u in units] + [(0, u, UNICODE | UP) for u in units]
    return out


def _raw(events: list[Event]) -> int:
    if dry_run():
        return len(events)
    items = []
    for vk, scan, flags in events:
        i = _win32.INPUT(type=1)
        i.ki = _win32.KEYBDINPUT(vk, scan, flags, 0, 0)
        items.append(i)
    return _win32.send_inputs(items)


def _send(events: list[Event]) -> None:
    """Send as one uninterrupted batch. Whatever happens, no key stays down."""
    with _lock:
        release_all()        # a held push-to-talk would turn these keys into another shortcut
        n = 0
        try:
            n = _raw(events)
        finally:
            for vk, _, flags in events[:n]:
                if vk:
                    (_held.discard if flags & UP else _held.add)(vk)
            release_all()
        if n != len(events):
            raise ActionError("Windows blocked the key press")


def release_all() -> None:
    with _lock:
        if _held:
            events = [key_event(vk, True) for vk in _held]
            _held.clear()
            _raw(events)


def tap(shortcut: str) -> None:
    """Press and release a shortcut such as 'ctrl+shift+t' in whatever is in front."""
    mods, key = parse_shortcut(shortcut)
    if not dry(f"keys {'+'.join([*mods, key])}"):
        _win32.check_reachable()
    vks = _codes([*mods, key])
    _send([key_event(v) for v in vks] + [key_event(v, True) for v in reversed(vks)])


def hold(shortcut: str) -> None:
    """Press a shortcut and keep it down until release_all(), or until DPAD sends any other key."""
    mods, key = parse_shortcut(shortcut)
    if not dry(f"hold {'+'.join([*mods, key])}"):
        _win32.check_reachable()
    vks = [_LEFT.get(v, v) for v in _codes([*mods, key])]
    with _lock:
        release_all()
        n = _raw([key_event(v) for v in vks])
        _held.update(vks[:n])
        if n != len(vks):
            release_all()
            raise ActionError("Windows blocked the key press")


async def type_text(text: str) -> None:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if dry(f"type {len(text)} characters"):
        return
    _win32.check_reachable()
    window = _win32.GetForegroundWindow()
    for i in range(0, len(text), CHUNK):
        if i:
            await asyncio.sleep(0.01)
            if _win32.GetForegroundWindow() != window:
                raise ActionError("Typing stopped: another window came to the front")
        _send(text_events(text[i:i + CHUNK]))
    log.debug("typed %d characters", len(text))


async def shortcut_action(a, phase: str) -> None:
    if a.focus:
        from . import windows
        await windows.focus_app(a.focus)
    tap(a.keys)


_hold_started = 0.0


async def hold_action(a, phase: str) -> None:
    global _hold_started
    if phase == "down":
        _hold_started = time.monotonic()
        hold(a.keys)
    elif phase == "up":
        await asyncio.sleep(max(0.0, HOLD_MIN - (time.monotonic() - _hold_started)))
        release_all()


async def text_action(a, phase: str) -> None:
    await type_text(a.text)


async def numpad_op(args: dict) -> None:
    tap(_NUMPAD[args["key"]])



async def keyboard_op(args: dict) -> None:
    try:
        tap("+".join([m for m in MODIFIERS if m in args["mods"]] + [args["key"]]))
    except ValueError as e:              # Win+L and Ctrl+Alt+Delete, which Windows keeps for itself
        raise ActionError(str(e)) from None


ACTIONS = {"key.shortcut": shortcut_action, "key.hold": hold_action, "text.type": text_action}
OPS = {"numpad.key": numpad_op, "keyboard.key": keyboard_op}
