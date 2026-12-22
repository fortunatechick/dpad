import asyncio
import io
import logging
import subprocess
import sys
import threading
import time
from types import SimpleNamespace as NS

import pytest

from dpad import contract as C, win
from dpad.win import _win32, audio, base, caps, devices, keys, media, music, night, openapps, system, timers, weather, windows

ptr = sys.modules["dpad.win.pointer"]
APP = {"kind": "app", "target": "Test.App", "match": "nothing.exe"}
ARGS = {"audio.output.set": {"device": "d1"}, "browser.jumpTab": {"index": 3}, "app.open": APP,
        "key.shortcut": {"keys": "ctrl+shift+t", "focus": APP}, "text.type": {"text": "secret words"},
        "key.hold": {"keys": "ctrl+win"}, "app.close": {"match": "Test.exe"},
        **{f"audio.app.{x}": {"match": "Test.exe"} for x in ("volumeUp", "volumeDown", "mute.toggle")},
        "macro.run": {"steps": [{"action": {"id": "app.open", "args": APP}, "delayMs": 0},
                                {"action": {"id": "system.lock"}, "delayMs": 0}]}}
OP_ARGS = {"mixer.volume": {"session": "a", "value": .5}, "mixer.mute": {"session": "a", "muted": True},
           "audio.output": {"device": "d"}, "media.select": {"session": "s"}, "media.seek": {"position": 5},
           "media.control": {"cmd": "back10"}, "timer.start": {"seconds": 60}, "timer.add": {"seconds": 60},
           "numpad.key": {"key": "+"}, "keyboard.key": {"key": "a", "mods": ["ctrl"]}, "bluetooth.connect": {"device": "a" * 12},
           "bluetooth.disconnect": {"device": "a" * 12}, "wifi.connect": {"network": "a" * 12}, "music.show": {"playlist": "0" * 12},
           "music.play": {"playlist": "0" * 12, "shuffle": True}, "music.control": {"cmd": "shuffle"},
           "music.seek": {"position": 5}, "music.select": {"player": "auto"}}


@pytest.fixture(autouse=True)
def nothing_real(monkeypatch, caplog):
    """Any call that would change the laptop fails the test."""
    def boom(*a, **k):
        raise AssertionError("touched the real machine")
    for name in ("SendInput", "SetForegroundWindow", "ShowWindowAsync", "PostMessage", "LockWorkStation",
                 "SendMessageTimeout", "SetThreadExecutionState"):
        monkeypatch.setattr(_win32, name, boom)
    for name in ("_exit_windows", "_suspend", "_display_off", "_shutdown_privilege", "write_dark"):
        monkeypatch.setattr(system, name, boom)
    monkeypatch.setattr(windows, "_launch", boom)
    caplog.set_level(logging.DEBUG, "dpad.win")


def logged(caplog):
    return [r.message for r in caplog.records if r.message.startswith("DRY")]


# ---------------------------------------------------------------- registry
def test_exports_cover_the_contract():
    assert set(win.ACTIONS) == set(C.ACTION_SPECS)
    assert set(win.SETTERS) == set(C.SET_KEYS)
    assert set(win.OPS) == set(C.WIN_OPS)


@pytest.mark.parametrize("id", C.ACTION_SPECS)
async def test_every_action_dry_runs(id, caplog):
    args = C.ActionRef(id=id, args=ARGS.get(id, {})).args
    await win.ACTIONS[id].run(args, "down" if C.ACTION_SPECS[id].hold else "up")
    keys.release_all()
    assert logged(caplog)
    assert "secret" not in caplog.text


@pytest.mark.parametrize("op", C.WIN_OPS)
async def test_every_op_dry_runs(op, caplog):
    await win.OPS[op](C.OP_ARGS[op].model_validate(OP_ARGS.get(op, {})).model_dump())
    assert logged(caplog) or op.split(".")[0] in ("timer", "stopwatch", "pomodoro")


@pytest.mark.parametrize("key", C.SET_KEYS)
async def test_every_setter_dry_runs(key, caplog):
    await win.SETTERS[key](0.5)
    assert logged(caplog)


async def test_bad_arguments_are_a_readable_error():
    with pytest.raises(C.ActionError):
        await win.ACTIONS["audio.volumeUp"].run({"step": 9}, "down")


def test_import_touches_nothing():
    code = ("import sys, threading, dpad.win; bad = {'comtypes','pycaw','pythoncom','winrt','screen_brightness_control'}"
            " & set(sys.modules); assert not bad, bad; assert threading.active_count() == 1")
    subprocess.run([sys.executable, "-c", code], check=True, cwd=C.ROOT)


# ---------------------------------------------------------------- keys
async def test_browser_and_window_keys(caplog):
    for id, want in {"browser.reopenTab": "ctrl+shift+t", "browser.zoomIn": "ctrl+plus", "youtube.faster": "shift+period",
                     "desktop.close": "win+ctrl+f4", "screenshot.area": "win+shift+s"}.items():
        await win.ACTIONS[id].run({}, "up")
        assert logged(caplog)[-1] == f"DRY keys {want}"
    await win.ACTIONS["browser.jumpTab"].run({"index": 9}, "up")
    assert logged(caplog)[-1] == "DRY keys ctrl+9"


def test_shortcut_events(monkeypatch):
    sent = []
    monkeypatch.setattr(keys, "_raw", lambda e: sent.append(e) or len(e))
    keys.tap("ctrl+shift+left")
    assert [(vk, bool(f & keys.UP)) for vk, _, f in sent[0]] == [
        (0x11, False), (0x10, False), (0x25, False), (0x25, True), (0x10, True), (0x11, True)]
    assert sent[0][2][2] & keys.EXTENDED and len(sent) == 1 and not keys._held


