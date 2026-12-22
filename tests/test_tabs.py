"""The host side of the tab bridge, driven end to end by a scripted fake extension."""
import json
import logging
import subprocess
import sys
from contextlib import contextmanager
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from dpad import contract as C
from dpad.server import tabs
from dpad.server.app import create_app
from dpad.server.pairing import Pairing
from dpad.server.security import extension_origin
from dpad.server.store import LayoutStore

PORT = 7999
HOST = f"127.0.0.1:{PORT}"
ORIGIN = extension_origin(C.ROOT / "extension" / "manifest.json")


def tab(i, **kw):
    return {"id": i, "window": 1, "title": f"Tab {i}", "icon": None, "active": False, "audible": False,
            "muted": False, "pinned": False, **kw}


class Extension:
    def __init__(self, ws, browser):
        self.ws = ws
        ws.send_json({"t": "hello", "browser": browser})
        assert ws.receive_json() == {"t": "ready"}

    def send(self, t, **kw):
        self.ws.send_json({"t": t, **kw})
        return self

    def sync(self):
        """Wait until the host has handled everything sent so far."""
        self.send("ping")
        assert self.ws.receive_json() == {"t": "pong"}

    def answer(self, err=None):
        cmd = self.ws.receive_json()
        self.send("ack", n=cmd["n"], ok=err is None, err=err)
        assert cmd.pop("t") == "cmd" and cmd.pop("n")
        return cmd


@pytest.fixture
def host(tmp_path):
    bridge = tabs.bridge
    assert not bridge.connections
    win = SimpleNamespace(PROVIDERS=[], OPS={}, ACTIONS={}, SETTERS={}, configure=lambda s: None,
                          release_all=lambda: None)
    pairing = Pairing(tmp_path / "tokens.json")
    app = create_app(win, tabs, port=PORT, store=LayoutStore(tmp_path / "none.json", tmp_path / "h"), pairing=pairing)
    with TestClient(app, base_url=f"http://{HOST}", client=("127.0.0.1", 5000),
                    headers={"origin": f"http://{HOST}"}) as client:
        token = client.post("/api/pair", json={"code": pairing.new_code()}).json()["token"]

        @contextmanager
        def extension(browser, snapshot=None):
            with client.websocket_connect("/ws/tabs", headers={"host": HOST, "origin": ORIGIN}) as ws:
                ext = Extension(ws, browser)
                if snapshot is not None:
                    ext.send("snapshot", tabs=snapshot).sync()
                yield ext

        with client.websocket_connect("/ws/pad", headers={"host": HOST, "origin": f"http://{HOST}"}) as pad:
            pad.send_json({"t": "hello", "v": 1, "token": token})
            state = pad.receive_json()["state"]
            assert state["tabs.list"] == [] and state["tabs.browsers"] == []
            numbers = iter(range(1, 999))

            def op(name, **args):
                n = next(numbers)
                pad.send_json({"t": "op", "op": name, "args": args, "n": n})
                return n

            def ack(n):
                while (m := pad.receive_json())["t"] != "ack":
                    state.update(m["patch"])
                assert m["n"] == n
                return m["err"]

            yield SimpleNamespace(extension=extension, op=op, ack=ack, state=state, client=client,
                                  bridge=bridge, published=lambda: client.app.state.hub.state)
    assert not bridge.connections


