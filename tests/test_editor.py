"""The layout editor: it is served to this PC only, and its copies of contract lists stay in step."""
import json
import re
import shutil
import subprocess

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from dpad import catalog
from dpad import contract as C
from dpad import win
from dpad.server import tabs
from dpad.server.app import create_app
from dpad.server.store import LayoutStore

EDITOR = C.WEB_DIR / "editor"
LOCAL = "127.0.0.1:7434"
MODEL = (EDITOR / "model.js").read_text("utf-8")


def client(tmp_path, ip="127.0.0.1", host=LOCAL):
    path = tmp_path / "layout.json"
    path.write_text(catalog.default_layout().model_dump_json(), "utf-8")
    app = create_app(win, tabs, port=7434, store=LayoutStore(path, tmp_path / "history"),
                     ips=lambda: ["192.168.1.20"])
    return TestClient(app, base_url=f"http://{host}", client=(ip, 50000)), path


def test_served_with_every_file_it_asks_for(tmp_path):
    c, _ = client(tmp_path)
    page = c.get("/editor")
    assert page.status_code == 200
    wanted = re.findall(r'(?:href|src)="(/[^"]+)"', page.text) + ["/editor/live", "/pad/tiles.js", "/pad/icons.js"]
    wanted += [f"/editor/{f.name}" for f in EDITOR.iterdir() if f.suffix in (".js", ".css")]
    for url in wanted:
        assert c.get(url).status_code == 200, url


def test_not_served_to_the_network(tmp_path):
    c, _ = client(tmp_path, ip="192.168.1.30", host="192.168.1.20:7434")
    for url in ("/editor", "/editor/live", "/editor/art/x", "/editor/editor.js", "/api/layout", "/api/actions"):
        assert c.get(url).status_code == 403, url


def names(const):
    found = re.search(rf"export const {const} = \[(.*?)\];", MODEL, re.S)
    return tuple(re.findall(r"'([^']*)'", found[1]))


def test_lists_match_the_contract():
    assert names("THEMES") == C.THEMES
    assert names("SET_KEYS") == C.SET_KEYS
    assert set(names("BOOL_KEYS")) == set(C.BOOL_STATE_KEYS)
    assert names("FONTS") == C.FONTS and names("PATTERNS") == C.PATTERNS
    kinds = re.search(r"export const KINDS = \{(.*?)\n\};", MODEL, re.S)[1]
    assert set(re.findall(r"^  (\w+): \['", kinds, re.M)) == set(C.TILE_OPTIONS)
    for kind, model in C.TILE_OPTIONS.items():
        for option in model.model_fields:
            assert re.search(rf"\b{option}:", kinds), (kind, option)


def test_recorder_only_produces_known_keys():
    fields = (EDITOR / "fields.js").read_text("utf-8")
    table = re.search(r"export const CODES = \{(.*?)\n\};", fields, re.S)[1]
    values = re.findall(r":\s*'([^']+)'", table)
    assert len(values) > 40 and set(values) <= set(C.KEYS)