def test_modifiers_are_released_when_windows_cuts_a_shortcut_short(monkeypatch):
    sent = []
    monkeypatch.setattr(keys, "_raw", lambda e: sent.append(e) or min(len(e), 2))
    with pytest.raises(C.ActionError):
        keys.tap("ctrl+shift+t")
    assert {(vk, f & keys.UP) for vk, _, f in sent[1]} == {(0x11, 2), (0x10, 2)}
    assert not keys._held


def test_text_events():
    e = keys.text_events("a😀\n")
    assert [x[1] for x in e[:2]] == [97, 97]
    assert [x[1] for x in e[2:6]] == [0xD83D, 0xDE00] * 2
    assert e[6][0] == 0x0D and not e[6][2] & keys.UNICODE


async def test_hold_stays_down_until_let_go(monkeypatch):
    sent = []
    monkeypatch.setattr(keys, "_raw", lambda ev: sent.extend((vk, bool(f & keys.UP)) for vk, _, f in ev) or len(ev))
    hold = win.ACTIONS["key.hold"]
    ctrl, w, c = 0xA2, C.KEYS["win"], C.KEYS["c"]
    start = time.monotonic()
    await hold.run({"keys": "ctrl+win"}, "down")
    assert sent == [(ctrl, False), (w, False)] and keys._held == {ctrl, w}
    await hold.run({"keys": "ctrl+win"}, "up")
    assert time.monotonic() - start >= keys.HOLD_MIN * 0.7      # long enough to be noticed
    assert sorted(sent[2:]) == sorted([(ctrl, True), (w, True)]) and not keys._held
    sent.clear()
    await hold.run({"keys": "ctrl+win"}, "down")
    keys.tap("ctrl+c")                       # another tile lets go first, so this is not Ctrl+Win+C
    assert (w, True) in sent[:4] and sent.index((w, True)) < sent.index((c, False)) and not keys._held


def test_logo_of_a_link_or_missing_app_is_none():
    assert win.get_logo(C.AppRef(kind="url", target="https://example.com")) is None
    assert win.get_logo(C.AppRef(target="No.Such.App")) is None
    assert win.get_logo(C.AppRef(kind="path", target="C:\\Windows\\explorer.exe")).startswith(b"\x89PNG")


async def test_typing_stops_when_the_window_changes(monkeypatch):
    monkeypatch.setenv("DPAD_DRY_RUN", "0")
    fronts, sent = iter([1, 1, 2]), []
    monkeypatch.setattr(_win32, "check_reachable", lambda *a: None)
    monkeypatch.setattr(_win32, "GetForegroundWindow", lambda: next(fronts))
    monkeypatch.setattr(keys, "_raw", lambda e: sent.append(e) or len(e))
    with pytest.raises(C.ActionError):
        await keys.type_text("x" * keys.CHUNK * 3)
    assert len(sent) == 2


async def test_nothing_is_sent_if_focus_fails(monkeypatch):
    monkeypatch.setenv("DPAD_DRY_RUN", "0")
    monkeypatch.setattr(_win32, "app_windows", lambda: [])
    with pytest.raises(C.ActionError, match="nothing is not open"):
        await win.ACTIONS["key.shortcut"].run({"keys": "ctrl+t", "focus": APP}, "up")
    with pytest.raises(C.ActionError, match="No browser"):
        monkeypatch.setattr(_win32, "GetForegroundWindow", lambda: None)
        await win.ACTIONS["browser.newTab"].run({}, "up")
    with pytest.raises(C.ActionError, match="YouTube"):
        await win.ACTIONS["youtube.captions"].run({}, "up")


async def test_auto_browser_is_the_most_recent(monkeypatch):
    monkeypatch.setenv("DPAD_DRY_RUN", "0")
    exe, got = {1: "code.exe", 2: "brave.exe", 3: "chrome.exe"}, []
    monkeypatch.setattr(_win32, "app_windows", lambda: [1, 2, 3])
    monkeypatch.setattr(_win32, "window_exe", exe.get)
    monkeypatch.setattr(_win32, "GetForegroundWindow", lambda: 1)

    async def activate(hwnd, name): got.append(hwnd)
    monkeypatch.setattr(windows, "activate", activate)
    await windows.focus_browser("auto")
    await windows.focus_browser("chrome")
    monkeypatch.setattr(_win32, "GetForegroundWindow", lambda: 3)
    await windows.focus_browser("auto")
    assert got == [2, 3]


async def test_macro_order_and_error(monkeypatch, caplog):
    slept = []

    async def sleep(s): slept.append(s)
    monkeypatch.setattr(windows.asyncio, "sleep", sleep)
    step = lambda id, ms, **a: {"action": {"id": id, "args": a}, "delayMs": ms}
    await win.ACTIONS["macro.run"].run({"steps": [step("key.shortcut", 0, keys="ctrl+a"), step("emoji.panel", 250)]}, "up")
    assert logged(caplog) == ["DRY keys ctrl+a", "DRY keys win+period"] and slept == [0.25]

    async def fail(a, phase): raise C.ActionError("no")
    monkeypatch.setitem(win.ACTIONS, "system.lock", NS(run=fail))
    with pytest.raises(C.ActionError, match="Step 2: no"):
        await win.ACTIONS["macro.run"].run({"steps": [step("emoji.panel", 0), step("system.lock", 0)]}, "up")


