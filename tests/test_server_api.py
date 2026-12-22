"""The setup, picture, status and pad endpoints, and the headers every page gets."""
import asyncio
import io
import struct
import zlib

import pytest
from PIL import Image

from dpad import contract as C
from dpad.server import assets as A
from dpad.server.apps import Apps
from dpad.server.status import Checks
from test_host import LAN, LOCAL, MDNS, Fake, client, closed_with, make, no_tabs, pairing, socket_to, store  # noqa: F401


def picture(kind="PNG", size=(40, 20), **kw):
    out = io.BytesIO()
    Image.new("RGB", size, "red").save(out, kind, **kw)
    return out.getvalue()


@pytest.fixture
def app(store, pairing, tmp_path):  # noqa: F811
    tabs = no_tabs()
    tabs.asked = []
    tabs.connected, tabs.waiting = lambda: ["edge"], lambda: [{"id": "w1", "name": "Firefox add-on"}]

    def answer(id, allow):
        if id != "w1":
            raise KeyError(id)
        tabs.asked.append(allow)
    tabs.answer = answer
    out = make(store, pairing, tmp_path, Fake(), tabs, assets=A.Assets(tmp_path / "assets"),
               checks=Checks(7433, {"network": lambda: False, "firewall": lambda: 1 / 0, "folder": lambda: True}))
    out.state.tabs = tabs
    return out


# ---------------------------------------------------------------- pictures
def test_pictures_are_rewritten_small_and_clean(app, pairing):  # noqa: F811
    c = client(app)
    exif = Image.Exif()
    exif[0x010E] = "WHERE-I-LIVE"
    raw = picture("JPEG", (3000, 1500), exif=exif)
    assert b"WHERE-I-LIVE" in raw
    id = c.post("/api/assets", content=raw).json()["id"]
    assert c.post("/api/assets", content=raw).json()["id"] == id        # the same picture is kept once
    assert c.get("/api/assets").json() == [{"id": id, "w": 1024, "h": 512}]
    got = c.get(f"/editor/asset/{id}")
    assert got.content.startswith(b"\x89PNG") and b"WHERE-I-LIVE" not in got.content and got.headers["content-type"] == "image/png"
    assert c.get(f"/asset/{id}").status_code == 401
    auth = {"authorization": f"Bearer {pairing.pair(pairing.new_code())}"}
    assert client(app, MDNS, "192.168.1.50").get(f"/asset/{id}", headers=auth).content == got.content
    assert c.get("/asset/..%2f..%2fhost.json", headers=auth).status_code == 404


def test_a_picture_in_use_stays(app, store):  # noqa: F811
    c = client(app)
    id = c.post("/api/assets", content=picture()).json()["id"]
    data = store.layout.model_dump()
    data["pages"][0]["icon"] = f"asset:{id}"
    store.save(C.Layout.model_validate(data))
    assert c.delete(f"/api/assets/{id}").status_code == 409
    data["pages"][0]["icon"] = None
    store.save(C.Layout.model_validate(data))
    asked = c.delete(f"/api/assets/{id}")                # an earlier version still needs it, so the editor asks first
    assert asked.status_code == 409 and asked.json()["earlier"]
    assert c.delete(f"/api/assets/{id}?anyway=1").status_code == 200 and c.delete(f"/api/assets/{id}").status_code == 404


def test_bad_pictures_are_refused(app, monkeypatch):
    c = client(app)
    chunk = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    bomb = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 60000, 60000, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(b"0" * 999)) + chunk(b"IEND", b"")
    for raw, word in ((b"<svg xmlns='http://www.w3.org/2000/svg'/>", "SVG"), (b"<?xml version='1.0'?><svg/>", "SVG"), (bomb, ""), (b"junk", "not a picture"),
                      (picture()[:60], "not a picture"), (b"", "not a picture")):
        r = c.post("/api/assets", content=raw)
        assert r.status_code == 422 and word in r.json()["err"], raw[:20]
    monkeypatch.setattr(A, "QUOTA", 100)
    assert "no room" in c.post("/api/assets", content=picture(size=(900, 900))).json()["err"]
    assert c.get("/api/assets").json() == []


