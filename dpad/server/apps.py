"""Which apps this PC has. Asking Windows takes seconds, so it happens in a thread, once, and is refreshed behind the scenes."""
import asyncio
import time
from typing import Any, Callable

from dpad import contract as C
from dpad.server.logs import failure

STALE = 120.0       # s: after this the next question starts a refresh, and still gets the answer already known
RETRY = 5.0         # s between tries while it fails


def players() -> list[dict]:
    try:
        from dpad.win.players import KNOWN
        return [{"id": p.id, "name": p.name} for p in KNOWN]
    except Exception as e:
        failure("Listing music players", e)
        return []


class Apps:
    def __init__(self, list_apps: Callable[[], list[C.AppInfo]], catalog: Any = None, clock: Callable[[], float] = time.monotonic):
        self._list, self._catalog, self.clock = list_apps, catalog, clock
        self.found: list[C.AppInfo] | None = None
        self.refs: dict[str, C.AppRef] = {}         # catalog id -> how to open it
        self._at = self._tried = float("-inf")
        self._task: asyncio.Task | None = None

    @property
    def catalog(self) -> Any:
        if self._catalog is None:
            from dpad import catalog
            self._catalog = catalog
        return self._catalog

    def _look(self) -> tuple[list[C.AppInfo], dict[str, C.AppRef]]:
        found = self._list()
        try:
            return found, self.catalog.installed(found)
        except Exception as e:
            failure("Recognising installed apps", e)
            return found, {}

    async def _refresh(self) -> None:
        self._tried = self.clock()
        try:
            self.found, self.refs = await asyncio.to_thread(self._look)
            self._at = self.clock()
        except Exception as e:
            failure("Listing installed apps", e)

    def refresh(self) -> asyncio.Task:
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._refresh())
        return self._task

    async def get(self) -> list[C.AppInfo] | None:
        """None: Windows would not say."""
        now = self.clock()
        if self.found is None:
            if now - self._tried >= RETRY or (self._task and not self._task.done()):
                await asyncio.shield(self.refresh())
        elif now - self._at >= STALE and now - self._tried >= RETRY:
            self.refresh()
        return self.found