# ---------------------------------------------------------------- pointer
@pytest.fixture
def mouse(monkeypatch):
    sent = []
    monkeypatch.setattr(ptr, "_send", lambda *e: sent.extend(e))
    monkeypatch.setattr(ptr, "_prefs", ptr.TrackpadSettings(smooth=0))      # other tests may have changed it
    win.release_all()
    yield sent
    win.release_all()


def test_slow_moves_add_up(mouse):
    for _ in range(10):
        win.pointer("move", 0.3, 0, "left")
    assert sum(e[1] for e in mouse) == 3
    assert ptr.gain(60, 0) > 2


def test_drag_is_released(mouse):
    win.pointer("down", 0, 0, "left")
    win.pointer("down", 0, 0, "left")
    win.release_all()
    win.pointer("up", 0, 0, "left")
    assert [e[0] for e in mouse] == [0x2, 0x4]


def test_scroll_direction_and_right_click(mouse):
    win.pointer("scroll", 0, 40, "left")
    win.pointer("scroll", 40, 0, "left")
    win.pointer("click", 0, 0, "right")
    assert mouse == [(0x800, 0, 0, 120), (0x1000, 0, 0, -120), (0x8, 0, 0, 0), (0x10, 0, 0, 0)]


# ---------------------------------------------------------------- timers
@pytest.fixture
async def clock():
    c = NS(now=1000.0, got={})
    c.t = timers.Timers(lambda: c.now)
    await c.t.start(lambda p: c.got.update(C.validate_patch(p)))
    yield c
    await c.t.stop()


async def test_timer(clock):
    t, s = clock.t, lambda: clock.got["timer.state"]
    await t.timer_op("start", {"seconds": 60})
    assert s() == dict(status="running", duration=60, remaining=60, endsAt=1_060_000)
    clock.now += 20
    await t.timer_op("pause", {})
    clock.now += 500
    assert s()["remaining"] == 40 and s()["endsAt"] is None
    await t.timer_op("add", {"seconds": 60})
    await t.timer_op("resume", {})
    assert s()["endsAt"] == round((clock.now + 100) * 1000) and s()["duration"] == 120
    clock.now += 101
    t.tick()
    assert s()["status"] == "done" and s()["remaining"] == 0
    await t.timer_op("reset", {})
    assert s() == dict(status="idle", duration=120, remaining=120, endsAt=None)


async def test_timer_finishes_by_itself():
    done, got = asyncio.Event(), {}
    t = timers.Timers()

    def publish(p):
        got.update(p)
        if p.get("timer.state", {}).get("status") == "done":
            done.set()
    await t.start(publish)
    await t.timer_op("start", {"seconds": 0.02})
    await asyncio.wait_for(done.wait(), 2)
    await t.stop()


async def test_stopwatch(clock):
    t, s = clock.t, lambda: clock.got["stopwatch.state"]
    await t.stopwatch_op("start", {})
    clock.now += 5
    await t.stopwatch_op("pause", {})
    clock.now += 50
    await t.stopwatch_op("start", {})
    assert s()["elapsed"] == 5 and s()["startedAt"] == (clock.now - 5) * 1000
    await t.stopwatch_op("reset", {})
    assert s() == dict(status="idle", elapsed=0, startedAt=None)


async def test_pomodoro_cycle(clock):
    t, s = clock.t, lambda: clock.got["pomodoro.state"]
    t.configure(C.PomodoroSettings(work=10, rest=2, longRest=6, rounds=2))
    assert s()["remaining"] == 600 and s()["rounds"] == 2
    await t.pomodoro_op("start", {})
    seen = []
    for _ in range(4):
        seen.append((s()["phase"], s()["round"], s()["status"]))
        clock.now += s()["remaining"]
        t.tick()
    assert seen == [("work", 1, "running"), ("break", 1, "running"), ("work", 2, "running"), ("longBreak", 2, "running")]
    assert (s()["phase"], s()["round"], s()["status"]) == ("work", 1, "idle")
    await t.pomodoro_op("skip", {})
    assert s()["phase"] == "break" and s()["status"] == "idle" and s()["remaining"] == 120


# ---------------------------------------------------------------- weather
async def test_weather(monkeypatch):
    c, got, calls = NS(now=1e9), [], []

    async def fetch(place):
        calls.append(place.name)
        if place.name == "Down":
            raise OSError
        return {"current": {"temperature_2m": 21.5, "apparent_temperature": 20, "weather_code": 3, "is_day": 1},
                "daily": {"temperature_2m_max": [25], "temperature_2m_min": [12]}}
    w = weather.Weather(fetch, lambda: c.now)
    await w.start(lambda p: got.append(C.validate_patch(p)["weather.now"]))
    assert got == [None] and await w.refresh() == weather.FRESH and not calls
    w.configure(C.Place(name="Here", lat=1, lon=2))
    assert await w.refresh() == weather.FRESH and got[-1]["temp"] == 21.5 and got[-1]["ts"] == 10**12
    c.now += 60
    assert await w.refresh() == weather.FRESH - 60 and calls == ["Here"]
    c.now += weather.FRESH
    await w.refresh()
    assert calls == ["Here"] * 2
    w.configure(C.Place(name="Down", lat=1, lon=2))
    assert got[-1] is None and await w.refresh() == weather.RETRY
    await w.stop()