def test_data_never_becomes_markup():
    """Only the drawings of icons.js, looked up by name, are set as markup."""
    uses = [(f.name, line.strip()) for f in EDITOR.glob("*.js") for line in f.read_text("utf-8").splitlines()
            if re.search(r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|\beval\(|new Function", line)]
    assert [name for name, _ in uses] == ["ui.js"] and "Object.hasOwn(ICONS, name)" in uses[0][1]


@pytest.mark.skipif(not shutil.which("node"), reason="needs Node.js")
def test_merging_two_edits_and_fixing_contrast():
    script = """
import assert from 'node:assert';
import { pathToFileURL } from 'node:url';
const m = await import(pathToFileURL(process.argv[2]));
const page = (id, name) => ({ id, name, tiles: [] }), base = { version: 1, theme: 'ember', customThemes: [], grid: {}, settings: { units: 'metric' }, pages: [page('a', 'A'), page('b', 'B')] };
const mine = structuredClone(base), theirs = structuredClone(base);
mine.pages[0].name = 'Mine'; theirs.pages[1].name = 'Theirs'; theirs.settings.units = 'imperial';
assert.equal(m.follow(mine, base, theirs).clash, false);
assert.equal(mine.settings.units, 'imperial');
assert.deepEqual(mine.pages.map((p) => p.name), ['Mine', 'Theirs']);
assert.deepEqual(['America/New_York', 'Europe/London', 'Asia/Kolkata', undefined].map(m.unitsOfZone), ['f', 'c', 'c', 'c']);
assert.deepEqual(['Oregon, United States', 'England, United Kingdom', ''].map(m.unitsOfPlace), ['f', 'c', 'c']);
assert.deepEqual(m.changes(base, base), []);
assert.deepEqual(m.changes(base, { ...base, pages: [page('a', 'Z')] }), ['The page "B" goes away, with 0 tiles', 'The page "A": is called "Z" again']);
assert(m.contrast('#000000', '#ffffff') > 20 && m.contrast('#333333', '#1c2027') < 4.5);
"""
    done = subprocess.run(["node", "--input-type=module", "-", str(EDITOR / "model.js")], input=script, text=True, capture_output=True, timeout=30)
    assert done.returncode == 0, done.stderr


def shortcut_tile(keys):
    return {"id": "new1", "kind": "button", "x": 0, "y": 0, "label": "New tab",
            "action": {"id": "key.shortcut", "args": {"keys": keys, "focus": None}}}


def test_an_invalid_layout_is_not_saved_and_a_new_shortcut_is(tmp_path):
    c, path = client(tmp_path)
    first = c.get("/api/layout")
    headers = {"Origin": f"http://{LOCAL}", "If-Match": first.headers["etag"]}
    layout = first.json()
    layout["pages"].append({"id": "p1", "name": "Mine", "tiles": [shortcut_tile("")]})
    before = path.read_bytes()
    for url, send in (("/api/layout/validate", c.post), ("/api/layout", c.put)):
        reply = send(url, content=json.dumps(layout), headers=headers)
        assert reply.status_code == 422 and reply.json()["errors"]
    assert path.read_bytes() == before
    layout["pages"][-1]["tiles"] = [shortcut_tile("ctrl+t")]
    assert c.put("/api/layout", content=json.dumps(layout), headers=headers).json() == {"ok": True}
    assert json.loads(path.read_bytes())["pages"][-1]["tiles"][0]["action"]["args"]["keys"] == "ctrl+t"


def test_an_editor_tab_from_before_an_update_cannot_save(tmp_path):
    c, path = client(tmp_path)
    before = path.read_bytes()
    reply = c.put("/api/layout", json=c.get("/api/layout").json(), headers={"Origin": f"http://{LOCAL}"})
    assert reply.status_code == 409 and "Reload" in reply.json()["err"] and path.read_bytes() == before


def test_the_live_screen_hears_everything_and_does_nothing(tmp_path):
    c, _ = client(tmp_path)
    hub = c.app.state.hub
    ran = []
    hub.handle = lambda *a: ran.append(a)
    with c.websocket_connect("/editor/ws", headers={"host": LOCAL, "origin": f"http://{LOCAL}"}) as ws:
        assert ws.receive_json()["t"] == "welcome"
        ws.send_json({"t": "op", "op": "audio.volume.set", "n": 1, "args": {"value": 1}})
        c.portal.call(hub.publish, {"audio.volume": .37}) if c.portal else hub.publish({"audio.volume": .37})
        while (m := ws.receive_json()).get("patch", {}).get("audio.volume") != .37:
            pass
        assert not ran
    for ip, host, origin in (("192.168.1.30", "192.168.1.20:7434", "http://192.168.1.20:7434"), ("127.0.0.1", LOCAL, "http://evil.example")):
        with pytest.raises(WebSocketDisconnect):
            with TestClient(c.app, base_url=f"http://{host}", client=(ip, 5)).websocket_connect("/editor/ws", headers={"host": host, "origin": origin}):
                pass
