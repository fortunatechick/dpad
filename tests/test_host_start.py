import socket

from dpad import __main__ as main
from dpad.server.pairing import Pairing


def test_refuses_to_run_elevated(monkeypatch):
    said = []
    monkeypatch.setattr(main, "alert", said.append)
    monkeypatch.setattr(main, "elevated", lambda: True)
    monkeypatch.setattr(main, "bind", lambda *a: (_ for _ in ()).throw(AssertionError("must not bind")))
    assert main.main(["--port", "7433"]) == 1
    assert "administrator" in said[0]


def test_a_port_in_use_is_explained(monkeypatch):
    said = []
    monkeypatch.setattr(main, "alert", said.append)
    monkeypatch.setattr(main, "elevated", lambda: False)
    monkeypatch.setattr(main, "is_dpad", lambda port: len(said) > 0)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        s.listen()
        start = ["--host", "127.0.0.1", "--port", str(s.getsockname()[1])]
        assert main.main(start) == 1 and main.main(start) == 1
    assert "used by python" in said[0] and "host.json" in said[0] and '{"port": ' in said[0]
    assert "already running" in said[1]


def test_a_second_copy_on_another_port_is_refused(monkeypatch):
    said, first = [], main.Lock()
    monkeypatch.setattr(main, "alert", said.append)
    monkeypatch.setattr(main, "elevated", lambda: False)
    assert first.take()
    try:
        assert main.main(["--host", "127.0.0.1", "--port", "7431"]) == 1
    finally:
        first.drop()
    assert "already running" in said[0]


def test_a_read_only_folder_is_explained(monkeypatch):
    said = []
    monkeypatch.setattr(main, "alert", said.append)
    monkeypatch.setattr(main, "elevated", lambda: False)
    monkeypatch.setattr(main.files, "writable", lambda folder: False)
    assert main.main([]) == 1 and "cannot save files" in said[0]


def test_paired(tmp_path):
    p = Pairing(tmp_path / "t.json")
    assert not p.paired()
    p.pair(p.new_code())
    assert p.paired() and Pairing(tmp_path / "t.json").paired()
    p.forget_all()
    assert not p.paired()


async def test_errors_shown_on_the_pad_are_logged(caplog):
    from dpad import contract as C
    from dpad.server.hub import Hub

    async def refuse():
        raise C.ActionError("Chrome is not open")
    with caplog.at_level("INFO", logger="dpad"):
        assert await Hub._guard(None, "browser.nextTab", refuse) == "Chrome is not open"
    assert "browser.nextTab refused: Chrome is not open" in caplog.text


async def test_action_log_never_holds_arguments(caplog):
    from types import SimpleNamespace

    from dpad.server.hub import Hub

    async def run(args, phase):
        pass
    hub = SimpleNamespace(win=SimpleNamespace(ACTIONS={"text.type": SimpleNamespace(run=run)}),
                          _guard=lambda what, call: Hub._guard(None, what, call))
    with caplog.at_level("INFO", logger="dpad"):
        assert await Hub.run_action(hub, "text.type", {"text": "my secret"}, "up") is None
    assert "text.type ok" in caplog.text and "secret" not in caplog.text


def test_socket_limit_fits_a_large_tab_list():
    from dpad.server import tabs
    assert main.WS_MAX >= 300 * (tabs.MAX_ICON + 4 * tabs.MAX_TITLE)


def test_editor_gets_output_device_names(tmp_path):
    from types import SimpleNamespace

    from fastapi.testclient import TestClient

    from dpad.server import tabs
    from dpad.server.app import create_app
    from dpad.server.store import LayoutStore
    from dpad import contract as C
    win = SimpleNamespace(PROVIDERS=[], OPS={}, ACTIONS={}, SETTERS={}, configure=lambda s: None, watch_apps=lambda a: None, watch_music=lambda t: None, release_all=lambda: None)
    app = create_app(win, tabs, port=7436, store=LayoutStore(tmp_path / "layout.json", tmp_path / "h"), pairing=Pairing(tmp_path / "t.json"))
    app.state.hub.state["audio.devices"] = [{"id": "{x}", "name": "Headphones", "active": True}]
    with TestClient(app, base_url="http://127.0.0.1:7436", client=("127.0.0.1", 5)) as c:
        spec = next(a for a in c.get("/api/actions").json() if a["id"] == "audio.output.set")
    assert spec["args"]["properties"]["device"]["options"] == [{"id": "{x}", "name": "Headphones"}]
