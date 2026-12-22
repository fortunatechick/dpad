"""DPAD shared contract. FROZEN: only the orchestrator edits this file.

HTTP surface (HOST implements, port 7420)
  GET  /                    web/pad/index.html (public: also the pairing page)
  GET  /pad/{path}          static files from web/pad (public, no secrets)
  POST /api/pair            {"code":"123456"} -> 200 {"token":"..."}
                            403 {"err":"...","triesLeft":n}; 423 {"err":"..."} when locked or no live code
  GET  /art/{hash}          artwork; needs header "Authorization: Bearer <token>". The pad fetches it
                            and shows a blob: URL, so a token never appears in an address.
  GET  /asset/{id}          PNG the user uploaded as an icon or background; same header.
  GET  /logo/{key}          PNG logo of the app a tile opens; same header. key is the tile's "logo".
  WS   /ws/pad              pad socket
  WS   /ws/tabs             extension socket (loopback + extension Origin only; a Firefox add-on waits until allowed). Answers hello with ready or wait
  Loopback only (editor): GET /editor, GET /editor/{path}
  GET  /api/layout          full layout
  GET replies with an ETag of the layout; X-Dpad-Web changes when the web files do.
  PUT  /api/layout          full layout; If-Match is required: 409 {"err"} without it or when the layout changed since. -> 200 {"ok":true} | 422 {"errors":[{"loc":"pages.0.tiles.3.x","msg":"..."}]}
  POST /api/layout/validate same body and replies as PUT, saves nothing
  GET  /api/actions         action_catalog()
  GET  /editor/live         the pad page itself, which the editor frames and lays its handles over
  WS   /editor/ws           the same messages a pad receives; anything sent is ignored
  GET  /editor/art/{hash}   artwork for that page
  GET  /editor/logo/{key}, /editor/asset/{id}   the same pictures as /logo and /asset, for that page
  GET  /legacy/{path}       static files from web/legacy (public)
  GET  /api/apps            [AppInfo]
  GET  /api/logo?kind=&target=   PNG logo of any app, for the editor's canvas
  GET  /api/places?q=       [{name, area, lat, lon}] cities by name, for the editor
  GET  /api/catalog         {"apps":[CatalogApp + "installed":bool], "packs":[{id,name,app,about}], "players":[{id,name}]}
  GET  /api/packs/{id}      a ready Page (fresh ids), for the editor to insert; saves nothing
  POST /api/setup           SetupChoices -> a full Layout, saves nothing (the editor PUTs it)
  GET  /api/assets          [{"id","w","h"}]; POST raw image bytes -> {"id"}; GET or DELETE /api/assets/{id} (409 while in use)
                            X-Dpad-Notice on GET /api/layout: why a saved layout was recovered, plain ASCII
  GET  /api/status          HostStatus, for the setup wizard and the health page
  POST /api/pairing         {"code","expires","urls":[...],"qr":"data:image/png;base64,..."}
  GET  /api/pads            [{"id","name","seen" (null: never),"connected"}]; DELETE /api/pads/{id}
  POST /api/pads/{id}       {"name"} renames a paired iPad (1 to 40 characters)
  GET  /api/config          HostConfig; PUT saves it -> {"ok":true,"restart":bool,"note":str|null}, 422 as for layouts, 409 if a command-line option wins
  POST /api/restart         restarts DPAD itself (never the PC), so a new port or name takes effect
  GET  /api/backups         [{"id","saved" (ms),"pages","tiles"}] newest first; GET /api/backups/{id} the full layout, saves nothing
  POST /api/browsers/{id}   {"allow":bool} answers a Firefox add-on waiting in HostStatus.waitingBrowsers
  POST /api/test            {"action":{"id","args"}} -> {"ok":bool,"err":str|null}

Socket close codes: 4400 malformed or no hello within 5 s; 4401 bad token (pad shows pairing).

Press semantics (the HOST hub owns these; the pad always sends down, then up or cancel)
  tap tiles     run(args,"up") once, on "up"; "cancel" does nothing
  repeat tiles  run(args,"down") on "down", then after REPEAT_DELAY run(args,"repeat") every
                REPEAT_EVERY until up/cancel/disconnect or REPEAT_MAX. Never overlap runs of one tile.
  hold tiles    run(args,"down") on "down", then run(args,"up") once on up/cancel/disconnect or HOLD_MAX
  confirm tiles the first "up" runs nothing and is acked {"ok":false,"err":null,"confirm":true};
                a second "up" from the same pad within CONFIRM_SECONDS runs it. Enforced by the host.
  Each press gets ONE ack: on "up" (tap, confirm) or on "down" (repeat, hold).

All timestamps are epoch milliseconds on the PC clock. The pad uses host.time from `welcome` to
correct for clock skew. The hub adds host.time to welcome only.
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
from typing import Annotated, Any, Awaitable, Callable, Literal, Protocol, Union

from pydantic import (AfterValidator, BaseModel, ConfigDict, Field, StrictBool, TypeAdapter,
                      ValidationError, model_validator)

PROTOCOL_VERSION = 1
PORT = 7420
MDNS_NAME = "dpad.local"
REPEAT_DELAY = 0.40
REPEAT_EVERY = 0.08
REPEAT_MAX = 30.0
HOLD_MAX = 600.0       # a forgotten or stuck hold ends by itself
CONFIRM_SECONDS = 3.0
CLOSE_BAD_MESSAGE = 4400
CLOSE_BAD_TOKEN = 4401

ROOT = Path(__file__).resolve().parent.parent
WEB_DIR = ROOT / "web"


def web_version() -> str:
    """Changes whenever a file under web/ does, so open pages know to reload themselves."""
    files = sorted((p.as_posix(), p.stat().st_mtime_ns, p.stat().st_size) for p in WEB_DIR.rglob("*") if p.is_file())
    return hashlib.sha256(repr(files).encode()).hexdigest()[:12]


def data_dir() -> Path:
    """Tokens, logs, layout history. Git-ignored. Tests set DPAD_DATA_DIR."""
    return Path(os.environ.get("DPAD_DATA_DIR") or ROOT / "data")


def layout_path() -> Path:
    return Path(os.environ.get("DPAD_LAYOUT") or config_dir() / "layout.json")


def config_dir() -> Path:
    """The user's own files (layout.json, host.json). Git-ignored."""
    return Path(os.environ.get("DPAD_CONFIG_DIR") or ROOT / "config")


def packs_dir() -> Path:
    return ROOT / "packs"


def dry_run() -> bool:
    return os.environ.get("DPAD_DRY_RUN") == "1"


