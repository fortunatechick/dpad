"""Host side of the tab bridge: the extension's socket, the merged tab list and the tab ops.

Extension -> host: hello {browser}, snapshot {tabs}, changes {upsert, remove, order}, focus, ping,
ack {n, ok, err}.  Host -> extension: ready | wait, pong, cmd {n, op, tab?, muted?, pinned?}.

A Chromium extension has a fixed ID, which the Guard checks. A Firefox add-on gets a random address per
install, so a new one only waits: nothing it sends is read and it gets no commands until the person at this
PC allows it (answer()). Allowed addresses are kept in data_dir()/browsers.json.
Tab titles are private: nothing here logs a message or any part of one.
"""
import asyncio
import hashlib
import itertools
import json
import os
import re
import time
from collections import deque
from typing import Annotated, Literal, Union

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field, TypeAdapter, ValidationError

from dpad import contract as C
from dpad.contract import BROWSERS, CLOSE_BAD_MESSAGE, TAB_OPS, ActionError, Publish

HELLO_TIMEOUT = 5.0
SILENCE_TIMEOUT = 50.0      # the extension pings every 20 s
COMMAND_TIMEOUT = 3.0
MAX_MESSAGE = 4_000_000     # characters; the server's own limit for a frame, and the extension stays below it
MAX_TABS = 1000
MAX_ICON = 8192
MAX_TITLE = 300
MAX_CONNECTIONS = 20
MAX_WAITING = 5             # unknown Firefox add-ons shown at once
MAX_ARRIVALS = 20           # new waiting sockets per minute
MAX_WAIT_MESSAGE = 2000     # a waiting add-on only sends hello and ping
MAX_WAIT_RATE = 30          # messages per minute
MAX_ALLOWED = 50
CLOSE_DENIED = 4403
CLOSE_BUSY = 1013
SLOT = 10**10               # one browser name can be two processes, so ids are slot * SLOT + tab id
NAMES = {"chrome": "Chrome", "brave": "Brave", "edge": "Edge", "firefox": "Firefox", "opera": "Opera",
         "vivaldi": "Vivaldi", "chromium": "Chromium"}
MOZ_ORIGIN = re.compile(r"moz-extension://([0-9a-f]{8})-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")

TabNumber = Annotated[int, Field(ge=0, lt=SLOT)]


class _Tab(BaseModel):
    id: TabNumber
    window: int
    title: str
    icon: str | None = None
    active: bool
    audible: bool
    muted: bool
    pinned: bool


class _Hello(BaseModel):
    t: Literal["hello"]
    browser: C.Browser


class _Snapshot(BaseModel):
    t: Literal["snapshot"]
    tabs: list[_Tab] = Field(max_length=MAX_TABS)


class _Changes(BaseModel):
    t: Literal["changes"]
    upsert: list[_Tab] = Field(max_length=MAX_TABS)
    remove: list[TabNumber]
    order: list[TabNumber] | None = None


class _Signal(BaseModel):
    t: Literal["focus", "ping"]


class _Ack(BaseModel):
    t: Literal["ack"]
    n: int
    ok: bool
    err: str | None = None


_Message = TypeAdapter(Annotated[Union[_Hello, _Snapshot, _Changes, _Signal, _Ack], Field(discriminator="t")])


class _Browser:
    """One connected extension. A browser with two profiles has two."""

    def __init__(self, ws: WebSocket, browser: str, origin: str):
        self.ws, self.browser, self.origin = ws, browser, origin
        self.loop = asyncio.get_running_loop()
        self.slot = 0
        self.pending = False        # a Firefox add-on nobody has allowed yet
        self.tabs: dict[int, dict] = {}
        self.order: list[int] = []
        self.focused = 0.0
        self.waiting: dict[int, asyncio.Future] = {}

    def put(self, t: _Tab) -> None:
        if t.id not in self.tabs:
            if len(self.tabs) >= MAX_TABS:
                return
            self.order.append(t.id)
        icon = t.icon if t.icon and len(t.icon) <= MAX_ICON and t.icon.startswith(("data:", "https:")) else None
        self.tabs[t.id] = {**t.model_dump(), "id": f"{self.browser}:{self.slot * SLOT + t.id}", "browser": self.browser,
                           "title": t.title[:MAX_TITLE], "icon": icon}

    def apply(self, m: _Snapshot | _Changes) -> None:
        if isinstance(m, _Snapshot):
            self.tabs, self.order = {}, []
            for t in m.tabs:
                self.put(t)
            return
        for i in m.remove:
            self.tabs.pop(i, None)
        self.order = [i for i in self.order if i in self.tabs]
        for t in m.upsert:
            self.put(t)
        if m.order is not None:
            listed = [i for i in dict.fromkeys(m.order) if i in self.tabs]
            self.order = listed + [i for i in self.order if i not in set(listed)]


def _allowed_file():
    return C.data_dir() / "browsers.json"


def _read_allowed() -> list[str]:
    try:
        found = json.loads(_allowed_file().read_text("utf-8"))["allowed"]
        return [o for o in found if isinstance(o, str) and MOZ_ORIGIN.fullmatch(o)]
    except (OSError, ValueError, KeyError, TypeError):
        return []


