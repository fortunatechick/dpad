import asyncio
import base64
import copy
import json
import logging
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from dpad import contract as C
from dpad.server import net, startup, tray
from dpad.server.app import create_app
from dpad.server.hub import Hub, parse_pad
from dpad.server.pairing import PairError, Pairing
from dpad.server.security import extension_origin, is_loopback
from dpad.server.store import LayoutStore

PORT = 7433
LOCAL = f"127.0.0.1:{PORT}"
LAN = "192.168.1.20"
MDNS = f"dpad.local:{PORT}"


class Clock:
    t = 1000.0

    def __call__(self):
        return self.t


class Fake:
    """Stands in for dpad.win and dpad.server.tabs."""

    def __init__(self):
        self.calls, self.released, self.fail = [], 0, {}
        fake = self

        class Act:
            def __init__(self, i):
                self.i = i

            async def run(self, args, phase):
                fake.calls.append((self.i, phase))
                if self.i in fake.fail:
                    raise fake.fail[self.i]

        class Provider:
            active = None

            async def start(self, publish):
                self.publish = publish
                publish({"audio.volume": 0.5})

            async def stop(self): ...

            async def set_active(self, active):
                self.active = active

        def op(name):
            async def run(args):
                fake.calls.append((name, args))
            return run

        async def setter(value):
            fake.calls.append(("set", value))

        self.ACTIONS = {i: Act(i) for i in C.ACTION_SPECS}
        self.SETTERS = {k: setter for k in C.SET_KEYS}
        self.OPS = {o: op(o) for o in C.OP_ARGS}
        self.PROVIDERS = [Provider()]

    def pointer(self, *a):
        self.calls.append(("ptr", a))

    def release_all(self):
        self.released += 1

    def configure(self, settings):
        self.settings = settings

    def watch_apps(self, refs):
        self.watched = refs

    def watch_music(self, tiles):
        self.music = tiles

    def logo_ref(self, key):
        return C.AppRef(target="np") if key == "player" else None

    def get_artwork(self, h):
        return (b"img", "image/png") if h == "abc" else None

    def get_logo(self, ref):
        return b"png" if ref.target == "np" else None

    def list_apps(self):
        return [C.AppInfo(name="Notepad", target="np")]

    async def find_places(self, text):
        if text == "offline":
            raise OSError
        return [dict(name=text, area="Somewhere", lat=1.0, lon=2.0)]

    def register(self, app): ...


def no_tabs():
    return SimpleNamespace(OPS={}, PROVIDERS=[], register=lambda app: None)


def button(i, x, action="media.next", **kw):
    return {"id": i, "kind": "button", "x": x, "y": 0, "action": {"id": action, "args": kw.pop("args", {})}, **kw}


LAYOUT = {"pages": [{"id": "home", "name": "Home", "tiles": [
    button("tap", 0), button("rep", 1, "audio.volumeUp"), button("ask", 2, "system.lock", confirm=True),
    button("snip", 3, "text.type", args={"text": "SECRET-SNIPPET"})]},
    {"id": "more", "name": "More", "tiles": [
        {"id": "touch", "kind": "trackpad", "x": 0, "y": 0}, {"id": "num", "kind": "numpad", "x": 1, "y": 0},
        {"id": "vol", "kind": "slider", "x": 2, "y": 0, "stateKey": "audio.volume"}]}]}


@pytest.fixture
def store(tmp_path):
    path = tmp_path / "layout.json"
    path.write_text(json.dumps(LAYOUT), "utf-8")
    return LayoutStore(path, tmp_path / "history")


@pytest.fixture
def pairing(tmp_path):
    return Pairing(tmp_path / "tokens.json", Clock())


def token_of(pairing):
    return pairing.pair(pairing.new_code())


def wrong(code):
    return f"{(int(code) + 1) % 1_000_000:06d}"


# ---------------------------------------------------------------- pairing
def test_pairing_single_use_and_only_hashes(pairing):
    code = pairing.new_code()
    assert len(code) == 6 and code.isdigit()
    token = pairing.pair(code)
    assert len(token) == 64 and token not in pairing.path.read_text()
    assert pairing.verify(token) and not pairing.verify("x" * 64)
    assert Pairing(pairing.path).verify(token)
    with pytest.raises(PairError) as e:
        pairing.pair(code)
    assert e.value.status == 423
    pairing.forget_all()
    assert not pairing.verify(token) and not Pairing(pairing.path).verify(token)


def test_pairing_expiry(pairing):
    code = pairing.new_code()
    pairing.clock.t += 299.9
    assert pairing.pair(code)
    code = pairing.new_code()
    pairing.clock.t += 300
    with pytest.raises(PairError) as e:
        pairing.pair(code)
    assert e.value.status == 423