class M(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class ActionError(Exception):
    """An expected failure. str(e) is short, readable and shown on the pad."""


# ---------------------------------------------------------------- keys
_K: dict[str, int] = {
    "ctrl": 0x11, "shift": 0x10, "alt": 0x12, "win": 0x5B,
    "enter": 0x0D, "esc": 0x1B, "tab": 0x09, "space": 0x20, "backspace": 0x08, "delete": 0x2E,
    "insert": 0x2D, "home": 0x24, "end": 0x23, "pageup": 0x21, "pagedown": 0x22,
    "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28,
    "printscreen": 0x2C, "pause": 0x13, "capslock": 0x14, "numlock": 0x90, "scrolllock": 0x91,
    "menu": 0x5D, "volumeup": 0xAF, "volumedown": 0xAE, "volumemute": 0xAD,
    "playpause": 0xB3, "nexttrack": 0xB0, "prevtrack": 0xB1,
    "plus": 0xBB, "minus": 0xBD, "comma": 0xBC, "period": 0xBE, "semicolon": 0xBA, "slash": 0xBF,
    "backtick": 0xC0, "lbracket": 0xDB, "backslash": 0xDC, "rbracket": 0xDD, "quote": 0xDE,
    "oem8": 0xDF, "oem102": 0xE2,      # keys only some layouts have: the French "!" and the "<>" beside left Shift
    "numadd": 0x6B, "numsub": 0x6D, "nummul": 0x6A, "numdiv": 0x6F, "numdecimal": 0x6E,
}
_K.update({c: ord(c.upper()) for c in "abcdefghijklmnopqrstuvwxyz0123456789"})
_K.update({f"f{i}": 0x6F + i for i in range(1, 25)})
_K.update({f"num{i}": 0x60 + i for i in range(10)})
KEYS = _K  # name -> Windows virtual-key code
MODIFIERS = ("ctrl", "shift", "alt", "win")
_ALIAS = {"control": "ctrl", "escape": "esc", "return": "enter", "del": "delete", "ins": "insert",
          "pgup": "pageup", "pgdn": "pagedown", "windows": "win", "cmd": "win", "=": "plus", "-": "minus",
          ",": "comma", ".": "period", ";": "semicolon", "/": "slash", "`": "backtick", "[": "lbracket",
          "]": "rbracket", "\\": "backslash", "'": "quote"}


def parse_shortcut(text: str) -> tuple[list[str], str]:
    """'Ctrl+Shift+T' -> (['ctrl','shift'], 't'). Raises ValueError with a readable message."""
    parts = [_ALIAS.get(p.strip().lower(), p.strip().lower()) for p in text.split("+")]
    for p in parts:
        if p not in KEYS:
            raise ValueError(f"Unknown key '{p}'" if p else "Empty key in shortcut")
    mods, key = parts[:-1], parts[-1]
    for m in mods:
        if m not in MODIFIERS:
            raise ValueError(f"'{m}' must be the last key")
    if len(set(parts)) != len(parts):
        raise ValueError("The same key appears twice")
    if key == "l" and mods == ["win"]:
        raise ValueError("Windows blocks Win+L; use the Lock action")
    if key == "delete" and {"ctrl", "alt"} <= set(mods):
        raise ValueError("Ctrl+Alt+Delete cannot be sent")
    return mods, key


def _shortcut(v: str) -> str:
    mods, key = parse_shortcut(v)
    return "+".join([*mods, key])


# ---------------------------------------------------------------- action arguments
Shortcut = Annotated[str, AfterValidator(_shortcut), Field(json_schema_extra={"format": "shortcut"})]
BROWSERS = ("chrome", "brave", "edge", "firefox", "opera", "vivaldi", "chromium")   # chromium: any other one, such as Arc
Browser = Literal["chrome", "brave", "edge", "firefox", "opera", "vivaldi", "chromium"]
# Links a tile may open: the web, Windows settings, and apps' own links. Never file:, javascript:, or a shell.
URL_SCHEMES = ("http", "https", "ms-settings", "mailto", "spotify", "tidal", "deezer", "music", "musics", "itmss", "steam", "vscode", "cursor",
               "discord", "slack", "msteams", "zoommtg", "whatsapp", "tg", "obsidian", "notion", "figma", "onenote",
               "com.epicgames.launcher", "roblox", "calculator", "ms-clock", "ms-photos", "ms-screenclip")


class NoArgs(M):
    pass


# Files that run code when opened. A tile may open apps and documents, never these.
RUNS_CODE = frozenset(""".bat .cmd .com .pif .scr .cpl .msc .msi .msp .mst .msix .appx .appxbundle .msixbundle .appinstaller .application .appref-ms
.ps1 .ps1xml .ps2 .psc1 .psc2 .psm1 .psd1 .vb .vbe .vbs .js .jse .ws .wsc .wsf .wsh .hta .sct .reg .inf .lnk .url .website .scf .gadget
.py .pyw .pyc .pyz .pyzw .rb .pl .php .tcl .lua .sh .jar .jnlp .ahk .au3 .chm .hlp .settingcontent-ms .library-ms .search-ms .searchconnector-ms
.diagcab .rdp .theme .themepack .desktopthemepackfile .xll .wll .iqy .slk .iso .img .vhd .vhdx .dll .ocx .sys .workflow .action""".split())


class AppRef(M):
    """kind=app: target is a Start-menu AppUserModelID, launched through shell:AppsFolder.
    kind=path: absolute file, folder or .exe; %VARS% allowed. kind=url: a link; see URL_SCHEMES."""
    kind: Literal["app", "path", "url"] = "app"
    target: str = Field(min_length=1, max_length=1000)
    args: list[str] = Field(default_factory=list, max_length=20)  # .exe paths only
    match: str | None = Field(None, max_length=100, description="Process name to focus, e.g. chrome.exe")

    @model_validator(mode="after")
    def _check(self):
        t = self.where()
        if self.kind == "url" and (":" not in t or t.split(":", 1)[0].lower() not in URL_SCHEMES or any(ord(ch) < 32 for ch in t)):
            raise ValueError("Links must start with https:// or be a link of a known app, such as spotify:")
        if self.kind == "path":
            if t.startswith(("\\\\", "//")) or not (len(t) > 2 and t[1] == ":" and t[2] in "\\/"):
                raise ValueError("Use a full path on this PC, such as C:\\Tools\\app.exe")
            if any(ch in t[2:] for ch in ':*?"<>|') or any(ord(ch) < 32 for ch in t):   # also file streams, a.cmd::$DATA
                raise ValueError("That path has characters Windows does not allow")
            if t != t.rstrip(". "):         # Windows drops them, so a.bat. would open a.bat
                raise ValueError("A path cannot end with a dot or a space")
            if os.path.splitext(t)[1].lower() in RUNS_CODE:
                raise ValueError("Scripts, shortcuts and installers cannot be opened. Pick the app itself")
        if self.kind == "app" and any(c in t for c in '/"\n\r'):
            raise ValueError("Not a valid app ID")
        if self.args and not (self.kind == "path" and t.lower().endswith(".exe")):
            raise ValueError("Arguments only work with a path to an .exe")
        return self

    def where(self) -> str:
        """The target with %VARS% filled in, for paths only: in a link they would leak this PC's settings to a website."""
        return os.path.expandvars(self.target) if self.kind == "path" else self.target


class AppInfo(M):
    name: str
    target: str  # AppUserModelID, for AppRef(kind="app")


class ShortcutArgs(M):
    keys: Shortcut
    focus: AppRef | None = Field(None, description="Focus this app first; nothing is sent if that fails")


class HoldArgs(M):
    keys: Shortcut


class TextArgs(M):
    text: str = Field(min_length=1, max_length=5000, json_schema_extra={"format": "multiline"})


class StepArgs(M):
    step: float = Field(0.02, gt=0, le=0.25)


class SkipArgs(M):
    seconds: float = Field(10, ge=-600, le=600)


class BrowserArgs(M):
    browser: Literal["auto", "chrome", "brave", "edge", "firefox", "opera", "vivaldi", "chromium"] = Field(
        "auto", description="auto: the focused browser, else the most recently used one")


class JumpArgs(BrowserArgs):
    index: int = Field(1, ge=1, le=9)


class OutputArgs(M):
    device: str = Field(min_length=1, max_length=300, description="Device ID from audio.devices")


class AppAudioArgs(M):
    match: str = Field(min_length=1, max_length=100, description="Process name, e.g. Spotify.exe")


class AppAudioStep(AppAudioArgs):
    step: float = Field(0.05, gt=0, le=0.25)


class CloseAppArgs(M):
    match: str = Field(min_length=1, max_length=100, description="Process name; asks its windows to close, never kills")


class MacroStep(M):
    action: "ActionRef"
    delayMs: int = Field(100, ge=0, le=10000, description="Wait before this step")


class MacroArgs(M):
    steps: list[MacroStep] = Field(min_length=1, max_length=20)


# ---------------------------------------------------------------- action registry
class ActionSpec(BaseModel):
    id: str
    title: str
    group: str
    args: type[BaseModel] = NoArgs
    repeat: bool = False          # default press mode; Tile.repeat overrides when repeatable
    repeatable: bool = False
    hold: bool = False            # down while touched, up when let go
    always_confirm: bool = False  # needs a second tap whatever the tile says
    state: str | None = None      # suggested stateKey


ACTION_SPECS: dict[str, ActionSpec] = {}


def _a(id: str, title: str, args: type[BaseModel] = NoArgs, **kw: Any) -> None:
    kw["repeatable"] = kw.get("repeatable", False) or kw.get("repeat", False)
    ACTION_SPECS[id] = ActionSpec(id=id, title=title, group=kw.pop("group", id.split(".")[0]), args=args, **kw)


_a("audio.volumeUp", "Volume up", StepArgs, repeat=True)
_a("audio.volumeDown", "Volume down", StepArgs, repeat=True)
_a("audio.mute.toggle", "Mute sound", state="audio.muted")
_a("audio.output.next", "Next output device")
_a("audio.output.set", "Use output device", OutputArgs)
_a("audio.app.volumeUp", "App volume up", AppAudioStep, repeat=True, group="audio")
_a("audio.app.volumeDown", "App volume down", AppAudioStep, repeat=True, group="audio")
_a("audio.app.mute.toggle", "Mute an app", AppAudioArgs, group="audio")
_a("mic.toggle", "Mute microphone", group="audio", state="mic.muted")
_a("media.playPause", "Play or pause", state="media.playing")
_a("media.next", "Next track")
_a("media.previous", "Previous track")
_a("media.stop", "Stop")
_a("media.skip", "Skip forward or back", SkipArgs)
_a("media.shuffle.toggle", "Shuffle")
_a("media.repeat.cycle", "Repeat mode")
for _i, _t in (("fullscreen", "fullscreen"), ("captions", "captions"), ("faster", "faster"), ("slower", "slower")):
    _a(f"youtube.{_i}", f"YouTube {_t}")   # f, c, shift+period, shift+comma to the focused browser
_a("browser.nextTab", "Next tab", BrowserArgs, repeatable=True)
_a("browser.previousTab", "Previous tab", BrowserArgs, repeatable=True)
_a("browser.newTab", "New tab", BrowserArgs)
_a("browser.closeTab", "Close tab", BrowserArgs)
_a("browser.reopenTab", "Reopen closed tab", BrowserArgs)
_a("browser.reload", "Reload", BrowserArgs)
_a("browser.back", "Back", BrowserArgs)
_a("browser.forward", "Forward", BrowserArgs)
_a("browser.zoomIn", "Zoom in", BrowserArgs, repeat=True)
_a("browser.zoomOut", "Zoom out", BrowserArgs, repeat=True)
_a("browser.zoomReset", "Reset zoom", BrowserArgs)
_a("browser.find", "Find in page", BrowserArgs)
_a("browser.jumpTab", "Jump to tab 1 to 9", JumpArgs)  # position N; 9 is the last tab, as in the browser
_a("app.open", "Open or focus app, folder or link", AppRef)
_a("app.close", "Close an app", CloseAppArgs, always_confirm=True)
_a("window.close", "Close window")                 # alt+f4 to the focused window, never the desktop
_a("window.fullscreen", "Full screen (F11)")
_a("window.nextMonitor", "Move to next monitor")   # win+shift+right
_a("window.previousMonitor", "Move to previous monitor")
_a("window.snapLeft", "Snap left")
_a("window.snapRight", "Snap right")
_a("window.maximize", "Maximise")
_a("window.minimize", "Minimise")
_a("window.showDesktop", "Show desktop")
_a("window.taskView", "Task View")
_a("window.appSwitcher", "App switcher")          # ctrl+alt+tab, which stays open
_a("desktop.next", "Next desktop", group="window")
_a("desktop.previous", "Previous desktop", group="window")
_a("desktop.new", "New desktop", group="window")
_a("desktop.close", "Close desktop", group="window")
_a("screenshot.full", "Screenshot full screen", group="system")   # win+printscreen
_a("screenshot.area", "Screenshot an area", group="system")       # win+shift+s
_a("clipboard.history", "Clipboard history", group="system")
_a("emoji.panel", "Emoji panel", group="system")
_a("system.darkMode.toggle", "Dark mode", state="system.darkMode")
_a("system.keepAwake.toggle", "Keep awake", state="system.keepAwake")
_a("system.lock", "Lock")
_a("system.displayOff", "Turn display off")
_a("system.sleep", "Sleep", always_confirm=True)
_a("system.hibernate", "Hibernate", always_confirm=True)
_a("system.signOut", "Sign out", always_confirm=True)
_a("system.restart", "Restart", always_confirm=True)
_a("system.shutdown", "Shut down", always_confirm=True)
_a("key.shortcut", "Keyboard shortcut", ShortcutArgs, group="input", repeatable=True)
_a("key.hold", "Hold keys while touched", HoldArgs, group="input", hold=True)   # push-to-talk
_a("text.type", "Type a text snippet", TextArgs, group="input")
_a("macro.run", "Run a macro", MacroArgs, group="input")


class ActionRef(M):
    id: str
    args: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _check(self):
        spec = ACTION_SPECS.get(self.id)
        if spec is None:
            raise ValueError(f"Unknown action '{self.id}'")
        try:
            parsed = spec.args.model_validate(self.args)
        except ValidationError as e:
            err = e.errors()[0]
            where = ".".join(map(str, err["loc"]))
            raise ValueError(f"{spec.title}: {where + ': ' if where else ''}{err['msg']}") from None
        if isinstance(parsed, MacroArgs) and any(s.action.id == "macro.run" for s in parsed.steps):
            raise ValueError("A macro cannot run another macro")
        if isinstance(parsed, MacroArgs) and any(ACTION_SPECS[s.action.id].hold for s in parsed.steps):
            raise ValueError("A macro cannot hold keys")
        self.args = parsed.model_dump()
        return self


MacroStep.model_rebuild()
MacroArgs.model_rebuild()


def action_catalog() -> list[dict]:
    """For the editor. `args` is a JSON schema; formats 'shortcut' and 'multiline' get special fields."""
    return [{**s.model_dump(exclude={"args"}), "args": s.args.model_json_schema()} for s in ACTION_SPECS.values()]


# ---------------------------------------------------------------- state keys
Unit = Annotated[float, Field(ge=0, le=1)]


class OutputDevice(M):
    id: str
    name: str
    active: bool


class MixerSession(M):
    id: str        # stable while the app runs; one entry per app
    name: str
    volume: Unit
    muted: bool
    exe: str = ""  # process name, e.g. Spotify.exe; slider tiles with options.app find their session by it


class MediaSession(M):
    id: str
    app: str
    title: str
    playing: bool
    selected: bool


class NowPlaying(M):
    session: str
    app: str
    title: str
    artist: str
    art: str | None         # content hash for /art/{hash}
    playing: bool
    position: float         # seconds, true at `ts`
    duration: float         # seconds, 0 if unknown
    rate: float
    ts: int
    shuffle: bool | None    # None: not supported by the app
    repeat: Literal["off", "one", "all"] | None
    canSeek: bool
    canNext: bool
    canPrevious: bool


class Battery(M):
    percent: Annotated[float, Field(ge=0, le=100)]
    plugged: bool


class Net(M):
    down: float  # bytes per second
    up: float


class Evening(M):
    level: Unit               # 0: day, 1: night; in between around sunset and sunrise
    sunset: int | None        # ms; None: the sun does not set or rise there now
    sunrise: int | None
    place: str | None         # None: no city set, so usual times are used


class Weather(M):
    place: str
    temp: float  # Celsius
    feels: float
    high: float
    low: float
    code: int    # WMO weather code
    day: bool
    ts: int


class TimerState(M):
    status: Literal["idle", "running", "paused", "done"]
    duration: float           # seconds
    remaining: float          # seconds, true when published
    endsAt: int | None        # set while running


class StopwatchState(M):
    status: Literal["idle", "running", "paused"]
    elapsed: float            # seconds, true when published
    startedAt: int | None     # while running: elapsed = now - startedAt


class PomodoroState(M):
    phase: Literal["work", "break", "longBreak"]
    status: Literal["idle", "running", "paused"]
    remaining: float
    endsAt: int | None
    round: int                # 1-based
    rounds: int


class Tab(M):
    id: str                   # "<browser>:<tabId>"
    browser: Browser
    window: int
    title: str
    icon: str | None          # favicon: data: or https: URL
    active: bool
    audible: bool
    muted: bool
    pinned: bool


class Playlist(M):
    id: str                   # hash of the player's own id
    name: str


class Track(M):
    title: str
    artist: str
    time: str


class OpenPlaylist(M):
    id: str
    name: str
    detail: str               # "24 items, 1 hour"
    tracks: list[Track]       # those the player has loaded; may be fewer than total
    total: int


PlayerId = Annotated[str, Field(pattern=r"^[a-z0-9-]{1,40}$")]


class Player(M):
    """A music app DPAD knows, or one with a media session it does not (id from its name)."""
    id: PlayerId
    name: str
    installed: bool
    open: bool
    library: bool             # playlists can be read and played
    seek: bool
    logo: str | None = None   # like Tile "logo", for /logo/{key}
    exe: str = ""             # its process, to find its volume in audio.sessions (MixerSession.exe)


class MusicLibrary(M):
    player: PlayerId | None = None   # the selected one; every music.* state and op is about it
    open: bool                # it is running
    playlists: list[Playlist]
    current: OpenPlaylist | None
    shuffle: bool | None      # None: not known
    repeat: Literal["off", "one", "all"] | None


class BluetoothItem(M):
    id: str                   # hash of its address
    name: str
    kind: Literal["audio", "phone", "other"]
    connected: bool
    output: str | None        # its device ID in audio.devices while it can play sound


class BluetoothNow(M):
    on: bool | None           # None: no Bluetooth, or not readable
    devices: list[BluetoothItem]


class WifiItem(M):
    id: str                   # hash of the saved profile
    name: str
    signal: Unit
    secure: bool
    current: bool


class WifiNow(M):
    on: bool
    name: str | None          # the network this PC is on
    signal: Unit | None
    networks: list[WifiItem]  # saved on this PC and in range
    blocked: bool             # Windows hides network names while Location is off


STATE_TYPES: dict[str, Any] = {
    "host.name": str,
    "host.time": int,
    "audio.volume": Unit,
    "audio.muted": bool,
    "audio.devices": list[OutputDevice],
    "audio.sessions": list[MixerSession],
    "bluetooth.now": BluetoothNow,
    "wifi.now": WifiNow,
    "mic.level": Unit,
    "mic.muted": bool,
    "media.playing": bool,
    "media.now": Union[NowPlaying, None],
    "media.sessions": list[MediaSession],
    "display.brightness": Unit,
    "system.darkMode": bool,
    "system.keepAwake": bool,
    "stats.cpu": Unit,
    "stats.ram": Unit,
    "stats.disk": Unit,
    "stats.battery": Union[Battery, None],
    "stats.net": Net,
    "weather.now": Union[Weather, None],
    "night.now": Evening,
    "timer.state": TimerState,
    "stopwatch.state": StopwatchState,
    "pomodoro.state": PomodoroState,
    "tabs.list": list[Tab],
    "tabs.browsers": list[Browser],   # connected browsers
    "apps.open": list[str],           # ids of app tiles whose app has a window
    "app.focused": Union[str, None],  # process name of the window in front; pages with autoOpen follow it
    "music.players": list[Player],    # installed or running, the likeliest first
    "music.now": Union[NowPlaying, None],     # the selected player's own media session
    "music.library": MusicLibrary,
}
_STATE = {k: TypeAdapter(v) for k, v in STATE_TYPES.items()}
BOOL_STATE_KEYS = tuple(k for k, v in STATE_TYPES.items() if v is bool)


def validate_patch(patch: dict) -> dict:
    """Return a JSON-ready copy of a state patch; raise ValueError on an unknown key or bad value."""
    out = {}
    for k, v in patch.items():
        if k not in _STATE:
            raise ValueError(f"Unknown state key '{k}'")
        out[k] = _STATE[k].dump_python(_STATE[k].validate_python(v), mode="json")
    return out


# ---------------------------------------------------------------- set keys and ops
SET_KEYS = ("audio.volume", "mic.level", "display.brightness")  # value 0..1, same key in state


class SessionVolume(M):
    session: str = Field(max_length=300)
    value: Unit


class SessionMute(M):
    session: str = Field(max_length=300)
    muted: StrictBool


class SessionArg(M):
    session: str = Field(max_length=300)


class SeekArgs(M):
    position: float = Field(ge=0)


class MediaCmd(M):
    cmd: Literal["playPause", "next", "previous", "back10", "forward10", "shuffle", "repeat"]


class SecondsArg(M):
    seconds: int = Field(ge=1, le=86400)


class NumpadArgs(M):
    key: Literal["0", "1", "2", "3", "4", "5", "6", "7", "8", "9", ".", "+", "-", "*", "/", "enter", "backspace"]


# Keys of the on-screen keyboard. The user asked for it, so with a keyboard tile in the layout a pad may
# send single keys with modifiers; without that tile the host refuses. Never logged.
KEYBOARD_KEYS = tuple(k for k in _K if len(k) == 1) + tuple(f"f{i}" for i in range(1, 13)) + (
    "esc", "tab", "enter", "space", "backspace", "delete", "win", "left", "up", "right", "down", "home", "end", "pageup", "pagedown",
    "plus", "minus", "comma", "period", "semicolon", "slash", "backtick", "lbracket", "backslash", "rbracket", "quote",
    "oem8", "oem102")


class KeyArgs(M):
    key: Literal[KEYBOARD_KEYS]
    mods: list[Literal[MODIFIERS]] = Field(default_factory=list, max_length=4)


class DeviceArg(M):
    device: str = Field(pattern=r"^[0-9a-f]{12}$")


class NetworkArg(M):
    network: str = Field(pattern=r"^[0-9a-f]{12}$")


TabId = Annotated[str, Field(pattern=r"^(chrome|brave|edge|firefox|opera|vivaldi|chromium):\d{1,12}$")]


class TabArg(M):
    tab: TabId


class TabMute(TabArg):
    muted: StrictBool


class TabPin(TabArg):
    pinned: StrictBool


class TabBrowser(M):
    browser: Browser


class PlaylistArg(M):
    playlist: str = Field(pattern=r"^[0-9a-f]{12}$")


class PlaylistPlay(PlaylistArg):
    shuffle: StrictBool = False


class PlayerArg(M):
    player: Annotated[str, Field(pattern=r"^(auto|[a-z0-9-]{1,40})$")]


class FavouriteArg(M):
    tile: str = Field(pattern=r"^[A-Za-z0-9_-]{1,60}$")
    index: int = Field(ge=0, le=59)


class MusicCmd(M):
    cmd: Literal["playPause", "next", "previous", "shuffle", "repeat"]


THEMES = ("graphite", "ember", "paper", "vintage", "crt", "cyberpunk", "vaporwave", "handheld", "blueprint",
          "comic", "aurora", "midnight", "fog", "pine", "candle", "darkroom", "linen")
# A built-in theme, or "my-..." for one in Layout.customThemes
ThemeId = Annotated[str, Field(pattern=r"^([a-z]{2,20}|my-[a-z0-9-]{1,40})$")]
Colour = Annotated[str, Field(pattern=r"^#[0-9a-fA-F]{6}$")]
AssetId = Annotated[str, Field(pattern=r"^[0-9a-f]{20}$")]
FONTS = ("system", "rounded", "serif", "mono", "condensed", "typewriter", "handwritten")
PATTERNS = ("none", "dots", "grid", "scanlines", "gradient", "image")


class ThemeColours(M):
    bg: Colour
    tile: Colour
    tile2: Colour         # keys, tracks and other raised parts
    line: Colour
    text: Colour
    dim: Colour
    accent: Colour
    onAccent: Colour
    warn: Colour = "#ffb454"
    bad: Colour = "#ff7b7b"


class CustomTheme(M):
    id: Annotated[str, Field(pattern=r"^my-[a-z0-9-]{1,40}$")]
    name: str = Field(min_length=1, max_length=30)
    dark: bool = True
    colours: ThemeColours
    radius: int = Field(14, ge=0, le=40)
    border: int = Field(1, ge=0, le=6)
    shadow: Unit = 0
    font: Literal["system", "rounded", "serif", "mono", "condensed", "typewriter", "handwritten"] = "system"
    pattern: Literal["none", "dots", "grid", "scanlines", "gradient", "image"] = "none"
    image: AssetId | None = None     # with pattern "image"

    @model_validator(mode="after")
    def _check(self):
        if (self.pattern == "image") != (self.image is not None):
            raise ValueError("Pick a picture for the background" if self.pattern == "image" else "Only the picture background has a picture")
        return self


class ThemeArg(M):
    theme: ThemeId       # the host refuses one the layout does not have


class IconArg(M):
    tile: str = Field(pattern=r"^[A-Za-z0-9_-]{1,60}$")
    icon: str | None          # see valid_icon; None goes back to the tile's own icon

    @model_validator(mode="after")
    def _check(self):
        if self.icon is not None and not valid_icon(self.icon):
            raise ValueError("Unknown icon")
        return self


class TrackpadSettings(M):
    speed: float = Field(1.0, ge=0.25, le=3)      # pointer
    scroll: float = Field(1.0, ge=0.25, le=3)
    smooth: float = Field(0.5, ge=0, le=1)        # 0: raw; 1: very soft


class NightSettings(M):
    mode: Literal["off", "sunset", "on"] = "sunset"
    warmth: float = Field(0.5, ge=0.1, le=1)


class InterfaceSettings(M):
    nav: Literal["top", "bottom"] = "top"
    navIcons: bool = False                        # show Page.icon beside or instead of long names
    textScale: float = Field(1.0, ge=0.8, le=1.5)
    gap: int = Field(8, ge=0, le=20)              # px between tiles
    animations: bool = True
    clickSound: bool = False
    swipe: bool = True                            # swipe sideways to change page


OP_ARGS: dict[str, type[BaseModel]] = {
    "mixer.volume": SessionVolume,
    "mixer.mute": SessionMute,
    "audio.output": OutputArgs,
    "media.select": SessionArg,
    "media.seek": SeekArgs,
    "media.control": MediaCmd,
    "timer.start": SecondsArg, "timer.pause": NoArgs, "timer.resume": NoArgs, "timer.reset": NoArgs,
    "timer.add": SecondsArg,
    "stopwatch.start": NoArgs, "stopwatch.pause": NoArgs, "stopwatch.reset": NoArgs,
    "pomodoro.start": NoArgs, "pomodoro.pause": NoArgs, "pomodoro.skip": NoArgs, "pomodoro.reset": NoArgs,
    "numpad.key": NumpadArgs,
    "keyboard.key": KeyArgs,
    "bluetooth.connect": DeviceArg, "bluetooth.disconnect": DeviceArg,
    "wifi.connect": NetworkArg, "wifi.scan": NoArgs,
    "tab.activate": TabArg, "tab.close": TabArg, "tab.mute": TabMute, "tab.pin": TabPin,
    "tab.new": TabBrowser, "tab.reopen": TabBrowser,
    "music.select": PlayerArg, "music.favourite": FavouriteArg,
    "music.launch": NoArgs, "music.refresh": NoArgs, "music.show": PlaylistArg, "music.play": PlaylistPlay,
    "music.control": MusicCmd, "music.seek": SeekArgs,
    "settings.theme": ThemeArg, "settings.icon": IconArg, "settings.trackpad": TrackpadSettings,
    "settings.night": NightSettings, "settings.interface": InterfaceSettings,
}
TAB_OPS = tuple(o for o in OP_ARGS if o.startswith("tab."))   # served by dpad/server/tabs.py
HOST_OPS = tuple(o for o in OP_ARGS if o.startswith("settings.") or o == "music.favourite")   # served by dpad/server/prefs.py
WIN_OPS = tuple(o for o in OP_ARGS if o not in TAB_OPS + HOST_OPS)  # served by dpad/win


# ---------------------------------------------------------------- socket messages
class Hello(M):
    t: Literal["hello"]
    v: int
    token: str = Field(max_length=200)


class Press(M):
    t: Literal["press"]
    tile: str = Field(max_length=60)
    phase: Literal["down", "up", "cancel"]
    n: int


class SetMsg(M):
    t: Literal["set"]
    key: Literal["audio.volume", "mic.level", "display.brightness"]
    value: Unit


class Op(M):
    t: Literal["op"]
    op: str
    args: dict[str, Any] = Field(default_factory=dict)
    n: int

    @model_validator(mode="after")
    def _check(self):
        model = OP_ARGS.get(self.op)
        if model is None:
            raise ValueError("Unknown op")
        self.args = model.model_validate(self.args).model_dump()
        return self


class Ptr(M):
    t: Literal["ptr"]
    k: Literal["move", "scroll", "click", "down", "up"]
    dx: float = Field(0, ge=-4000, le=4000)   # CSS px of finger travel; the host applies acceleration
    dy: float = Field(0, ge=-4000, le=4000)
    b: Literal["left", "right"] = "left"


PadMessage = TypeAdapter(Annotated[Union[Hello, Press, SetMsg, Op, Ptr], Field(discriminator="t")])
MAX_PAD_MESSAGE = 8192  # bytes


# ---------------------------------------------------------------- layout
ICONS = tuple("""
app globe browser code folder folder-open terminal file note chat phone mail calendar camera video film music
gamepad cart book calculator settings gauge search home star heart link image palette
volume volume-up volume-down volume-off mic mic-off headphones speaker sliders
play pause play-pause next previous forward-10 back-10 shuffle repeat fullscreen captions faster slower
tab tab-new tab-close tab-reopen reload arrow-left arrow-right arrow-up arrow-down zoom-in zoom-out zoom-reset
snap-left snap-right maximize minimize desktop desktop-new desktop-close task-view app-switcher
screenshot screenshot-area clipboard emoji sun moon coffee lock display-off sleep restart power
keyboard text macro copy paste cut undo redo save select-all enter escape backspace
trackpad numpad clock timer stopwatch tomato weather cpu battery wifi bluetooth plus x check pin more layers
""".split())


def valid_icon(name: str) -> bool:
    """A name in ICONS, "asset:<AssetId>" for an uploaded picture, or "emoji:<one emoji>"."""
    if name in ICONS:
        return True
    kind, _, rest = name.partition(":")
    if kind == "asset":
        return len(rest) == 20 and all(ch in "0123456789abcdef" for ch in rest)
    if kind == "emoji":
        return 1 <= len(rest) <= 12 and all(ord(ch) > 0xA8 or ch in "0123456789#*" for ch in rest) and any(ord(ch) > 0xA8 for ch in rest)
    return False


class NoOptions(M):
    pass


class SliderOptions(M):
    app: str | None = Field(None, max_length=100)   # process name: this slider is that app's volume, and stateKey is null


class Favourite(M):
    name: str = Field(min_length=1, max_length=60)
    url: str = Field(min_length=1, max_length=1000)    # opened as AppRef(kind="url"); never sent to a pad

    @model_validator(mode="after")
    def _check(self):
        AppRef(kind="url", target=self.url)
        return self


class MusicOptions(M):
    player: Annotated[str, Field(pattern=r"^(auto|[a-z0-9-]{1,40})$")] = "auto"
    favourites: list[Favourite] = Field(default_factory=list, max_length=60)   # playlists, albums, radio: any link


class WeatherOptions(M):
    unit: Literal["auto", "c", "f"] = "auto"      # auto: Settings.units


class StatsOptions(M):
    show: list[Literal["cpu", "ram", "disk", "battery", "net"]] = Field(
        default_factory=lambda: ["cpu", "ram", "disk", "battery", "net"], min_length=1, max_length=5)


class KeyboardOptions(M):
    layout: Literal["qwerty", "qwertz", "azerty"] = "qwerty"   # what the keys are drawn as; Windows' own layout decides what they type


class ClockOptions(M):
    hour24: bool = True
    seconds: bool = False


class TimerOptions(M):
    mode: Literal["timer", "stopwatch"] = "timer"
    presets: list[Annotated[int, Field(ge=1, le=86400)]] = Field(
        default_factory=lambda: [60, 300, 600, 1500], max_length=6)   # seconds


class FolderOptions(M):
    page: str


TILE_OPTIONS: dict[str, type[BaseModel]] = {
    "button": NoOptions, "slider": SliderOptions, "nowplaying": NoOptions, "mixer": NoOptions, "tabs": NoOptions,
    "clock": ClockOptions, "weather": WeatherOptions, "timer": TimerOptions, "pomodoro": NoOptions,
    "stats": StatsOptions, "trackpad": NoOptions, "numpad": NoOptions, "folder": FolderOptions,
    "music": MusicOptions, "settings": NoOptions, "keyboard": KeyboardOptions, "devices": NoOptions,
}
TileKind = Literal["button", "slider", "nowplaying", "mixer", "tabs", "clock", "weather", "timer", "pomodoro",
                   "stats", "trackpad", "numpad", "folder", "music", "settings", "keyboard", "devices"]
Id = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,60}$")]


