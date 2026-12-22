"""The Music page for any player: which one is selected, what it plays, and its playlists where it has them.

Playing goes through the player's Windows media session when it has one; players/ fills the gaps. The choices are made on
the event loop; everything that can block runs in a thread. Titles and playlist names go to the pad only: never log them."""
from __future__ import annotations

import asyncio
import hashlib
import json
import ntpath
import os
import re
import time
from dataclasses import dataclass

from dpad.contract import ActionError, AppInfo, AppRef, Player as PlayerModel, data_dir

from . import _win32, windows
from .base import BaseProvider, dry, log
from .media import provider as media, same_track
from .players import BY_ID, KNOWN, RANK, PlayerInfo, identify, slug
from .players.apple import AppleMusic, track      # noqa: F401  (track: tests)
from .players.base import CLOSED, Player
from .players.itunes import ITunes
from .players.local import Aimp, Foobar, Winamp, Window

Music = AppleMusic                       # the name tests/test_win.py knows it by

EVERY, EVERY_LOCAL = 4.0, 1.5            # s between looks at what is open; quicker for a player that sends no events
APPS_FOR = 600.0                         # s before the Start menu is read again
SPECIAL = {"apple-music": lambda p: AppleMusic(p.id, p.name), "itunes": lambda p: ITunes(p.id, p.name),
           "winamp": lambda p: Winamp(p.id, p.name, p.exes), "aimp": lambda p: Aimp(p.id, p.name, p.exes),
           "foobar2000": lambda p: Foobar(p.id, p.name, p.exes)}


@dataclass
class Session:
    id: str              # of the media session
    app: str             # AppUserModelID or process name
    shot: dict           # NowPlaying


def read_apps(apps: list[AppInfo]) -> dict[str, AppInfo]:
    """Known players in the Start menu, by id. Several entries can belong to one; its own name wins."""
    found: dict[str, AppInfo] = {}
    for a in apps:
        if p := identify(a.target, name=a.name):
            if p.id not in found or a.name.casefold() == p.name.casefold():
                found[p.id] = a
    return found


def running() -> dict[str, tuple[str, int]]:
    """Known players that are open: id -> (process name, pid)."""
    import psutil
    out: dict[str, tuple[str, int]] = {}
    by_exe = {e: p for p in KNOWN for e in p.exes}
    for proc in psutil.process_iter(["name"]):
        name = proc.info["name"] or ""
        p = by_exe.get(name.lower())
        if p and p.id not in out:
            out[p.id] = name, proc.pid
    if any(BY_ID[i].lingers for i in out):
        shown = {_win32.window_exe(h) for h in _win32.app_windows()}
        out = {i: v for i, v in out.items() if not BY_ID[i].lingers or v[0].lower() in shown}
    return out