def test_pairing_lockout(pairing):
    code = pairing.new_code()
    for left in (4, 3, 2, 1):
        with pytest.raises(PairError) as e:
            pairing.pair(wrong(code))
        assert (e.value.status, e.value.tries_left) == (403, left)
    for attempt in (wrong(code), code):
        with pytest.raises(PairError) as e:
            pairing.pair(attempt)
        assert e.value.status == 423
    assert pairing.pair(pairing.new_code())


# ---------------------------------------------------------------- layout store
def test_layout_rollback_and_history(store, tmp_path, caplog):
    seen = []
    store.on_change = seen.append
    good = store.layout
    data = copy.deepcopy(LAYOUT)
    data["pages"][0]["tiles"][1]["x"] = 99
    store.path.write_text(json.dumps(data), "utf-8")
    store.poll()
    assert store.layout == good and not seen and "outside the grid" in store.errors[0]["msg"]
    data["pages"][0]["tiles"][1]["x"] = "no"
    store.path.write_text(json.dumps(data), "utf-8")
    store.poll()
    assert store.errors[0]["loc"] == "pages.0.tiles.1.x" and "pages.0.tiles.1.x" in caplog.text
    store.path.write_text("{ broken", "utf-8")
    store.poll()
    assert store.layout == good and store.errors
    # a restart with a broken file uses the last good version and leaves the file alone
    again = LayoutStore(store.path, store.history)
    assert again.layout == good and store.path.read_text() == "{ broken" and "last version" in again.notice
    assert not again.first_run and len(list(tmp_path.glob("layout.broken-*.json"))) == 3     # one for each different mistake
    for i in range(15):
        store.save(good.model_copy(update={"theme": ("ember", "paper")[i % 2]}))
    assert len(store.versions()) == 10 and len(seen) == 15 and not store.errors
    assert not list(tmp_path.glob("*.tmp"))
    data = copy.deepcopy(LAYOUT)
    data["theme"] = "graphite"
    store.path.write_bytes(b"\xef\xbb\xbf" + json.dumps(data).encode())
    store.poll()
    assert store.layout.theme == "graphite" and len(seen) == 16


def test_no_layout_at_all(tmp_path):
    from dpad import catalog
    s = LayoutStore(tmp_path / "none.json", tmp_path / "h")
    assert s.first_run and s.layout == catalog.default_layout() and not s.path.exists() and s.notice is None
    s.save(s.layout)
    assert not s.first_run and not LayoutStore(s.path, s.history).first_run


# ---------------------------------------------------------------- HTTP and sockets
def make(store, pairing, tmp_path, win=None, tabs=None, **kw):
    return create_app(win or Fake(), tabs or no_tabs(), port=PORT, store=store, pairing=pairing,
                      ips=lambda: [LAN], manifest=tmp_path / "manifest.json", **kw)


def client(app, host=LOCAL, ip="127.0.0.1", origin=True):
    headers = {"origin": f"http://{host}"} if origin else {}
    return TestClient(app, base_url=f"http://{host}", client=(ip, 5000), headers=headers)


def socket_to(c, host=LOCAL, origin=None, path="/ws/pad", **extra):
    headers = {"host": host, "origin": origin or f"http://{host}", **extra}
    return c.websocket_connect(path, headers=headers)


def closed_with(ws):
    with pytest.raises(WebSocketDisconnect) as e:
        while True:
            ws.receive_json()
    return e.value.code


def test_bad_host_and_origin(store, pairing, tmp_path):
    app = make(store, pairing, tmp_path)
    c = client(app, MDNS, "192.168.1.50")
    ok = lambda **h: c.post("/api/pair", json={"code": "1"}, headers=h).status_code
    assert ok() == 423
    assert client(app, f"{LAN}:{PORT}", "192.168.1.50").post("/api/pair", json={"code": "1"}).status_code == 423
    for host in ("evil.example", f"evil.example:{PORT}", "dpad.local", "dpad.local:1", f"10.0.0.9:{PORT}"):
        assert ok(host=host) == 403, host
        assert c.get("/", headers={"host": host}).status_code == 403
    for origin in ("http://evil.example", "null", f"https://{MDNS}", f"http://{LAN}:{PORT}", "chrome-extension://abc"):
        assert ok(origin=origin) == 403, origin
        assert c.get("/", headers={"origin": origin}).status_code == 403
    assert client(app, MDNS, origin=False).post("/api/pair", json={"code": "1"}).status_code == 403
    for host, origin in ((MDNS, "http://evil.example"), ("evil.example", None)):
        with pytest.raises(WebSocketDisconnect):
            with socket_to(c, host, origin):
                pass
    with pytest.raises(WebSocketDisconnect):
        with client(app, MDNS, origin=False).websocket_connect("/ws/pad", headers={"host": MDNS}):
            pass