def test_every_command_reaches_the_right_browser(host):
    with host.extension("chrome", [tab(5), tab(6, active=True)]) as chrome, \
            host.extension("brave", [tab(5, window=9, title="Brave five")]) as brave:
        now = host.published()
        assert now["tabs.browsers"] == ["chrome", "brave"]
        assert [(t["id"], t["browser"], t["title"]) for t in now["tabs.list"]] == [
            ("chrome:5", "chrome", "Tab 5"), ("chrome:6", "chrome", "Tab 6"), ("brave:5", "brave", "Brave five")]
        cases = [
            (chrome, "tab.activate", {"tab": "chrome:6"}, {"op": "activate", "tab": 6}),
            (brave, "tab.activate", {"tab": "brave:5"}, {"op": "activate", "tab": 5}),
            (chrome, "tab.close", {"tab": "chrome:5"}, {"op": "close", "tab": 5}),
            (brave, "tab.mute", {"tab": "brave:5", "muted": True}, {"op": "mute", "tab": 5, "muted": True}),
            (chrome, "tab.pin", {"tab": "chrome:6", "pinned": False}, {"op": "pin", "tab": 6, "pinned": False}),
            (chrome, "tab.new", {"browser": "chrome"}, {"op": "new"}),
            (brave, "tab.reopen", {"browser": "brave"}, {"op": "reopen"}),
        ]
        assert {c[1] for c in cases} == set(C.TAB_OPS)
        for ext, name, args, sent in cases:
            n = host.op(name, **args)
            assert ext.answer() == sent
            assert host.ack(n) is None, name
        n = host.op("tab.reopen", browser="chrome")
        chrome.answer(err="No closed tab to reopen")
        assert host.ack(n) == "No closed tab to reopen"
        assert host.ack(host.op("tab.close", tab="chrome:99")) == "That tab is gone"


def test_changes_order_and_bad_values(host):
    with host.extension("chrome", [tab(1), tab(2), tab(3)]) as chrome:
        chrome.send("changes", upsert=[tab(2, title="x" * 1000, icon="http://plain/i.png", muted=True),
                                       tab(4, icon="data:image/png;base64,AA==")], remove=[1], order=[4, 3, 2]).sync()
        got = host.published()["tabs.list"]
        assert [t["id"] for t in got] == ["chrome:4", "chrome:3", "chrome:2"]
        assert got[0]["icon"].startswith("data:") and got[2]["icon"] is None and len(got[2]["title"]) == 300
        chrome.send("changes", upsert=[tab(3, audible=True)], remove=[], order=None).sync()
        assert [t["audible"] for t in host.published()["tabs.list"]] == [False, True, False]


def test_restarted_worker_recovers(host):
    with host.extension("chrome", [tab(1)]):
        with host.extension("brave", [tab(2)]):
            pass
        with host.extension("brave", []) as again:          # the list is replaced, never doubled
            assert [t["id"] for t in host.published()["tabs.list"]] == ["chrome:1"]
            again.send("snapshot", tabs=[tab(2), tab(3)]).sync()
            assert len(host.published()["tabs.list"]) == 3
    assert host.ack(host.op("tab.new", browser="brave")) == "Brave extension not connected"
    assert host.published()["tabs.list"] == [] and host.published()["tabs.browsers"] == []
    with host.extension("chrome", [tab(1)]):
        assert [t["id"] for t in host.published()["tabs.list"]] == ["chrome:1"]


def test_two_profiles_of_one_browser(host):
    with host.extension("chrome", [tab(1)]) as first, host.extension("chrome", [tab(2)]) as second:
        second.send("changes", upsert=[tab(1, title="other")], remove=[], order=[1, 2]).sync()   # two Chromium-likes may share tab ids
        other = f"chrome:{tabs.SLOT + 1}"
        assert [t["id"] for t in host.published()["tabs.list"]] == ["chrome:1", other, f"chrome:{tabs.SLOT + 2}"]
        n = host.op("tab.close", tab="chrome:1")
        assert first.answer()["tab"] == 1 and host.ack(n) is None
        n = host.op("tab.close", tab=other)
        assert second.answer()["tab"] == 1 and host.ack(n) is None
        first.send("focus").sync()
        n = host.op("tab.new", browser="chrome")
        assert first.answer()["op"] == "new" and host.ack(n) is None
        second.send("focus").sync()
        n = host.op("tab.new", browser="chrome")
        assert second.answer()["op"] == "new" and host.ack(n) is None


def test_every_browser_name_and_status(host):
    with host.extension("edge", [tab(1)]), host.extension("chromium", [tab(1)]):
        assert host.published()["tabs.browsers"] == ["edge", "chromium"] == tabs.connected()
        assert [t["id"] for t in host.published()["tabs.list"]] == ["edge:1", "chromium:1"]
    assert tabs.connected() == [] and tabs.waiting() == []
    with pytest.raises(KeyError):
        tabs.answer("nothing", True)


