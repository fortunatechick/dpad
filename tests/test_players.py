"""Every kind of music player with fakes. Nothing here plays, opens or messages a real app."""
import json
import logging
import struct
import sys
import threading
from datetime import datetime, timedelta as td, timezone
from types import SimpleNamespace as NS

import pytest

from dpad import contract as C
from dpad.win import _win32, keys, media, music, windows
from dpad.win.players import BY_ID, KNOWN, display_name, identify, local, slug
from dpad.win.players.base import Player
from dpad.win.players.itunes import ITunes

SECRET = "Quiet Harbour"      # a made-up title that must never reach the log
RUNNING = music.running


@pytest.fixture(autouse=True)
def nothing_real(monkeypatch, caplog, tmp_path):
    def boom(*a, **k):
        raise AssertionError("touched the real machine")
    for name in ("SendInput", "SetForegroundWindow", "ShowWindowAsync", "PostMessage"):
        monkeypatch.setattr(_win32, name, boom)
    monkeypatch.setattr(local, "ask_window", boom)
    monkeypatch.setattr(local, "_find", lambda *a: None)
    monkeypatch.setattr(local.subprocess, "Popen", boom)
    monkeypatch.setattr(windows, "_launch", boom)
    monkeypatch.setattr(_win32, "app_windows", lambda: [])
    monkeypatch.setattr(_win32, "check_reachable", lambda *a: None)
    monkeypatch.setattr(windows, "app_name", lambda a: a)
    monkeypatch.setattr(windows, "list_apps", lambda: [])
    monkeypatch.setattr(music, "running", dict)
    monkeypatch.setenv("DPAD_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("DPAD_DRY_RUN", raising=False)
    caplog.set_level(logging.DEBUG, "dpad.win")
    yield
    assert SECRET not in caplog.text


# ---------------------------------------------------------------- recognising
@pytest.mark.parametrize("app, id", [
    ("Spotify.exe", "spotify"), ("SpotifyAB.SpotifyMusic_zpdnekdrzrea0!Spotify", "spotify"),
    ("AppleInc.AppleMusicWin_nzyj5cx40ttqa!App", "apple-music"), ("AppleInc.iTunes_nzyj5cx40ttqa!iTunes", "itunes"),
    ("com.github.th-ch.youtube-music", "youtube-music"), ("electron.app.YouTube Music", "youtube-music"),
    ("com.squirrel.TIDAL.TIDAL", "tidal"), ("com.deezer.deezer-desktop", "deezer"), ("Amazon Music.exe", "amazon-music"),
    ("com.squirrel.Qobuz.Qobuz", "qobuz"), ("soundcloud.com-1234_abc!App", "soundcloud"), ("foobar2000.exe", "foobar2000"),
    ("MusicBee.exe", "musicbee"), ("AIMP.exe", "aimp"), ("Winamp.exe", "winamp"), ("wacup.exe", "winamp"),
    (r"{6D809377-6AF0-444B-8957-A3773F02200E}\VideoLAN\VLC\vlc.exe", "vlc"), ("Microsoft.Windows.MediaPlayer32", "windows-media-player"),
    ("Microsoft.ZuneMusic_8wekyb3d8bbwe!Microsoft.ZuneMusic", "media-player"), ("tv.plex.plexamp", "plexamp"),
    ("MediaMonkey.exe", "mediamonkey"), ("electron.app.Cider", "cider"), ("PandoraMediaInc.29680B314EFC2_n619g4d5j0fnw!App", "pandora"),
    ("Chrome", None), ("MSEdge", None), ("Some.Radio_123!App", None)])
def test_store_and_desktop_versions_are_recognised(app, id):
    p = identify(app)
    assert (p and p.id) == id


def test_registry_and_names():
    assert len({p.id for p in KNOWN}) == len(KNOWN) == 20
    assert {p.id for p in KNOWN if p.library} == {"apple-music", "itunes"}
    assert [display_name(a) for a in ("Chrome", "MSEdge", "308046B0AF4A39CB", "electron.app.Radio")] == [
        "Google Chrome", "Microsoft Edge", "Firefox", "Radio"]
    assert display_name("Chrome._crx_abc", lambda a: "YouTube Music") == "YouTube Music"       # a web app in its own window
    assert slug("Google Chrome") == "google-chrome" and slug("Spotify") == "spotify-app" and slug("auto") == "auto-app"
    assert slug("ラジオ").startswith("app-") and len(slug("x" * 90)) <= 40


def test_start_menu_entries():
    apps = [C.AppInfo(name="VLC media player", target=r"{6D80}\VideoLAN\VLC\vlc.exe"),
            C.AppInfo(name="YouTube Music", target="Chrome._crx_abc"), C.AppInfo(name="Notepad", target="notepad")]
    assert {k: v.name for k, v in music.read_apps(apps).items()} == {"vlc": "VLC media player", "youtube-music": "YouTube Music"}


def test_open_players(monkeypatch):
    import psutil
    names = ["Spotify.exe", "AppleMusic.exe", "notepad.exe"]
    monkeypatch.setattr(psutil, "process_iter", lambda attrs: [NS(info={"name": n}, pid=i) for i, n in enumerate(names)])
    assert RUNNING() == {"spotify": ("Spotify.exe", 0)}          # Apple Music's process outlives its window


# ---------------------------------------------------------------- media sessions
class FakeSession:
    def __init__(self, app, title=SECRET, playing=True, pos=30.0, end=200.0, at=1e9, stop=False):
        self.source_app_user_model_id, self.title, self.playing, self.pos, self.end, self.at = app, title, playing, pos, end, at
        self.controls = NS(is_shuffle_enabled=False, is_repeat_enabled=False, is_playback_position_enabled=True,
                           is_next_enabled=True, is_previous_enabled=True, is_stop_enabled=stop)
        self.calls = []

    def get_playback_info(self):
        return NS(playback_status=4 if self.playing else 5, playback_rate=None, is_shuffle_active=False, auto_repeat_mode=0,
                  controls=self.controls)

    def get_timeline_properties(self):
        at = datetime(1601, 1, 1, tzinfo=timezone.utc) if self.at is None else datetime.fromtimestamp(self.at, timezone.utc)
        return NS(position=td(seconds=self.pos), start_time=td(0), end_time=td(seconds=self.end), last_updated_time=at)

    async def try_get_media_properties_async(self):
        if self.title is None:
            raise RuntimeError(SECRET)
        return NS(title=self.title, artist="", album_artist="", thumbnail=None)

    def __getattr__(self, name):
        if name.startswith(("add_", "remove_")):
            return lambda *a: name
        if name.startswith("try_"):
            async def call(*a):
                self.calls.append(name)
                return True
            return call
        raise AttributeError(name)


@pytest.fixture
def sessions():
    """A media provider whose manager lists whatever is in .live."""
    clock = NS(now=1e9 + 10)
    m = media.Media(lambda: clock.now)
    m.live, m.got, m.time, m._soon = [], {}, clock, lambda *a: None
    m.manager = NS(get_sessions=lambda: m.live, get_current_session=lambda: m.live[0] if m.live else None)
    m.emit = m.got.update
    return m


async def test_sessions_come_and_go_and_keep_their_ids(sessions):
    a, b = FakeSession("Chrome"), FakeSession("Chrome", playing=False)
    sessions.live = [a, b]
    await sessions._refresh()
    sessions._select("Chrome#2")
    sessions.live = [b]
    await sessions._refresh()
    assert [s["id"] for s in sessions.got["media.sessions"]] == ["Chrome#2"]       # still the one that was picked
    assert sessions.got["media.now"]["app"] == "Google Chrome"
    sessions.live = [b, FakeSession("Spotify.exe", title=None)]                    # one that cannot be read hides nothing
    await sessions._refresh()
    assert [s["app"] for s in sessions.got["media.sessions"]] == ["Google Chrome", "Spotify"]
    C.validate_patch(sessions.got)
    sessions.live = []
    await sessions._refresh()
    assert sessions.got["media.now"] is None and sessions.got["media.sessions"] == []


@pytest.mark.parametrize("end", [0.0, -1.0, 9e8])
async def test_live_radio_has_no_length(sessions, end):
    sessions.live = [FakeSession("Chrome", end=end)]
    await sessions._refresh()
    now = sessions.got["media.now"]
    assert now["duration"] == 0 and not now["canSeek"] and now["art"] is None


async def test_a_missing_or_future_timestamp_counts_from_when_it_was_first_seen(sessions):
    s = FakeSession("Chrome")
    sessions.live = [s]
    for at in (None, 1e9 + 9999):
        s.at, s.pos = at, s.pos + 50
        await sessions._refresh()
        first = sessions.got["media.now"]
        assert first["ts"] == sessions.time.now * 1000
        sessions.time.now += 7
        assert sessions._snapshot("Chrome")["ts"] == first["ts"]


async def test_stop_falls_back_to_pause(sessions):
    a, b = FakeSession("a", stop=True), FakeSession("b")
    sessions.live = [a, b]
    await sessions._refresh()
    await sessions._command("stop")
    await sessions._command("stop", session="b")
    assert a.calls == ["try_stop_async"] and b.calls == ["try_pause_async"]


async def test_windows_refusing_clears_the_pad(sessions):
    sessions.live = [FakeSession("Chrome")]
    await sessions._refresh()

    def broken():
        raise OSError(SECRET)
    sessions.manager.get_sessions = broken
    await sessions._refresh()
    assert sessions.got["media.now"] is None and sessions.manager is None


async def test_without_the_media_package_nothing_crashes(monkeypatch):
    monkeypatch.setitem(sys.modules, "winrt.windows.media.control", None)
    m, got = media.Media(), {}
    await m.start(got.update)
    try:
        assert got["media.sessions"] == [] and m.scheduled is None       # off, and not retried
        with pytest.raises(C.ActionError, match="Nothing"):
            await m.command("playPause")
    finally:
        await m.stop()


# ---------------------------------------------------------------- choosing
def shot(app, playing=True, **kw):
    return {**dict(session=app, app=display_name(app), title=SECRET, artist="", art=None, playing=playing, position=1.0, duration=9.0,
                   rate=1.0, ts=0, shuffle=None, repeat=None, canSeek=False, canNext=True, canPrevious=True), **kw}


@pytest.fixture
async def hub(monkeypatch):
    """A started provider; .state is what a pad would see, checked against the contract."""
    h = music.Hub()
    h.state, h.sent = {}, []

    async def command(cmd, value=0, session=None):
        h.sent.append((session, cmd, value))
    monkeypatch.setattr(music.media, "command", command)
    await h.start(lambda p: h.state.update(C.validate_patch(p)))
    h.hear = lambda *shots: h._sessions([music.Session(s["session"], s["session"], s) for s in shots])
    h.install = lambda *ids: h.apps.update({i: C.AppInfo(name=BY_ID[i].name, target=BY_ID[i].exes[0]) for i in ids})
    while h._tasks:                      # its first look around
        await next(iter(h._tasks))
        await music.asyncio.sleep(0)
    yield h
    await h.stop()


async def test_auto_follows_what_plays(hub):
    assert hub.state["music.library"]["player"] is None and hub.selected() is None
    hub.install("vlc", "deezer")
    hub.hear()
    assert hub.selected() == "deezer"                                  # nothing used yet: an installed one
    hub.hear(shot("Chrome", playing=False))
    assert hub.selected() == "google-chrome"                           # one that is open
    hub.hear(shot("Chrome"), shot("Spotify.exe"))
    assert hub.selected() == "spotify"                                 # music before a browser
    hub.hear(shot("Chrome"), shot("Spotify.exe", playing=False))
    assert hub.selected() == "google-chrome" and hub.state["music.now"]["app"] == "Google Chrome"
    hub.hear(shot("Spotify.exe", playing=False), shot("Chrome", playing=False))
    assert hub.selected() == "google-chrome"                           # the last one heard
    hub.hear(shot("Spotify.exe", playing=False))
    assert hub.selected() == "spotify"
    row = hub.state["music.players"][0]
    assert row["id"] == "spotify" and row["open"] and not row["library"]


async def test_a_choice_is_remembered_and_wins(hub, tmp_path, monkeypatch):
    monkeypatch.setattr(music, "provider", hub)
    tiles = lambda *ids: [C.Tile(id=f"m{n}", kind="music", x=0, y=0, options={"player": i}) for n, i in enumerate(ids)]
    music.watch(tiles("deezer", "auto"))
    hub.hear(shot("Spotify.exe"))
    assert hub.selected() == "deezer" and hub.state["music.now"] is None
    await music.OPS["music.select"]({"player": "vlc"})
    music.watch(tiles("deezer"))                                       # the same layout again changes nothing
    assert hub.state["music.library"]["player"] == "vlc"
    assert "vlc" in [p["id"] for p in hub.state["music.players"]]      # shown although it is not installed
    again = music.Hub()
    again._load()
    assert again.selected() == "vlc" and SECRET not in (tmp_path / "music.json").read_text()
    music.watch(tiles("tidal", "deezer"))                              # two that differ: automatic
    assert hub.wanted() == "auto" and hub.selected() == "spotify"
    with pytest.raises(C.ActionError):
        await music.OPS["music.select"]({"player": "gone-app"})
    (tmp_path / "music.json").write_text("[broken")
    music.Hub()._load()
    (tmp_path / "music.json").write_text(json.dumps({"player": "../x"}))
    again._load()
    assert again.choice is None


async def test_commands_go_to_the_selected_player(hub):
    hub.hear(shot("Spotify.exe", canSeek=True, shuffle=False), shot("Chrome"))
    for cmd in ("playPause", "next", "seek", "shuffle"):
        await hub.control(cmd, 5)
    assert [s[:2] for s in hub.sent] == [("Spotify.exe", c) for c in ("playPause", "next", "seek", "shuffle")]
    hub.choice = "google-chrome"
    with pytest.raises(C.ActionError, match="^Google Chrome does not allow seeking"):
        await hub.control("seek", 5)
    with pytest.raises(C.ActionError, match="Add favourites"):
        await hub.playlist("show", "0" * 12)
    hub.choice = "tidal"
    with pytest.raises(C.ActionError, match="Open TIDAL first"):
        await hub.control("next")
    with pytest.raises(C.ActionError, match="not installed"):
        await hub.launch()


async def test_launch_and_logo(hub, monkeypatch):
    opened = []

    async def open_app(ref):
        opened.append(ref)
    monkeypatch.setattr(windows, "open_app", open_app)
    hub.install("spotify")
    hub.hear()
    await hub.launch()
    assert opened == [C.AppRef(target="spotify.exe", match="spotify.exe")]
    assert hub.logos[hub.state["music.players"][0]["logo"]].target == "spotify.exe"
    hub.apps["youtube-music"] = C.AppInfo(name="YouTube Music", target="Chrome._crx_abc")
    hub.choice = "youtube-music"
    await hub.launch()
    assert opened[-1].match is None                                    # it runs inside a browser: do not just focus that


async def test_library_failure_leaves_control_alone(hub, monkeypatch):
    def broken(self):
        raise RuntimeError(SECRET)
    monkeypatch.setattr(music.AppleMusic, "_check", broken)
    monkeypatch.setattr(music, "running", lambda: {"apple-music": ("AppleMusic.exe", 0)})
    app = "AppleInc.AppleMusicWin_nzyj5cx40ttqa!App"
    hub.hear(shot(app))
    await hub._look()
    assert hub.state["music.library"]["open"] and hub.state["music.library"]["player"] == "apple-music"
    await hub.control("playPause")
    assert hub.sent == [(app, "playPause", 0)]
    with pytest.raises(C.ActionError, match="Open Apple Music first"):
        await hub.control("shuffle")                                   # its own button, not the session's


async def test_player_without_a_session(hub, monkeypatch):
    done = []
    monkeypatch.setattr(music, "running", lambda: {"winamp": ("winamp.exe", 0)})
    monkeypatch.setattr(local.Winamp, "_read", lambda self: dict(title=SECRET, artist="", playing=True, position=5, duration=60, canSeek=True))
    monkeypatch.setattr(local.Winamp, "_control", lambda self, cmd, value=0: done.append((cmd, value)))
    await hub._look()
    assert hub.selected() == "winamp" and hub.state["music.now"]["duration"] == 60
    await hub.control("seek", 12)
    assert await hub._media_key("stop") and done == [("seek", 12), ("stop", 0)]


async def test_a_hung_app_costs_one_thread():
    p, free = Player("x", "X"), threading.Event()
    p.patience = 0.1
    with pytest.raises(C.ActionError, match="X did not respond"):
        await p.run("show", free.wait, 5)
    p.patience = 5
    assert await p.ask(lambda: 7) == 7
    free.set()
    await p.stop()


# ---------------------------------------------------------------- players with their own way
def make(id, kind=local.Window):
    return kind(id, BY_ID[id].name, BY_ID[id].exes)


def test_window_players(monkeypatch):
    sent = []
    title = {1: f"{SECRET}.flac - VLC media player", 2: f"The Band - [Album #01] {SECRET}  [foobar2000]", 3: f"{SECRET} - MusicBee"}
    exe = {1: "vlc.exe", 2: "foobar2000.exe", 3: "musicbee.exe"}
    monkeypatch.setattr(_win32, "app_windows", lambda: list(title))
    monkeypatch.setattr(_win32, "window_title", title.get)
    monkeypatch.setattr(_win32, "window_exe", exe.get)
    monkeypatch.setattr(_win32, "PostMessage", lambda *a: sent.append(a))
    monkeypatch.setattr(local, "sounding", lambda exes: "vlc.exe" in exes)
    assert make("vlc")._read() == dict(title=f"{SECRET}.flac", artist="", playing=True)
    assert make("foobar2000", local.Foobar)._read() == dict(title=SECRET, artist="The Band", playing=False)
    assert make("musicbee")._read()["title"] == SECRET
    make("vlc")._control("next")
    assert sent == [(1, 0x319, 1, 11 << 16)]
    with pytest.raises(C.ActionError):
        make("vlc")._control("shuffle")
    title[1] = "VLC media player"
    assert make("vlc")._read() is None
    title.clear()
    monkeypatch.setattr(keys, "tap", lambda k: sent.append(k))         # in the tray: the keyboard's media key
    make("windows-media-player")._control("playPause")
    assert sent[-1] == "playpause"


def test_foobar_uses_its_switches(monkeypatch):
    ran = []
    monkeypatch.setattr(local.subprocess, "Popen", lambda args, **k: ran.append(args))
    f = make("foobar2000", local.Foobar)
    f._path = lambda: r"C:\Apps\foobar2000.exe"
    f._control("previous")
    assert ran == [[r"C:\Apps\foobar2000.exe", "/prev"]]


def test_winamp(monkeypatch):
    sent, state = [], {104: 1, 250: 0, 251: 1}

    def ask(hwnd, message, data, id):
        sent.append((id, data))
        return {(105, 0): 61500, (105, 1): 200}.get((id, data), state.get(id, 0))
    monkeypatch.setattr(local, "ask_window", ask)
    monkeypatch.setattr(local, "_find", lambda cls, _: 9)
    monkeypatch.setattr(_win32, "window_exe", lambda h: "winamp.exe")
    monkeypatch.setattr(_win32, "window_title", lambda h: f"3. The Band - {SECRET} - Winamp [Paused]")
    monkeypatch.setattr(_win32, "PostMessage", lambda *a: sent.append(a))
    p = make("winamp", local.Winamp)
    assert p._read() == dict(title=SECRET, artist="The Band", playing=True, position=61.5, duration=200, shuffle=False, repeat="all",
                             canSeek=True)
    for cmd in ("playPause", "next", "shuffle", "repeat"):
        p._control(cmd)
    p._control("seek", 90)
    assert [s for s in sent if len(s) == 4] == [(9, 0x111, 40046, 0), (9, 0x111, 40048, 0)]
    assert {(252, 1), (253, 0), (106, 90000)} <= set(sent)
    monkeypatch.setattr(_win32, "window_exe", lambda h: "other.exe")   # a program that copies Winamp's window
    assert p._read() is None


def test_aimp(monkeypatch):
    texts = ["Album", "The Band", "2020", r"C:\a.mp3", "Pop", SECRET]
    raw = bytes(60) + struct.pack("<6L", *map(len, texts)) + "".join(texts).encode("utf-16-le")
    asked, values = [], {0x20: 5000, 0x30: 90000, 0x40: 2, 0x70: 0, 0x80: 1}
    monkeypatch.setattr(local, "ask_window", lambda h, m, a, b: asked.append((a, b)) or values.get(a, 0))
    monkeypatch.setattr(local, "_find", lambda cls, _: 9)
    monkeypatch.setattr(_win32, "window_exe", lambda h: "aimp.exe")
    p = make("aimp", local.Aimp)
    p._memory = lambda: raw.ljust(2048, b"\0")
    got = p._read()
    assert (got["title"], got["artist"], got["position"], got["duration"]) == (SECRET, "The Band", 5, 90)
    assert got["playing"] and got["shuffle"] and got["repeat"] == "off"
    p._control("shuffle")
    p._control("seek", 7)
    assert asked[-1] == (0x21, 7000) and (0x81, 0) in asked


def test_itunes(monkeypatch):
    class Many(list):
        Count = property(len)

        def Item(self, i):
            return self[i - 1]
    tracks = Many(NS(Name=f"{SECRET} {i}", Artist="The Band", Time="3:00", Duration=180, TrackDatabaseID=i, Artwork=Many()) for i in range(3))
    calls = []

    def playlist(id, name, kind=2, special=0):
        return NS(Name=name, Kind=kind, Visible=True, SpecialKind=special, SourceID=1, PlaylistID=id, Tracks=tracks, Time="9:00",
                  Shuffle=False, SongRepeat=0, PlayFirstTrack=lambda: calls.append(id))
    lists = Many([playlist(1, "Library", 1), playlist(2, "Evening"), playlist(3, "Podcasts", special=3)])
    app = NS(LibrarySource=NS(Playlists=lists), CurrentTrack=tracks[0], CurrentPlaylist=lists[1], PlayerState=1, PlayerPosition=4,
             GetITObjectByID=lambda s, p, t, d: lists[p - 1], NextTrack=lambda: calls.append("next"))
    p = ITunes()
    monkeypatch.setattr(p, "_running", lambda: True)
    monkeypatch.setattr(p, "_app", lambda: app)
    p._check()
    assert [x["name"] for x in p.library["playlists"]] == ["Evening"]
    p._play(p.library["playlists"][0]["id"], True)
    C.validate_patch({"music.library": {"player": "itunes", **p.library}})
    assert calls == [2] and lists[1].Shuffle and p.library["current"]["total"] == 3
    assert p._read()["duration"] == 180 and p._read()["shuffle"]
    p._control("repeat")
    p._control("seek", 30.5)
    p._control("next")
    assert lists[1].SongRepeat == 2 and app.PlayerPosition == 30 and calls[-1] == "next"
    with pytest.raises(C.ActionError, match="no longer"):
        p._open("f" * 12)
    monkeypatch.setattr(p, "_running", lambda: False)
    assert p._read() is None
    p._check()
    assert not p.library["open"]