def test_loopback_only(store, pairing, tmp_path):
    app = make(store, pairing, tmp_path)
    remote = client(app, MDNS, "192.168.1.50")
    spoof = client(app, LOCAL, "192.168.1.50")
    named = client(app, MDNS, "127.0.0.1")
    for path in ("/editor", "/editor/x.js", "/api/layout", "/api/actions", "/api/apps", "/api/places?q=Here", "/api/catalog", "/api/packs/x",
                 "/api/assets", "/api/status", "/api/pads", "/api/not-made-yet", "/editor/asset/x"):
        for c in (remote, spoof, named):
            assert c.get(path).status_code == 403, path
    for path in ("/api/test", "/api/layout/validate", "/api/setup", "/api/assets", "/api/pairing", "/api/browsers/x"):
        assert spoof.post(path, json={}).status_code == 403
    assert spoof.put("/api/layout", json=LAYOUT).status_code == 403
    assert is_loopback("::1") and is_loopback("::ffff:127.0.0.1") and not is_loopback(LAN) and not is_loopback(None)


def test_tabs_socket_needs_the_extension(store, pairing, tmp_path):
    from fastapi import WebSocket

    def register(app):
        @app.websocket("/ws/tabs")
        async def ws_tabs(ws: WebSocket):
            await ws.accept()
            await ws.close(1000)

    tabs = no_tabs()
    tabs.register = register
    app = make(store, pairing, tmp_path, tabs=tabs)

    def allowed(origin, ip="127.0.0.1", host=LOCAL):
        try:
            with socket_to(client(app, host, ip), host, origin, "/ws/tabs") as ws:
                return closed_with(ws) == 1000
        except WebSocketDisconnect:
            return False

    assert not allowed("chrome-extension://anything")       # no manifest key yet
    (tmp_path / "manifest.json").write_text(json.dumps({"key": base64.b64encode(b"test key").decode()}))
    mine = extension_origin(tmp_path / "manifest.json")
    assert len(mine) == len("chrome-extension://") + 32
    assert allowed(mine)
    assert not allowed("chrome-extension://" + "a" * 32)
    assert not allowed(f"http://{LOCAL}")
    assert not allowed(mine, "192.168.1.50")
    assert not allowed(mine, host=MDNS)


def test_pair_and_art_and_api(store, pairing, tmp_path):
    app = make(store, pairing, tmp_path)
    c = client(app)
    code = pairing.new_code()
    r = c.post("/api/pair", json={"code": wrong(code)})
    assert r.status_code == 403 and r.json()["triesLeft"] == 4
    assert c.post("/api/pair", content=b"nope").status_code == 400
    token = c.post("/api/pair", json={"code": code}).json()["token"]
    assert c.get("/art/abc").status_code == 401
    assert c.get("/art/abc", headers={"authorization": "Bearer bad"}).status_code == 401
    auth = {"authorization": f"Bearer {token}"}
    assert c.get("/art/abc", headers=auth).content == b"img"
    assert c.get("/art/zzz", headers=auth).status_code == 404
    assert c.get("/api/apps").json() == [{"name": "Notepad", "target": "np"}]
    assert len(c.get("/api/actions").json()) == len(C.ACTION_SPECS)
    c.headers["if-match"] = c.get("/api/layout").headers["etag"]
    full = c.get("/api/layout").json()
    assert full["pages"][0]["tiles"][3]["action"]["args"]["text"] == "SECRET-SNIPPET"
    full["pages"][0]["tiles"][0]["x"] = 50
    for r in (c.put("/api/layout", json=full), c.post("/api/layout/validate", json=full)):
        assert r.status_code == 422 and r.json()["errors"][0]["msg"]
    assert c.put("/api/layout", content=b"[").status_code == 422
    full["pages"][0]["tiles"][0]["x"] = 0
    full["theme"] = "paper"
    assert c.post("/api/layout/validate", json=full).json() == {"ok": True} and store.layout.theme == "graphite"
    assert c.put("/api/layout", json=full).json() == {"ok": True} and store.layout.theme == "paper"
    assert c.post("/api/test", json={"action": {"id": "media.next"}}).json() == {"ok": True, "err": None}
    assert c.post("/api/test", json={"action": {"id": "rm"}}).json()["ok"] is False
    assert c.post("/api/test", json={}).status_code == 400


