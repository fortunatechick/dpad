"""Trackpad: relative moves with acceleration, fine-grained scrolling, clicks and drags.

The pad sends about 60 moves a second, unevenly over Wi-Fi, while the screen draws more often. With
smoothing on, a small thread spreads each move over the next few milliseconds."""
from __future__ import annotations

import logging
import math
import threading
import time

from dpad.contract import TrackpadSettings, dry_run

from . import _win32
from .base import log

MOVE, WHEEL, HWHEEL = 0x1, 0x800, 0x1000
_BUTTON = {"left": (0x2, 0x4), "right": (0x8, 0x10)}   # down, up
SCROLL_GAIN = 3.0      # wheel units per CSS px; 120 units is one notch
SCROLL_MIN = 12        # smallest wheel step worth sending

_lock = threading.RLock()
_held: set[str] = set()
_rest = [0.0, 0.0]     # unsent fractions of a pixel
_wheel = [0.0, 0.0]
FRAME = 1 / 60         # s; the pad's usual gap between moves
TICK = 0.004           # s between smoothed steps
_prefs = TrackpadSettings(smooth=0)
_todo = [0.0, 0.0]     # travel the smoothing thread still has to make
_pace = [0.0, 0.0]     # smoothed finger speed in px per FRAME, time of the last move
_more = threading.Condition(_lock)
_thread: threading.Thread | None = None


def configure(prefs: TrackpadSettings) -> None:
    global _prefs
    with _lock:
        _flush()
        _prefs = prefs


def _step(x: float, y: float) -> None:
    """Move now, keeping fractions of a pixel for next time."""
    _rest[0] += x
    _rest[1] += y
    ix, iy = int(_rest[0]), int(_rest[1])
    if ix or iy:
        _rest[0] -= ix
        _rest[1] -= iy
        _send((MOVE, ix, iy, 0))


def _flush() -> None:
    if _todo[0] or _todo[1]:
        x, y = _todo
        _todo[:] = 0.0, 0.0
        _step(x, y)


def _glide() -> None:
    last = time.perf_counter()
    while True:
        with _lock:
            if not (_todo[0] or _todo[1]):
                _more.wait()
                last = time.perf_counter() - TICK
            now = time.perf_counter()
            part = 1 - math.exp(-(now - last) / max(0.001, _prefs.smooth * 0.03))
            last = now
            x, y = _todo
            if math.hypot(x, y) < 0.5:
                _flush()
            else:
                _todo[0] -= x * part
                _todo[1] -= y * part
                _step(x * part, y * part)
        time.sleep(TICK)


def _speed(dx: float, dy: float) -> float:
    """Finger speed in px per FRAME, evened out so uneven delivery does not make the pointer jump."""
    now = time.perf_counter()
    gap, _pace[1] = now - _pace[1], now
    if gap > 0.15:          # a new stroke
        _pace[0] = math.hypot(dx, dy)
    else:
        _pace[0] += (math.hypot(dx, dy) * FRAME / min(max(gap, FRAME / 2), 0.05) - _pace[0]) * 0.4
    return _pace[0]


def _send(*events: tuple[int, int, int, int]) -> None:
    if dry_run():
        log.log(logging.DEBUG, "DRY pointer %s", events)
        return
    _win32.send_inputs([_win32.mouse(*e) for e in events])


def gain(dx: float, dy: float) -> float:
    """Slow fingers stay precise; fast flicks cross the screen."""
    return 1.0 + min(math.hypot(dx, dy) / 20.0, 1.8)


def pointer(k: str, dx: float = 0, dy: float = 0, b: str = "left") -> None:
    with _lock:
        if k == "move":
            global _thread
            g = gain(_speed(dx, dy), 0) * _prefs.speed
            if not _prefs.smooth:
                return _step(dx * g, dy * g)
            _todo[0] += dx * g
            _todo[1] += dy * g
            if _thread is None:
                _thread = threading.Thread(target=_glide, name="dpad-pointer", daemon=True)
                _thread.start()
            return _more.notify()
        _flush()                  # a click lands where the finger left the pointer
        if k == "scroll":         # content follows the fingers
            _wheel[0] -= dx * SCROLL_GAIN * _prefs.scroll
            _wheel[1] += dy * SCROLL_GAIN * _prefs.scroll
            for i, flag in ((0, HWHEEL), (1, WHEEL)):
                n = int(_wheel[i])
                if abs(n) >= SCROLL_MIN:
                    _wheel[i] -= n
                    _send((flag, 0, 0, n))
        elif k == "click":
            _wheel[:] = 0.0, 0.0
            down, up = _BUTTON[b]
            if b in _held:
                _held.discard(b)
                _send((up, 0, 0, 0))
            else:
                _send((down, 0, 0, 0), (up, 0, 0, 0))
        elif k == "down" and b not in _held:
            _held.add(b)
            _send((_BUTTON[b][0], 0, 0, 0))
        elif k == "up" and b in _held:
            _held.discard(b)
            _send((_BUTTON[b][1], 0, 0, 0))


def release_all() -> None:
    with _lock:
        for b in tuple(_held):
            pointer("up", b=b)
        _todo[:] = _rest[:] = _wheel[:] = 0.0, 0.0
