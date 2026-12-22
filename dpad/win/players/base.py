"""What every player adapter shares: its own worker thread, readable failures, and recovery when an app hangs.

An adapter adds what a player's Windows media session does not offer. Titles and names go to the pad only: never log them."""
from __future__ import annotations

import asyncio
from typing import Callable

from dpad.contract import ActionError

from ..base import LoopThread, dry, log

CLOSED = dict(open=False, playlists=[], current=None, shuffle=None, repeat=None)


class Player:
    """One music app. Methods starting with an underscore run on the worker thread."""

    reads = False                          # _read says what is playing
    cmds: frozenset[str] = frozenset()     # what _control can do, of: playPause next previous stop seek shuffle repeat
    first = False                          # its own way is better than its media session for those
    patience = 20.0                        # s before the app counts as hung

    def __init__(self, id: str, name: str):
        self.id, self.name = id, name
        self.worker = LoopThread(f"dpad-{id}")
        self.library = dict(CLOSED)
        self.changed: Callable[[], None] = lambda: None      # called on any thread when self.library changed

    # ---- for one player
    def _read(self) -> dict | None:
        """title, artist, playing, and optionally position, duration, shuffle, repeat, canSeek, art (bytes)."""
        return None

    def _control(self, cmd: str, value: float = 0) -> None:
        raise ActionError(f"{self.name} does not support that")

    def _check(self) -> None:
        """Re-read the library's state. Must not disturb the user."""

    def _refresh(self) -> None:
        self._check()

    def _open(self, playlist: str) -> None:
        raise ActionError(f"DPAD cannot read playlists from {self.name}. Add favourites to this tile instead")

    def _play(self, playlist: str, shuffle: bool) -> None:
        self._open(playlist)

    def _forget(self) -> None:
        """Drop objects that belong to the app; it closed or stopped answering."""

    # ---- shared
    def _set(self, **kw) -> None:
        self.library = {**self.library, **kw}
        self.changed()

    async def ask(self, fn: Callable, *args):
        """Run fn on the worker. A hung app costs one thread: that one is left behind and a new one takes over."""
        self.worker.start()
        worker = self.worker
        try:
            return await asyncio.wait_for(worker.call(fn, *args), self.patience)
        except ActionError:
            raise
        except (asyncio.TimeoutError, Exception) as e:
            if isinstance(e, asyncio.TimeoutError) and self.worker is worker:
                if worker.loop:
                    worker.post(worker.loop.stop)
                self.worker = LoopThread(worker.name)
            self._forget()
            raise

    async def run(self, what: str, fn: Callable, *args) -> None:
        """Something the user asked for."""
        if dry(f"music {what}"):
            return
        try:
            await self.ask(fn, *args)
        except ActionError:
            raise
        except Exception as e:
            log.warning("music %s: %s", what, type(e).__name__)
            raise ActionError(f"{self.name} did not respond") from None

    async def stop(self) -> None:
        if self.worker.loop:
            await self.worker.stop()
        self._forget()
        self.library = dict(CLOSED)
