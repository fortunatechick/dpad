"""Shared plumbing: dry-run gate, action wrapper, provider base and the COM worker thread."""
from __future__ import annotations

import asyncio
import ctypes
import logging
import threading
from typing import Any, Awaitable, Callable

from pydantic import BaseModel, ValidationError

from dpad.contract import ACTION_SPECS, ActionError, Publish, dry_run

from .caps import MISSING

log = logging.getLogger("dpad.win")


def dry(what: str, level: int = logging.INFO) -> bool:
    """True when this must not really happen. Never pass snippet text: it ends up in the log."""
    if not dry_run():
        return False
    log.log(level, "DRY %s", what)
    return True


def exe_key(name: str) -> str:
    """'Spotify' or 'Spotify.exe' -> 'spotify.exe'."""
    name = name.strip().lower()
    return name if name.endswith(".exe") or name == "system" else name + ".exe"


class FnAction:
    """An Action built from `async fn(args_model, phase)`."""

    def __init__(self, id: str, fn: Callable[[Any, str], Awaitable[None]]):
        self.id, self._fn = id, fn

    async def run(self, args: dict, phase: str) -> None:
        try:
            parsed: BaseModel = ACTION_SPECS[self.id].args.model_validate(args)
        except ValidationError:
            raise ActionError("This tile has invalid settings") from None
        try:
            await self._fn(parsed, phase)
        except ImportError as e:
            log.warning("%s needs %s", self.id, e.name)
            raise ActionError(MISSING) from None


class BaseProvider:
    """emit() works from any thread and forwards only values that changed."""

    _loop: asyncio.AbstractEventLoop | None = None
    _publish: Publish | None = None
    active = False

    def _begin(self, publish: Publish) -> None:
        self._loop, self._publish, self._last = asyncio.get_running_loop(), publish, {}

    def emit(self, patch: dict) -> None:
        if self._loop is None:
            return
        try:
            self._loop.call_soon_threadsafe(self._emit, patch)
        except RuntimeError:
            pass  # the loop closed while a worker was still finishing

    def _emit(self, patch: dict) -> None:
        if self._publish is None:
            return
        new = {k: v for k, v in patch.items() if k not in self._last or self._last[k] != v}
        if new:
            self._last.update(new)
            self._publish(new)

    async def start(self, publish: Publish) -> None:
        self._begin(publish)

    async def stop(self) -> None:
        self._publish = None

    async def set_active(self, active: bool) -> None:
        self.active = active


class Poller(BaseProvider):
    """Calls poll() every EVERY seconds while a pad is connected. After an error it tries again, less and less often."""

    EVERY, SLOWEST = 2.0, 60.0
    _task: asyncio.Task | None = None

    async def poll(self) -> float | None:
        """Read and emit once. May return the seconds until the next time."""
        raise NotImplementedError

    async def _run(self) -> None:
        fails = 0
        while True:
            try:
                wait = await self.poll() or self.EVERY
                fails = 0
            except Exception as e:
                fails += 1
                wait = min(self.SLOWEST, self.EVERY * 2 ** min(fails, 10))
                if fails == 1:
                    log.warning("%s could not be read: %s", type(self).__name__, type(e).__name__)
            await asyncio.sleep(wait)

    async def set_active(self, active: bool) -> None:
        await super().set_active(active)
        self._restart()

    def _restart(self) -> None:
        if self._task:
            self._task.cancel()
        self._task = asyncio.create_task(self._run()) if self.active else None

    async def stop(self) -> None:
        self.active = False
        self._restart()
        await super().stop()


class LoopThread:
    """One daemon thread with its own event loop, in the COM multithreaded apartment."""

    def __init__(self, name: str):
        self.name = name
        self.loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        ready = threading.Event()

        def main():
            ctypes.WinDLL("ole32").CoInitializeEx(None, 0)
            self.loop = loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            loop.call_soon(ready.set)
            try:
                loop.run_forever()
            finally:
                loop.close()

        self._thread = threading.Thread(target=main, name=self.name, daemon=True)
        self._thread.start()
        ready.wait(5)

    async def run(self, coro) -> Any:
        """Await a coroutine on the worker thread."""
        if self.loop is None or not self.loop.is_running():
            coro.close()
            raise ActionError("DPAD is still starting")
        return await asyncio.wrap_future(asyncio.run_coroutine_threadsafe(coro, self.loop))

    async def call(self, fn: Callable, *args) -> Any:
        """Run a blocking function on the worker thread."""
        async def go():
            return fn(*args)
        return await self.run(go())

    def post(self, fn: Callable, *args) -> None:
        """Queue fn on the worker thread, from any thread."""
        try:
            if self.loop:
                self.loop.call_soon_threadsafe(fn, *args)
        except RuntimeError:
            pass

    async def stop(self) -> None:
        if self._thread and self.loop:
            self.post(self.loop.stop)
            await asyncio.to_thread(self._thread.join, 3)
        self._thread = self.loop = None