# ---------------------------------------------------------------- setup and status
def test_catalog_pack_and_setup(app, store):  # noqa: F811
    c, before = client(app), store.layout
    cat = c.get("/api/catalog").json()
    assert cat["apps"] and all("installed" in a for a in cat["apps"]) and {"id", "name"} == set(cat["players"][0])
    page = C.Page.model_validate(c.get(f"/api/packs/{cat['packs'][0]['id']}").json())
    assert page.tiles and c.get("/api/packs/none").status_code == 404
    made = c.post("/api/setup", json={"theme": "ember"})
    assert C.Layout.model_validate(made.json()).theme == "ember" and store.layout == before      # saves nothing
    assert c.post("/api/setup", json={"apps": ["no-such-app"]}).status_code == 422
    assert c.post("/api/setup", json={"screen": "huge"}).json()["errors"][0]["loc"] == "screen"


def test_status_says_unknown_instead_of_failing(app, store):  # noqa: F811
    store.notice = "The layout file has a mistake."
    s = C.HostStatus.model_validate(client(app).get("/api/status").json())
    checks = {x["id"]: x for x in s.checks}
    assert checks["network"]["ok"] is False and checks["network"]["fix"] and checks["firewall"]["ok"] is None and checks["folder"]["fix"] == ""
    assert any(x["fix"] == store.notice for x in s.checks)
    assert s.browsers == ["edge"] and s.waitingBrowsers and s.urls == [f"http://{MDNS}", f"http://{LAN}:7433"] and not s.firstRun
    assert client(app).get("/api/layout").headers["x-dpad-notice"] == store.notice


def test_browsers_are_answered(app):
    c = client(app)
    assert c.post("/api/browsers/w1", json={"allow": True}).json() == {"ok": True} and app.state.tabs.asked == [True]
    assert c.post("/api/browsers/w2", json={"allow": True}).status_code == 404
    assert c.post("/api/browsers/w1", json={"allow": "yes"}).status_code == 400


async def test_app_list_is_cached_and_refreshed_behind_the_scenes():
    calls, now = [], [1000.0]
    apps = Apps(lambda: calls.append(1) or [C.AppInfo(name="Notepad", target=f"np{len(calls)}")], clock=lambda: now[0])
    first, again = await asyncio.gather(apps.get(), apps.get())
    assert len(calls) == 1 and first == again
    now[0] += 1000
    assert (await apps.get())[0].target == "np1"        # answers at once with what it knows
    await apps._task
    assert (await apps.get())[0].target == "np2"
    broken = Apps(lambda: 1 / 0)
    assert await broken.get() is None and broken.refs == {}


# ---------------------------------------------------------------- pads
def test_pairing_from_the_editor_and_forgetting_one_pad(app, pairing):  # noqa: F811
    c = client(app)
    p = c.post("/api/pairing").json()
    assert p["qr"].startswith("data:image/png;base64,") and p["urls"][0] == f"http://{MDNS}"
    assert c.post("/api/pairing").json()["code"] == p["code"] == pairing.code()[0]      # the tray window shows the same one
    ipad = {"user-agent": "Mozilla/5.0 (iPad; CPU OS 9_3_5 like Mac OS X) AppleWebKit/601.1 Safari/601.1"}
    one = c.post("/api/pair", json={"code": p["code"]}, headers=ipad).json()["token"]
    two = c.post("/api/pair", json={"code": pairing.new_code()}, headers=ipad).json()["token"]
    with client(app) as c, socket_to(c) as a, socket_to(c) as b:
        for ws, token in ((a, one), (b, two)):
            ws.send_json({"t": "hello", "v": 1, "token": token})
            assert ws.receive_json()["t"] == "welcome"
        pads = c.get("/api/pads").json()
        assert [x["name"] for x in pads] == ["iPad", "iPad 2"] and all(x["connected"] for x in pads)
        assert one not in str(pads) and c.get("/api/status").json()["connected"] == 2
        assert c.delete(f"/api/pads/{pads[0]['id']}").json() == {"ok": True}
        assert closed_with(a) == 4401 and pairing.verify(two) and not pairing.verify(one)
        assert [x["name"] for x in c.get("/api/pads").json()] == ["iPad 2"]
        assert c.delete(f"/api/pads/{pads[0]['id']}").status_code == 404