def test_activate_raises_the_window(host, monkeypatch):
    raised = []

    async def raise_window(browser, title):
        raised.append((browser, title))

    monkeypatch.setattr(tabs, "raise_window", raise_window)
    with host.extension("brave", [tab(3)]) as brave:
        n = host.op("tab.activate", tab="brave:3")
        brave.answer()
        assert host.ack(n) is None and raised == [("brave", "Tab 3")]


def test_no_answer_and_disconnect(host, monkeypatch):
    with host.extension("chrome", [tab(1)]) as chrome:
        monkeypatch.setattr(tabs, "COMMAND_TIMEOUT", 0)
        assert host.ack(host.op("tab.close", tab="chrome:1")) == "Chrome did not respond"
        assert chrome.ws.receive_json()["op"] == "close"
        monkeypatch.setattr(tabs, "COMMAND_TIMEOUT", 30)
        n = host.op("tab.close", tab="chrome:1")
        chrome.ws.receive_json()
        chrome.ws.close()
        assert host.ack(n) == "Chrome disconnected"


@pytest.mark.parametrize("message", ["nonsense", json.dumps({"t": "snapshot", "tabs": [{"id": "1"}]}),
                                     json.dumps({"t": "hello", "browser": "chrome"}),
                                     "[" * 100000])
def test_bad_message_closes(host, message):
    with host.extension("chrome", [tab(1)]) as chrome:
        chrome.ws.send_text(message)
        with pytest.raises(WebSocketDisconnect) as e:
            chrome.ws.receive_json()
        assert e.value.code == C.CLOSE_BAD_MESSAGE


def test_silent_connection_is_dropped(host, monkeypatch):
    monkeypatch.setattr(tabs, "SILENCE_TIMEOUT", 0)
    with host.extension("chrome") as chrome:
        with pytest.raises(WebSocketDisconnect):
            chrome.ws.receive_json()


def test_only_the_extension_gets_in(host):
    for origin in (f"http://{HOST}", "chrome-extension://" + "a" * 32):
        with pytest.raises(WebSocketDisconnect):
            with host.client.websocket_connect("/ws/tabs", headers={"host": HOST, "origin": origin}):
                pass


def test_titles_are_never_logged(host, caplog):
    caplog.set_level(logging.DEBUG, logger="dpad")
    with host.extension("chrome", [tab(1, title="SECRET-TITLE")]) as chrome:
        n = host.op("tab.close", tab="chrome:1")
        chrome.answer(err="That tab is gone")
        host.ack(n)
        chrome.ws.send_json({"t": "snapshot", "tabs": [{"title": "SECRET-TITLE"}]})
        with pytest.raises(WebSocketDisconnect):
            chrome.ws.receive_json()
    assert "SECRET-TITLE" not in caplog.text


def test_manifest():
    m = json.loads((C.ROOT / "extension" / "manifest.json").read_text("utf-8"))
    assert m["permissions"] == ["tabs", "alarms", "storage"] and m["incognito"] == "not_allowed"
    assert not {"content_scripts", "host_permissions"} & set(m)
    assert ORIGIN and len(ORIGIN) == len("chrome-extension://") + 32
    code = (C.ROOT / "extension" / "background.js").read_text("utf-8")
    assert f"DEFAULT_PORT = {C.PORT};" in code
    assert not any(x in code for x in ("console.", "localStorage", "indexedDB", "storage.local.set"))
    firefox = json.loads((C.ROOT / "extension" / "firefox" / "manifest.json").read_text("utf-8"))
    assert [firefox[k] for k in ("version", "permissions", "incognito")] == [m[k] for k in ("version", "permissions", "incognito")]


def test_firefox_build(tmp_path):
    script = C.ROOT / "extension" / "firefox" / "build.py"
    subprocess.run([sys.executable, str(script), str(tmp_path)], check=True, capture_output=True, timeout=30)
    assert sorted(p.name for p in (tmp_path / "addon").iterdir()) == ["background.js", "manifest.json", "popup.html", "popup.js"]
    assert (tmp_path / "dpad-tabs-firefox.zip").is_file()