# ---------------------------------------------------------------- audio and brightness
def test_mixer_has_one_entry_per_app():
    got = audio.group_sessions([("system", "System sounds", 1, False), ("chrome.exe", "Chrome", .4, True),
                                ("chrome.exe", "Chrome", .7, False), ("vlc.exe", "VLC", 1, True)])
    assert [(a["id"], a["volume"], a["muted"]) for a in got] == [("chrome.exe", .7, False), ("vlc.exe", 1, True), ("system", 1, False)]
    C.validate_patch({"audio.sessions": got})


class Endpoint:
    def __init__(self, muted): self.muted, self.level = muted, 0.5
    def GetMute(self): return self.muted
    def SetMute(self, m, _): self.muted = m
    def GetMasterVolumeLevelScalar(self): return self.level
    def SetMasterVolumeLevelScalar(self, v, _): self.level = v


def test_mic_mute_covers_every_default_microphone():
    a, one, two = audio.Audio(), Endpoint(1), Endpoint(0)
    a.mics = [("1", one), ("2", two)]
    assert a._mic_muted() is False
    a._toggle_mic()
    assert (one.muted, two.muted) == (1, 1)
    a._toggle_mic()
    assert (one.muted, two.muted) == (0, 0)
    a.mics = []
    with pytest.raises(C.ActionError):
        a._toggle_mic()


def test_volume_up_unmutes_and_stops_at_full():
    a, ep = audio.Audio(), Endpoint(1)
    a.speaker, ep.level = ("d", ep), 0.99
    a._step(0.02)
    assert ep.level == 1.0 and ep.muted == 0


async def test_slow_monitor_gets_only_the_latest_brightness(monkeypatch):
    monkeypatch.setenv("DPAD_DRY_RUN", "0")
    b, wrote, gate, begun = system.Brightness(), [], threading.Event(), threading.Event()

    def write(v):
        wrote.append(v)
        begun.set()
        gate.wait(2)
    b._write = write
    b.worker.start()
    first = asyncio.create_task(b.set(0.1))
    await asyncio.to_thread(begun.wait, 2)
    for v in (0.2, 0.3, 0.4):
        await b.set(v)
    gate.set()
    await first
    await b.worker.stop()
    assert wrote == [0.1, 0.4]


# ---------------------------------------------------------------- media
def picture(mode, size=(900, 600)):
    from PIL import Image
    out = io.BytesIO()
    Image.new(mode, size).save(out, "PNG")
    return out.getvalue()


def test_artwork_is_shrunk_and_hashed():
    from PIL import Image
    h, data, mime = media.shrink(picture("RGB"))
    assert Image.open(io.BytesIO(data)).size == (400, 267) and mime == "image/jpeg" and len(h) == 32
    assert media.shrink(picture("RGB"))[0] == h
    assert media.shrink(picture("RGBA", (50, 50)))[2] == "image/png"


def fake_session(playing=True, pos=30.0, seekable=True, at=None):
    from datetime import datetime, timedelta as td, timezone
    calls = []

    def reply(name):
        async def go(*a):
            calls.append((name, *a))
            return True
        return go
    s = NS(calls=calls, get_playback_info=lambda: NS(
        playback_status=4 if playing else 5, playback_rate=None, is_shuffle_active=None, auto_repeat_mode=None,
        controls=NS(is_shuffle_enabled=False, is_repeat_enabled=False, is_playback_position_enabled=seekable,
                    is_next_enabled=True, is_previous_enabled=False)),
        get_timeline_properties=lambda: NS(position=td(seconds=pos), start_time=td(0), end_time=td(seconds=200),
                                           last_updated_time=datetime.fromtimestamp(at or 1e9, timezone.utc)))
    for n in ("try_pause", "try_play", "try_skip_next", "try_change_playback_position"):
        setattr(s, n + "_async", reply(n))
    return s


@pytest.fixture
def player(monkeypatch):
    monkeypatch.setattr(windows, "app_name", lambda a: a.title())
    m = media.Media(lambda: 1e9 + 10)
    m._soon = lambda *a: None

    def add(id, **kw):
        s = fake_session(**kw)
        m.sessions[id] = dict(s=s, title="T", artist="A", art=None, dirty=False, tokens=[])
        return s
    m.add = add
    return m


async def test_skip_counts_time_already_played(player):
    s = player.add("chrome")
    await player._command("skip", 10)
    assert s.calls == [("try_change_playback_position", 50 * 10**7)]
    await player._command("skip", 10)         # the app has not reported the first skip yet
    assert s.calls[-1][1] == 60 * 10**7
    await player._command("skip", 600)
    assert s.calls[-1][1] == 200 * 10**7


async def test_media_commands_and_picker(player):
    with pytest.raises(C.ActionError, match="Nothing"):
        await player._command("playPause")
    a, b = player.add("a"), player.add("b", playing=False, seekable=False)
    player.current = "a"
    await player._command("playPause")
    player._select("b")
    await player._command("playPause")
    assert a.calls == [("try_pause",)] and b.calls == [("try_play",)]
    for cmd in ("seek", "shuffle", "repeat"):
        with pytest.raises(C.ActionError, match="^B "):
            await player._command(cmd, 5)
    got = {}
    player.emit = got.update
    player._report()
    C.validate_patch(got)
    assert got["media.now"]["session"] == "b" and [s["selected"] for s in got["media.sessions"]] == [False, True]
    del player.sessions["b"]
    assert player.selected() == "a"


def test_steady_playback_is_not_resent():
    old = dict(playing=True, rate=1.0, position=10, ts=0, title="x")
    assert media.same_track(old, {**old, "position": 15.2, "ts": 5000})
    assert not media.same_track(old, {**old, "position": 40, "ts": 5000})
    assert not media.same_track(old, {**old, "title": "y"}) and not media.same_track(None, old)


