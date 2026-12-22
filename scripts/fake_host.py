"""A stand-in host for pad and editor work: speaks the contract with changing fake state. Touches nothing real and saves nothing.

  python scripts/fake_host.py [--port 7421] [--layout file.json]     then open http://127.0.0.1:7421/ (add /editor or /legacy/... as needed)
Pairing code 123456. Token "fake-token". The sample layout has every kind of tile. Any tile whose label is "Lock" acks an error.
All of /api is here too, held in memory; actions tested from the editor always succeed. Extra test hooks (POST):
  /fake/drop            close every pad socket         /fake/refuse?s=5   refuse sockets for s seconds
  /fake/patch           body = state patch, broadcast  /fake/tabs?n=100   publish n fake tabs
  /fake/firstrun?on=1   act like a first start         /fake/slow?s=2     delay every /api answer
GET /fake/log returns the last 200 pad messages.
"""
import argparse
import asyncio
import base64
import hashlib
import io
import json
import math
import sys
import time
from collections import deque
from contextlib import asynccontextmanager
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import uvicorn
from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, Response

from pydantic import ValidationError

from dpad import contract as C
from dpad.server import config
from dpad.server.files import Static
from dpad.server.security import page_headers
from dpad.server.upgrade import upgrade

TOKEN = "fake-token"
now = lambda: int(time.time() * 1000)