class TileStyle(M):
    """Overrides for one tile; null follows the theme."""
    bg: Colour | None = None
    text: Colour | None = None
    accent: Colour | None = None
    showLabel: bool = True
    size: Literal["s", "m", "l"] = "m"            # of the icon and label


class Tile(M):
    id: Id
    kind: TileKind
    x: int = Field(ge=0)
    y: int = Field(ge=0)
    w: int = Field(1, ge=1)
    h: int = Field(1, ge=1)
    label: str = Field("", max_length=40)
    icon: str | None = None
    customIcon: str | None = None            # chosen on the pad; wins over icon until reset
    onlyOpen: bool = False                   # app tiles: shown only while the app has a window
    confirm: bool = False
    repeat: bool | None = None               # None: the action's default
    action: ActionRef | None = None          # buttons only
    stateKey: str | None = None              # buttons: a bool key. sliders: one of SET_KEYS
    style: TileStyle = Field(default_factory=TileStyle)
    options: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _check(self):
        for i in (self.icon, self.customIcon):
            if i is not None and not valid_icon(i):
                raise ValueError(f"Unknown icon '{i}'")
        if self.onlyOpen and not (self.action and self.action.id == "app.open" and self.action.args["kind"] != "url"):
            raise ValueError("Only a tile that opens an app can be hidden while the app is closed")
        if (self.kind == "button") != (self.action is not None):
            raise ValueError("A button needs an action" if self.kind == "button" else "Only buttons have an action")
        if self.kind == "slider" and self.options.get("app"):
            if self.stateKey is not None:
                raise ValueError("An app's volume slider has no stateKey")
        elif self.kind == "slider" and self.stateKey not in SET_KEYS:
            raise ValueError(f"A slider's stateKey must be one of {', '.join(SET_KEYS)}")
        if self.kind == "button" and self.stateKey is not None and self.stateKey not in BOOL_STATE_KEYS:
            raise ValueError("A button's stateKey must be an on/off state")
        if self.kind not in ("button", "slider") and self.stateKey is not None:
            raise ValueError("Only buttons and sliders have a stateKey")
        if self.repeat and not (self.action and ACTION_SPECS[self.action.id].repeatable):
            raise ValueError("This action cannot repeat")
        if press_mode(self) != "tap" and needs_confirm(self):
            raise ValueError("A repeating or holding tile cannot ask for confirmation")
        self.options = TILE_OPTIONS[self.kind].model_validate(self.options).model_dump()
        return self