# ---------------------------------------------------------------- trackpad feel, open apps, Apple Music
def test_trackpad_speed_and_smoothing_keep_the_distance(mouse):
    try:
        win.configure(C.Settings(trackpad={"speed": 2, "scroll": 2, "smooth": 0}))
        win.pointer("move", 1, 0, "left")
        raw = sum(e[1] for e in mouse)
        win.pointer("scroll", 0, 20, "left")
        assert raw == 2 and mouse[-1] == (0x800, 0, 0, 120)
        mouse.clear()
        win.configure(C.Settings(trackpad={"speed": 1, "scroll": 1, "smooth": 1}))
        time.sleep(0.2)
        win.pointer("move", 100, 0, "left")
        end = time.time() + 2
        while sum(e[1] for e in mouse) < 280 and time.time() < end:
            time.sleep(0.005)
        assert sum(e[1] for e in mouse) == 280 and len(mouse) > 5      # many small steps, nothing lost
        mouse.clear()
        win.pointer("move", 10, 0, "left")
        win.pointer("click", 0, 0, "left")
        assert [e[0] for e in mouse[-2:]] == [0x2, 0x4]                # never moves after the click
        n = len(mouse)
        time.sleep(0.05)
        assert len(mouse) == n
    finally:
        ptr.configure(C.TrackpadSettings(smooth=0))


def test_open_apps_by_exe_and_by_store_id(monkeypatch):
    monkeypatch.setattr(_win32, "app_windows", lambda: [1, 2])
    monkeypatch.setattr(_win32, "window_exe", {1: "chrome.exe", 2: "whatsapp.root.exe"}.get)
    monkeypatch.setattr(_win32, "app_pid", lambda h: h)
    monkeypatch.setattr(_win32, "process_aumid", {1: "", 2: "Whats!App"}.get)
    p = openapps.OpenApps()
    p.refs = {"a": C.AppRef(target="C", match="Chrome.exe"), "b": C.AppRef(target="Whats!App"),
              "c": C.AppRef(target="N", match="notion.exe")}
    assert p.read() == ["a", "b"]


def test_track_rows():
    assert music.track(["Song", "Artist", "Album", "", "3:14"]) == dict(title="Song", artist="Artist", time="3:14")
    assert music.track([]) == dict(title="", artist="", time="")


async def test_music_errors_are_readable_and_names_stay_out_of_the_log(monkeypatch, caplog):
    monkeypatch.delenv("DPAD_DRY_RUN", raising=False)
    monkeypatch.setattr(_win32, "app_windows", lambda: [])
    m = music.Music()
    m.worker.start()
    try:
        m.ids = {"0" * 12: "secret playlist"}
        with pytest.raises(C.ActionError, match="Open Apple Music first"):
            await m.run("show", m._open, "0" * 12)
        with pytest.raises(C.ActionError, match="no longer"):
            await m.run("show", m._open, "1" * 12)

        def broken():
            raise RuntimeError("secret playlist")
        with pytest.raises(C.ActionError, match="did not respond"):
            await m.run("show", broken)
        assert "secret" not in caplog.text
    finally:
        await m.worker.stop()


# ---------------------------------------------------------------- night light
def test_sunset_matches_published_times():
    from datetime import datetime, timezone as tz
    at = lambda *a: datetime(*a, tzinfo=tz.utc).timestamp()
    for lat, lon, now, rise, sets in (      # Open-Meteo, 22 December 2026
            (18.52, 73.857, at(2026, 12, 22, 7), at(2026, 12, 22, 1, 32), at(2026, 12, 22, 12, 33)),
            (51.509, -0.126, at(2026, 12, 22, 12), at(2026, 12, 22, 8, 4), at(2026, 12, 22, 15, 54)),
            (-33.868, 151.207, at(2026, 12, 22, 2), at(2026, 12, 21, 18, 41), at(2026, 12, 22, 9, 5))):
        got = night.sun(C.Place(name="x", lat=lat, lon=lon), now)
        assert abs(got[0] - rise) < 150 and abs(got[1] - sets) < 150


def test_evening_fades_in_and_out():
    here = C.Place(name="Here", lat=18.52, lon=73.857)
    first = night.evening(here, 1797900000)
    s, r = first["sunset"] / 1000, first["sunrise"] / 1000
    level = lambda t: night.evening(here, t)["level"]
    assert [level(s - 60), level(s + 900), level(s + 7200), level(r - 900), level(r + 60)] == [0, .5, 1, .5, 0]
    assert night.evening(here, s + 60)["sunset"] == first["sunset"] and night.evening(here, r + 60)["sunset"] > r * 1000
    for where in (None, here, C.Place(name="Pole", lat=90, lon=0)):
        C.validate_patch({"night.now": night.evening(where, s)})
    assert night.evening(None, s)["sunset"] and night.evening(C.Place(name="Pole", lat=90, lon=0), s)["sunset"] is None


async def test_night_follows_a_new_city():
    got = []
    n = night.Night(lambda: 1797900000)
    await n.start(got.append)
    n.configure(C.Place(name="Here", lat=18.52, lon=73.857))
    assert [g["night.now"]["place"] for g in got] == [None, "Here"]
    await n.stop()