def test_socket_auth_and_invalid_messages(store, pairing, tmp_path):
    token = token_of(pairing)
    fake = Fake()
    app = make(store, pairing, tmp_path, fake, hello_timeout=0.05)
    hello = {"t": "hello", "v": 1, "token": token}
    with client(app, MDNS, "192.168.1.50") as c:
        def first(msg):
            with socket_to(c, MDNS) as ws:
                if msg is not None:
                    ws.send_text(msg) if isinstance(msg, str) else ws.send_json(msg)
                return closed_with(ws)

        assert first({**hello, "token": "bad"}) == 4401
        for msg in (None, "junk", {**hello, "v": 2}, {"t": "press", "tile": "tap", "phase": "up", "n": 1},
                    {**hello, "extra": 1}, "x" * 9000):
            assert first(msg) == 4400, msg
        for bad in ("junk", {"t": "set", "key": "audio.muted", "value": 1}, {"t": "set", "key": "mic.level", "value": 2},
                    {"t": "op", "op": "shell.run", "args": {}, "n": 1}, {"t": "op", "op": "tab.close", "args": {"tab": "x"}, "n": 1},
                    {"t": "press", "tile": "tap", "phase": "up", "n": 1, "action": "system.lock"}, hello):
            with socket_to(c, MDNS) as ws:
                ws.send_json(hello)
                assert ws.receive_json()["t"] == "welcome"
                ws.send_text(bad) if isinstance(bad, str) else ws.send_json(bad)
                assert closed_with(ws) == 4400, bad
        with socket_to(c, MDNS) as ws:
            ws.send_json(hello)
            w = ws.receive_json()
            assert w["state"]["audio.volume"] == 0.5 and w["state"]["host.time"] and w["state"]["host.name"]
            assert "SECRET-SNIPPET" not in json.dumps(w)
            ws.send_json({"t": "press", "tile": "tap", "phase": "up", "n": 7})
            assert ws.receive_json() == {"t": "ack", "n": 7, "ok": True, "err": None}
            pairing.forget_all()
            c.portal.call(app.state.hub.disconnect_all, 4401)
            assert closed_with(ws) == 4401
    assert fake.calls == [("media.next", "up")]


def test_key_release_on_socket_disconnect(store, pairing, tmp_path):
    token = token_of(pairing)
    fake = Fake()
    with client(make(store, pairing, tmp_path, fake)) as c:
        with socket_to(c) as ws:
            ws.send_json({"t": "hello", "v": 1, "token": token})
            ws.receive_json()
            ws.send_json({"t": "press", "tile": "rep", "phase": "down", "n": 1})
            assert ws.receive_json()["n"] == 1
    assert fake.released >= 1


# ---------------------------------------------------------------- hub
def press(hub, pad, tile, phase, n=1):
    hub.handle(pad, C.Press(t="press", tile=tile, phase=phase, n=n))


def drain(pad):
    out = []
    while not pad.queue.empty():
        out.append(pad.queue.get_nowait())
    return out


def new_hub(store, **kw):
    fake, clock = Fake(), Clock()
    hub = Hub(store.layout, fake, no_tabs(), clock=clock, **kw)
    pad = hub.add_pad()
    drain(pad)
    return hub, pad, fake, clock


async def test_tap_cancel_confirm_and_errors(store, caplog):
    hub, pad, fake, clock = new_hub(store)
    press(hub, pad, "tap", "down")
    press(hub, pad, "tap", "cancel")
    await hub.settle()
    assert not fake.calls and not drain(pad)
    for n, wait, confirmed in ((1, 0, False), (2, 4, False), (3, 2, True), (4, 0, False)):
        clock.t += wait
        press(hub, pad, "ask", "up", n)
        await hub.settle()
        ack = drain(pad)[0]
        assert ack["ok"] is confirmed and ack.get("confirm", False) is not confirmed
    assert fake.calls == [("system.lock", "up")]
    fake.fail = {"media.next": C.ActionError("No player"), "text.type": RuntimeError("SECRET-SNIPPET")}
    for tile in ("tap", "snip", "nope"):
        press(hub, pad, tile, "up")
        await hub.settle()
    assert [a["err"] for a in drain(pad)] == ["No player", "Action failed", "Unknown tile"]
    assert "RuntimeError" in caplog.text and "SECRET-SNIPPET" not in caplog.text