def picture(size: int = 256) -> bytes:
    from PIL import Image, ImageDraw
    img = Image.new("RGB", (size, size), "#2d4a63")
    ImageDraw.Draw(img).ellipse((size // 4, size // 4, size * 3 // 4, size * 3 // 4), fill="#e0a458")
    out = io.BytesIO()
    img.save(out, "PNG")
    return out.getvalue()


assets = {hashlib.sha256(p).hexdigest()[:20]: p for p in (picture(),)}
SAMPLE_ASSET = next(iter(assets))


def sample() -> C.Layout:
    """Every kind of tile, press mode and look, on any PC."""
    n = 0

    def tile(kind, x, y, w=1, h=1, label="", **kw):
        nonlocal n
        n += 1
        return dict(id=f"t{n}", kind=kind, x=x, y=y, w=w, h=h, label=label, **kw)

    def button(x, y, label, action, icon=None, w=1, h=1, args=None, **kw):
        return tile("button", x, y, w, h, label, icon=icon, action=dict(id=action, args=args or {}), **kw)

    def app(x, y, label, target, kind="app", **kw):
        return button(x, y, label, "app.open", args=dict(kind=kind, target=target), **kw)

    def folder(x, y, label, page, icon="folder"):
        return tile("folder", x, y, label=label, icon=icon, options=dict(page=page))

    def grid(items, cols=4):
        return [button(i % cols, i // cols, *item) for i, item in enumerate(items)]

    pages = [
        dict(id="home", name="Home", icon="home", tiles=[
            tile("nowplaying", 0, 0, 4, 2, "Now playing"), tile("clock", 4, 0, 2), tile("weather", 6, 0, 2), tile("stats", 4, 1, 4, label="This PC"),
            tile("slider", 0, 2, 3, label="Volume", icon="volume", stateKey="audio.volume"),
            tile("slider", 3, 2, 3, label="Brightness", icon="sun", stateKey="display.brightness"),
            button(6, 2, "Mute", "audio.mute.toggle", "volume-off", stateKey="audio.muted"),
            button(7, 2, "Microphone", "mic.toggle", "mic", stateKey="mic.muted"),
            app(0, 3, "Notepad", "%WINDIR%\\notepad.exe", "path"), app(1, 3, "Files", "Microsoft.Windows.Explorer", onlyOpen=True),
            app(2, 3, "Terminal", "Microsoft.WindowsTerminal_8wekyb3d8bbwe!App", onlyOpen=True), app(3, 3, "Example site", "https://example.com", "url", icon="globe"),
            button(4, 3, "Lock", "system.lock", "lock"), folder(5, 3, "Power", "power", "power"), folder(6, 3, "Timers", "timers", "timer"),
            folder(7, 3, "Looks", "looks", "palette"),
            button(0, 4, "Volume down", "audio.volumeDown", "volume-down"), button(1, 4, "Volume up", "audio.volumeUp", "volume-up"),
            button(2, 4, "Talk", "key.hold", "mic", args=dict(keys="ctrl+space")), button(3, 4, "Dark mode", "system.darkMode.toggle", "moon", stateKey="system.darkMode"),
            button(4, 4, "Keep awake", "system.keepAwake.toggle", "coffee", stateKey="system.keepAwake"),
            button(5, 4, "Signature", "text.type", "text", args=dict(text="PRIVATE SNIPPET")),
            button(6, 4, "Close window", "window.close", "x", confirm=True), button(7, 4, "Macro", "macro.run", "macro", args=dict(steps=[
                dict(action=dict(id="window.showDesktop")), dict(action=dict(id="key.shortcut", args=dict(keys="win+e")), delayMs=300)]))]),
        dict(id="media", name="Media", icon="film", tiles=[
            tile("mixer", 0, 0, 4, 6, "Mixer"), tile("nowplaying", 4, 0, 4, 3, "Now playing"),
            tile("slider", 4, 3, 4, label="Music app", icon="music", options=dict(app="Spotify.exe")),
            tile("slider", 4, 4, 1, 2, "Mic", icon="mic", stateKey="mic.level"),
            button(5, 4, "Previous", "media.previous", "previous"), button(6, 4, "Play", "media.playPause", "play-pause", stateKey="media.playing"),
            button(7, 4, "Next", "media.next", "next"), button(5, 5, "Back 10", "media.skip", "back-10", args=dict(seconds=-10)),
            button(6, 5, "On 10", "media.skip", "forward-10", args=dict(seconds=10)), button(7, 5, "Output", "audio.output.next", "speaker")]),
        dict(id="music", name="Music", icon="music", autoOpen=["Spotify.exe"], tiles=[tile("music", 0, 0, 8, 6, "Music", options=dict(player="auto", favourites=[
            dict(name="Morning radio", url="https://example.com/radio"), dict(name="Focus \U0001F3A7", url="spotify:playlist:sample"),
            dict(name="An album with quite a long name", url="https://example.com/album")]))]),
        dict(id="tabs", name="Tabs", icon="tab", tiles=[tile("tabs", 0, 0, 8, 6, "Tabs")]),
        dict(id="touch", name="Touch & Type", icon="trackpad", tiles=[tile("trackpad", 0, 0, 6, 3, "Trackpad"), tile("keyboard", 0, 3, 8, 3, "Keyboard"),
            button(6, 0, "Copy", "key.shortcut", "copy", args=dict(keys="ctrl+c")), button(7, 0, "Paste", "key.shortcut", "paste", args=dict(keys="ctrl+v")),
            button(6, 1, "Back", "browser.back", "arrow-left"), button(7, 1, "Forward", "browser.forward", "arrow-right"),
            button(6, 2, "Zoom in", "browser.zoomIn", "zoom-in"), button(7, 2, "Zoom out", "browser.zoomOut", "zoom-out")]),
        dict(id="devices", name="Devices", icon="bluetooth", tiles=[tile("devices", 0, 0, 8, 6, "Devices")]),
        dict(id="settings", name="Settings", icon="settings", tiles=[tile("settings", 0, 0, 8, 6, "Settings")]),
        dict(id="power", name="Power", nav=False, grid=dict(cols=4, rows=3), tiles=grid([
            ("Lock", "system.lock", "lock"), ("Display off", "system.displayOff", "display-off"), ("Sleep", "system.sleep", "sleep"),
            ("Restart", "system.restart", "restart"), ("Shut down", "system.shutdown", "power")])),
        dict(id="timers", name="Timers", nav=False, tiles=[tile("timer", 0, 0, 4, 3, "Timer"), tile("timer", 4, 0, 4, 3, "Stopwatch", options=dict(mode="stopwatch")),
            tile("pomodoro", 0, 3, 4, 3, "Pomodoro"), tile("numpad", 4, 3, 4, 3, "Numpad")]),
        dict(id="looks", name="Looks", nav=False, icon="emoji:\U0001F3A8", grid=dict(cols=4, rows=3), tiles=[
            button(0, 0, "Emoji", "emoji.panel", "emoji:\U0001F680"), button(1, 0, "Picture", "media.next", "asset:" + SAMPLE_ASSET),
            button(2, 0, "Red", "media.next", "star", style=dict(bg="#7a1f2b", text="#ffffff", accent="#ffcc00")),
            button(3, 0, "No label", "media.next", "heart", style=dict(showLabel=False)), button(0, 1, "Small", "media.next", "next", style=dict(size="s")),
            button(1, 1, "Large", "media.next", "next", w=2, h=2, style=dict(size="l")),
            button(3, 1, "A label that is far too long to fit", "media.next", "text"), tile("clock", 0, 2, options=dict(hour24=False, seconds=True))])]
    colours = dict(bg="#1d1428", tile="#2c1f3d", tile2="#3a2a50", line="#4b3866", text="#fff4e6", dim="#b9a5c9", accent="#ff9e64", onAccent="#1d1428")
    return C.Layout.model_validate(dict(pages=pages, customThemes=[
        dict(id="my-sunset", name="Sunset", colours=colours, radius=20, font="rounded", pattern="gradient"),
        dict(id="my-picture", name="Picture", colours=colours, pattern="image", image=SAMPLE_ASSET)]))


layout = sample()
tiles = {t.id: t for p in layout.pages for t in p.tiles}
first_run, slow = False, 0.0


def use(new: C.Layout) -> None:
    global layout
    layout = new            # in memory only
    tiles.clear()
    tiles.update({t.id: t for p in layout.pages for t in p.tiles})


pads: set[WebSocket] = set()
log: deque = deque(maxlen=200)
refuse_until = 0.0
TRACKS = [("Night Drive", "The Placeholders"), ("A Rather Long Video Title That Has To Be Cut Off Somewhere", "Sample Channel")]


def tab(i: int) -> dict:
    b = "chrome" if i % 3 else "brave"
    return dict(id=f"{b}:{i + 1}", browser=b, window=1, title=f"Sample tab {i + 1} with a longish title", icon=None,
                active=i in (0, 1), audible=i == 2, muted=False, pinned=i < 2)


def track(i: int) -> dict:
    t, a = TRACKS[i % 2]
    return dict(session="s1", app="Chrome", title=t, artist=a, art=f"fake{i % 2}", playing=True, position=0, duration=215,
                rate=1, ts=now(), shuffle=False, repeat="off", canSeek=True, canNext=True, canPrevious=True)


state = C.validate_patch({
    "host.name": "SAMPLE-PC", "audio.volume": 0.42, "audio.muted": False, "mic.level": 0.8, "mic.muted": False,
    "audio.devices": [dict(id="d1", name="Speakers", active=True), dict(id="d2", name="Headphones", active=False)],
    "bluetooth.now": dict(on=True, devices=[
        dict(id="a" * 12, name="Sample Earbuds Pro", kind="audio", connected=True, output="d2"),
        dict(id="b" * 12, name="Party Speaker", kind="audio", connected=False, output=None),
        dict(id="c" * 12, name="A phone", kind="phone", connected=False, output=None)]),
    "wifi.now": dict(on=True, name="Sample-5G", signal=0.8, blocked=False, networks=[
        dict(id="1" * 12, name="Sample-5G", signal=0.8, secure=True, current=True),
        dict(id="2" * 12, name="Sample", signal=0.65, secure=True, current=False),
        dict(id="3" * 12, name="Phone hotspot", signal=0.4, secure=True, current=False)]),
    "audio.sessions": [dict(id=f"a{i}", name=x, volume=0.3 + i / 10, muted=False, exe=exe) for i, (x, exe) in enumerate([
        ("Chrome", "chrome.exe"), ("Discord", "Discord.exe"), ("Spotify", "Spotify.exe"), ("System sounds", ""), ("Steam", "steam.exe"), ("VLC", "vlc.exe")])],
    "media.playing": True, "media.now": track(0),
    "media.sessions": [dict(id="s1", app="Chrome", title=TRACKS[0][0], playing=True, selected=True),
                       dict(id="s2", app="Spotify", title="Another Song", playing=False, selected=False)],
    "display.brightness": 0.7, "system.darkMode": True, "system.keepAwake": False,
    "stats.cpu": 0.12, "stats.ram": 0.55, "stats.disk": 0.71, "stats.battery": dict(percent=83, plugged=True),
    "stats.net": dict(down=120000, up=9000),
    "night.now": dict(level=1.0, sunset=now() - 3_600_000, sunrise=now() + 36_000_000, place="Sampleville"),
    "weather.now": dict(place="Sampleville", temp=24.3, feels=25, high=29, low=18, code=2, day=True, ts=now()),
    "timer.state": dict(status="idle", duration=300, remaining=300, endsAt=None),
    "stopwatch.state": dict(status="idle", elapsed=0, startedAt=None),
    "pomodoro.state": dict(phase="work", status="idle", remaining=1500, endsAt=None, round=1, rounds=4),
    "tabs.list": [tab(i) for i in range(12)], "tabs.browsers": ["chrome", "brave"],
    "apps.open": [t.id for t in tiles.values() if t.onlyOpen and t.label == "Terminal"], "app.focused": "chrome.exe",
    "music.players": [dict(id="spotify", name="Spotify", installed=True, open=True, library=True, seek=True),
                      dict(id="vlc", name="VLC", installed=True, open=False, library=False, seek=True),
                      dict(id="sample-player", name="Sample Player", installed=False, open=True, library=False, seek=False)],
    "music.now": {**track(0), "app": "Spotify", "shuffle": None, "repeat": None},
    "music.library": dict(player="spotify", open=True, shuffle=False, repeat="off", current=None, playlists=[
        dict(id=f"{i:012x}", name=n) for i, n in enumerate(["Night drive \U0001F697", "Study", "Gym", "A long playlist name that must be cut",
                                                            *(f"Sample {i}" for i in range(5, 20))])])})


async def send_all(msg: dict) -> None:
    for ws in list(pads):
        try:
            await ws.send_json(msg)
        except Exception:
            pads.discard(ws)


async def publish(patch: dict) -> None:
    patch = {k: v for k, v in C.validate_patch(patch).items() if state.get(k) != v}
    state.update(patch)
    if patch:
        await send_all({"t": "state", "patch": patch})


async def ticker() -> None:
    i = 0
    while True:
        await asyncio.sleep(2)
        i += 1
        await publish({"stats.cpu": round(0.3 + 0.25 * math.sin(i / 3), 3), "stats.ram": round(0.55 + 0.05 * math.sin(i / 7), 3),
                       "stats.net": dict(down=200000 * (1 + math.sin(i / 2)), up=20000)})
        if i % 15 == 0:
            await publish({"media.now": track(i // 15)})
        t = state["timer.state"]
        if t["status"] == "running" and now() >= t["endsAt"]:
            await publish({"timer.state": {**t, "status": "done", "remaining": 0, "endsAt": None}})


def media(**kw) -> dict:
    m = state["media.now"]
    pos = m["position"] + ((now() - m["ts"]) / 1000 if m["playing"] else 0)
    return {**m, "position": min(pos, m["duration"]), "ts": now(), **kw}


async def do_op(op: str, a: dict) -> None:
    L = lambda key, id_, **kw: [{**x, **kw} if x["id"] == id_ else x for x in state[key]]
    t, w, p = state["timer.state"], state["stopwatch.state"], state["pomodoro.state"]
    left = lambda s: max(0, (s["endsAt"] - now()) / 1000) if s["endsAt"] else s["remaining"]
    if op.startswith(("music.", "settings.")): return await do_music(op, a)
    if op.startswith(("bluetooth.", "wifi.")): return await do_devices(op, a)
    if op == "mixer.volume": await publish({"audio.sessions": L("audio.sessions", a["session"], volume=a["value"])})
    elif op == "mixer.mute": await publish({"audio.sessions": L("audio.sessions", a["session"], muted=a["muted"])})
    elif op == "audio.output": await publish({"audio.devices": [{**d, "active": d["id"] == a["device"]} for d in state["audio.devices"]]})
    elif op == "media.select": await publish({"media.sessions": [{**s, "selected": s["id"] == a["session"]} for s in state["media.sessions"]]})
    elif op == "media.seek": await publish({"media.now": media(position=min(a["position"], 215))})
    elif op == "media.control":
        m, c = media(), a["cmd"]
        if c == "playPause": await publish({"media.now": {**m, "playing": not m["playing"]}, "media.playing": not m["playing"]})
        elif c in ("next", "previous"): await publish({"media.now": track(TRACKS.index((m["title"], m["artist"])) + 1)})
        elif c in ("back10", "forward10"): await publish({"media.now": {**m, "position": max(0, m["position"] + (10 if c == "forward10" else -10))}})
        elif c == "shuffle": await publish({"media.now": {**m, "shuffle": not m["shuffle"]}})
        else: await publish({"media.now": {**m, "repeat": {"off": "all", "all": "one", "one": "off"}[m["repeat"]]}})
    elif op == "timer.start": await publish({"timer.state": dict(status="running", duration=a["seconds"], remaining=a["seconds"], endsAt=now() + a["seconds"] * 1000)})
    elif op == "timer.pause": await publish({"timer.state": {**t, "status": "paused", "remaining": left(t), "endsAt": None}})
    elif op == "timer.resume": await publish({"timer.state": {**t, "status": "running", "endsAt": now() + int(t["remaining"] * 1000)}})
    elif op == "timer.reset": await publish({"timer.state": {**t, "status": "idle", "remaining": t["duration"], "endsAt": None}})
    elif op == "timer.add":
        s = a["seconds"]
        await publish({"timer.state": {**t, "duration": t["duration"] + s, "remaining": left(t) + s, "endsAt": t["endsAt"] and t["endsAt"] + s * 1000}})
    elif op == "stopwatch.start": await publish({"stopwatch.state": {**w, "status": "running", "startedAt": now() - int(w["elapsed"] * 1000)}})
    elif op == "stopwatch.pause" and w["startedAt"]: await publish({"stopwatch.state": dict(status="paused", elapsed=(now() - w["startedAt"]) / 1000, startedAt=None)})
    elif op == "stopwatch.reset": await publish({"stopwatch.state": dict(status="idle", elapsed=0, startedAt=None)})
    elif op == "pomodoro.start": await publish({"pomodoro.state": {**p, "status": "running", "endsAt": now() + int(p["remaining"] * 1000)}})
    elif op == "pomodoro.pause": await publish({"pomodoro.state": {**p, "status": "paused", "remaining": left(p), "endsAt": None}})
    elif op == "pomodoro.skip":
        wk = p["phase"] == "work"
        await publish({"pomodoro.state": dict(phase="break" if wk else "work", status="idle", remaining=300 if wk else 1500, endsAt=None,
                                              round=p["round"] if wk else p["round"] % 4 + 1, rounds=4)})
    elif op == "pomodoro.reset": await publish({"pomodoro.state": dict(phase="work", status="idle", remaining=1500, endsAt=None, round=1, rounds=4)})
    elif op == "tab.activate":
        b = a["tab"].split(":")[0]
        await publish({"tabs.list": [{**x, "active": x["id"] == a["tab"]} if x["browser"] == b else x for x in state["tabs.list"]]})
    elif op == "tab.close": await publish({"tabs.list": [x for x in state["tabs.list"] if x["id"] != a["tab"]]})
    elif op == "tab.mute": await publish({"tabs.list": L("tabs.list", a["tab"], muted=a["muted"])})
    elif op == "tab.pin": await publish({"tabs.list": L("tabs.list", a["tab"], pinned=a["pinned"])})
    elif op in ("tab.new", "tab.reopen"):
        i = max([int(x["id"].split(":")[1]) for x in state["tabs.list"]] + [0])
        await publish({"tabs.list": state["tabs.list"] + [{**tab(i), "id": f"{a['browser']}:{i + 1}", "browser": a["browser"], "active": False}]})


def playlist(id: str) -> dict:
    n = 24 + int(id, 16)
    return dict(id=id, name=next(p["name"] for p in state["music.library"]["playlists"] if p["id"] == id), detail=f"{n} items, 1 hour",
                total=n, tracks=[dict(title=TRACKS[i % 2][0] if i < 2 else f"Song {i + 1}", artist="Sample Artist", time="3:21") for i in range(n)])


async def do_devices(op: str, a: dict) -> None:
    await asyncio.sleep(0.8)
    outs, bt, net = state["audio.devices"], state["bluetooth.now"], state["wifi.now"]
    if op == "bluetooth.connect":
        name = next(d["name"] for d in bt["devices"] if d["id"] == a["device"])
        await publish({"audio.devices": [{**d, "active": False} for d in outs] + [dict(id="new", name=name, active=True)], "bluetooth.now": {
            **bt, "devices": [{**d, "connected": True, "output": "new"} if d["id"] == a["device"] else d for d in bt["devices"]]}})
    elif op == "bluetooth.disconnect":
        gone = next(d["output"] for d in bt["devices"] if d["id"] == a["device"])
        await publish({"audio.devices": [{**d, "active": d["id"] == "d1"} for d in outs if d["id"] != gone], "bluetooth.now": {
            **bt, "devices": [{**d, "connected": False, "output": None} if d["id"] == a["device"] else d for d in bt["devices"]]}})
    elif op == "wifi.connect":
        nets = [{**n, "current": n["id"] == a["network"]} for n in net["networks"]]
        await publish({"wifi.now": {**net, "networks": nets, "name": next(n["name"] for n in nets if n["current"])}})


async def do_music(op: str, a: dict) -> None:
    lib = state["music.library"]
    if op in ("music.show", "music.play"):
        await asyncio.sleep(0.4)
        await publish({"music.library": {**lib, "current": playlist(a["playlist"]), "shuffle": a.get("shuffle", lib["shuffle"])}})
    elif op == "music.select":
        player = next((p for p in state["music.players"] if a["player"] in ("auto", p["id"])), None)
        if player is None:
            raise C.ActionError("That player is not installed")
        lists = [dict(id=f"{i:012x}", name=n) for i, n in enumerate(["Night drive", "Study", "Gym"])] if player["library"] else []
        await publish({"music.library": {**lib, "player": player["id"], "open": player["open"], "current": None, "playlists": lists},
                       "music.now": {**track(0), "app": player["name"], "canSeek": player["seek"]} if player["open"] else None})
    elif op == "music.favourite":
        tile = tiles.get(a["tile"])
        if tile is None or tile.kind != "music" or a["index"] >= len(tile.options["favourites"]):
            raise C.ActionError("That favourite is gone")
    elif op == "music.launch": await publish({"music.library": {**lib, "open": True}})
    elif op == "music.seek": await publish({"music.now": {**state["music.now"], "position": min(a["position"], 215), "ts": now()}})
    elif op == "music.control":
        c, m = a["cmd"], state["music.now"]
        if m is None:
            raise C.ActionError("Nothing is playing")
        if c == "playPause": await publish({"music.now": {**m, "playing": not m["playing"], "ts": now()}})
        elif c == "shuffle": await publish({"music.library": {**lib, "shuffle": not lib["shuffle"]}})
        elif c == "repeat": await publish({"music.library": {**lib, "repeat": {"off": "all", "all": "one", "one": "off"}[lib["repeat"]]}})
        else: await publish({"music.now": {**m, **{k: v for k, v in track(1 if m["title"] == TRACKS[0][0] else 0).items() if k in ("title", "artist", "art", "ts", "position")}}})
    elif op.startswith("settings."):
        d = layout.model_dump()
        if op == "settings.theme": d["theme"] = a["theme"]
        elif op != "settings.icon": d["settings"][op[9:]] = a
        else:
            for t in (t for p in d["pages"] for t in p["tiles"] if t["id"] == a["tile"]): t["customIcon"] = a["icon"]
        try:
            use(C.Layout.model_validate(d))
        except ValidationError:
            raise C.ActionError("That theme is not in the layout") from None
        await send_all({"t": "layout", "layout": C.public_layout(layout)})


async def do_action(tile: C.Tile) -> None:
    aid, args = tile.action.id, tile.action.args
    if tile.label == "Lock":
        raise C.ActionError("Fake error: lock is disabled here")
    if tile.stateKey and aid != "media.playPause": await publish({tile.stateKey: not state[tile.stateKey]})
    elif aid in ("audio.volumeUp", "audio.volumeDown"):
        await publish({"audio.volume": min(1, max(0, round(state["audio.volume"] + (args["step"] if aid.endswith("Up") else -args["step"]), 3)))})
    elif aid in ("media.playPause", "media.next", "media.previous"): await do_op("media.control", {"cmd": aid[6:]})
    elif aid == "media.skip": await publish({"media.now": media(position=max(0, media()["position"] + args["seconds"]))})


@asynccontextmanager
async def lifespan(app):
    task = asyncio.create_task(ticker())
    yield
    task.cancel()


app = FastAPI(lifespan=lifespan)


@app.middleware("http")
async def headers(r: Request, call_next):
    if time.time() < refuse_until and not r.url.path.startswith("/fake"):
        return Response(status_code=503)
    if slow and r.url.path.startswith("/api"):
        await asyncio.sleep(slow)
    out = await call_next(r)
    for k, v in page_headers(r.headers.get("host", "")):        # the real host's rules, so a page that breaks them breaks here too
        out.headers[k.decode()] = v.decode()
    out.headers["Cache-Control"] = "no-cache"
    return out


@app.get("/")
@app.get("/editor/live")
def index():
    return FileResponse(C.WEB_DIR / "pad" / "index.html")


@app.post("/api/pair")
async def pair(r: Request):
    ok = (await r.json()).get("code") == "123456"
    return {"token": TOKEN} if ok else JSONResponse({"err": "Wrong code", "triesLeft": 4}, 403)


def paired(r: Request) -> bool:
    return r.headers.get("authorization") == f"Bearer {TOKEN}"


def png(data: bytes | None) -> Response:
    return Response(data, media_type="image/png") if data else Response(status_code=404)


@app.get("/logo/{key}")
def logo(key: str, r: Request):
    return live_logo(key) if paired(r) else Response(status_code=401)


@app.get("/editor/logo/{key}")
def live_logo(key: str):
    return png(picture(96) if any(C.logo_key(t) == key for t in tiles.values()) else None)


@app.get("/asset/{id}")
def asset(id: str, r: Request):
    return png(assets.get(id)) if paired(r) else Response(status_code=401)


@app.get("/art/{h}")
def art(h: str, r: Request):
    return cover(h) if paired(r) else Response(status_code=401)


@app.get("/editor/art/{h}")
def cover(h: str):
    a, b = ("#3a6ea5", "#e0a458") if h.endswith("0") else ("#7a3b69", "#58c4a0")
    return Response(f'<svg xmlns="http://www.w3.org/2000/svg" width="400" height="400"><rect width="400" height="400" fill="{a}"/>'
                    f'<circle cx="200" cy="200" r="120" fill="{b}"/></svg>', media_type="image/svg+xml")


# ---------------------------------------------------------------- the editor's API
def tag() -> str:
    return '"' + hashlib.sha256(layout.model_dump_json().encode()).hexdigest()[:20] + '"'


def catalog():
    """dpad/catalog.py once it exists and loads; a tiny stand-in until then."""
    try:
        from dpad import catalog as real
        return real, real.apps(), real.packs()
    except Exception as e:
        print("Using the stand-in catalog:", type(e).__name__, flush=True)
        apps = [C.CatalogApp(id=i, name=n, category=c, popular=True) for i, n, c in (
            ("chrome", "Chrome", "browser"), ("spotify", "Spotify", "music"), ("vlc", "VLC", "video"), ("discord", "Discord", "chat"), ("excel", "Excel", "office"))]
        return None, apps, [dict(id="sample", name="Sample app", app="excel", about="Shortcuts for an example app")]


INSTALLED = {"chrome", "spotify", "vlc", "excel"}


def refs() -> dict[str, C.AppRef]:
    return {i: C.AppRef(kind="app", target=f"Sample.{i}", match=f"{i}.exe") for i in INSTALLED}


async def valid(model, r: Request):
    try:
        return model.model_validate_json(await r.body()), None
    except ValidationError as e:
        return None, JSONResponse({"errors": C.layout_errors(e)}, 422)


@app.get("/editor")
@app.get("/editor/")
def editor():
    return FileResponse(C.WEB_DIR / "editor" / "index.html")


@app.get("/api/layout")
def get_layout():
    return JSONResponse(layout.model_dump(mode="json"), headers={"ETag": tag(), "X-Dpad-Web": C.web_version()})


@app.put("/api/layout")
async def put_layout(r: Request):
    global first_run
    new, bad = await valid(C.Layout, r)
    if bad:
        return bad
    if r.headers.get("if-match") != tag():
        return JSONResponse({"err": "The layout changed on the iPad"}, 409)
    use(upgrade(new))
    first_run = False
    await send_all({"t": "layout", "layout": C.public_layout(layout)})
    return JSONResponse({"ok": True}, headers={"ETag": tag()})


@app.post("/api/layout/validate")
async def validate_layout(r: Request):
    return (await valid(C.Layout, r))[1] or {"ok": True}


@app.get("/api/actions")
def actions():
    out = C.action_catalog()
    for a in out:
        if a["id"] == "audio.output.set":
            a["args"]["properties"]["device"]["options"] = [{"id": d["id"], "name": d["name"]} for d in state["audio.devices"]]
    return out


@app.get("/api/apps")
def list_apps():
    return [dict(name=n, target=f"Sample.{n.replace(' ', '')}") for n in ("Calculator", "Chrome", "Excel", "Notepad", "Paint", "Spotify", "VLC media player")]


@app.get("/api/logo")
def any_logo(kind: str = "", target: str = ""):
    return png(picture(96) if target and kind != "url" else None)


@app.get("/api/places")
def places(q: str = ""):
    return [dict(name=n, area=a, lat=la, lon=lo) for n, a, la, lo in (
        ("London", "England, United Kingdom", 51.5, -0.13), ("London", "Ontario, Canada", 42.98, -81.25), ("Paris", "France", 48.85, 2.35))
        if n.lower().startswith(q.strip().lower())]


@app.get("/api/catalog")
def get_catalog():
    _, apps, packs = catalog()
    return {"apps": [{**a.model_dump(), "installed": a.id in INSTALLED} for a in apps], "packs": packs,
            "players": [{"id": p["id"], "name": p["name"]} for p in state["music.players"]]}


@app.get("/api/packs/{id}")
def pack(id: str):
    real, _, packs = catalog()
    if id not in [p["id"] for p in packs]:
        return JSONResponse({"err": "That page does not exist"}, 404)
    if real:
        return real.page(id, layout, refs()).model_dump(mode="json")
    n = len(tiles) + int(time.time())
    return C.Page(id=f"pack{n}", name="Sample app", tiles=[C.Tile(id=f"pack{n}-1", kind="button", x=0, y=0, label="Save", icon="save", action=C.ActionRef(
        id="key.shortcut", args={"keys": "ctrl+s"}))]).model_dump(mode="json")


@app.post("/api/setup")
async def setup(r: Request):
    choices, bad = await valid(C.SetupChoices, r)
    if bad:
        return bad
    real = catalog()[0]
    try:
        made = real.setup(choices, refs()) if real else sample().model_copy(update={"theme": choices.theme})
    except KeyError:
        return JSONResponse({"errors": [{"loc": "", "msg": "One of the chosen apps or pages does not exist"}]}, 422)
    return made.model_dump(mode="json")


@app.get("/api/assets")
def list_assets():
    from PIL import Image
    sizes = {i: Image.open(io.BytesIO(d)).size for i, d in assets.items()}
    return [{"id": i, "w": w, "h": h} for i, (w, h) in sizes.items()]


@app.post("/api/assets")
async def add_asset(r: Request):
    from PIL import Image
    try:
        img = Image.open(io.BytesIO(await r.body())).convert("RGBA")
        img.thumbnail((1024, 1024))
        img.save(out := io.BytesIO(), "PNG")
    except Exception:
        return JSONResponse({"err": "That is not a picture DPAD can read. Use a PNG or JPEG."}, 422)
    id = hashlib.sha256(out.getvalue()).hexdigest()[:20]
    assets[id] = out.getvalue()
    return {"id": id}


@app.get("/api/assets/{id}")
@app.get("/editor/asset/{id}")
def get_asset(id: str):
    return png(assets.get(id))


@app.delete("/api/assets/{id}")
def delete_asset(id: str):
    if id in C.layout_assets(layout):
        return JSONResponse({"err": "The layout still uses this picture"}, 409)
    return {"ok": True} if assets.pop(id, None) else JSONResponse({"err": "That picture is gone"}, 404)


fake_pads = [dict(id="aaaaaaaaaaaa", name="iPad"), dict(id="bbbbbbbbbbbb", name="iPad 2")]
waiting = [dict(id="ffffffffffff", name="Firefox add-on sample")]


@app.get("/api/status")
def status(r: Request):
    host = r.headers.get("host", "")
    check = lambda id, ok, title, fix="": dict(id=id, ok=ok, title=title, fix="" if ok else fix)
    return C.HostStatus(version="0.0.0", port=r.url.port or 0, urls=["http://dpad.local:7420", "http://192.168.1.20:7420"],
                        windows="Windows 11 (build 26200)", python="3.12.0", paired=len(fake_pads), connected=len(pads), browsers=state["tabs.browsers"],
                        extensionPath=r"C:\DPAD\extension", firefoxPath=r"C:\DPAD\data\firefox-addon\addon",
                        waitingBrowsers=waiting, firstRun=first_run, checks=[
        check("port", True, "DPAD answers on port 7420"), check("network", False, "Network is set to Public", "In Windows Settings, open this network and choose Private."),
        check("firewall", None, "Windows Firewall lets the iPad in", "Run scripts\\firewall.ps1 as administrator."),
        check("extension", None, "Browser extension", "Add the browser extension if you want your tabs on the iPad.")])


@app.post("/api/pairing")
def pairing():
    img = base64.b64encode(picture(200)).decode()
    return {"code": "123456", "expires": now() + 300_000, "urls": ["http://dpad.local:7420", "http://192.168.1.20:7420"], "qr": "data:image/png;base64," + img}


@app.get("/api/pads")
def list_pads():
    return [{**p, "seen": now() - i * 86_400_000, "connected": i == 0} for i, p in enumerate(fake_pads)]


@app.delete("/api/pads/{id}")
def forget_pad(id: str):
    found = [p for p in fake_pads if p["id"] == id]
    fake_pads[:] = [p for p in fake_pads if p["id"] != id]
    return {"ok": True} if found else JSONResponse({"err": "That iPad is already forgotten"}, 404)


@app.post("/api/pads/{id}")
async def rename_pad(id: str, r: Request):
    try:
        name = json.loads(await r.body())["name"].strip()
    except (ValueError, KeyError, TypeError, AttributeError):
        name = ""
    if not (1 <= len(name) <= 40 and name.isprintable()):
        return JSONResponse({"err": "Use a name of 1 to 40 characters"}, 400)
    found = [p for p in fake_pads if p["id"] == id]
    for p in found:
        p["name"] = name
    return {"ok": True} if found else JSONResponse({"err": "That iPad is no longer paired"}, 404)


host_config = C.HostConfig()
running = C.HostConfig()


@app.get("/api/config")
def get_config():
    return host_config.model_dump()


@app.put("/api/config")
async def put_config(r: Request):
    """Port 8080 stands for one that another program uses."""
    global host_config
    new, bad = await valid(C.HostConfig, r)
    if bad:
        return bad
    if new.port == 8080:
        return JSONResponse({"errors": [{"loc": "port", "msg": "Another program uses this port, or Windows keeps it. Choose another."}]}, 422)
    host_config = new
    return {"ok": True, "restart": new != running, "note": config.advice(running, new)}


@app.post("/api/restart")
async def restart():
    """Away for three seconds, as the real one is. The port stays."""
    global running, refuse_until
    running, refuse_until = host_config, time.time() + 3
    asyncio.get_running_loop().call_later(0.3, lambda: asyncio.ensure_future(drop()))
    return {"ok": True}


def backup(n: int) -> C.Layout:
    return layout if n == 1 else sample().model_copy(update={"theme": ("ember", "paper")[n % 2]})


@app.get("/api/backups")
def list_backups():
    return [{"id": f"{n:020d}", "saved": now() - n * 5_400_000, "pages": len(b.pages), "tiles": sum(len(p.tiles) for p in b.pages)}
            for n in range(1, 5) for b in [backup(n)]]


@app.get("/api/backups/{id}")
def get_backup(id: str):
    if id not in [f"{n:020d}" for n in range(1, 5)]:
        return JSONResponse({"err": "That version is gone"}, 404)
    return backup(int(id)).model_dump(mode="json")


@app.post("/api/browsers/{id}")
async def answer(id: str, r: Request):
    if id not in [w["id"] for w in waiting]:
        return JSONResponse({"err": "That browser is not waiting any more"}, 404)
    waiting.clear()
    if (await r.json())["allow"]:
        await publish({"tabs.browsers": [*state["tabs.browsers"], "firefox"]})
    return {"ok": True}


@app.post("/api/test")
async def test_action(r: Request):
    try:
        C.ActionRef.model_validate(json.loads(await r.body())["action"])
    except ValidationError as e:
        return {"ok": False, "err": C.layout_errors(e)[0]["msg"]}
    return {"ok": True, "err": None}


@app.websocket("/editor/ws")
async def ws_live(ws: WebSocket):
    await ws.accept()
    await ws.send_json(welcome())
    pads.add(ws)
    try:
        while True:
            await ws.receive_text()
    except (WebSocketDisconnect, RuntimeError):
        pads.discard(ws)


# ---------------------------------------------------------------- test hooks
@app.post("/fake/firstrun")
async def firstrun(on: int = 1):
    global first_run
    first_run = bool(on)
    return {"ok": True}


@app.post("/fake/slow")
async def slowly(s: float = 2):
    global slow
    slow = s
    return {"ok": True}


@app.post("/fake/drop")
async def drop():
    for ws in list(pads):
        await ws.close(1001)
    return {"ok": True}


@app.post("/fake/refuse")
async def refuse(s: float = 5):
    global refuse_until
    refuse_until = time.time() + s
    return await drop()


@app.post("/fake/patch")
async def patch(r: Request):
    await publish(await r.json())
    return {"ok": True}


@app.post("/fake/tabs")
async def tabs(n: int = 100):
    await publish({"tabs.list": [tab(i) for i in range(n)]})
    return {"ok": True}


@app.get("/fake/log")
def get_log():
    return list(log)


def welcome() -> dict:
    return {"t": "welcome", "layout": C.public_layout(layout), "web": C.web_version(), "state": {**state, "host.time": now()}}


@app.websocket("/ws/pad")
async def ws_pad(ws: WebSocket):
    if time.time() < refuse_until:
        return await ws.close()
    await ws.accept()
    repeats: dict[str, asyncio.Task] = {}
    armed: dict[str, float] = {}

    async def ack(n, ok=True, err=None, **kw):
        await ws.send_json({"t": "ack", "n": n, "ok": ok, "err": err, **kw})

    async def repeat(tile):
        await asyncio.sleep(C.REPEAT_DELAY)
        end = time.time() + C.REPEAT_MAX
        while time.time() < end:
            await do_action(tile)
            await asyncio.sleep(C.REPEAT_EVERY)

    try:
        try:
            hello = C.Hello.model_validate_json(await asyncio.wait_for(ws.receive_text(), 5))
        except (ValidationError, asyncio.TimeoutError):
            return await ws.close(C.CLOSE_BAD_MESSAGE)
        if hello.token != TOKEN:
            return await ws.close(C.CLOSE_BAD_TOKEN)
        await ws.send_json(welcome())
        pads.add(ws)
        while True:
            try:
                m = C.PadMessage.validate_json(await ws.receive_text())
            except ValidationError as e:
                print("BAD MESSAGE", C.layout_errors(e), flush=True)
                await ws.close(C.CLOSE_BAD_MESSAGE)
                return
            log.append({"at": now(), **m.model_dump()})
            if m.t == "set": await publish({m.key: m.value})
            elif m.t == "op":
                try:
                    await do_op(m.op, m.args)
                    await ack(m.n)
                except C.ActionError as e:
                    await ack(m.n, False, str(e))
                except (LookupError, StopIteration, RuntimeError, TypeError) as e:       # an id this state does not have
                    print("OP FAILED", m.op, type(e).__name__, flush=True)
                    await ack(m.n, False, "Action failed")
            elif m.t == "press":
                tile = tiles.get(m.tile)
                if tile is None or tile.action is None:
                    await ack(m.n, False, "Unknown tile")
                    continue
                mode = C.press_mode(tile)
                rep = mode != "tap"
                if m.phase in ("up", "cancel") and m.tile in repeats: repeats.pop(m.tile).cancel()
                if (m.phase != "down" if rep else m.phase != "up"): continue
                if C.needs_confirm(tile) and time.time() - armed.pop(m.tile, 0) > C.CONFIRM_SECONDS:
                    armed[m.tile] = time.time()
                    await ack(m.n, False, None, confirm=True)
                    continue
                try:
                    await do_action(tile)
                    await ack(m.n)
                except C.ActionError as e:
                    await ack(m.n, False, str(e))
                if mode == "repeat": repeats[m.tile] = asyncio.create_task(repeat(tile))
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        pads.discard(ws)
        for task in repeats.values():
            task.cancel()


for name in ("pad", "legacy", "editor"):
    app.mount("/" + name, Static(C.WEB_DIR / name), name=name)

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=7421)
    ap.add_argument("--layout", type=Path, help="use this layout.json instead of the sample; it is only read")
    args = ap.parse_args()
    if args.layout:
        use(upgrade(C.Layout.model_validate_json(args.layout.read_text("utf-8-sig"))))
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")