def test_apple_music_volume_reaches_the_process_that_plays(monkeypatch):
    monkeypatch.setattr(_win32, "process_path", {1: r"C:\x\AppleMusic.exe", 2: r"C:\x\AMPLibraryAgent.exe"}.get)
    a, vols = audio.Audio(), {1: 1.0, 2: 1.0}

    def session(pid):
        return NS(SimpleAudioVolume=NS(SetMasterVolume=lambda v, _: vols.update({pid: v})))
    a.sessions = {pid: (session(pid), *a._app(pid)) for pid in vols}
    assert {s[1:] for s in a.sessions.values()} == {("applemusic.exe", "Apple Music")}
    a._app_volume("applemusic.exe", 0.3)
    assert vols == {1: 0.3, 2: 0.3}


# ---------------------------------------------------------------- keyboard and devices
async def test_keyboard_keys_and_the_two_windows_keeps(caplog):
    await win.OPS["keyboard.key"]({"key": "a", "mods": ["shift", "ctrl"]})
    await win.OPS["keyboard.key"]({"key": "win", "mods": []})
    assert logged(caplog) == ["DRY keys ctrl+shift+a", "DRY keys win"]
    for key, mods in (("l", ["win"]), ("delete", ["alt", "ctrl"])):
        with pytest.raises(C.ActionError):
            await win.OPS["keyboard.key"]({"key": key, "mods": mods})


def test_bluetooth_twins_become_one_entry():
    d = lambda name, on, kind="other": dict(id=name + kind, name=name, kind=kind, connected=on)
    out = devices.merge([d("Buds", False, "audio"), d("Phone", False, "phone"), d("Box", False, "audio")], [d("Buds", True), d("Mouse", False)])
    assert [(x["name"], x["kind"], x["connected"]) for x in out] == [
        ("Buds", "audio", True), ("Box", "audio", False), ("Mouse", "other", False), ("Phone", "phone", False)]
    assert devices.address_in("{2}.x#bthenum#{0000110b-0000-1000-8000-00805f9b34fb}_vid&1#7&1a&0&A1B2C3D4E5F6_c0000#x") == "a1b2c3d4e5f6"


def test_wifi_state_lists_saved_networks_once():
    read = dict(current=("Home", 83), saved={"Home": ("Home", 83, True), "Home 2": ("Home", 40, True), "Cafe": ("Cafe", 90, False)})
    s = devices.wifi_state(read)
    C.validate_patch({"wifi.now": s, "bluetooth.now": {"on": None, "devices": []}})
    assert s["name"] == "Home" and s["signal"] == .85 and [(n["name"], n["current"]) for n in s["networks"]] == [("Home", True), ("Cafe", False)]
    assert s["networks"][0]["id"] == devices.short_id("Home") and not devices.wifi_state(None)["on"]


async def test_connecting_a_speaker_moves_the_sound_there(monkeypatch):
    monkeypatch.setattr(devices, "dry", lambda what: False)
    p, asked = devices.Devices(), []
    p.paired = [dict(id="s", name="Box", kind="audio", address="a1")]
    state = lambda out: {"bluetooth.now": dict(on=True, devices=[dict(id="s", output=out)]), "wifi.now": {}}
    reads = iter([state(None), state(None), state("endpoint")])

    async def read():
        return next(reads)

    async def call(fn, *a):
        asked.append(a)

    async def do(what, fn, *a):
        asked.append(a)
    monkeypatch.setattr(p, "read", read)
    monkeypatch.setattr(p.worker, "call", call)
    monkeypatch.setattr(audio.provider, "do", do)
    await p.connect("s")
    assert asked == [(p.paired[0], devices.RECONNECT), ("endpoint",)]
    with pytest.raises(C.ActionError):
        await p.connect("gone")


async def test_joining_a_network(monkeypatch):
    monkeypatch.setattr(devices, "dry", lambda what: False)
    monkeypatch.setattr(devices, "CONNECT_WAIT", 0)
    p, joined = devices.Devices(), []
    p.wlan = NS(read=lambda: dict(current=("Home", 80), saved={"Home": ("Home", 80, True), "Cafe": ("Cafe", 60, True)}), connect=joined.append)

    async def call(fn, *a):
        return fn(*a)

    async def read():
        return {"wifi.now": devices.wifi_state(dict(current=((joined or ["Home"])[-1], 80), saved=p.wlan.read()["saved"]))}
    monkeypatch.setattr(p.worker, "call", call)
    monkeypatch.setattr(p, "read", read)
    await p.join(devices.short_id("Home"))
    assert not joined                       # already there
    await p.join(devices.short_id("Cafe"))
    assert joined == ["Cafe"]
    with pytest.raises(C.ActionError):
        await p.join(devices.short_id("Elsewhere"))


# ---------------------------------------------------------------- apps' own volume
def app_audio(*rows):
    """(process, volume, muted) per session, as Windows lists them."""
    a, made = audio.Audio(), []
    for n, (exe, volume, muted) in enumerate(rows):
        v = NS(volume=volume, muted=muted)
        v.GetMasterVolume, v.GetMute = (lambda v=v: v.volume), (lambda v=v: v.muted)
        v.SetMasterVolume, v.SetMute = (lambda x, _, v=v: setattr(v, "volume", x)), (lambda x, _, v=v: setattr(v, "muted", x))
        made.append(v)
        a.sessions[str(n)] = NS(SimpleAudioVolume=v), audio.app_id(exe), exe
    return a, made


def test_app_volume_covers_every_session_and_helper():
    a, (ui, helper, other) = app_audio(("TIDAL.exe", .9, 0), ("TIDALPlayer.exe", .5, 1), ("vlc.exe", .2, 0))
    a._app_step("tidal", .05)
    assert ui.volume == helper.volume == pytest.approx(.95) and not helper.muted and other.volume == .2
    a._app_step("TIDAL.exe", .25)
    assert helper.volume == 1
    a._app_toggle_mute("tidal.exe")
    assert (ui.muted, helper.muted, other.muted) == (1, 1, 0)
    a._app_toggle_mute("tidal.exe")
    assert (ui.muted, helper.muted) == (0, 0)
    with pytest.raises(C.ActionError, match="spotify is not playing"):
        a._app_step("Spotify.exe", .05)