async def test_repeat_until_release_and_limit(store):
    waits = []
    gate: asyncio.Queue = asyncio.Queue()

    async def wait(stop, seconds):
        waits.append(seconds)
        clock.t += await gate.get()
        return stop.is_set()

    hub, pad, fake, clock = new_hub(store, wait=wait)
    press(hub, pad, "rep", "down", 5)
    press(hub, pad, "rep", "down", 6)          # duplicate is ignored
    for _ in range(2):
        gate.put_nowait(0)
    for _ in range(20):
        await asyncio.sleep(0)
    press(hub, pad, "rep", "up", 7)
    gate.put_nowait(0)
    await hub.settle()
    assert [p for _, p in fake.calls] == ["down", "repeat", "repeat"]
    assert waits == [C.REPEAT_DELAY, C.REPEAT_EVERY, C.REPEAT_EVERY]
    assert [a["n"] for a in drain(pad)] == [5]
    fake.calls.clear()
    press(hub, pad, "rep", "down")
    gate.put_nowait(1)
    gate.put_nowait(C.REPEAT_MAX)              # held too long: stops by itself
    await hub.settle()
    assert [p for _, p in fake.calls] == ["down", "repeat"]


async def test_hold_runs_down_then_up_once(store):
    lay = C.Layout.model_validate({"pages": [{"id": "home", "name": "Home", "tiles": [
        button("talk", 0, "key.hold", args={"keys": "ctrl+win"})]}]})
    assert C.public_layout(lay)["pages"][0]["tiles"][0]["mode"] == "hold"
    hub, pad, fake, _ = new_hub(store)
    hub.set_layout(lay)
    drain(pad)
    for end in ("up", "cancel"):
        press(hub, pad, "talk", "down", 5)
        for _ in range(10):
            await asyncio.sleep(0)
        assert fake.calls == [("key.hold", "down")] and [a["n"] for a in drain(pad)] == [5]
        press(hub, pad, "talk", end, 6)
        await hub.settle()
        assert fake.calls == [("key.hold", "down"), ("key.hold", "up")] and not drain(pad)
        fake.calls.clear()
    press(hub, pad, "talk", "down")
    hub.remove_pad(pad)                        # the iPad vanished: nothing may stay down
    assert fake.released == 1


def test_logos_need_a_token_and_a_tile(store, pairing, tmp_path):
    store.save(C.Layout.model_validate({"pages": [{"id": "home", "name": "Home", "tiles": [
        button("np", 0, "app.open", args={"target": "np"}),
        button("own", 1, "app.open", args={"target": "np"}, icon="star")]}]}))
    app = make(store, pairing, tmp_path)
    c = client(app)
    auth = {"authorization": f"Bearer {pairing.pair(pairing.new_code())}"}
    logo, own = (t["logo"] for t in C.public_layout(app.state.hub.layout)["pages"][0]["tiles"])
    assert own is None and "np" not in logo
    assert c.get(f"/logo/{logo}").status_code == 401
    assert c.get(f"/editor/logo/{logo}").content == b"png"
    assert c.get(f"/logo/{logo}", headers=auth).content == b"png"
    assert c.get("/logo/zzz", headers=auth).status_code == 404
    assert c.get("/logo/player", headers=auth).content == b"png"        # a music player's own
    assert c.get("/api/logo", params={"kind": "app", "target": "np"}).content == b"png"
    assert c.get("/api/logo", params={"kind": "app", "target": ""}).status_code == 404


async def test_release_on_disconnect_and_layout_change(store):
    hub, pad, fake, _ = new_hub(store)
    hub.remove_pad(pad)
    assert fake.released == 0                  # nothing was held
    pad = hub.add_pad()
    press(hub, pad, "rep", "down")
    hub.remove_pad(pad)
    assert fake.released == 1 and not pad.repeats
    pad = hub.add_pad()
    hub.handle(pad, C.Ptr(t="ptr", k="down"))
    hub.remove_pad(pad)
    assert fake.released == 2
    pad = hub.add_pad()
    hub.handle(pad, C.Ptr(t="ptr", k="down"))
    hub.handle(pad, C.Ptr(t="ptr", k="up"))
    hub.remove_pad(pad)
    assert fake.released == 2
    pad = hub.add_pad()
    press(hub, pad, "ask", "up")
    press(hub, pad, "rep", "down")
    drain(pad)
    hub.set_layout(store.layout)
    assert not pad.armed and not pad.repeats and drain(pad)[0]["t"] == "layout"
    await hub.settle()
    await hub.stop()


async def test_state_changes_only_several_pads_sets_and_ops(store):
    hub, a, fake, _ = new_hub(store)
    await hub.start()
    b = hub.add_pad()
    drain(a), drain(b)
    hub.publish({"audio.volume": 0.5})
    assert not drain(a)
    hub.publish({"audio.volume": 0.6, "audio.muted": False, "bogus": 1, "mic.level": 7})
    expected = [{"t": "state", "patch": {"audio.volume": 0.6, "audio.muted": False}}]
    assert drain(a) == expected and drain(b) == expected
    for v in (0.1, 0.2, 0.9):
        hub.handle(a, C.SetMsg(t="set", key="audio.volume", value=v))
    hub.handle(a, C.Op(t="op", op="numpad.key", args={"key": "1"}, n=3))
    await hub.settle()
    assert ("set", 0.9) in fake.calls and ("set", 0.1) not in fake.calls
    assert ("numpad.key", {"key": "1"}) in fake.calls and drain(a)[0]["ok"]
    assert fake.PROVIDERS[0].active is True
    hub.remove_pad(a), hub.remove_pad(b)
    await hub.settle()
    assert fake.PROVIDERS[0].active is False
    assert parse_pad('{"t":"nope"}') is None


