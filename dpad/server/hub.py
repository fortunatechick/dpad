"""The hub: current state, pads, press semantics, setters, ops and pointer. Runs on the event loop."""
import asyncio
import socket
import time
from typing import Any, Awaitable, Callable

from pydantic import ValidationError

from dpad import contract as C
from dpad.server.logs import failure, log

MAX_QUEUE = 500      # outgoing messages before a stuck pad is dropped
MAX_PENDING = 64     # actions one pad may have in flight
START_WAIT = 4.0     # s the start waits for slow providers; they go on behind the scenes
MAX_SOCKETS = 8      # one pad's sockets; the oldest makes room
CALL_LIMIT = 15.0    # s a provider may take to wake, rest or stop


async def _wait(stop: asyncio.Event, seconds: float) -> bool:
    """True if released before the time is up."""
    try:
        await asyncio.wait_for(stop.wait(), seconds)
        return True
    except asyncio.TimeoutError:
        return False


# Which kinds of tile offer an op. A pad may use one only while the layout has such a tile; mixer.* and timers look closer, in _offers.
OFFERED_BY = {
    "audio": ("mixer", "devices"), "bluetooth": ("devices",), "keyboard": ("keyboard",), "media": ("nowplaying",), "mixer": ("mixer",),
    "music": ("music",), "numpad": ("numpad",), "pomodoro": ("pomodoro",), "settings": ("settings",), "stopwatch": (), "tab": ("tabs",),
    "timer": (), "wifi": ("devices",)}


class Pad:
    def __init__(self, id: str | None = None, full: Callable[["Pad"], None] = lambda pad: None):
        self.full = full                              # called when it stopped reading
        self.id = id                                  # None: the editor's live screen
        self.queue: asyncio.Queue = asyncio.Queue()   # dicts, then an int close code
        self.repeats: dict[str, asyncio.Event] = {}   # touched repeating and holding tiles
        self.buttons: set[str] = set()                # held pointer buttons
        self.armed: dict[str, float] = {}             # confirm tiles awaiting a second tap
        self.tasks: set[asyncio.Task] = set()
        self.closed = False
        self.since = 0.0

    def send(self, msg: dict) -> None:
        if self.closed:
            return
        if self.queue.qsize() >= MAX_QUEUE:
            return self.full(self)
        self.queue.put_nowait(msg)