class Hub(BaseProvider):
    def __init__(self, clock=time.time):
        self.clock = clock
        self.adapters: dict[str, Player] = {}
        self._task: asyncio.Task | None = None
        self._tasks: set[asyncio.Task] = set()
        self._clear()

    def _clear(self) -> None:
        self.apps: dict[str, AppInfo] = {}                  # installed known players
        self.apps_read = float("-inf")
        self.running: dict[str, tuple[str, int]] = {}
        self.sessions: list[Session] = []
        self.local: dict[str, dict] = {}                    # player id -> NowPlaying of one without a media session
        self.names: dict[str, str] = {}                     # of players DPAD does not know
        self.choice: str | None = None                      # picked on a pad; None: never
        self.wish = "auto"                                  # what the layout's music tiles ask for
        self.last: str | None = None                        # heard last
        self.auto: str | None = None                        # what "auto" follows now
        self.now: dict | None = None
        self.shown: str | None = None
        self.logos: dict[str, AppRef] = {}

    # ---- lifecycle
    async def start(self, publish) -> None:
        self._begin(publish)
        self._load()
        media.listener, media.fallback = self._heard, self._media_key
        self._emit({"music.players": [], "music.now": None, "music.library": {"player": None, **CLOSED}})
        media.worker.post(media._soon, 0)        # it started first, so ask it to tell us what it found
        self._spawn(self._look())

    async def stop(self) -> None:
        media.listener = media.fallback = None
        await self.set_active(False)
        for t in list(self._tasks):
            t.cancel()
        for a in self.adapters.values():
            await a.stop()
        self.adapters.clear()
        await super().stop()

    async def set_active(self, active: bool) -> None:
        await super().set_active(active)
        if self._task:
            self._task.cancel()
            self._task = None
        if active:
            self._task = asyncio.create_task(self._poll())

    def _spawn(self, coro) -> None:
        t = asyncio.create_task(coro)
        self._tasks.add(t)
        t.add_done_callback(self._tasks.discard)

    async def _poll(self) -> None:
        while True:
            await self._look()
            id = self.selected()
            await asyncio.sleep(EVERY_LOCAL if id in self.local else EVERY)

    # ---- what is remembered: player ids only
    def _path(self):
        return data_dir() / "music.json"

    def _load(self) -> None:
        def valid(v):
            return v if isinstance(v, str) and re.fullmatch(r"[a-z0-9-]{1,40}", v) else None
        try:
            d = json.loads(self._path().read_text("utf-8"))
            self.choice, self.wish, self.last = valid(d.get("player")), valid(d.get("wish")) or "auto", valid(d.get("last"))
        except FileNotFoundError:
            pass
        except (OSError, ValueError, AttributeError) as e:
            log.info("the chosen music player could not be read: %s", type(e).__name__)

    def _save(self) -> None:
        try:
            self._path().parent.mkdir(parents=True, exist_ok=True)
            new = self._path().with_suffix(".tmp")
            new.write_text(json.dumps({"player": self.choice, "wish": self.wish, "last": self.last}), "utf-8")
            os.replace(new, self._path())
        except OSError as e:
            log.warning("the chosen music player could not be saved: %s", type(e).__name__)

    # ---- looking around
    async def _look(self, apps: bool = False) -> None:
        """What is installed and open, and what players without a media session are doing."""
        try:
            if apps or time.monotonic() - self.apps_read > APPS_FOR:
                self.apps_read = time.monotonic()
                try:
                    self.apps = await asyncio.to_thread(lambda: read_apps(windows.list_apps()))
                except Exception as e:
                    log.info("music apps: %s", type(e).__name__)
            try:
                self.running = await asyncio.to_thread(running)
            except Exception as e:
                log.info("open music apps: %s", type(e).__name__)
            with_session = {self._owner(s) for s in self.sessions}
            local = {}
            for id in self.running:
                a = self._adapter(id)
                if a.reads and id not in with_session:
                    try:
                        if got := await a.ask(a._read):
                            local[id] = self._local_shot(id, got)
                    except Exception as e:
                        log.debug("reading %s: %s", id, type(e).__name__)
            self.local = local
            self._update()
            id = self.selected()
            if id in BY_ID and BY_ID[id].library:
                a = self._adapter(id)
                try:
                    await a.ask(a._check)
                except Exception as e:
                    log.debug("library of %s: %s", id, type(e).__name__)
        except Exception:
            log.exception("music players")

    def _local_shot(self, id: str, got: dict) -> dict:
        art = got.get("art")
        if art:
            try:
                art = media.keep_art(art)
            except Exception:
                art = None
        length = max(0.0, float(got.get("duration") or 0))
        return dict(session=f"player:{id}", app=self._name(id), title=got["title"], artist=got["artist"], art=art or None,
                    playing=bool(got["playing"]), position=max(0.0, float(got.get("position") or 0)), duration=length, rate=1.0,
                    ts=round(self.clock() * 1000), shuffle=got.get("shuffle"), repeat=got.get("repeat"),
                    canSeek=bool(got.get("canSeek") and length), canNext=True, canPrevious=True)

    def _adapter(self, id: str) -> Player:
        if id not in self.adapters:
            p = BY_ID.get(id) or PlayerInfo(id, self._name(id))
            a = self.adapters[id] = SPECIAL[id](p) if id in SPECIAL else Window(p.id, p.name, p.exes)
            a.changed = self._changed
        return self.adapters[id]

    def _on_loop(self, fn, *args) -> None:
        try:
            if self._loop:
                self._loop.call_soon_threadsafe(fn, *args)
        except RuntimeError:
            pass             # the loop closed while a worker was still finishing

    def _changed(self) -> None:
        self._on_loop(self._update)

    def _heard(self, shots: dict[str, dict], apps: dict[str, str]) -> None:
        """From the media worker: every media session there is now."""
        self._on_loop(self._sessions, [Session(i, apps[i], s) for i, s in shots.items()])

    def _sessions(self, sessions: list[Session]) -> None:
        self.sessions = sessions
        self._update()

    # ---- choosing (event loop)
    def _owner(self, s: Session) -> str:
        if p := identify(s.app, name=s.shot["app"]):
            return p.id
        id = slug(s.shot["app"])
        self.names[id] = s.shot["app"]
        return id

    def _session(self, id: str | None) -> Session | None:
        """A player's session; of several, the one that plays."""
        mine = [s for s in self.sessions if self._owner(s) == id]
        return next((s for s in mine if s.shot["playing"]), mine[0] if mine else None)

    def _name(self, id: str) -> str:
        if id == "media-player" and id in self.apps:
            return self.apps[id].name               # Groove Music on Windows 10
        return BY_ID[id].name if id in BY_ID else self.names.get(id) or id.replace("-", " ").capitalize()

    def _is_open(self, id: str) -> bool:
        return id in self.running or self._session(id) is not None

    def _choose(self) -> str | None:
        """What "auto" means now: whoever plays, then the last one heard, then one that is open, then an installed one."""
        order = lambda ids: sorted(set(ids), key=lambda i: RANK.get(i, 99))
        shots = [(self._owner(s), s.shot) for s in self.sessions] + list(self.local.items())
        playing = order(i for i, s in shots if s["playing"])
        playing = [i for i in playing if i in BY_ID] or playing          # a music app over a video in a browser
        if playing:
            return self.auto if self.auto in playing else playing[0]
        if self.last and (self._is_open(self.last) or self.last in self.apps):
            return self.last
        return next(iter(order([*self.running, *(i for i, _ in shots)]) or order(self.apps)), None)

    def wanted(self) -> str:
        return self.choice or self.wish

    def selected(self) -> str | None:
        return self.auto if self.wanted() == "auto" else self.wanted()

    def select(self, player: str) -> None:
        self.choice = player
        self._save()
        self._update()
        if self._publish:
            self._spawn(self._look())

    def prefer(self, players: list[str]) -> None:
        """options.player of the layout's music tiles. Several that differ mean "auto"; a choice made on a pad wins until
        the layout asks for something new."""
        asked = {p for p in players if p != "auto"}
        wish = asked.pop() if len(asked) == 1 else "auto"
        if self._loop is None:
            self._load()                 # configured before start()
        if wish != self.wish:
            self.wish, self.choice = wish, None
            self._save()
            if self._publish:
                self._update()

    # ---- telling the pad (event loop)
    def _ref(self, id: str) -> AppRef | None:
        try:
            return self._how(id)
        except ValueError:           # run from a network folder, or an id Windows made up
            return None

    def _how(self, id: str) -> AppRef | None:
        """How to open it."""
        exe, pid = self.running.get(id, ("", 0))
        known = BY_ID.get(id)
        if a := self.apps.get(id):
            own = identify(a.target)         # found by its name alone, it may be a web app that runs inside a browser
            return AppRef(target=a.target, match=exe or (known.exes[0] if own and known.exes and "!" not in a.target else None))
        if pid and (path := _win32.process_path(pid)):
            return AppRef(kind="path", target=path, match=exe)
        s = self._session(id)
        if s and not known and not s.app.lower().endswith(".exe"):
            return AppRef(target=s.app)
        return None

    def _row(self, id: str) -> dict:
        known, s = BY_ID.get(id), self._session(id)
        ref = self._ref(id)
        logo = None
        if ref:
            logo = hashlib.sha256(f"{ref.kind}|{ref.target}".encode()).hexdigest()[:20]
            self.logos[logo] = ref
        row = dict(id=id, name=self._name(id), installed=id in self.apps or id in self.running or s is not None, open=self._is_open(id),
                   library=bool(known and known.library), seek=bool(known and known.seek or s and s.shot["canSeek"]), logo=logo)
        if "exe" in PlayerModel.model_fields:            # links it to its MixerSession
            exe = self.running.get(id, ("", 0))[0] or (known.exes[0] if known and known.exes else "")
            row["exe"] = exe or (ntpath.basename(s.app) if s and s.app.lower().endswith(".exe") else "")
        return row

    def _update(self) -> None:
        self.auto = self._choose()
        id = self.selected()
        s = self._session(id)
        shot = s.shot if s else self.local.get(id)
        if id != self.shown:
            self.shown, self.now = id, None
        if not same_track(self.now, shot):
            self.now = shot
        if shot and shot["playing"] and id != self.last:
            self.last = id
            self._save()
        ids = {*self.apps, *self.running, *(self._owner(x) for x in self.sessions), *([id] if id else [])}
        rows = [self._row(i) for i in ids]
        rows.sort(key=lambda r: (not r["open"], RANK.get(r["id"], 99), r["name"].casefold()))
        library = dict(CLOSED)
        if id in BY_ID and BY_ID[id].library:
            library = dict(self._adapter(id).library)
        for mode in ("shuffle", "repeat"):
            if library[mode] is None and shot:
                library[mode] = shot[mode]
        library.update(player=id, open=bool(id and self._is_open(id)))
        self._emit({"music.players": rows, "music.now": self.now, "music.library": library})

    # ---- doing (event loop)
    def _need(self) -> str:
        id = self.selected()
        if id is None:
            raise ActionError("Choose a music player first")
        return id

    async def control(self, cmd: str, value: float = 0) -> None:
        if dry(f"music {cmd}"):
            return
        id = self._need()
        await self._do(id, cmd, value)
        if self._session(id) is None or BY_ID.get(id, KNOWN[0]).library:
            self._spawn(self._again())

    async def _do(self, id: str, cmd: str, value: float = 0) -> None:
        s, name = self._session(id), self._name(id)
        a = self._adapter(id)
        can = {"shuffle": s and s.shot["shuffle"] is not None, "repeat": s and s.shot["repeat"] is not None,
               "seek": s and s.shot["canSeek"]}.get(cmd, s is not None)
        if can and not (a.first and cmd in a.cmds):
            return await media.command(cmd, value, s.id)
        if not self._is_open(id):
            raise ActionError(f"Open {name} first")
        if cmd in a.cmds:
            return await a.run(cmd, a._control, cmd, value)
        if cmd == "seek":
            raise ActionError(f"{name} does not allow seeking")
        if cmd in ("shuffle", "repeat"):
            raise ActionError(f"{name} has no {cmd} control")
        raise ActionError("Start a playlist first")

    async def _again(self) -> None:
        await asyncio.sleep(0.3)
        await self._look()

    async def _media_key(self, cmd: str) -> bool:
        """A media tile was pressed while no app has a media session: ask a player that lives without one.
        Called from the event loop by the media provider."""
        id = next((i for i, s in self.local.items() if s["playing"]), None) or next(
            (i for i in [self.selected(), *self.running] if i in self.running and cmd in self._adapter(i).cmds), None)
        if id is None or cmd not in self._adapter(id).cmds:
            return False
        await self._do(id, cmd)
        self._spawn(self._again())
        return True

    async def launch(self) -> None:
        id = self.selected()
        ref = self._ref(id) if id else None
        if ref:
            return await windows.open_app(ref)
        if dry("music launch"):
            return
        raise ActionError(f"{self._name(self._need())} is not installed on this PC")

    async def refresh(self) -> None:
        if dry("music refresh"):
            return
        await self._look(apps=True)
        id = self.selected()
        if id in BY_ID and BY_ID[id].library and self._is_open(id):
            a = self._adapter(id)
            await a.run("refresh", a._refresh)

    async def playlist(self, what: str, *args) -> None:
        if dry(f"music {what}"):
            return
        a = self._adapter(self._need())
        await a.run(what, a._play if what == "play" else a._open, *args)


provider = Hub()


def watch(tiles) -> None:
    """The layout's music tiles, at the start and after each change."""
    provider.prefer([t.options.get("player") or "auto" for t in tiles])


def logo_ref(key: str) -> AppRef | None:
    """The app behind a player's "logo", for /logo/{key}."""
    return provider.logos.get(key)


async def _select(a: dict):
    dry(f"music select {a['player']}")       # logged like the others, but only changes what the pad shows, so always done
    if a["player"] not in ("auto", *BY_ID, *provider.names):
        raise ActionError("That player is not open any more")
    provider.select(a["player"])


async def _launch(a: dict): await provider.launch()
async def _refresh(a: dict): await provider.refresh()
async def _show(a: dict): await provider.playlist("show", a["playlist"])
async def _play(a: dict): await provider.playlist("play", a["playlist"], a["shuffle"])
async def _seek(a: dict): await provider.control("seek", a["position"])
async def _control(a: dict): await provider.control(a["cmd"])


OPS = {"music.select": _select, "music.launch": _launch, "music.refresh": _refresh, "music.show": _show, "music.play": _play,
       "music.control": _control, "music.seek": _seek}