def test_pads_from_before_names_stay_paired(tmp_path):
    import json
    from dpad.server.pairing import Pairing, _hash
    (tmp_path / "t.json").write_text(json.dumps([_hash("a" * 64), _hash("b" * 64)]))
    p = Pairing(tmp_path / "t.json")
    assert p.verify("a" * 64) and p.verify("b" * 64) and [x["name"] for x in p.pads()] == ["iPad", "iPad 2"]


def test_wrong_codes_lock_out_the_guesser_not_the_owner(pairing):  # noqa: F811
    from dpad.server import pairing as P
    code = pairing.code()[0]
    wrong = f"{(int(code) + 1) % 1_000_000:06d}"

    def guess(address, text=wrong):
        with pytest.raises(P.PairError) as e:
            pairing.pair(text, "", address)
        return e.value.status
    assert [guess("bad") for _ in range(6)] == [403] * 4 + [423] * 2 and guess("bad", code) == 423
    assert guess("owner") == 403 and pairing.pair(code, "", "owner")
    # an owner who mistyped too often gets a code that works
    code = pairing.new_code()
    wrong = f"{(int(code) + 1) % 1_000_000:06d}"
    for _ in range(P.MAX_TRIES):
        guess("owner")
    fresh = pairing.code()[0]
    assert pairing._tries == {} and pairing.pair(fresh, "", "owner")
    # many addresses together end the code
    code = pairing.new_code()
    wrong = f"{(int(code) + 1) % 1_000_000:06d}"
    results = [guess(f"a{i // 4}") for i in range(P.MAX_TOTAL)]
    assert results == [403] * (P.MAX_TOTAL - 1) + [423] and guess("owner", code) == 423
    assert pairing.pair(pairing.code()[0], "", "owner")


def test_a_pad_can_be_renamed(app, pairing):  # noqa: F811
    c = client(app)
    pairing.pair(pairing.new_code())
    id = pairing.pads()[0]["id"]
    assert c.post(f"/api/pads/{id}", json={"name": "  Küche "}).json() == {"ok": True}
    assert type(pairing)(pairing.path).pads()[0]["name"] == "Küche"
    for bad in ({"name": " "}, {"name": "x" * 41}, {"name": "a\nb"}, {"name": 1}, {}, []):
        assert c.post(f"/api/pads/{id}", json=bad).status_code == 400, bad
    assert c.post("/api/pads/zzz", json={"name": "x"}).status_code == 404


def test_port_and_name_from_the_editor(store, pairing, tmp_path, monkeypatch):  # noqa: F811
    from dpad.server import config, net
    monkeypatch.setenv("DPAD_CONFIG_DIR", str(tmp_path / "c"))
    monkeypatch.setattr(net, "port_free", lambda port: port != 7502)
    config.save(C.HostConfig(port=7433))
    c = client(make(store, pairing, tmp_path))
    assert c.get("/api/config").json() == {"port": 7433, "name": "dpad"}
    r = c.put("/api/config", json={"port": 7501, "name": "study"}).json()
    assert r["restart"] and "http://study.local:7501" in r["note"] and "pair" in r["note"] and "firewall" in r["note"]
    assert config.load()[0] == C.HostConfig(port=7501, name="study")
    assert c.put("/api/config", json={"port": 7433}).json() == {"ok": True, "restart": False, "note": ""}
    for bad, loc in (({"port": 7502}, "port"), ({"port": 80}, "port"), ({"name": "a.b"}, "name")):
        r = c.put("/api/config", json=bad)
        assert r.status_code == 422 and r.json()["errors"][0]["loc"] == loc
    fixed = client(make(store, pairing, tmp_path, fixed_port=True))
    config.save(C.HostConfig(port=7600))
    assert fixed.get("/api/config").json()["port"] == 7433 and fixed.put("/api/config", json={"port": 7501}).status_code == 409
    assert fixed.put("/api/config", json={"port": 7433, "name": "study"}).json()["restart"]
    assert config.load()[0] == C.HostConfig(port=7600, name="study")        # the port for a start without the option is kept