class Hub:
    def __init__(self, layout: C.Layout, win: Any, tabs: Any, clock: Callable[[], float] = time.monotonic,
                 wait: Callable[[asyncio.Event, float], Awaitable[bool]] = _wait):
        self.win, self.clock, self.wait = win, clock, wait
        self.providers = [*win.PROVIDERS, *tabs.PROVIDERS]
        self.ops = {**win.OPS, **tabs.OPS}
        self.pads: set[Pad] = set()
        self.state: dict = {"host.name": socket.gethostname()}
        self._locks: dict[str, asyncio.Lock] = {}
        self._sets: dict[str, float] = {}
        self._set_tasks: dict[str, asyncio.Task] = {}
        self._active = False
        self._active_lock = asyncio.Lock()
        self._background: set[asyncio.Task] = set()
        self._ptr_logged = float("-inf")
        self._starting: dict[asyncio.Task, Any] = {}
        self._ready: list = []                         # providers that have started
        self._index(layout)

    # ------------------------------------------------------------ lifecycle and state
    async def start(self) -> None:
        """Every provider starts on its own, so one that fails or hangs does not keep DPAD or the others from starting."""
        self._configure()
        self._starting = {asyncio.create_task(self._start_one(p)): p for p in self.providers}
        if self._starting:
            _, slow = await asyncio.wait(self._starting, timeout=START_WAIT)
            for task in slow:
                log.warning("%s is slow to start", type(self._starting[task]).__name__)

    async def _start_one(self, p: Any) -> None:
        try:
            await p.start(self.publish)
        except Exception as e:
            return failure(f"Starting {type(p).__name__}", e)
        async with self._active_lock:
            self._ready.append(p)
            if self.pads:
                await self._call(p, "set_active", True)

    async def _call(self, p: Any, what: str, *args) -> None:
        try:
            await asyncio.wait_for(getattr(p, what)(*args), CALL_LIMIT)
        except Exception as e:
            failure(f"{type(p).__name__}.{what}", e)

    async def stop(self) -> None:
        for pad in list(self.pads):
            self.drop(pad, 1001)
        self._release()
        for task in self._starting:
            task.cancel()
        await asyncio.gather(*self._starting, return_exceptions=True)
        await asyncio.gather(*(self._call(p, "stop") for p in self.providers))

    def publish(self, patch: dict) -> None:
        changed = {}
        for key, value in patch.items():
            try:
                clean = C.validate_patch({key: value})[key]
            except ValueError:
                log.warning("Dropped a bad state value for %r", key)
                continue
            if key not in self.state or self.state[key] != clean:
                self.state[key] = changed[key] = clean
        if changed:
            self._broadcast({"t": "state", "patch": changed})

    def _broadcast(self, msg: dict) -> None:
        for pad in list(self.pads):
            pad.send(msg)

    def _full(self, pad: Pad) -> None:
        log.warning("Dropping a pad that stopped reading")
        while not pad.queue.empty():        # it will not read these, and they need memory
            pad.queue.get_nowait()
        self.drop(pad, 1013)

    def _index(self, layout: C.Layout) -> None:
        self.layout = layout
        self.tiles = {t.id: t for p in layout.pages for t in p.tiles}
        self._kinds = {t.kind for t in self.tiles.values()}
        self._timers = {t.options["mode"] for t in self.tiles.values() if t.kind == "timer"}
        self._sliders = {t.stateKey for t in self.tiles.values() if t.kind == "slider"}
        self._apps = {t.options["app"].lower() for t in self.tiles.values() if t.kind == "slider" and t.options["app"]}

    def _configure(self) -> None:
        apps = {i: C.AppRef.model_validate(t.action.args) for i, t in self.tiles.items() if t.onlyOpen}
        for what, call in (("settings", lambda: self.win.configure(self.layout.settings)), ("open apps", lambda: self.win.watch_apps(apps)),
                           ("music tiles", lambda: self.win.watch_music([t for t in self.tiles.values() if t.kind == "music"]))):
            try:
                call()
            except Exception as e:
                failure(f"Applying {what}", e)

    def set_layout(self, layout: C.Layout) -> None:
        self._index(layout)
        for pad in self.pads:
            pad.armed.clear()       # a changed tile must be confirmed afresh
            for stop in pad.repeats.values():
                stop.set()
            pad.repeats.clear()
        self._configure()
        self._broadcast({"t": "layout", "layout": C.public_layout(layout)})

    # ------------------------------------------------------------ pads
    def add_pad(self, id: str | None = None) -> Pad:
        same = [p for p in self.pads if id is not None and p.id == id]
        if len(same) >= MAX_SOCKETS:
            self.drop(min(same, key=lambda p: p.since), 1013)
        pad = Pad(id, self._full)
        pad.since = self.clock()
        pad.send({"t": "welcome", "layout": C.public_layout(self.layout), "web": C.web_version(),
                  "state": {**self.state, "host.time": int(time.time() * 1000)}})
        self.pads.add(pad)
        self._update_active()
        return pad

    def remove_pad(self, pad: Pad) -> None:
        if pad not in self.pads:
            return
        self.pads.discard(pad)
        pad.closed = True
        held = bool(pad.repeats or pad.buttons)
        for stop in pad.repeats.values():
            stop.set()
        pad.repeats.clear()
        pad.buttons.clear()
        if held:
            self._release()
        self._update_active()

    def drop(self, pad: Pad, code: int) -> None:
        self.remove_pad(pad)
        pad.queue.put_nowait(code)

    def disconnect_all(self, code: int) -> None:
        for pad in list(self.pads):
            if pad.id is not None or code != C.CLOSE_BAD_TOKEN:     # the editor's live screen has no pairing to lose
                self.drop(pad, code)

    def disconnect(self, id: str, code: int) -> None:
        for pad in list(self.pads):
            if pad.id == id:
                self.drop(pad, code)

    def connected(self) -> set[str]:
        return {p.id for p in self.pads if p.id is not None}

    def _release(self) -> None:
        try:
            self.win.release_all()
        except Exception as e:
            failure("Releasing keys", e)

    def _spawn(self, coro, group: set) -> asyncio.Task:
        task = asyncio.create_task(coro)
        group.add(task)
        task.add_done_callback(group.discard)
        return task

    def _update_active(self) -> None:
        if bool(self.pads) != self._active:
            self._active = bool(self.pads)
            self._spawn(self._set_active(), self._background)

    async def _set_active(self) -> None:
        async with self._active_lock:
            await asyncio.gather(*(self._call(p, "set_active", bool(self.pads)) for p in self._ready))

    async def settle(self) -> None:
        """Wait for everything in flight (tests and shutdown)."""
        while tasks := [t for t in (*self._background, *self._set_tasks.values(),
                                    *(t for p in self.pads for t in p.tasks)) if not t.done()]:
            await asyncio.wait(tasks)

    # ------------------------------------------------------------ messages
    def handle(self, pad: Pad, msg) -> None:
        """One validated message. Never blocks: a slow action must not delay a release."""
        if isinstance(msg, C.Press):
            self._press(pad, msg)
        elif isinstance(msg, C.SetMsg):
            self._set(msg.key, msg.value)
        elif isinstance(msg, C.Op):
            self._start(pad, msg.n, self._op(pad, msg))
        elif isinstance(msg, C.Ptr):
            self._pointer(pad, msg)

    def _ack(self, pad: Pad, n: int, err: str | None = None, ok: bool | None = None, **extra) -> None:
        pad.send({"t": "ack", "n": n, "ok": err is None if ok is None else ok, "err": err, **extra})

    def _start(self, pad: Pad, n: int, coro) -> None:
        if len(pad.tasks) >= MAX_PENDING:
            coro.close()
            return self._ack(pad, n, "The PC is busy")
        self._spawn(coro, pad.tasks)

    async def _guard(self, what: str, call: Callable[[], Awaitable[None]]) -> str | None:
        """Run one action; return the short error to show, or None."""
        try:
            await call()
            return None
        except C.ActionError as e:
            err = str(e)[:200] or "Action failed"
            log.info("%s refused: %s", what, err)     # what the pad shows; never holds snippet text
            return err
        except Exception as e:
            failure(what, e)
            return "Action failed"

    async def run_action(self, action_id: str, args: dict, phase: str) -> str | None:
        action = self.win.ACTIONS.get(action_id)
        if action is None:
            return "Action not available"
        start = time.perf_counter()
        err = await self._guard(action_id, lambda: action.run(dict(args), phase))
        if phase != "repeat":       # the action's name only: arguments can hold snippets and paths
            log.info("%s %s in %d ms", action_id, "failed" if err else "ok", (time.perf_counter() - start) * 1000)
        return err

    def _lock(self, name: str) -> asyncio.Lock:    # FIFO, so order is kept
        return self._locks.setdefault(name, asyncio.Lock())

    def _press(self, pad: Pad, m: C.Press) -> None:
        if m.phase in ("up", "cancel"):
            if stop := pad.repeats.pop(m.tile, None):
                return stop.set()
        tile = self.tiles.get(m.tile)
        if tile is None or tile.action is None:
            if m.phase == "up":
                self._ack(pad, m.n, "Unknown tile")
            return
        mode = C.press_mode(tile)
        if mode != "tap":
            if m.phase == "down" and m.tile not in pad.repeats:
                stop = pad.repeats[m.tile] = asyncio.Event()
                self._start(pad, m.n, (self._hold if mode == "hold" else self._repeat)(pad, tile, m.n, stop))
            return
        if m.phase != "up":
            return
        if C.needs_confirm(tile):
            armed = pad.armed.pop(m.tile, None)
            if armed is None or self.clock() - armed > C.CONFIRM_SECONDS:
                pad.armed[m.tile] = self.clock()
                return self._ack(pad, m.n, ok=False, confirm=True)
        self._start(pad, m.n, self._tap(pad, tile, m.n))

    async def _tap(self, pad: Pad, tile: C.Tile, n: int) -> None:
        async with self._lock("tile:" + tile.id):
            err = await self.run_action(tile.action.id, tile.action.args, "up")
        self._ack(pad, n, err)

    async def _repeat(self, pad: Pad, tile: C.Tile, n: int, stop: asyncio.Event) -> None:
        async with self._lock("tile:" + tile.id):
            start = self.clock()
            err = await self.run_action(tile.action.id, tile.action.args, "down")
            self._ack(pad, n, err)
            delay = C.REPEAT_DELAY
            while err is None and not await self.wait(stop, delay):
                if stop.is_set() or self.clock() - start >= C.REPEAT_MAX:
                    break
                err = await self.run_action(tile.action.id, tile.action.args, "repeat")
                delay = C.REPEAT_EVERY

    async def _hold(self, pad: Pad, tile: C.Tile, n: int, stop: asyncio.Event) -> None:
        async with self._lock("tile:" + tile.id):
            err = await self.run_action(tile.action.id, tile.action.args, "down")
            self._ack(pad, n, err)
            if err is None:
                await self.wait(stop, C.HOLD_MAX)
                await self.run_action(tile.action.id, tile.action.args, "up")

    def _offers(self, op: str, args: dict) -> bool:
        """Whether some tile of the layout lets a person do this."""
        group = op.split(".")[0]
        if self._kinds.intersection(OFFERED_BY.get(group, ())):
            return True
        if group in ("timer", "stopwatch"):
            return group in self._timers
        if group != "mixer":
            return False
        # Without a mixer tile: only the app of a slider, or a music app next to a music tile.
        session = next((s for s in self.state.get("audio.sessions", []) if s["id"] == args.get("session")), None)
        if session is None:
            return False
        exe, name = session["exe"].lower(), session["name"].lower()
        if op == "mixer.volume" and exe and exe in self._apps:
            return True
        return "music" in self._kinds and any(p["name"].lower() == name or exe and (p.get("exe") or "").lower() == exe
                                              for p in self.state.get("music.players", []))

    async def _op(self, pad: Pad, m: C.Op) -> None:
        handler = self.ops.get(m.op)
        if handler is None:
            return self._ack(pad, m.n, "Not available")
        if not self._offers(m.op, m.args):
            return self._ack(pad, m.n, "No tile in the layout does that")
        async with self._lock("op:" + m.op.split(".")[0]):
            err = await self._guard(m.op, lambda: handler(m.args))
        self._ack(pad, m.n, err)

    def _set(self, key: str, value: float) -> None:
        """A key no slider shows is ignored; set has no ack. Only the newest value waits while a slow setter runs, so the final one always lands."""
        if key not in self.win.SETTERS or not (key in self._sliders or key == "audio.volume" and "devices" in self._kinds):
            return
        self._sets[key] = value
        if key not in self._set_tasks or self._set_tasks[key].done():
            self._set_tasks[key] = asyncio.create_task(self._drain(key))

    async def _drain(self, key: str) -> None:
        while key in self._sets:
            value = self._sets.pop(key)
            if err := await self._guard(key, lambda: self.win.SETTERS[key](value)):
                log.warning("Could not set %s: %s", key, err)

    def _pointer(self, pad: Pad, m: C.Ptr) -> None:
        if "trackpad" not in self._kinds and not (m.k == "up" and m.b in pad.buttons):      # letting go always works
            return
        if m.k == "down":
            pad.buttons.add(m.b)
        elif m.k == "up":
            pad.buttons.discard(m.b)
        try:
            self.win.pointer(m.k, m.dx, m.dy, m.b)
        except Exception as e:                      # ptr has no ack; do not flood the log
            if self.clock() - self._ptr_logged > 10:
                self._ptr_logged = self.clock()
                log.warning("Pointer failed: %s", type(e).__name__)


def parse_pad(text: str):
    """A validated pad message, or None. Logs field names only."""
    if len(text.encode("utf-8", "surrogatepass")) > C.MAX_PAD_MESSAGE:
        return None
    try:
        return C.PadMessage.validate_json(text)
    except ValidationError as e:
        log.warning("Bad pad message at: %s", ", ".join(x["loc"] for x in C.layout_errors(e))[:200])
        return None
