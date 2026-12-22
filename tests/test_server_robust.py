"""Old layouts, broken files, odd networks, firewall rules, hanging providers and the log."""
import asyncio
import json
import logging

import pytest

from dpad import contract as C
from dpad.server import config, hub as H, logs, net, status
from dpad.server.store import LayoutStore
from dpad.server.upgrade import upgrade
from test_host import Fake, no_tabs, store  # noqa: F401


def test_version_2_is_upgraded_on_disk_and_the_old_file_is_kept(tmp_path):
    old = {"version": 2, "theme": "ember", "settings": {"weather": {"name": "London", "lat": 51.5, "lon": -0.1}}, "pages": [{"id": "home", "name": "Home", "tiles": [
        {"id": "m", "kind": "music", "x": 0, "y": 0, "w": 4, "h": 4}, {"id": "s", "kind": "button", "x": 5, "y": 0, "customIcon": "star", "label": "Mine",
         "action": {"id": "text.type", "args": {"text": "hello"}}}]}]}
    (tmp_path / "layout.json").write_text(json.dumps(old))
    s = LayoutStore(tmp_path / "layout.json", tmp_path / "h")
    saved = json.loads((tmp_path / "layout.json").read_text())
    assert saved["version"] == 3 and s.layout.theme == "ember" and s.layout.settings.weather.name == "London"
    assert s.layout.pages[0].tiles[0].options["player"] == "apple-music" and s.layout.pages[0].tiles[1].customIcon == "star"
    assert json.loads(s.versions()[0].read_text("utf-8"))["version"] == 2
    assert upgrade(s.layout) is s.layout


def test_upgrade_keeps_tiles_that_do_not_fit_beside_the_keyboard():
    tiles = [{"id": "p", "kind": "trackpad", "x": 0, "y": 0, "w": 6, "h": 6}] + [
        {"id": f"b{i}", "kind": "button", "x": 6, "y": i, "label": f"My {i}", "action": {"id": "media.next"}} for i in range(6)]
    new = upgrade(C.Layout.model_validate({"version": 1, "pages": [{"id": "home", "name": "Home", "tiles": tiles}]}))
    ids = {t.id for p in new.pages for t in p.tiles}
    assert {t["id"] for t in tiles} <= ids and {"keyboard", "devices"} <= {t.kind for p in new.pages for t in p.tiles}


def test_nothing_usable_still_starts(tmp_path):
    (tmp_path / "layout.json").write_bytes(b"\xff\x00 not json")
    s = LayoutStore(tmp_path / "layout.json", tmp_path / "h")
    assert s.layout.pages and not s.first_run and "default layout" in s.notice
    kept = next(tmp_path.glob("layout.broken-*.json"))
    assert kept.read_bytes() == b"\xff\x00 not json" and kept.name in s.notice
    s.save(s.layout, burst=True)
    assert s.notice is None


def test_host_json(tmp_path, monkeypatch):
    monkeypatch.setenv("DPAD_CONFIG_DIR", str(tmp_path))
    assert config.load() == (C.HostConfig(), None)
    (tmp_path / "host.json").write_bytes(b'\xef\xbb\xbf{"port": 7500, "name": "study"}')
    assert config.load()[0] == C.HostConfig(port=7500, name="study")
    (tmp_path / "host.json").write_text('{"port": "x"}')
    assert config.load()[0].port == C.PORT and "port" in config.load()[1]


def test_real_adapters_come_before_vpns_and_virtual_machines():
    found = [("172.28.0.1", "vEthernet (WSL)"), ("10.8.0.2", "Office"), ("192.168.1.20", "Wi-Fi"), ("192.168.56.1", "VirtualBox Host-Only Network"),
             ("192.168.1.21", "Ethernet"), (net.HOTSPOT_IP, "Local Area Connection* 2")]
    got = net.rank(found, "10.8.0.2", {"Office": False, "Wi-Fi": True, "Ethernet": True})
    assert [a.ip for a in got[:3]] == ["192.168.1.20", "192.168.1.21", "10.8.0.2"] and [a.real for a in got] == [True] * 2 + [False] * 4
    assert net.rank(found, "192.168.1.21", {})[0].ip == "192.168.1.21"
    assert net.rank([("172.28.0.1", "vEthernet (LAN)"), ("172.29.0.1", "vEthernet (A)")], "172.29.0.1", {})[0].ip == "172.29.0.1"
    assert net.urls("study", 7500, ["192.168.1.20"]) == ["http://study.local:7500", "http://192.168.1.20:7500"]