# ---------------------------------------------------------------- startup, mDNS, tray
def test_startup_uses_pythonw_and_never_writes_in_dry_run(monkeypatch):
    class Reg:
        value = None
        get = lambda self: self.value

        def set(self, v):
            self.value = v

    reg = Reg()
    startup.set_enabled(True, reg)
    assert startup.enabled(reg) and "pythonw.exe" in reg.value and "__main__.py" in reg.value
    startup.set_enabled(False, reg)
    assert not startup.enabled(reg)
    monkeypatch.setattr(startup.Registry, "set", lambda *a: pytest.fail("wrote the registry"))
    startup.set_enabled(True)


async def test_mdns_follows_the_address():
    events = []

    async def done(): ...

    class Zc:
        def __init__(self, ip):
            self.ip = ip

        async def async_register_service(self, info, **kw):
            events.append((self.ip, info.server, info.parsed_addresses()))
            return done()

        async def async_unregister_all_services(self):
            events.append("gone")

        async def async_close(self): ...

    ips = ["192.168.1.20"]
    ad = net.Advertiser(PORT, "study", ips=lambda: list(ips), factory=Zc)
    await ad.update()
    await ad.update()
    ips[:] = ["192.168.1.99", net.HOTSPOT_IP]      # hotspot on: each network only hears its own address
    await ad.update()
    await ad.close()
    assert events == [("192.168.1.20", "study.local.", ["192.168.1.20"]), "gone",
                      ("192.168.1.99", "study.local.", ["192.168.1.99"]),
                      (net.HOTSPOT_IP, "study.local.", [net.HOTSPOT_IP]), "gone", "gone"]


def test_tray_menu():
    hit = []
    c = tray.Controls(*[lambda n=n: hit.append(n) for n in ("show", "editor")], lambda: True,
                      *[lambda n=n: hit.append(n) for n in ("start", "restart", "forget", "quit")])
    items = list(tray.menu(c))
    assert [i.text for i in items] == ["Show QR and pairing code", "Open editor", "Start with Windows",
                                       "Restart", "Forget all pads", "Quit"]
    assert items[2].checked
    for i in items:
        i(None)
    assert hit == ["show", "editor", "start", "restart", "forget", "quit"]
    assert tray.image().size == (64, 64)
    tray.show_pairing("000000", 300, [f"http://{MDNS}"])      # dry run: no window


async def test_pad_settings_are_saved_without_filling_the_history(store):
    from dpad.server import prefs
    ops, before = prefs.ops(store), len(store.versions())
    await ops["settings.theme"]({"theme": "crt"})
    await ops["settings.trackpad"]({"speed": 2.0, "scroll": 1.0, "smooth": 0.0})
    assert len(store.versions()) == before
    await ops["settings.icon"]({"tile": "tap", "icon": "star"})
    saved = C.Layout.model_validate_json(store.path.read_bytes())
    assert saved.theme == "crt" and saved.settings.trackpad.speed == 2 and saved.pages[0].tiles[0].customIcon == "star"
    await ops["settings.icon"]({"tile": "tap", "icon": None})
    assert store.layout.pages[0].tiles[0].customIcon is None
    with pytest.raises(C.ActionError):
        await ops["settings.icon"]({"tile": "gone", "icon": "star"})


def test_every_host_op_is_served(store):
    from dpad.server import prefs
    assert set(prefs.ops(store)) == set(C.HOST_OPS)


def test_city_search(store, pairing, tmp_path):
    c = client(make(store, pairing, tmp_path), LOCAL, "127.0.0.1")
    assert c.get("/api/places", params={"q": " Here "}).json()[0]["name"] == "Here"
    assert c.get("/api/places", params={"q": "x"}).status_code == 400
    r = c.get("/api/places", params={"q": "offline"})
    assert r.status_code == 502 and "internet" in r.json()["err"]


async def test_night_light_choice_is_saved(store):
    from dpad.server import prefs
    await prefs.ops(store)["settings.night"]({"mode": "on", "warmth": 0.8})
    assert C.public_layout(store.layout)["night"] == {"mode": "on", "warmth": 0.8}