def press_mode(tile: Tile) -> Literal["tap", "repeat", "hold"]:
    if tile.action is None:
        return "tap"
    if ACTION_SPECS[tile.action.id].hold:
        return "hold"
    default = ACTION_SPECS[tile.action.id].repeat
    return "repeat" if (default if tile.repeat is None else tile.repeat) else "tap"


def needs_confirm(tile: Tile) -> bool:
    """True if the tile asks, or its action (or any macro step) always needs a second tap."""
    if tile.confirm:
        return True
    if tile.action is None:
        return False
    ids = [tile.action.id]
    if tile.action.id == "macro.run":
        ids += [s["action"]["id"] for s in tile.action.args["steps"]]
    return any(ACTION_SPECS[i].always_confirm for i in ids)


def logo_key(tile: Tile) -> str | None:
    """Names the real logo of the app a tile opens. None when the tile has its own icon or opens a link."""
    if tile.icon or tile.customIcon or tile.action is None or tile.action.id != "app.open" or tile.action.args["kind"] == "url":
        return None
    a = tile.action.args
    return hashlib.sha256(f"{a['kind']}|{a['target']}".encode()).hexdigest()[:20]


class Page(M):
    id: Id
    name: str = Field(min_length=1, max_length=30)
    nav: bool = True         # False: not in the top bar; opened by a folder tile
    icon: str | None = None
    grid: Union["Grid", None] = None     # None: Layout.grid
    autoOpen: list[Annotated[str, Field(min_length=1, max_length=100)]] = Field(
        default_factory=list, max_length=20)     # process names: the pad shows this page while one is in front
    tiles: list[Tile] = Field(default_factory=list, max_length=200)

    @model_validator(mode="after")
    def _check(self):
        if self.icon is not None and not valid_icon(self.icon):
            raise ValueError(f"Unknown icon '{self.icon}'")
        return self