def test_web_view_sound_belongs_to_the_app_that_hosts_it(monkeypatch):
    import psutil
    names = {1: "Chat.exe", 2: "msedgewebview2.exe", 3: "msedgewebview2.exe"}
    monkeypatch.setattr(_win32, "process_path", lambda pid: "C:\\x\\" + names[pid])
    proc = lambda pid: NS(pid=pid, name=lambda: names[pid])
    monkeypatch.setattr(psutil, "Process", lambda pid: NS(parents=lambda: [proc(2), proc(1)]))
    a = audio.Audio()
    assert a._app(3)[0] == "chat.exe"
    got = audio.group_sessions([("chat.exe", "Chat", 1, False)], a._exes)
    assert C.validate_patch({"audio.sessions": got})["audio.sessions"][0]["exe"] == "Chat.exe"


# ---------------------------------------------------------------- windows and browsers for real, on a pretend desktop
@pytest.fixture
def desktop(monkeypatch):
    monkeypatch.setenv("DPAD_DRY_RUN", "0")
    d = NS(front=1, exe={}, cls={}, path={}, title={}, sent=[], closed=[], pid={})
    monkeypatch.setattr(_win32, "GetForegroundWindow", lambda: d.front)
    monkeypatch.setattr(_win32, "app_windows", lambda: list(d.exe))
    monkeypatch.setattr(_win32, "window_exe", lambda h: d.exe.get(h, ""))
    monkeypatch.setattr(_win32, "window_class", lambda h: d.cls.get(h, "App"))
    monkeypatch.setattr(_win32, "window_title", lambda h: d.title.get(h, ""))
    monkeypatch.setattr(_win32, "app_pid", lambda h: d.pid.get(h, h))
    monkeypatch.setattr(_win32, "process_path", lambda pid: d.path.get(pid, ""))
    monkeypatch.setattr(_win32, "check_reachable", lambda *a: None)
    monkeypatch.setattr(_win32, "PostMessage", lambda h, msg, *a: d.closed.append((h, msg)) or 1)
    monkeypatch.setattr(keys, "tap", d.sent.append)

    async def activate(hwnd, name): d.front = hwnd
    monkeypatch.setattr(windows, "activate", activate)
    d.run = lambda id, **args: win.ACTIONS[id].run(args, "up")
    return d


async def test_close_window_never_reaches_the_desktop_or_the_shell(desktop, monkeypatch):
    for front, cls, exe in ((None, "", ""), (1, "Progman", "explorer.exe"), (1, "WorkerW", "explorer.exe"),
                            (1, "Shell_TrayWnd", "explorer.exe"), (1, "Windows.UI.Core.CoreWindow", "searchapp.exe")):
        desktop.front, desktop.cls, desktop.exe = front, {1: cls}, {1: exe}
        with pytest.raises(C.ActionError, match="No window"):
            await desktop.run("window.close")
    assert not desktop.sent
    desktop.cls, desktop.exe = {1: "CabinetWClass"}, {1: "explorer.exe"}      # a folder window is fine
    await desktop.run("window.close")
    monkeypatch.setattr(caps, "displays", lambda: 1)
    with pytest.raises(C.ActionError, match="one display"):
        await desktop.run("window.nextMonitor")
    monkeypatch.setattr(caps, "displays", lambda: 2)
    await desktop.run("window.nextMonitor")
    assert desktop.sent == ["alt+f4", "win+shift+right"]


async def test_close_app_asks_its_windows_only(desktop):
    import os
    desktop.exe = {1: "notes.exe", 2: "other.exe", 3: "notes.exe", 4: "python.exe"}
    desktop.pid = {4: os.getpid()}
    await desktop.run("app.close", match="Notes.exe")
    assert desktop.closed == [(1, 0x10), (3, 0x10)]
    for match, why in (("explorer.exe", "part of Windows"), ("LSASS", "part of Windows"), ("python.exe", "itself"), ("gone.exe", "not open")):
        with pytest.raises(C.ActionError, match=why):
            await desktop.run("app.close", match=match)
    assert len(desktop.closed) == 2


async def test_every_browser_is_known_and_gets_its_own_keys(desktop):
    assert set(windows.BROWSERS) == set(C.BROWSERS)
    desktop.exe = {1: "code.exe", 2: "firefox.exe", 3: "msedge.exe", 4: "vivaldi.exe", 5: "opera.exe", 6: "arc.exe", 7: "chrome.exe"}
    desktop.path = {7: "C:\\x\\Chromium\\Application\\chrome.exe"}
    for browser, front, key in (("auto", 2, "ctrl+pagedown"), ("edge", 3, "ctrl+tab"), ("vivaldi", 4, "ctrl+pagedown"),
                                ("opera", 5, "ctrl+tab"), ("auto", 5, "ctrl+tab"), ("chromium", 6, "ctrl+tab")):
        await desktop.run("browser.nextTab", browser=browser)
        assert (desktop.front, desktop.sent[-1]) == (front, key)
    with pytest.raises(C.ActionError, match="Chrome is not open"):      # Chromium keeps Chrome's file name
        await desktop.run("browser.newTab", browser="chrome")
    desktop.front, desktop.title = 2, {2: "Ein Video - YouTube \u2014 Mozilla Firefox"}
    await desktop.run("youtube.captions")
    assert desktop.sent[-1] == "c"


