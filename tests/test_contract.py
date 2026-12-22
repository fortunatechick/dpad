import copy
import json

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from dpad import contract as C
from scripts.fake_host import sample

RAW = sample().model_dump()         # has every kind of tile


def bad(change):
    d = copy.deepcopy(RAW)
    change(d)
    with pytest.raises(ValidationError) as e:
        C.Layout.model_validate(d)
    errs = C.layout_errors(e.value)
    assert errs and all(x["msg"] for x in errs)
    return errs


def button(d, aid):
    return next(t for p in d["pages"] for t in p["tiles"] if (t["action"] or {}).get("id") == aid)


def test_sample_layout_round_trips():
    L = C.Layout.model_validate(RAW)
    folders = {t.options["page"] for p in L.pages for t in p.tiles if t.kind == "folder"}
    assert {p.id for p in L.pages if not p.nav} <= folders      # every page can be reached
    assert C.Layout.model_validate(L.model_dump()) == L
    assert {t.kind for p in L.pages for t in p.tiles} == set(C.TILE_OPTIONS)


def test_public_layout_hides_arguments():
    text = json.dumps(C.public_layout(C.Layout.model_validate(RAW)))
    for secret in ("WINDIR", "PRIVATE SNIPPET", "ctrl+", "settings\": {", "args", "example.com", "spotify:"):
        assert secret not in text


def test_layout_rejects_bad_edits():
    bad(lambda d: d["pages"][0]["tiles"][0].update(x=7))
    bad(lambda d: d["pages"][0]["tiles"][1].update(x=0))
    bad(lambda d: d["pages"][0]["tiles"][1].update(id="t1"))
    bad(lambda d: button(d, "system.lock")["action"].update(id="shell.run"))
    assert "Unknown key" in bad(lambda d: button(d, "key.shortcut")["action"].update(args={"keys": "ctrl+blah"}))[0]["msg"]
    bad(lambda d: button(d, "app.open")["action"].update(args={"kind": "path", "target": r"\\evil\x.exe"}))
    bad(lambda d: button(d, "app.open")["action"].update(args={"kind": "path", "target": r"C:\x.bat"}))
    bad(lambda d: button(d, "app.open")["action"].update(args={"kind": "url", "target": "file:///c:/x"}))
    step = {"action": {"id": "system.lock"}, "delayMs": 0}
    bad(lambda d: button(d, "macro.run")["action"].update(args={"steps": [step] * 21}))
    bad(lambda d: button(d, "macro.run")["action"].update(args={"steps": [{"action": {"id": "macro.run", "args": {"steps": [step]}}}]}))


def test_power_actions_always_confirm():
    tiles = {t.action.id: t for p in C.Layout.model_validate(RAW).pages for t in p.tiles if t.action}
    for a in ("system.sleep", "system.restart", "system.shutdown"):
        assert not tiles[a].confirm and C.needs_confirm(tiles[a])
    m = C.Tile(id="m", kind="button", x=0, y=0, action={"id": "macro.run", "args": {"steps": [{"action": {"id": "system.sleep"}}]}})
    assert C.needs_confirm(m)


def test_shortcuts():
    assert C.parse_shortcut("Ctrl+Shift+T") == (["ctrl", "shift"], "t")
    for s in ("", "ctrl+", "a+b", "ctrl+ctrl", "win+l", "ctrl+alt+del", "ctrl+foo"):
        with pytest.raises(ValueError):
            C.parse_shortcut(s)


def test_pad_messages():
    ok = C.PadMessage.validate_python
    ok({"t": "op", "op": "tab.activate", "args": {"tab": "chrome:12"}, "n": 1})
    for m in ({"t": "set", "key": "audio.volume", "value": 1.5}, {"t": "set", "key": "system.darkMode", "value": 1},
              {"t": "set", "key": "audio.volume", "value": float("nan")}, {"t": "op", "op": "run", "args": {}, "n": 1},
              {"t": "op", "op": "numpad.key", "args": {"key": "win"}, "n": 1}, {"t": "press", "tile": "t1", "phase": "up"},
              {"t": "press", "tile": "t1", "phase": "up", "n": 1, "action": {"id": "system.lock"}}, {"t": "zzz"}):
        with pytest.raises(ValidationError):
            ok(m)


def test_macros_cannot_hold_keys():
    step = {"action": {"id": "key.hold", "args": {"keys": "ctrl+win"}}}
    with pytest.raises(ValueError, match="cannot hold"):
        C.ActionRef(id="macro.run", args={"steps": [step]})


def test_catalog_is_json():
    assert len(json.loads(json.dumps(C.action_catalog()))) == len(C.ACTION_SPECS)