class Grid(M):
    cols: int = Field(8, ge=2, le=16)
    rows: int = Field(6, ge=2, le=12)


Page.model_rebuild()


class Place(M):
    name: str = Field(min_length=1, max_length=60)
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)


class PomodoroSettings(M):
    work: int = Field(25, ge=1, le=180)      # minutes
    rest: int = Field(5, ge=1, le=60)
    longRest: int = Field(15, ge=1, le=120)
    rounds: int = Field(4, ge=1, le=12)


class Settings(M):
    weather: Place | None = None
    pomodoro: PomodoroSettings = Field(default_factory=PomodoroSettings)
    trackpad: TrackpadSettings = Field(default_factory=TrackpadSettings)
    night: NightSettings = Field(default_factory=NightSettings)
    interface: InterfaceSettings = Field(default_factory=InterfaceSettings)
    units: Literal["c", "f"] = "c"
    followApps: bool = True                      # pages with autoOpen


class Layout(M):
    version: Literal[1, 2, 3] = 3         # older ones are upgraded at start; see dpad/server/upgrade.py
    theme: ThemeId = "graphite"
    customThemes: list[CustomTheme] = Field(default_factory=list, max_length=30)
    grid: Grid = Field(default_factory=Grid)
    settings: Settings = Field(default_factory=Settings)
    pages: list[Page] = Field(min_length=1, max_length=30)

    @model_validator(mode="after")
    def _check(self):
        page_ids = [p.id for p in self.pages]
        if len(set(page_ids)) != len(page_ids):
            raise ValueError("Two pages share an id")
        themes = [t.id for t in self.customThemes]
        if len(set(themes)) != len(themes):
            raise ValueError("Two themes share an id")
        if self.theme not in THEMES and self.theme not in themes:
            raise ValueError("That theme does not exist")
        if not self.pages[0].nav:
            raise ValueError("The first page must be in the top bar")
        seen: set[str] = set()
        for p in self.pages:
            used: dict[tuple[int, int], str] = {}
            grid = p.grid or self.grid
            for t in p.tiles:
                if t.id in seen:
                    raise ValueError(f"Two tiles share the id '{t.id}'")
                seen.add(t.id)
                if t.x + t.w > grid.cols or t.y + t.h > grid.rows:
                    raise ValueError(f"Tile '{t.id}' on page '{p.id}' is outside the grid")
                for cx in range(t.x, t.x + t.w):
                    for cy in range(t.y, t.y + t.h):
                        if (cx, cy) in used:
                            raise ValueError(f"Tiles '{used[cx, cy]}' and '{t.id}' overlap on page '{p.id}'")
                        used[cx, cy] = t.id
                if t.kind == "folder" and t.options["page"] not in page_ids:
                    raise ValueError(f"Folder '{t.id}' points to a missing page")
        return self