def test_a_stale_editor_cannot_overwrite_the_ipads_change(store, pairing, tmp_path):
    c = client(make(store, pairing, tmp_path), LOCAL, "127.0.0.1")
    first = c.get("/api/layout")
    assert first.headers["x-dpad-web"] == C.web_version()
    store.save(store.layout.model_copy(update={"theme": "crt"}), keep=False)          # chosen on the iPad
    mine = {**first.json(), "theme": "paper"}
    stale = c.put("/api/layout", json=mine, headers={"If-Match": first.headers["etag"]})
    assert stale.status_code == 409 and store.layout.theme == "crt"
    done = c.put("/api/layout", json=mine, headers={"If-Match": c.get("/api/layout").headers["etag"]})
    assert done.status_code == 200 and store.layout.theme == "paper"
    assert done.headers["etag"] == c.get("/api/layout").headers["etag"]


def test_one_editor_sitting_is_one_version(store):
    before = len(store.versions())
    for theme in ("ember", "paper", "crt"):
        store.save(store.layout.model_copy(update={"theme": theme}), burst=True)
    assert len(store.versions()) == before + 1
    assert C.Layout.model_validate_json(store.versions()[-1].read_bytes()).theme == "crt"



def test_an_import_does_not_replace_the_edits_before_it(store):
    def put(theme):
        store.save(store.layout.model_copy(update={"theme": theme}), burst=True)
    put("ember")
    store.end_sitting()
    put("paper")
    kept = [C.Layout.model_validate_json(p.read_bytes()).theme for p in store.versions()]
    assert kept[-2:] == ["ember", "paper"]


SAMPLES = {"bluetooth": {"device": "a" * 12}, "wifi": {"network": "2" * 12}, "keyboard": {"key": "a", "mods": []}, "settings.icon": {"tile": "t", "icon": None}}
ANY = {"session": "s1", "value": .5, "muted": True, "device": "d", "position": 5, "cmd": "next", "seconds": 5, "key": "1", "tab": "chrome:2", "pinned": True,
       "browser": "brave", "playlist": "0" * 12, "shuffle": True, "theme": "crt", "tile": "t", "index": 0, "player": "auto"}


def op(name):
    """A valid message for any op."""
    given = {**ANY, **SAMPLES.get(name.split(".")[0], {}), **SAMPLES.get(name, {})}
    fields = C.OP_ARGS[name].model_fields
    return C.Op(t="op", op=name, n=1, args={k: given[k] for k in fields if k in given})


async def tried(hub, pad, fake, names):
    """The ops that got through."""
    out = set()
    for name in names:
        hub.handle(pad, op(name))
        await hub.settle()
        ack = drain(pad)[-1]
        assert ack["ok"] or "layout" in ack["err"]
        if ack["ok"]:
            out.add(name)
    assert not pad.closed           # a refusal is an answer, not a disconnect
    return out


def with_tiles(*tiles):
    return C.Layout.model_validate({"pages": [{"id": "home", "name": "Home", "tiles": [dict(id=f"x{i}", x=i, y=0, **t) for i, t in enumerate(tiles)]}]})


async def test_ops_need_a_tile_that_offers_them(store):
    hub, pad, fake, _ = new_hub(store)
    hub.state["audio.sessions"] = [dict(id="s1", name="Player", exe="Player.exe", volume=1, muted=False)]
    hub.set_layout(with_tiles())
    drain(pad)
    assert await tried(hub, pad, fake, C.OP_ARGS) == set()
    group = lambda *names: {o for o in C.OP_ARGS if o.startswith(names)}
    for tile, allowed in (
            ({"kind": "keyboard"}, group("keyboard.")), ({"kind": "numpad"}, group("numpad.")), ({"kind": "tabs"}, group("tab.")),
            ({"kind": "nowplaying"}, group("media.")), ({"kind": "mixer"}, group("mixer.", "audio.")), ({"kind": "devices"}, group("bluetooth.", "wifi.", "audio.")),
            ({"kind": "timer"}, group("timer.")), ({"kind": "timer", "options": {"mode": "stopwatch"}}, group("stopwatch.")), ({"kind": "pomodoro"}, group("pomodoro.")),
            ({"kind": "settings"}, group("settings.")), ({"kind": "music"}, group("music.")), ({"kind": "clock"}, set()),
            ({"kind": "slider", "options": {"app": "PLAYER.EXE"}}, {"mixer.volume"}), ({"kind": "slider", "options": {"app": "other.exe"}}, set())):
        hub.set_layout(with_tiles(tile))
        drain(pad)
        assert await tried(hub, pad, fake, C.OP_ARGS) == allowed, tile
    hub.set_layout(with_tiles({"kind": "music"}))           # its volume bar, for the players it can show and no other app
    hub.state["music.players"] = [dict(id="player", name="Player", exe="player.exe", installed=True, open=True, library=False, seek=False, logo=None)]
    drain(pad)
    assert await tried(hub, pad, fake, ["mixer.volume", "mixer.mute"]) == {"mixer.volume", "mixer.mute"}
    hub.state["audio.sessions"][0].update(name="Call", exe="call.exe")
    assert await tried(hub, pad, fake, ["mixer.volume", "mixer.mute"]) == set()