def test_fake_host_speaks_the_contract():
    from scripts import fake_host as F
    lock = next(i for i, t in F.tiles.items() if t.label == "Lock")
    sleep = next(i for i, t in F.tiles.items() if t.label == "Sleep")
    with TestClient(F.app) as c, c.websocket_connect("/ws/pad") as ws:
        ws.send_json({"t": "hello", "v": 1, "token": F.TOKEN})
        w = ws.receive_json()
        C.validate_patch(w["state"])

        def ack():
            while (m := ws.receive_json())["t"] != "ack":
                pass
            return m
        more = {"keyboard": {"key": "a", "mods": []}, "bluetooth": {"device": "a" * 12}, "wifi": {"network": "2" * 12}}
        for n, op in enumerate(C.OP_ARGS):
            music = next(i for i, t in F.tiles.items() if t.kind == "music")
            args = {"session": "a0", "value": .5, "muted": True, "device": "d2", "position": 5, "cmd": "next", "seconds": 5,
                    "key": "1", "tab": "chrome:2", "pinned": True, "browser": "brave", "playlist": "000000000001", "shuffle": True, "theme": "crt", "tile": "t7",
                    "icon": "star", "player": "spotify", "index": 0, **C.InterfaceSettings().model_dump(), "speed": 2, "scroll": 1, "smooth": 0, "mode": "on", "warmth": 0.5}
            if op == "music.favourite":
                args["tile"] = music
            ws.send_json({"t": "op", "op": op, "n": n, "args": {k: {**args, **more.get(op.split(".")[0], {})}[k] for k in C.OP_ARGS[op].model_fields}})
            assert ack()["ok"], op
        ws.send_json({"t": "press", "tile": lock, "phase": "up", "n": 90})
        assert ack()["err"]
        for expect in ({"ok": False, "confirm": True}, {"ok": True}):
            ws.send_json({"t": "press", "tile": sleep, "phase": "up", "n": 91})
            assert expect.items() <= ack().items()


def test_pad_choices_are_bounded():
    ok = lambda op, **a: C.PadMessage.validate_python({"t": "op", "op": op, "n": 1, "args": a})
    ok("settings.icon", tile="t7", icon=None)
    for op, a in (("settings.theme", {"theme": "Evil!"}), ("settings.icon", {"tile": "t7", "icon": "<svg>"}),
                  ("settings.trackpad", {"speed": 99}), ("music.show", {"playlist": "../x"}), ("music.control", {"cmd": "rm"})):
        with pytest.raises(ValidationError):
            ok(op, **a)


def test_custom_icon_replaces_the_logo_until_reset():
    t = C.Tile(id="a", kind="button", x=0, y=0, action={"id": "app.open", "args": {"target": "X"}}, onlyOpen=True)
    assert C.logo_key(t) and not C.logo_key(t.model_copy(update={"customIcon": "star"}))
    L = C.Layout(pages=[C.Page(id="p", name="P", tiles=[t.model_copy(update={"customIcon": "star"})])])
    pub = C.public_layout(L)
    assert pub["pages"][0]["tiles"][0]["icon"] == "star" and pub["pages"][0]["tiles"][0]["custom"] and pub["trackpad"]["speed"] == 1
    with pytest.raises(ValidationError):
        C.Tile(id="a", kind="button", x=0, y=0, action={"id": "system.lock"}, onlyOpen=True)


def test_default_layout_works_and_every_page_can_be_reached():
    from dpad import catalog
    L = catalog.default_layout()
    assert C.Layout.model_validate(L.model_dump()) == L and L.version == 3
    folders = {t.options["page"] for p in L.pages for t in p.tiles if t.kind == "folder"}
    assert {p.id for p in L.pages if not p.nav} <= folders


@pytest.mark.parametrize("target", ["C:\\x\\a.bat", "C:\\x\\a.bat.", "C:\\x\\a.bat ", "C:\\x\\a.cmd::$DATA", "C:\\x\\a.LNK", "C:\\x\\a.pyw", "C:\\x\\a.scr",
                                    "C:\\x\\a.reg", "\\\\server\\a.exe", "%NOT_SET%\\a.exe"])
def test_files_that_run_code_are_refused(target):
    with pytest.raises(ValueError):
        C.AppRef(kind="path", target=target)


def test_variables_fill_in_paths_but_never_links(monkeypatch):
    monkeypatch.setenv("DPAD_T", "C:\\Tools")
    assert C.AppRef(kind="path", target="%DPAD_T%\\a.exe").where() == "C:\\Tools\\a.exe"
    assert C.AppRef(kind="url", target="https://example.com/?a=%DPAD_T%").where() == "https://example.com/?a=%DPAD_T%"