def layout_errors(e: ValidationError) -> list[dict]:
    """[{'loc':'pages.0.tiles.3','msg':'...'}] for the editor and the log. Never includes input values."""
    return [{"loc": ".".join(map(str, x["loc"])), "msg": x["msg"].removeprefix("Value error, ")}
            for x in e.errors(include_input=False, include_url=False, include_context=False)]


def public_layout(layout: Layout) -> dict:
    """What a pad receives: no settings (except "trackpad", "night", "interface", "units", "followApps") and no action arguments (paths, snippets, shortcuts).
    Each tile gains "mode" ("tap"|"repeat"|"hold"), "logo" (see logo_key) and its effective "confirm"; "action" becomes {"id"},
    "icon" is the effective one and "custom" says it was chosen on the pad."""
    out = layout.model_dump(exclude={"settings"})
    out["trackpad"] = layout.settings.trackpad.model_dump()
    out["night"] = layout.settings.night.model_dump()
    out["interface"] = layout.settings.interface.model_dump()
    out["units"], out["followApps"] = layout.settings.units, layout.settings.followApps
    for page, src in zip(out["pages"], layout.pages):
        for d, tile in zip(page["tiles"], src.tiles):
            d["mode"], d["confirm"] = press_mode(tile), needs_confirm(tile)
            d["action"] = {"id": tile.action.id} if tile.action else None
            d["logo"] = logo_key(tile)
            d["custom"] = d.pop("customIcon") is not None
            d["icon"] = tile.customIcon or tile.icon
            if tile.kind == "music":
                d["options"]["favourites"] = [{"name": f["name"]} for f in d["options"]["favourites"]]
            d.pop("repeat")
    return out