async def test_pointer_and_sliders_need_their_tile(store):
    hub, pad, fake, _ = new_hub(store)
    hub.handle(pad, C.Ptr(t="ptr", k="down"))
    hub.set_layout(with_tiles({"kind": "slider", "stateKey": "mic.level"}))
    for k in ("move", "click", "down", "up", "up"):          # the button that was down is still let go, once
        hub.handle(pad, C.Ptr(t="ptr", k=k))
    for key in C.SET_KEYS:
        hub.handle(pad, C.SetMsg(t="set", key=key, value=0.3))
    await hub.settle()
    assert [c[1][0] for c in fake.calls if c[0] == "ptr"] == ["down", "up"] and fake.calls.count(("set", 0.3)) == 1
    hub.set_layout(with_tiles({"kind": "devices"}))
    for key in C.SET_KEYS:
        hub.handle(pad, C.SetMsg(t="set", key=key, value=0.4))
    await hub.settle()
    assert fake.calls.count(("set", 0.4)) == 1 and not pad.closed


async def test_a_pad_that_does_not_read_is_dropped_whatever_fills_its_queue(store):
    from dpad.server import hub as H
    hub, pad, _, _ = new_hub(store)
    other = hub.add_pad("x")
    for n in range(H.MAX_QUEUE + 5):
        press(hub, pad, "nope", "up", n)
    assert pad.closed and pad not in hub.pads and drain(pad) == [1013] and other in hub.pads
    first = [hub.add_pad("y") for _ in range(H.MAX_SOCKETS)][0]
    first.since = -1
    hub.add_pad("y")
    assert first.closed and len([p for p in hub.pads if p.id == "y"]) == H.MAX_SOCKETS


def test_other_websites_cannot_probe_the_pc(store, pairing, tmp_path):
    c = client(make(store, pairing, tmp_path), origin=False)
    url = "/api/logo?kind=app&target=np"
    for site, code in ((None, 200), ("same-origin", 200), ("none", 200), ("cross-site", 403), ("same-site", 403)):
        r = c.get(url, headers={"sec-fetch-site": site} if site else {})
        assert r.status_code == code, site
    assert c.get("/editor/", headers={"sec-fetch-site": "cross-site"}).status_code == 403
    for path in ("/", "/pad/app.js", "/legacy/loader.js", url):
        assert c.get(path).headers["cross-origin-resource-policy"] == "same-origin"


def test_one_address_cannot_use_up_the_waiting_sockets(store, pairing, tmp_path):
    from dpad.server import app as A
    token = token_of(pairing)
    app = make(store, pairing, tmp_path)
    with client(app, MDNS, "192.168.1.66") as bad:
        held = [socket_to(bad, MDNS) for _ in range(A.MAX_NEW_EACH)]
        for ws in held:
            ws.__enter__()
        with socket_to(bad, MDNS) as ws:
            assert closed_with(ws) == 1013
        good = client(app, MDNS, "192.168.1.50")
        good.portal = bad.portal
        with socket_to(good, MDNS) as ws:
            ws.send_json({"t": "hello", "v": 1, "token": token})
            assert ws.receive_json()["t"] == "welcome"
        for ws in held:
            ws.__exit__(None, None, None)


def test_an_old_layout_gains_devices_and_a_keyboard():
    from dpad.server.upgrade import upgrade
    pad = {"id": "p", "kind": "trackpad", "x": 0, "y": 0, "w": 6, "h": 6, "label": "Trackpad"}
    old = C.Layout.model_validate({"version": 1, "theme": "ember", "pages": [
        {"id": "home", "name": "Home"}, {"id": "t", "name": "Trackpad", "tiles": [pad]},
        {"id": "s", "name": "Settings", "tiles": [{"id": "devices", "kind": "settings", "x": 0, "y": 0, "w": 8, "h": 6}]}]})
    new = upgrade(old)
    assert [p.name for p in new.pages] == ["Home", "Touch & Type", "Devices", "Settings"] and new.theme == "ember"
    assert [t.kind for t in new.pages[1].tiles] == ["trackpad", "keyboard"] and new.version == 3
    assert upgrade(new) is new