# ---------------------------------------------------------------- Firefox add-ons wait to be allowed
MOZ = "moz-extension://1234abcd-0000-4000-8000-000000000000"


@pytest.fixture
def firefox(tmp_path, monkeypatch):
    """The bridge without the Guard, which is the host's and only has to let a moz-extension origin through."""
    monkeypatch.setenv("DPAD_DATA_DIR", str(tmp_path))
    bridge = tabs.Bridge()
    app = FastAPI()
    app.add_api_websocket_route("/ws/tabs", bridge.serve)
    state = {}
    bridge._publish = state.update
    with TestClient(app) as client:
        opened = []

        def connect(origin=MOZ, browser="firefox"):
            session = client.websocket_connect("/ws/tabs", headers={"origin": origin})
            ws = session.__enter__()
            opened.append(session)
            ws.send_json({"t": "hello", "browser": browser})
            return ws

        yield SimpleNamespace(bridge=bridge, connect=connect, state=state, client=client)
        for session in opened:
            session.__exit__(None, None, None)


def closed_with(ws):
    with pytest.raises(WebSocketDisconnect) as e:
        ws.receive_json()
    return e.value.code


def test_unknown_firefox_waits_until_allowed(firefox, tmp_path):
    ws = firefox.connect()
    assert ws.receive_json() == {"t": "wait"}
    ws.send_json({"t": "snapshot", "tabs": [tab(1)]})        # ignored
    ws.send_json({"t": "ping"})
    assert ws.receive_json() == {"t": "pong"}
    assert firefox.state.get("tabs.list", []) == [] and firefox.bridge.connected() == []
    [asking] = firefox.bridge.waiting()
    assert asking["name"] == "Firefox add-on 1234abcd"
    firefox.bridge.answer(asking["id"], True)
    assert ws.receive_json() == {"t": "ready"}
    ws.send_json({"t": "snapshot", "tabs": [tab(2)]})
    ws.send_json({"t": "ping"})
    assert ws.receive_json() == {"t": "pong"}
    assert [t["id"] for t in firefox.state["tabs.list"]] == ["firefox:2"] and firefox.bridge.waiting() == []
    ws.close()
    assert MOZ in (tmp_path / "browsers.json").read_text("utf-8")
    again = firefox.connect(browser="chrome")       # remembered, and a moz origin is always Firefox
    assert again.receive_json() == {"t": "ready"}
    assert firefox.bridge.connected() == ["firefox"]


def test_refused_capped_and_strangers(firefox, tmp_path, monkeypatch):
    origin = lambda n: f"moz-extension://{n:08x}-0000-4000-8000-000000000000"
    ws = firefox.connect(origin(0))
    ws.receive_json()
    firefox.bridge.answer(firefox.bridge.waiting()[0]["id"], False)
    assert closed_with(ws) == tabs.CLOSE_DENIED
    assert closed_with(firefox.connect(origin(0))) == tabs.CLOSE_DENIED
    assert not (tmp_path / "browsers.json").exists()
    held = [firefox.connect(origin(n)) for n in range(1, tabs.MAX_WAITING + 1)]
    assert all(w.receive_json() == {"t": "wait"} for w in held)
    assert closed_with(firefox.connect(origin(99))) == tabs.CLOSE_BUSY
    held[0].send_text("x" * (tabs.MAX_WAIT_MESSAGE + 1))
    assert closed_with(held[0]) == C.CLOSE_BAD_MESSAGE
    monkeypatch.setattr(tabs, "MAX_ARRIVALS", 0)
    assert closed_with(firefox.connect(origin(100))) == tabs.CLOSE_BUSY
    for stranger in ("http://127.0.0.1", "moz-extension://not-a-uuid"):
        with pytest.raises(WebSocketDisconnect):
            with firefox.client.websocket_connect("/ws/tabs", headers={"origin": stranger}):
                pass