def test_restart_is_local_and_needs_someone_to_do_it(app):
    import time
    asked = []
    with client(app) as c:
        assert c.post("/api/restart").status_code == 503
        app.state.restart = lambda: asked.append(1)
        for who in (client(app, LOCAL, "192.168.1.50"), client(app, MDNS), client(app, origin=False)):
            assert who.post("/api/restart").status_code == 403
        assert c.post("/api/restart", headers={"origin": "http://evil.example"}).status_code == 403
        assert c.post("/api/restart").json() == {"ok": True} and not asked
        time.sleep(0.5)
        assert asked == [1]


def test_backups_can_be_listed_and_read_only_by_id(app, store):  # noqa: F811
    c, before = client(app), store.layout
    store.save(before.model_copy(update={"theme": "ember"}))
    (store.history / "layout-99999999999999999999.json").write_text("{ broken")
    (store.history / "layout-secret.json").write_text(before.model_dump_json())
    found = c.get("/api/backups").json()
    assert len(found) == 2 and found[0]["pages"] == 2 and found[0]["tiles"] == 7 and found[0]["saved"] > 1e12
    assert [c.get(f"/api/backups/{b['id']}").json()["theme"] for b in found] == ["ember", "graphite"]
    for id in ("secret", "..%2flayout", "..%5clayout", "9" * 20, "1", "%D9%A1" * 20):
        assert c.get(f"/api/backups/{id}").status_code == 404, id


def test_the_firefox_addon_is_built_when_missing_or_stale(tmp_path, monkeypatch):
    from pathlib import Path
    from dpad.server import addon
    monkeypatch.setenv("DPAD_DATA_DIR", str(tmp_path / "Дані"))
    folder = Path(addon.ensure())
    assert (folder / "manifest.json").read_bytes() == (C.ROOT / "extension" / "firefox" / "manifest.json").read_bytes()
    stamp = (folder / "background.js").stat().st_mtime_ns
    assert addon.ensure() == str(folder) and (folder / "background.js").stat().st_mtime_ns == stamp
    (folder / "background.js").write_text("old")
    addon.ensure()
    assert (folder / "background.js").read_bytes() == (C.ROOT / "extension" / "background.js").read_bytes()
    monkeypatch.setattr(C, "ROOT", tmp_path)
    assert addon.ensure() == ""


# ---------------------------------------------------------------- headers and pad choices
def test_policy_names_the_socket_of_the_host_in_use(app):
    for host, ip in ((MDNS, "192.168.1.50"), (f"{LAN}:7433", "192.168.1.50"), (LOCAL, "127.0.0.1")):
        for path in ("/", "/pad/app.js", "/legacy/none.js"):
            r = client(app, host, ip).get(path)
            policy = r.headers["content-security-policy"]
            assert f"connect-src 'self' ws://{host};" in policy and "script-src 'self';" in policy and r.headers["cache-control"] == "no-cache"
    assert r.status_code == 404
    page = client(app).get("/").text
    import re
    assert not re.search(r"<script(?![^>]*\bsrc=)", page), "the policy blocks scripts written inside the page"


async def test_music_favourite_opens_the_saved_link_only(store):  # noqa: F811
    from dpad.server import prefs
    opened = []

    class Open:
        async def run(self, args, phase):
            opened.append((args["kind"], args["target"], phase))
    data = store.layout.model_dump()
    data["pages"].append({"id": "m", "name": "M", "tiles": [{"id": "mus", "kind": "music", "x": 0, "y": 0, "w": 8, "h": 6, "options": {
        "favourites": [{"name": "Radio", "url": "https://example.com/radio"}]}}]})
    store.save(C.Layout.model_validate(data))
    ops = prefs.ops(store, {"app.open": Open()}, lambda id: False)
    await ops["music.favourite"]({"tile": "mus", "index": 0})
    assert opened == [("url", "https://example.com/radio", "up")]
    for op, args in (("music.favourite", {"tile": "mus", "index": 1}), ("music.favourite", {"tile": "tap", "index": 0}),
                     ("settings.theme", {"theme": "my-gone"}), ("settings.icon", {"tile": "tap", "icon": "asset:" + "0" * 20})):
        with pytest.raises(C.ActionError):
            await ops[op](args)
    await ops["settings.interface"](C.InterfaceSettings(gap=3).model_dump())
    assert store.layout.settings.interface.gap == 3