def layout_assets(layout: Layout) -> set[str]:
    """Every uploaded picture the layout uses."""
    icons = [i for p in layout.pages for i in (p.icon, *(x for t in p.tiles for x in (t.icon, t.customIcon)))]
    return {i[6:] for i in icons if i and i.startswith("asset:")} | {t.image for t in layout.customThemes if t.image}


# ---------------------------------------------------------------- host settings, catalog and setup
class HostConfig(M):
    """config/host.json, all optional. Command-line options win over it."""
    port: int = Field(PORT, ge=1024, le=65535)
    name: str = Field("dpad", pattern=r"^[a-z0-9]([a-z0-9-]{0,30}[a-z0-9])?$")   # <name>.local


class CatalogApp(M):
    """packs/apps.json: an app DPAD can recognise on any PC."""
    id: Annotated[str, Field(pattern=r"^[a-z0-9-]{1,40}$")]
    name: str
    category: Literal["browser", "music", "video", "chat", "meeting", "office", "notes", "code", "design", "game", "creator", "files", "utility"]
    names: list[str] = Field(default_factory=list)        # Start-menu names, exact, any case
    targets: list[str] = Field(default_factory=list)      # AppUserModelIDs or their prefixes ("SpotifyAB.SpotifyMusic_*")
    match: list[str] = Field(default_factory=list)        # process names
    pack: str | None = None                               # its page in packs/<pack>.json
    player: str | None = None                             # its PlayerId
    browser: Browser | None = None
    popular: bool = False                                 # offered first in setup


