"""Now playing and media control through Windows media sessions, on one worker thread."""
from __future__ import annotations

import asyncio
import hashlib
import io
import time
from collections import OrderedDict
from datetime import timedelta
from typing import Awaitable, Callable

from dpad.contract import ActionError

from .base import BaseProvider, LoopThread, dry, log
from .players import display_name

ART_MAX, ART_KEEP = 400, 24
PLAYING = 4
REPEAT = {0: "off", 1: "one", 2: "all"}             # MediaPlaybackAutoRepeatMode: None, Track, List
NEXT_REPEAT = {"off": 2, "all": 1, "one": 0}
DRIFT = 1.0      # s of timeline drift worth telling the pad about
LONGEST = 7 * 86400     # s; live streams give an endless or negative length, which means "unknown"
PATIENCE = 3.0   # s for one app to answer
RETRY = 5, 15, 60        # s before looking again after Windows refused, longer each time


def shrink(data: bytes) -> tuple[str, bytes, str]:
    """(content hash, image bytes, mime type), at most 400 px on the long side."""
    from PIL import Image
    im = Image.open(io.BytesIO(data))
    im.thumbnail((ART_MAX, ART_MAX))
    alpha = im.mode in ("RGBA", "LA", "PA") or "transparency" in im.info
    out = io.BytesIO()
    if alpha:
        im.convert("RGBA").save(out, "PNG")
    else:
        im.convert("RGB").save(out, "JPEG", quality=85)
    raw = out.getvalue()
    return hashlib.sha256(raw).hexdigest()[:32], raw, "image/png" if alpha else "image/jpeg"


def same_track(old: dict | None, new: dict | None) -> bool:
    """True if a pad that has `old` would already be showing `new`."""
    if not old or not new:
        return old == new
    skip = ("position", "ts")
    if any(old[k] != new[k] for k in new if k not in skip):
        return False
    run = (new["ts"] - old["ts"]) / 1000 * old["rate"] if old["playing"] else 0
    return abs(old["position"] + run - new["position"]) < DRIFT