def test_firewall_rules_are_judged_like_windows_does():
    app, other = "c:\\py\\pythonw.exe", "c:\\other.exe"
    rule = lambda action="Allow", more="|LPort=7420", profile="|Profile=Private", app=app: f"v2.31|Action={action}|Active=TRUE|Dir=In|Protocol=6{profile}{more}|App={app}|Name=x|"
    judge = lambda *rules: status.judge(list(rules), 7420, {app})
    assert judge(rule()) and judge(rule(more="")) and judge(rule(more="|LPort=80|LPort2_10=7000-8000")) and judge(rule(profile=""))
    assert not judge() and not judge(rule(more="|LPort=7421")) and not judge(rule(profile="|Profile=Public")) and not judge(rule(app=other))
    assert not judge(rule(), rule("Block", "")) and judge(rule(), rule("Block", profile="|Profile=Public")) and judge(rule(), rule("Block", app=other))
    assert not judge(rule().replace("Active=TRUE", "Active=FALSE")) and not judge(rule().replace("Dir=In", "Dir=Out"))


async def test_a_failing_or_hanging_provider_does_not_stop_the_others(store, monkeypatch):  # noqa: F811
    monkeypatch.setattr(H, "START_WAIT", 0.05)
    monkeypatch.setattr(H, "CALL_LIMIT", 0.05)

    class Bad:
        async def start(self, publish): raise RuntimeError
        async def stop(self): raise RuntimeError
        async def set_active(self, active): raise RuntimeError

    class Stuck(Bad):
        async def start(self, publish): await asyncio.sleep(60)
        async def stop(self): await asyncio.sleep(60)

    class Lazy(Bad):
        async def start(self, publish): ...
        async def set_active(self, active): await asyncio.sleep(60)
    fake = Fake()
    good = fake.PROVIDERS[0]
    fake.PROVIDERS = [Bad(), Stuck(), Lazy(), good]
    hub = H.Hub(store.layout, fake, no_tabs())
    await asyncio.wait_for(hub.start(), 2)
    hub.add_pad("x")
    await asyncio.wait_for(hub.settle(), 2)
    assert hub.state["audio.volume"] == 0.5 and good.active is True
    await asyncio.wait_for(hub.stop(), 2)


async def test_slow_checks_do_not_hold_the_page_up(monkeypatch):
    import threading
    monkeypatch.setattr(status, "PATIENCE", 0.05)
    gate, calls = threading.Event(), []

    def slow():
        calls.append(1)
        gate.wait(5)
        return True
    checks = status.Checks(7431, {"network": slow, "firewall": lambda: True, "folder": lambda: True})
    ok = lambda found: next(x["ok"] for x in found if x["id"] == "network")
    assert ok(await checks.list([], False)) is None and ok(await checks.list([], False)) is None and len(calls) == 1
    gate.set()
    await checks.running["network"]
    assert ok(await checks.list([], False)) is True


def test_the_log_keeps_going_while_another_program_reads_it(tmp_path):
    h = logs.LogFile(tmp_path / "Prüfung.log", maxBytes=200, backupCount=2, encoding="utf-8")
    say = lambda text: h.emit(logging.LogRecord("x", 20, "", 0, text, None, None))
    try:
        for i in range(12):
            say(f"line {i} " + "x" * 50)
        assert sorted(p.name for p in tmp_path.iterdir()) == ["Prüfung.log", "Prüfung.log.1", "Prüfung.log.2"]
        with open(h.baseFilename):
            for i in range(12):
                say(f"held {i} " + "x" * 50)
        assert "held 11" in (tmp_path / "Prüfung.log").read_text("utf-8") and (tmp_path / "Prüfung.log.2").exists()
    finally:
        h.close()


@pytest.mark.parametrize("folder", ["Прибор 测试", "Zoë's files"])
def test_folders_with_any_letters(tmp_path, monkeypatch, folder):
    monkeypatch.setenv("DPAD_CONFIG_DIR", str(tmp_path / folder))
    s = LayoutStore(config.layout_file(), tmp_path / folder / "history")
    s.save(s.layout)
    assert LayoutStore(config.layout_file(), tmp_path / folder / "history").layout == s.layout