def test_front_app_is_a_process_name_even_for_store_apps(monkeypatch):
    f, now = openapps.Focus(), NS(hwnd=1, exe="Spotify.exe", shell=False)
    monkeypatch.setattr(_win32, "GetForegroundWindow", lambda: now.hwnd)
    monkeypatch.setattr(_win32, "app_pid", lambda h: h)
    monkeypatch.setattr(_win32, "process_exe", lambda pid: now.exe)
    monkeypatch.setattr(_win32, "is_shell", lambda h: now.shell)
    assert f.read() == "Spotify.exe"
    now.hwnd, now.exe = 2, "ApplicationFrameHost.exe"       # the frame is up, the app is not inside it yet
    assert f.read() == "Spotify.exe"
    now.exe = "WhatsApp.exe"
    assert f.read() == "WhatsApp.exe"
    now.hwnd = None
    assert f.read() == "WhatsApp.exe"
    now.hwnd, now.shell = 3, True
    assert f.read() is None


# ---------------------------------------------------------------- opening, power, layouts
def test_launch_refuses_command_lines_and_missing_apps(monkeypatch):
    import os
    monkeypatch.undo()                       # the real _launch, but nothing may start
    def boom(*a, **k): raise AssertionError("opened something")
    monkeypatch.setattr(os, "startfile", boom)
    monkeypatch.setattr(subprocess, "Popen", boom)
    for ref, why in ((dict(kind="path", target="%WINDIR%\\System32\\cmd.exe", args=["/c", "x"]), "commands"),
                     (dict(kind="path", target="C:\\No\\such.exe"), "such was not found"),
                     (dict(target="Maker.TheApp_1a2b!App"), "TheApp is not installed")):
        with pytest.raises(C.ActionError, match=why):
            windows._launch(C.AppRef(**ref))
    err = OSError(22, "x", "secret path", 740)
    assert "administrator" in windows._why(err, C.AppRef(kind="path", target="C:\\a\\Tool.exe"))


async def test_hibernate_says_when_it_is_off(monkeypatch):
    monkeypatch.setenv("DPAD_DRY_RUN", "0")
    monkeypatch.setattr(caps, "can_hibernate", lambda: False)
    with pytest.raises(C.ActionError, match="turned off"):
        await win.ACTIONS["system.hibernate"].run({}, "up")


def test_a_layout_without_a_plus_key_uses_the_number_pad(monkeypatch):
    sent = []
    monkeypatch.setattr(keys, "_raw", lambda e: sent.extend(e) or len(e))
    monkeypatch.setattr(_win32, "MapVirtualKey", lambda vk, kind, layout: 0 if vk == C.KEYS["plus"] else 1)
    keys.tap("ctrl+plus")
    assert C.KEYS["numadd"] in {e[0] for e in sent} and C.KEYS["plus"] not in {e[0] for e in sent}


# ---------------------------------------------------------------- errors, and PCs that lack something
async def test_a_failing_reader_slows_down_and_recovers(monkeypatch, caplog):
    waits, real = [], asyncio.sleep

    async def sleep(s):
        waits.append(s)
        await real(0)
    monkeypatch.setattr(base.asyncio, "sleep", sleep)

    class P(base.Poller):
        EVERY, n = 2.0, 0

        async def poll(self):
            self.n += 1
            if self.n < 9:
                raise OSError("secret name")
    p = P()
    await p.set_active(True)
    while len(waits) < 10:
        await real(0)
    await p.stop()
    assert waits[:10] == [4, 8, 16, 32, 60, 60, 60, 60, 2, 2]
    assert "secret" not in caplog.text and len(caplog.records) == 1


def test_windows_10_without_the_optional_packages():
    """Importing works, every provider of this package starts, and what is left still answers."""
    code = """
import asyncio, sys
class Block:
    def find_spec(self, name, path=None, target=None):
        if name.split('.')[0] in ('winrt','comtypes','pycaw','screen_brightness_control','psutil','PIL','httpx','win32api','win32com','pythoncom'):
            raise ModuleNotFoundError(name, name=name)
sys.meta_path.insert(0, Block())
from dpad import contract as C, win
from dpad.win import caps, media, music
caps.build = lambda: 17763
assert caps.supported() and not caps.windows_11() and not caps.light_taskbar() and not any(caps.features().values())
async def main():
    state = {}
    mine = [p for p in win.PROVIDERS if type(p).__module__ not in (media.__name__, music.__name__)]
    for p in mine: await p.start(lambda x: state.update(C.validate_patch(x)))
    for p in mine: await p.set_active(True)
    await asyncio.sleep(0.6)
    try: await win.audio.provider.do('x', win.audio.provider._open)
    except C.ActionError as e: assert 'missing' in str(e), e
    else: raise AssertionError
    for p in mine: await p.stop()
    assert state['audio.devices'] == [] and state['bluetooth.now']['on'] is None and state['stats.battery'] is None, state
    assert {'night.now', 'timer.state', 'wifi.now', 'system.darkMode', 'apps.open', 'app.focused'} <= set(state)
asyncio.run(main())
"""
    done = subprocess.run([sys.executable, "-c", code], cwd=C.ROOT, env={**__import__("os").environ, "DPAD_DRY_RUN": ""},
                          capture_output=True, text=True, timeout=50)
    assert done.returncode == 0, done.stderr[-2000:]
    assert "Traceback" not in done.stderr