class Media(BaseProvider):
    def __init__(self, clock=time.time):
        self.clock = clock
        self.worker = LoopThread("dpad-media")
        self.art: OrderedDict[str, tuple[bytes, str]] = OrderedDict()
        # The music provider listens: (snapshots, app ids), both by session id. Called on the worker thread.
        self.listener: Callable[[dict[str, dict], dict[str, str]], None] | None = None
        # It may also serve media keys while no app has a session; returns False if it cannot.
        self.fallback: Callable[[str], Awaitable[bool]] | None = None
        self.failures = 0
        self._clear()

    def _clear(self) -> None:
        self.manager = None
        self.tokens: list = []
        self.sessions: dict[str, dict] = {}      # id -> {s, app, tokens, dirty, title, artist, art, seen}
        self.current: str | None = None
        self.picked: str | None = None
        self.seeks: dict[str, tuple[float, float]] = {}      # id -> (position, when), until the app reports it
        self.now: dict | None = None
        self.scheduled = None
        self.running = False
        self.again = False

    # ---- lifecycle
    async def start(self, publish) -> None:
        self._begin(publish)
        self.now = None
        self._emit({"media.now": None, "media.playing": False, "media.sessions": []})
        self.worker.start()
        await self.worker.run(self._refresh())

    async def stop(self) -> None:
        if self.worker.loop:
            await self.worker.call(self._close)
            await self.worker.stop()
        await super().stop()

    async def set_active(self, active: bool) -> None:
        await super().set_active(active)
        if active:
            self.worker.post(self._soon)

    def _close(self) -> None:
        if self.scheduled:
            self.scheduled.cancel()
        for e in list(self.sessions.values()):
            self._unhook(e)
        for remove, token in self.tokens:
            self._quiet(remove, token)
        self._clear()

    @staticmethod
    def _quiet(fn, *args) -> None:
        try:
            fn(*args)
        except Exception:
            pass

    def _unhook(self, e: dict) -> None:
        for remove, token in e["tokens"]:
            self._quiet(remove, token)

    # ---- reading (worker thread)
    def _soon(self, delay: float = 0.04) -> None:
        if self.scheduled is None and self._publish:
            def go():
                self.scheduled = None
                asyncio.ensure_future(self._refresh())
            self.scheduled = self.worker.loop.call_later(delay, go)

    def _event(self, id: str | None = None):
        """A handler Windows may call on any thread."""
        def dirty():
            if id in self.sessions:
                self.sessions[id]["dirty"] = True
            self._soon()
        return lambda *_: self.worker.post(dirty)

    async def _connect(self) -> None:
        from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionManager as Manager
        m = await Manager.request_async()
        changed = self._event()
        self.tokens = [(m.remove_sessions_changed, m.add_sessions_changed(changed)),
                       (m.remove_current_session_changed, m.add_current_session_changed(changed))]
        self.manager = m

    def _list(self) -> None:
        """Match our entries to what Windows lists now."""
        live = [(s, s.source_app_user_model_id or "unknown") for s in self.manager.get_sessions()]
        for id in list(self.sessions):
            if not any(self.sessions[id]["s"] == s for s, _ in live):
                self._unhook(self.sessions.pop(id))
        for s, app in live:
            if any(e["s"] == s for e in self.sessions.values()):
                continue
            id, n = app, 2
            while id in self.sessions:         # a second session of the same app
                id, n = f"{app}#{n}", n + 1
            e = self.sessions[id] = dict(s=s, app=app, dirty=True, title="", artist="", art=None, seen=None, tokens=[])
            media, other = self._event(id), self._event()
            try:
                e["tokens"] += [(s.remove_media_properties_changed, s.add_media_properties_changed(media))]
                e["tokens"] += [(s.remove_playback_info_changed, s.add_playback_info_changed(other))]
                e["tokens"] += [(s.remove_timeline_properties_changed, s.add_timeline_properties_changed(other))]
            except Exception as err:           # it closed this instant
                log.debug("session events: %s", type(err).__name__)
                self._unhook(self.sessions.pop(id))
        cur = self.manager.get_current_session()
        self.current = next((i for i, e in self.sessions.items() if cur and e["s"] == cur), None)
        if self.current is None and cur:
            self.current = next((i for i, e in self.sessions.items() if e["app"] == cur.source_app_user_model_id), None)

    async def _artwork(self, ref) -> str | None:
        if ref is None:
            return None
        try:
            from winrt.windows.storage.streams import Buffer, InputStreamOptions
            stream = await ref.open_read_async()
            if not 0 < stream.size <= 20_000_000:
                return None
            buf = await stream.read_async(Buffer(stream.size), stream.size, InputStreamOptions.NONE)
            return self.keep_art(bytes(memoryview(buf)))
        except Exception as e:
            log.debug("artwork: %s", type(e).__name__)
            return None

    def keep_art(self, picture: bytes) -> str:
        """The hash /art/ serves this picture under."""
        hash, data, mime = shrink(picture)
        self.art[hash] = data, mime
        self.art.move_to_end(hash)
        while len(self.art) > ART_KEEP:
            self.art.popitem(last=False)
        return hash

    async def _refresh(self) -> None:
        if self.running:
            self.again = True
            return
        self.running = True
        try:
            if self.manager is None:
                await asyncio.wait_for(self._connect(), 10)
            self._list()
            for e in list(self.sessions.values()):
                if e["dirty"]:
                    e["dirty"] = False
                    try:
                        p = await asyncio.wait_for(e["s"].try_get_media_properties_async(), PATIENCE)
                        e.update(title=p.title or "", artist=p.artist or p.album_artist or "", art=None)
                        e["art"] = await asyncio.wait_for(self._artwork(p.thumbnail), PATIENCE)
                    except Exception as err:      # the app is between tracks; it will send another event
                        log.debug("media properties: %s", type(err).__name__)
            self._report()
            self.failures = 0
        except ImportError as e:         # the Windows media package is not installed: no media, but nothing else breaks
            if not self.failures:
                log.warning("media sessions are off: %s", e)
            self.failures = 1
            return
        except Exception as e:
            log.warning("media sessions: %s", type(e).__name__)
            wait = RETRY[min(self.failures, len(RETRY) - 1)]
            self.failures += 1
            self._close()
            self._report()               # nothing stale stays on the pad
            self._soon(wait)
            return
        finally:
            self.running = False
        if self.again:
            self.again = False
            self._soon()

    def selected(self) -> str | None:
        if self.picked in self.sessions:
            return self.picked
        return self.current or next(iter(self.sessions), None)

    def _position(self, id: str, tl, start: float) -> tuple[float, float]:
        """(seconds from the start, epoch seconds at which that was true)."""
        now, pos = self.clock(), tl.position.total_seconds()
        try:
            at = tl.last_updated_time.timestamp()
        except (OSError, OverflowError, ValueError):
            at = 0
        e = self.sessions[id]
        if not 1e9 <= at <= now + 1:     # missing or impossible: it was true when this position first showed up
            if e.get("seen") is None or e["seen"][0] != pos:
                e["seen"] = pos, now
            at = e["seen"][1]
        at = min(at, now)
        if id in self.seeks:
            spos, sat = self.seeks[id]
            if at < sat and now - sat < 5:      # the app has not reported our seek yet
                return spos - start, sat
            del self.seeks[id]
        return pos - start, at

    def _snapshot(self, id: str) -> dict:
        from .windows import app_name
        e = self.sessions[id]
        info = e["s"].get_playback_info()
        c = info.controls
        playing = int(info.playback_status) == PLAYING
        rate = info.playback_rate if info.playback_rate and info.playback_rate > 0 else 1.0
        try:
            tl = e["s"].get_timeline_properties()
            start = tl.start_time.total_seconds()
            duration = tl.end_time.total_seconds() - start
            pos, at = self._position(id, tl, start)
        except (OverflowError, ValueError):          # a live stream whose times do not fit
            duration = pos = 0.0
            at = self.clock()
        if not 0 < duration < LONGEST:
            duration = 0.0
        if not 0 <= pos < LONGEST:
            pos = 0.0
        repeat = info.auto_repeat_mode
        return dict(session=id, app=display_name(e.get("app", id), app_name), title=e["title"], artist=e["artist"], art=e["art"],
                    playing=playing, position=round(max(0.0, min(pos, duration) if duration else pos), 3),
                    duration=round(duration, 3), rate=rate, ts=round(at * 1000),
                    shuffle=bool(info.is_shuffle_active) if c.is_shuffle_enabled else None,
                    repeat=REPEAT.get(int(repeat or 0)) if c.is_repeat_enabled else None,
                    canSeek=bool(c.is_playback_position_enabled and duration), canNext=bool(c.is_next_enabled),
                    canPrevious=bool(c.is_previous_enabled))

    def _report(self) -> None:
        shots = {}
        for id in list(self.sessions):
            try:
                shots[id] = self._snapshot(id)
            except Exception as e:      # that app just closed
                log.debug("session %s: %s", id, type(e).__name__)
        sel = self.selected()
        now = shots.get(sel)
        patch = {"media.playing": bool(now and now["playing"]),
                 "media.sessions": [dict(id=i, app=s["app"], title=s["title"], playing=s["playing"], selected=i == sel)
                                    for i, s in shots.items()]}
        if not same_track(self.now, now):
            self.now = now
        patch["media.now"] = self.now
        self.emit(patch)
        if self.listener:
            self.listener(shots, {i: self.sessions[i].get("app", i) for i in shots})

    # ---- control (worker thread)
    async def _command(self, cmd: str, value: float = 0, session: str | None = None) -> None:
        id = session or self.selected()
        if id not in self.sessions:
            raise ActionError("That app has stopped playing" if session else "Nothing is playing")
        s = self.sessions[id]["s"]
        now = self._snapshot(id)
        if cmd == "playPause":
            call = s.try_pause_async() if now["playing"] else s.try_play_async()
        elif cmd == "stop":        # many players only know pause
            if s.get_playback_info().controls.is_stop_enabled:
                call = s.try_stop_async()
            elif now["playing"]:
                call = s.try_pause_async()
            else:
                return
        elif cmd == "next":
            call = s.try_skip_next_async()
        elif cmd == "previous":
            call = s.try_skip_previous_async()
        elif cmd == "shuffle":
            if now["shuffle"] is None:
                raise ActionError(f"{now['app']} has no shuffle control")
            call = s.try_change_shuffle_active_async(not now["shuffle"])
        elif cmd == "repeat":
            if now["repeat"] is None:
                raise ActionError(f"{now['app']} has no repeat control")
            from winrt.windows.media import MediaPlaybackAutoRepeatMode
            call = s.try_change_auto_repeat_mode_async(MediaPlaybackAutoRepeatMode(NEXT_REPEAT[now["repeat"]]))
        else:      # seek to a position, or skip by an amount
            if not now["canSeek"]:
                raise ActionError(f"{now['app']} does not allow seeking")
            if cmd == "skip":
                here = now["position"]
                if now["playing"]:
                    here += (self.clock() - now["ts"] / 1000) * now["rate"]
                value += here
            value = min(max(0.0, value), now["duration"])
            start = s.get_timeline_properties().start_time
            call = s.try_change_playback_position_async(int((start + timedelta(seconds=value)).total_seconds() * 1e7))
        if not await asyncio.wait_for(call, PATIENCE):
            raise ActionError(f"{now['app']} did not accept that")
        if cmd in ("seek", "skip"):
            self.seeks[id] = value + start.total_seconds(), self.clock()
        self._soon()

    def _select(self, id: str) -> None:
        if id not in self.sessions:
            raise ActionError("That app has stopped playing")
        self.picked = id
        self._soon(0)

    async def command(self, cmd: str, value: float = 0, session: str | None = None) -> None:
        if dry(f"media {cmd} {value:g}" if cmd in ("seek", "skip") else f"media {cmd}"):
            return
        if not self.sessions and self.fallback and cmd not in ("seek", "skip") and await self.fallback(cmd):
            return
        try:
            await self.worker.run(self._command(cmd, value, session))
        except ActionError:
            raise
        except Exception as e:
            log.warning("media %s: %s", cmd, type(e).__name__)
            raise ActionError("The media app did not respond") from None

    async def select(self, id: str) -> None:
        if not dry(f"media select {id}"):
            await self.worker.call(self._select, id)


provider = Media()


def get_artwork(hash: str) -> tuple[bytes, str] | None:
    return provider.art.get(hash)


def _cmd(cmd: str):
    async def run(a, phase):
        await provider.command(cmd)
    return run


async def _skip(a, phase):
    await provider.command("skip", a.seconds)


async def _control(a: dict):
    skip = {"back10": -10, "forward10": 10}.get(a["cmd"])
    await provider.command("skip" if skip else a["cmd"], skip or 0)


async def _seek(a: dict): await provider.command("seek", a["position"])
async def _select(a: dict): await provider.select(a["session"])


ACTIONS = {"media.playPause": _cmd("playPause"), "media.next": _cmd("next"), "media.previous": _cmd("previous"),
           "media.stop": _cmd("stop"),
           "media.skip": _skip, "media.shuffle.toggle": _cmd("shuffle"), "media.repeat.cycle": _cmd("repeat")}
OPS = {"media.select": _select, "media.seek": _seek, "media.control": _control}