class SetupChoices(M):
    apps: list[str] = Field(default_factory=list, max_length=60)       # CatalogApp ids, in order
    packs: list[str] = Field(default_factory=list, max_length=20)
    player: str = "auto"
    theme: ThemeId = "graphite"
    weather: Place | None = None
    units: Literal["c", "f"] = "c"
    keyboard: bool = True                                             # a pad may type
    screen: Literal["small", "standard", "large"] = "standard"        # iPad mini / 9.7-11 / 12.9: picks the grid


class HostStatus(M):
    version: str
    port: int
    urls: list[str]
    windows: str
    python: str
    paired: int
    connected: int
    browsers: list[Browser]                     # with the extension connected
    waitingBrowsers: list[dict[str, str]]       # [{"id","name"}] Firefox add-ons asking to connect
    extensionPath: str                          # folder to load in Chromium browsers
    firefoxPath: str                            # the add-on built for Firefox, "" if that failed
    firstRun: bool                              # no layout has been saved yet
    checks: list[dict[str, Any]]                # [{"id","ok":bool|null,"title","fix"}] firewall, network profile, Python, ...


# ---------------------------------------------------------------- Python interfaces
Publish = Callable[[dict], None]   # call on the event loop thread; use loop.call_soon_threadsafe elsewhere


class Action(Protocol):
    async def run(self, args: dict, phase: str) -> None: ...   # phase: "up" | "down" | "repeat"


class Provider(Protocol):
    async def start(self, publish: Publish) -> None: ...       # publishes initial values, then changes only
    async def stop(self) -> None: ...
    async def set_active(self, active: bool) -> None: ...      # True while at least one pad is connected


Setter = Callable[[float], Awaitable[None]]
OpHandler = Callable[[dict], Awaitable[None]]                  # args already validated

# dpad/win/__init__.py exports exactly:
#   ACTIONS: dict[str, Action]        every id in ACTION_SPECS
#   SETTERS: dict[str, Setter]        every key in SET_KEYS
#   OPS: dict[str, OpHandler]         every op in WIN_OPS
#   PROVIDERS: list[Provider]
#   pointer(k, dx, dy, b) -> None     synchronous and fast; ptr messages
#   release_all() -> None             release held keys and buttons; hub calls it on pad disconnect
#                                     (only when that pad held something) and at shutdown
#   configure(settings: Settings) -> None   called before start() and after each layout change
#   watch_apps(refs: dict[str, AppRef]) -> None   app tiles by id, for apps.open; called with configure()
#   watch_music(tiles) -> None        music tiles of the layout; called with configure()
#   logo_ref(key: str) -> AppRef | None     what a player's logo key stands for, for get_logo
#   find_places(query)                place search for the editor
# Process names (match, exe, app.focused, autoOpen, options.app) compare ignoring case.
#   get_artwork(hash: str) -> tuple[bytes, str] | None      (data, mime type)
#   get_logo(ref: AppRef) -> bytes | None                   PNG; blocking; the host calls it in a thread
#   list_apps() -> list[AppInfo]      blocking; the host calls it in a thread
# Importing dpad.win must not touch the machine; start() does.
#
# dpad/server/tabs.py exports: OPS (every op in TAB_OPS), PROVIDERS, register(app: FastAPI) -> None.
# All failures the user should see are raised as ActionError.