async def raise_window(browser: str, title: str) -> None:
    """Windows often only flashes a background browser that asks for the front, so DPAD helps it.
    The window is the one of that browser whose title starts with the tab's."""
    if C.dry_run() or not title:
        return
    from dpad.win import _win32, windows
    exes = windows.BROWSERS.get(browser, set())
    for _ in range(3):      # the window title follows the tab a moment later
        for hwnd in _win32.app_windows():
            if _win32.window_exe(hwnd) in exes and _win32.window_title(hwnd).startswith(title):
                return await windows.activate(hwnd, NAMES[browser])
        await asyncio.sleep(0.1)


class Bridge:
    def __init__(self):
        self.connections: list[_Browser] = []      # oldest first, allowed ones only
        self.pending: dict[str, _Browser] = {}     # id -> a Firefox add-on waiting for an answer
        self._publish: Publish | None = None
        self._numbers = itertools.count(1)
        self._arrivals: deque[float] = deque()
        self._denied: set[str] = set()             # until DPAD restarts
        self._unsaved: set[str] = set()            # allowed, but the file could not be written
        self._tasks: set[asyncio.Task] = set()

    # ------------------------------------------------------------ provider
    async def start(self, publish: Publish) -> None:
        self._publish = publish
        self.changed()

    async def stop(self) -> None:
        self._publish = None

    async def set_active(self, active: bool) -> None: ...

    def changed(self) -> None:
        if not self._publish:
            return
        tabs: dict[str, dict] = {}
        for name in BROWSERS:
            for c in sorted((c for c in self.connections if c.browser == name), key=lambda c: c.slot):
                tabs.update((c.tabs[i]["id"], c.tabs[i]) for i in c.order)
        self._publish({"tabs.list": list(tabs.values()), "tabs.browsers": self.connected()})

    # ------------------------------------------------------------ for the host's status page
    def connected(self) -> list[str]:
        found = {c.browser for c in self.connections}
        return [b for b in BROWSERS if b in found]

    def waiting(self) -> list[dict[str, str]]:
        return [{"id": i, "name": f"Firefox add-on {MOZ_ORIGIN.fullmatch(c.origin)[1]}"} for i, c in list(self.pending.items())]

    def answer(self, id: str, allow: bool) -> None:
        """KeyError if nothing with that id is waiting."""
        conn = self.pending.pop(id)
        if allow:
            self._remember(conn.origin)
        else:
            self._denied.add(conn.origin)
        conn.loop.call_soon_threadsafe(self._decided, conn, allow)

    def _decided(self, conn: _Browser, allow: bool) -> None:
        async def tell() -> None:
            if not allow:
                return await self._close(conn.ws, CLOSE_DENIED)
            self._add(conn)
            conn.pending = False
            try:
                await conn.ws.send_json({"t": "ready"})
            except (WebSocketDisconnect, RuntimeError):
                pass

        task = conn.loop.create_task(tell())
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    def _allowed(self, origin: str) -> bool:
        return origin in self._unsaved or origin in _read_allowed()

    def _remember(self, origin: str) -> None:
        keep = [o for o in _read_allowed() if o != origin][-(MAX_ALLOWED - 1):] + [origin]
        path = _allowed_file()
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_name(path.name + ".tmp")
            tmp.write_text(json.dumps({"allowed": keep}), "utf-8")
            os.replace(tmp, path)
        except OSError:
            self._unsaved.add(origin)

    def _add(self, conn: _Browser) -> None:
        used = {c.slot for c in self.connections if c.browser == conn.browser}
        conn.slot = next(i for i in itertools.count() if i not in used)
        self.connections.append(conn)
        self.changed()

    # ------------------------------------------------------------ socket
    async def serve(self, ws: WebSocket) -> None:
        """The Guard has already checked loopback, Host and a Chromium extension's ID."""
        origin = ws.headers.get("origin", "")
        firefox = bool(MOZ_ORIGIN.fullmatch(origin))
        if not (firefox or origin.startswith("chrome-extension://")):
            return await ws.close(1008)
        await ws.accept()
        conn = key = None
        try:
            hello = await self._read(ws, HELLO_TIMEOUT)
            if not isinstance(hello, _Hello):
                return await ws.close(CLOSE_BAD_MESSAGE)
            conn = _Browser(ws, "firefox" if firefox else hello.browser, origin)
            if len(self.connections) >= MAX_CONNECTIONS:
                return await ws.close(CLOSE_BUSY)
            if firefox and not self._allowed(origin):
                if origin in self._denied:
                    return await ws.close(CLOSE_DENIED)
                key = hashlib.sha256(origin.encode()).hexdigest()[:12]
                if not await self._hold(key, conn):
                    return await ws.close(CLOSE_BUSY)
                await ws.send_json({"t": "wait"})
            else:
                self._add(conn)
                await ws.send_json({"t": "ready"})
            recent: deque[float] = deque(maxlen=MAX_WAIT_RATE)
            while True:
                text = await self._receive(ws, SILENCE_TIMEOUT)
                if conn.pending:        # only pings are answered; tab data is not even parsed
                    now = time.monotonic()
                    if text is None or len(text) > MAX_WAIT_MESSAGE or (len(recent) == MAX_WAIT_RATE and now - recent[0] < 60):
                        return await ws.close(CLOSE_BAD_MESSAGE)
                    recent.append(now)
                    m = self._parse(text)
                    if isinstance(m, _Signal) and m.t == "ping":
                        await ws.send_json({"t": "pong"})
                    continue
                m = self._parse(text)
                if isinstance(m, (_Snapshot, _Changes)):
                    conn.apply(m)
                    self.changed()
                elif isinstance(m, _Ack):
                    future = conn.waiting.get(m.n)
                    if future and not future.done():
                        future.set_result(None if m.ok else (m.err or "The browser could not do that")[:100])
                elif isinstance(m, _Signal):
                    if m.t == "ping":
                        await ws.send_json({"t": "pong"})
                    else:
                        conn.focused = time.monotonic()
                else:
                    return await ws.close(CLOSE_BAD_MESSAGE)
        except asyncio.TimeoutError:
            await self._close(ws, 1001)
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            if key and self.pending.get(key) is conn:
                del self.pending[key]
            if conn in self.connections:
                self.connections.remove(conn)
                for future in conn.waiting.values():
                    if not future.done():
                        future.set_result(f"{NAMES[conn.browser]} disconnected")
                self.changed()

    async def _hold(self, key: str, conn: _Browser) -> bool:
        """Put an unknown add-on in the waiting list, unless there are too many or they come too fast."""
        now = time.monotonic()
        while self._arrivals and now - self._arrivals[0] > 60:
            self._arrivals.popleft()
        if len(self._arrivals) >= MAX_ARRIVALS or (key not in self.pending and len(self.pending) >= MAX_WAITING):
            return False
        self._arrivals.append(now)
        old = self.pending.get(key)
        conn.pending = True
        self.pending[key] = conn
        if old:
            await self._close(old.ws, 1001)
        return True

    async def _receive(self, ws: WebSocket, timeout: float) -> str | None:
        """The next text frame, or None for a binary or oversized one."""
        message = await asyncio.wait_for(ws.receive(), timeout)
        if message["type"] == "websocket.disconnect":
            raise WebSocketDisconnect(message.get("code", 1000))
        text = message.get("text")
        return text if text is not None and len(text) <= MAX_MESSAGE else None

    def _parse(self, text: str | None):
        """A valid message, or None."""
        if text is None:
            return None
        try:
            return _Message.validate_json(text)
        except (ValidationError, ValueError, RecursionError):
            return None

    async def _read(self, ws: WebSocket, timeout: float):
        return self._parse(await self._receive(ws, timeout))

    async def _close(self, ws: WebSocket, code: int) -> None:
        try:
            await ws.close(code)
        except (WebSocketDisconnect, RuntimeError):
            pass

    # ------------------------------------------------------------ ops
    def _connected(self, browser: str) -> list[_Browser]:
        found = [c for c in self.connections if c.browser == browser]
        if not found:
            raise ActionError(f"{NAMES[browser]} extension not connected")
        return found

    async def _command(self, conn: _Browser, op: str, **args) -> None:
        name = NAMES[conn.browser]
        n = next(self._numbers)
        future = conn.waiting[n] = asyncio.get_running_loop().create_future()
        try:
            await conn.ws.send_json({"t": "cmd", "n": n, "op": op, **args})
            err = await asyncio.wait_for(future, COMMAND_TIMEOUT)
        except asyncio.TimeoutError:
            raise ActionError(f"{name} did not respond") from None
        except (WebSocketDisconnect, RuntimeError):
            raise ActionError(f"{name} disconnected") from None
        finally:
            conn.waiting.pop(n, None)
        if err:
            raise ActionError(err)

    async def run(self, op: str, args: dict) -> None:
        """A validated op from OP_ARGS, such as tab.mute {tab: "brave:12", muted: true}."""
        verb = op.removeprefix("tab.")
        if "tab" not in args:           # new, reopen: the profile used last
            conns = self._connected(args["browser"])
            return await self._command(max(reversed(conns), key=lambda c: c.focused), verb)
        browser, number = args["tab"].split(":")
        slot, tab = divmod(int(number), SLOT)
        for conn in self._connected(browser):
            if conn.slot == slot and tab in conn.tabs:
                title = conn.tabs[tab]["title"]
                extra = {k: v for k, v in args.items() if k != "tab"}
                await self._command(conn, verb, tab=tab, **extra)
                if verb == "activate":
                    await raise_window(browser, title)
                return
        raise ActionError("That tab is gone")


bridge = Bridge()


def _op(name: str):
    async def handler(args: dict) -> None:
        await bridge.run(name, args)
    return handler


OPS = {op: _op(op) for op in TAB_OPS}
PROVIDERS = [bridge]
connected, waiting, answer = bridge.connected, bridge.waiting, bridge.answer


def register(app: FastAPI) -> None:
    app.add_api_websocket_route("/ws/tabs", bridge.serve)
