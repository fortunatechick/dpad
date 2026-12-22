"""The apps DPAD knows, ready pages of shortcuts, and first layouts. Reads only packs/; see docs/PACKS.md."""
from __future__ import annotations

import copy
import json
import ntpath
import re
from functools import lru_cache
from typing import Any, Iterable

from dpad import contract as C

GRIDS = {"small": (6, 6), "standard": (8, 6), "large": (10, 7)}
BAR = {"small": 860, "standard": 860, "large": 1200}      # px for page names, beside the status text, in landscape
MAX_PAGES = 30
SUBPAGES = ("numpad", "keys", "timers", "power")          # left out in this order when a layout would have too many pages


# ---------------------------------------------------------------- packs/
@lru_cache(1)
def _apps() -> tuple[C.CatalogApp, ...]:
    return tuple(C.CatalogApp.model_validate(a) for a in json.loads((C.packs_dir() / "apps.json").read_text("utf-8")))


@lru_cache(1)
def _packs() -> dict[str, dict]:
    files = sorted(p for p in C.packs_dir().glob("*.json") if p.name != "apps.json")
    return {p.stem: json.loads(p.read_text("utf-8")) for p in files}


def apps() -> list[C.CatalogApp]:
    return [a.model_copy(deep=True) for a in _apps()]


def packs() -> list[dict]:
    """app is the catalog id of the main app, or "" for a page that belongs to no single app."""
    return [{"id": id, "name": p["name"], "app": (p["apps"] or [""])[0], "about": p["about"]} for id, p in _packs().items()]


# ---------------------------------------------------------------- installed apps
_NOT_AN_APP = re.compile(r"\.(url|html?|txt|chm|pdf|rtf|msc|md)$|^https?:", re.I)
_NOT_ITS_NAME = re.compile(r"\b(uninstall|help|manual|website|web site|documentation|release notes|readme|safe mode|reset|updater?)\b", re.I)
_ARCH = re.compile(r"\s*\((x?\d\d[ -]?bits?|x64|x86|arm64)\)", re.I)
_VERSION = re.compile(r"\s+v?\d[\d.]*$", re.I)
_WEB_APP = re.compile(r"_crx_|^[a-z0-9-]+(\.[a-z0-9-]+)+-[0-9a-f]{8}_", re.I)      # a site installed from a browser


def _plain(name: str) -> str:
    """'OBS Studio (64bit)' -> 'obs studio', 'Adobe Photoshop 2025' -> 'adobe photoshop'."""
    return _VERSION.sub("", _ARCH.sub("", name.strip())).casefold()


def _target_fits(patterns: Iterable[str], target: str) -> bool:
    t = target.casefold()
    return any(t.startswith(p[:-1].casefold()) if p.endswith("*") else t == p.casefold() for p in patterns)


_COMMON = {"app", "browser", "desktop", "editor", "for", "media", "microsoft", "adobe", "player", "studio", "the", "windows"}


def _program_fits(app: C.CatalogApp, info: C.AppInfo) -> bool:
    """A translated name, such as 'Lecteur multimédia VLC': the program must be right and the name must share a word.
    The word keeps other programs built on the same .exe out, such as Tor Browser's firefox.exe."""
    if ntpath.basename(info.target).casefold() not in [m.casefold() for m in app.match]:
        return False
    words = {w for n in (app.name, *app.names) for w in re.findall(r"\w{3,}", n.casefold())} - _COMMON
    return bool(words & set(re.findall(r"\w{3,}", info.name.casefold())))


def _ref(app: C.CatalogApp, info: C.AppInfo) -> C.AppRef:
    exe = ntpath.basename(info.target).casefold()
    match = next((m for m in app.match if m.casefold() == exe), app.match[0] if app.match else None)
    return C.AppRef(target=info.target, match=None if _WEB_APP.search(info.target) else match)


def installed(found: list[C.AppInfo]) -> dict[str, C.AppRef]:
    """Surest test first, over all apps, so a Start-menu entry goes to the app it fits best and to no other."""
    left = [i for i in found if not _NOT_AN_APP.search(i.target) and not _NOT_ITS_NAME.search(i.name)]
    tests = (lambda a, i: not _WEB_APP.search(i.target) and _target_fits(a.targets, i.target),
             lambda a, i: i.name.strip().casefold() in [n.casefold() for n in (a.names or [a.name])],
             lambda a, i: _plain(i.name) in [n.casefold() for n in (a.names or [a.name])],
             _program_fits)
    out: dict[str, C.AppRef] = {}
    for test in tests:
        for app in _apps():
            hits = [i for i in left if test(app, i)]
            if hits and app.id not in out:
                out[app.id] = _ref(app, hits[0])
            if hits:
                left = [i for i in left if i not in hits]
    return {a.id: out[a.id] for a in _apps() if a.id in out}


# ---------------------------------------------------------------- ready pages
def _fresh(want: str, used: set[str]) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", want.lower()).strip("-")[:50] or "tile"
    n, id = 1, base
    while id in used:
        n, id = n + 1, f"{base}-{n + 1}"
    used.add(id)
    return id


def _used(layout: C.Layout | None) -> set[str]:
    return {i for p in layout.pages for i in (p.id, *(t.id for t in p.tiles))} if layout else set()


def _set_focus(action: dict, ref: C.AppRef) -> None:
    if action["id"] == "macro.run":
        action = action["args"]["steps"][0]["action"]      # the later steps go to the same window
    if action["id"] == "key.shortcut":
        action.setdefault("args", {}).setdefault("focus", ref.model_dump())


def _pack_page(pack_id: str, used: set[str], refs: dict[str, C.AppRef]) -> dict:
    pack = _packs()[pack_id]
    page = copy.deepcopy(pack["page"])
    page["id"] = _fresh(pack_id, used)
    # With two of its apps installed the page cannot know which one is meant: the keys go to the window in front.
    known = [refs[a] for a in pack["apps"] if a in refs]
    ref = known[0] if len(known) == 1 and known[0].match and pack.get("focus", True) else None
    for t in page["tiles"]:
        t["id"] = _fresh(f"{pack_id}-{t.get('label') or t['kind']}", used)
        if ref and t.get("action"):
            _set_focus(t["action"], ref)
    return page


def page(pack_id: str, layout: C.Layout | None = None, refs: dict[str, C.AppRef] | None = None) -> C.Page:
    return C.Page.model_validate(_pack_page(pack_id, _used(layout), refs or {}))


# ---------------------------------------------------------------- filling a grid
def _spread(n: int, size: int) -> list[int]:
    """n whole sizes that add up to size, the larger ones first."""
    return [size // n + (i < size % n) for i in range(n)]


def _counts(n: int, rows: int, cols: int) -> list[int]:
    """Tiles per row, fullest row first. Within a row all are equally wide if that keeps the rows alike."""
    even = [d for d in range(cols, 0, -1) if cols % d == 0]

    def ways(left: int, rows: int, top: int) -> Iterable[list[int]]:
        if rows == 0:
            if left == 0:
                yield []
            return
        for d in even:
            if d <= min(top, left):
                yield from ([d, *rest] for rest in ways(left - d, rows - 1, d))
    best = min(ways(n, rows, cols), key=lambda c: (c[0] / c[-1], c), default=None)
    return best if best and best[0] <= 2 * best[-1] else _spread(rows, n)


def _fill(tiles: list[dict], x: int, y: int, w: int, h: int, per_row: int | None = None) -> list[dict]:
    """Lays tiles over a w by h area without gaps. There must be at least one and at most w * h."""
    n = len(tiles)
    rows = min(h, n, -(-n // per_row) if per_row else h)
    rows = max(rows, -(-n // w))
    it = iter(tiles)
    for count, height in zip(_counts(n, rows, w), _spread(rows, h)):
        left = x
        for width in _spread(count, w):
            next(it).update(x=left, y=y, w=width, h=height)
            left += width
        y += height
    return tiles


# ---------------------------------------------------------------- tiles
def _tile(kind: str, label: str = "", icon: str | None = None, x: int = 0, y: int = 0, w: int = 1, h: int = 1, **kw: Any) -> dict:
    return dict(kind=kind, label=label, icon=icon, x=x, y=y, w=w, h=h, **kw)


def _btn(label: str, icon: str | None, action: str, state: str | None = None, repeat: bool | None = None, **args: Any) -> dict:
    return _tile("button", label, icon, action=dict(id=action, args=args), stateKey=state, repeat=repeat)


def _key(label: str, icon: str, keys: str, repeat: bool | None = None) -> dict:
    return _btn(label, icon, "key.shortcut", repeat=repeat, keys=keys)


def _folder(label: str, icon: str, page: str) -> dict:
    return _tile("folder", label, icon, options={"page": page})


def _open(label: str, ref: C.AppRef, icon: str | None = None) -> dict:
    return _tile("button", label[:40], icon, action=dict(id="app.open", args=ref.model_dump()))


def _volume(**at: int) -> dict:
    return _tile("slider", "Volume", "volume", stateKey="audio.volume", **at)


def _mute() -> dict:
    return _btn("Mute", "volume-off", "audio.mute.toggle", "audio.muted")


def _mic() -> dict:
    return _btn("Mic mute", "mic-off", "mic.toggle", "mic.muted")


def _play() -> dict:
    return _btn("Play", "play-pause", "media.playPause", "media.playing")


def _back_home() -> dict:
    return _folder("Back to Home", "home", "home")


# ---------------------------------------------------------------- pages every layout has
def _home(cols: int, rows: int, weather: bool, items: list[dict]) -> list[dict]:
    half = cols // 2
    clock = half // 2 + half % 2 if weather else half
    tiles = [_tile("nowplaying", "Now playing", w=half, h=2), _tile("clock", "Clock", x=half, w=clock)]
    if weather:
        tiles.append(_tile("weather", "Weather", x=half + clock, w=half - clock))
    tiles += [_tile("stats", "System", x=half, y=1, w=half),
              _volume(y=2, w=half), _tile("slider", "Brightness", "sun", x=half, y=2, w=half, stateKey="display.brightness")]
    quick = [_mute(), _mic(), _play(), _btn("Snip", "screenshot-area", "screenshot.area"),
             _btn("Dark mode", "moon", "system.darkMode.toggle", "system.darkMode"), _btn("Lock", "lock", "system.lock"),
             _btn("Clipboard", "clipboard", "clipboard.history"),
             _btn("Keep awake", "coffee", "system.keepAwake.toggle", "system.keepAwake"),
             _btn("Desktop", "desktop", "window.showDesktop"), _btn("Emoji", "emoji", "emoji.panel")]
    return tiles + _fill(quick[:cols], 0, 3, cols, 1) + _fill(items, 0, 4, cols, rows - 4)


def _media(cols: int, rows: int) -> list[dict]:
    mixer = 2 if cols < 8 else 3
    left = cols - mixer
    skip = [_btn("Previous", "previous", "media.previous"), _btn("Back 10 s", "back-10", "media.skip", seconds=-10), _play(),
            _btn("Skip 10 s", "forward-10", "media.skip", seconds=10), _btn("Next", "next", "media.next")]
    order = [_btn("Shuffle", "shuffle", "media.shuffle.toggle"), _btn("Repeat", "repeat", "media.repeat.cycle")]
    output = _btn("Output", "speaker", "audio.output.next")
    video = [_btn("Fullscreen", "fullscreen", "youtube.fullscreen"), _btn("Captions", "captions", "youtube.captions"),
             _btn("Slower", "slower", "youtube.slower"), _btn("Faster", "faster", "youtube.faster")]
    mute = {**_mute(), "x": left - 1, "y": rows - 3}
    tiles = [_tile("nowplaying", "Now playing", w=left, h=rows - 3), _volume(y=rows - 3, w=left - 1), mute,
             _tile("mixer", "Mixer", x=left, w=mixer, h=rows - 2)]
    if cols < 8:
        return tiles + _fill([*skip, output], 0, rows - 2, cols, 1) + _fill([*order, *video], 0, rows - 1, cols, 1)
    top = [*skip, *order, output] + ([_btn("Stop", "x", "media.stop"), _btn("Desktop", "desktop", "window.showDesktop")] if cols > 8 else [])
    mic = _tile("slider", "Mic level", "mic", x=5, y=rows - 1, w=cols - 5, stateKey="mic.level")
    return tiles + _fill(top, 0, rows - 2, cols, 1) + _fill([*video, _mic()], 0, rows - 1, 5, 1) + [mic]


def _tabs(cols: int, rows: int) -> list[dict]:
    side = [_btn("Previous", "arrow-left", "browser.previousTab"), _btn("Next", "arrow-right", "browser.nextTab"),
            _btn("New", "tab-new", "browser.newTab"), _btn("Close", "tab-close", "browser.closeTab"),
            _btn("Reopen", "tab-reopen", "browser.reopenTab"), _btn("Reload", "reload", "browser.reload"),
            _btn("Back", "arrow-left", "browser.back"), _btn("Forward", "arrow-right", "browser.forward"),
            _btn("Zoom out", "zoom-out", "browser.zoomOut"), _btn("Zoom in", "zoom-in", "browser.zoomIn"),
            _btn("Reset zoom", "zoom-reset", "browser.zoomReset"), _btn("Find", "search", "browser.find"),
            _btn("Full screen", "fullscreen", "window.fullscreen"), _btn("Last tab", "tab", "browser.jumpTab", index=9)]
    return [_tile("tabs", "Tabs", w=cols - 2, h=rows)] + _fill(side[:2 * rows], cols - 2, 0, 2, rows)


def _windows(cols: int, rows: int) -> list[dict]:
    return _fill([
        _btn("Snap left", "snap-left", "window.snapLeft"), _btn("Snap right", "snap-right", "window.snapRight"),
        _btn("Maximise", "maximize", "window.maximize"), _btn("Minimise", "minimize", "window.minimize"),
        _btn("Desktop", "desktop", "window.showDesktop"), _btn("Task View", "task-view", "window.taskView"),
        _btn("Prev desk", "arrow-left", "desktop.previous"), _btn("Next desk", "arrow-right", "desktop.next"),
        _btn("Screenshot", "screenshot", "screenshot.full"), _btn("Snip", "screenshot-area", "screenshot.area"),
        _btn("Next screen", "app-switcher", "window.nextMonitor"), _btn("Full screen", "fullscreen", "window.fullscreen"),
        _btn("New desk", "desktop-new", "desktop.new"), _btn("Close desk", "desktop-close", "desktop.close"),
        _btn("Emoji", "emoji", "emoji.panel"), _btn("Close window", "x", "window.close")], 0, 0, cols, rows, cols // 2)


def _shortcuts(cols: int, rows: int, folders: list[dict]) -> list[dict]:
    keys = [_key("Copy", "copy", "ctrl+c"), _key("Paste", "paste", "ctrl+v"), _key("Cut", "cut", "ctrl+x"), _key("Undo", "undo", "ctrl+z"),
            _key("Redo", "redo", "ctrl+y"), _key("Save", "save", "ctrl+s"), _key("Select all", "select-all", "ctrl+a"),
            _key("Find", "search", "ctrl+f"), _key("New", "plus", "ctrl+n"), _key("Print", "file", "ctrl+p"),
            _btn("Clipboard", "clipboard", "clipboard.history"), _btn("Switch app", "app-switcher", "window.appSwitcher"),
            _key("Search PC", "search", "win+s"), _key("Quick panel", "sliders", "win+a"),
            _key("Task Manager", "gauge", "ctrl+shift+esc"), _key("Explorer", "folder", "win+e"),
            _key("Rename", "note", "f2"), _key("Escape", "escape", "esc")]
    return _fill([*keys, *folders], 0, 0, cols, rows, cols // 2)


def _trackpad(cols: int, rows: int, keyboard: bool) -> list[dict]:
    pad = rows - 3 if keyboard else rows
    side = [_key("Copy", "copy", "ctrl+c"), _key("Paste", "paste", "ctrl+v"),
            _btn("Back", "arrow-left", "browser.back"), _btn("Forward", "arrow-right", "browser.forward"),
            _btn("Volume down", "volume-down", "audio.volumeDown"), _btn("Volume up", "volume-up", "audio.volumeUp"),
            _btn("Task View", "task-view", "window.taskView"), _btn("Desktop", "desktop", "window.showDesktop"),
            _play(), _key("Undo", "undo", "ctrl+z"), _key("Cut", "cut", "ctrl+x"), _key("Select all", "select-all", "ctrl+a")]
    if not keyboard:
        side = [_key("Escape", "escape", "esc"), _key("Enter", "enter", "enter"), *side]
    tiles = [_tile("trackpad", "Trackpad", w=cols - 2, h=pad)] + _fill(side[:2 * pad], cols - 2, 0, 2, pad)
    return tiles + ([_tile("keyboard", "Keyboard", y=pad, w=cols, h=3)] if keyboard else [])


def _timers(cols: int, rows: int) -> list[dict]:
    half = cols // 2
    return [_tile("timer", "Timer", "timer", w=half, h=rows - 1), _tile("pomodoro", "Pomodoro", "tomato", x=half, w=half, h=rows - 3),
            _tile("timer", "Stopwatch", "stopwatch", x=half, y=rows - 3, w=half, h=2, options={"mode": "stopwatch"}),
            {**_back_home(), "y": rows - 1, "w": cols}]


def _power(cols: int, rows: int) -> list[dict]:
    return _fill([_btn("Lock", "lock", "system.lock"), _btn("Display off", "display-off", "system.displayOff"),
                  _btn("Sleep", "sleep", "system.sleep"), _btn("Restart", "restart", "system.restart"),
                  _btn("Shut down", "power", "system.shutdown"), _back_home()], 0, 0, cols, rows, 2)


def _numpad(cols: int, rows: int) -> list[dict]:
    side = [_key("Copy", "copy", "ctrl+c"), _key("Paste", "paste", "ctrl+v"), _key("Undo", "undo", "ctrl+z"), _back_home()]
    return [_tile("numpad", "Numpad", "numpad", w=cols - 2, h=rows)] + _fill(side, cols - 2, 0, 2, rows, 1)


def _keys(cols: int, rows: int) -> list[dict]:
    return _fill([
        _key("Escape", "escape", "esc"), _key("Up", "arrow-up", "up", True), _key("Enter", "enter", "enter"), _key("Page up", "arrow-up", "pageup", True),
        _key("Left", "arrow-left", "left", True), _key("Down", "arrow-down", "down", True), _key("Right", "arrow-right", "right", True),
        _key("Page down", "arrow-down", "pagedown", True),
        _key("Start", "arrow-left", "home"), _key("End", "arrow-right", "end"), _key("Backspace", "backspace", "backspace", True),
        _key("Delete", "x", "delete", True),
        _key("Tab", "tab", "tab"), _key("Space", "keyboard", "space"), _key("Menu", "more", "menu"), _back_home()], 0, 0, cols, rows, 4)


def _apps_page(tiles: list[dict]) -> tuple[dict, list[dict]]:
    """Its own grid, as large as it has to be: 60 apps and 20 folders still fit."""
    n = len(tiles)
    cols, rows = next((c, r) for c, r in ((8, 6), (10, 8), (12, 8), (16, 12)) if n <= c * r)
    return dict(cols=cols, rows=rows), _fill(tiles, 0, 0, cols, rows, 4 if n <= 4 * rows else None)


# ---------------------------------------------------------------- first layouts
def _bar_fits(names: list[str], screen: str) -> bool:
    return sum(len(n) * 8 + 18 for n in names) <= BAR[screen]


def _build(choices: C.SetupChoices, app_tiles: list[dict], refs: dict[str, C.AppRef]) -> C.Layout:
    cols, rows = GRIDS[choices.screen]
    pack_ids = list(dict.fromkeys(choices.packs))
    names = {"home": "Home", "media": "Media", "music": "Music", "tabs": "Tabs", "windows": "Windows", "shortcuts": "Shortcuts",
             "trackpad": "Trackpad", "devices": "Devices", "settings": "Settings"}
    in_bar = _bar_fits([*names.values(), *(_packs()[p]["page"]["name"] for p in pack_ids)], choices.screen)
    subs = [s for i, s in enumerate(SUBPAGES) if len(names) + 1 + len(pack_ids) + len(SUBPAGES) - i <= MAX_PAGES]

    used = {*names, *SUBPAGES, "apps"}
    pack_pages = [_pack_page(p, used, refs) for p in pack_ids]
    for p in pack_pages:
        p["nav"] = in_bar

    look = {"timers": ("Timers", "timer"), "keys": ("Keys", "keyboard"), "numpad": ("Numpad", "numpad"), "power": ("Power", "power")}
    folders = [_folder(*look[s], s) for s in look if s in subs]
    room = cols * (rows - 4) - len(folders)
    more = not in_bar or len(app_tiles) > room
    if more:
        folders.insert(0, _folder("All apps" if in_bar else "Apps", "app", "apps"))
    shown = app_tiles[:room - more]

    content = {
        "home": _home(cols, rows, choices.weather is not None, copy.deepcopy(shown) + folders), "media": _media(cols, rows),
        "music": [_tile("music", "Music", w=cols, h=rows, options={"player": choices.player})], "tabs": _tabs(cols, rows),
        "windows": _windows(cols, rows), "shortcuts": _shortcuts(cols, rows, [_folder(*look[s], s) for s in ("keys", "numpad") if s in subs]),
        "trackpad": _trackpad(cols, rows, choices.keyboard),
        "devices": [_tile("devices", "Devices", w=cols, h=rows)], "settings": [_tile("settings", "Settings", w=cols, h=rows)]}
    icons = {"home": "home", "media": "play-pause", "music": "music", "tabs": "tab", "windows": "desktop", "shortcuts": "keyboard",
             "trackpad": "trackpad", "devices": "bluetooth", "settings": "settings"}
    pages = [dict(id=i, name=names[i], icon=icons[i], tiles=t) for i, t in content.items()]
    if more:
        behind = [] if in_bar else [_folder(p["name"], p.get("icon") or "app", p["id"]) for p in pack_pages]
        grid, tiles = _apps_page(behind + copy.deepcopy(app_tiles))
        pages.append(dict(id="apps", name="Apps", icon="app", nav=not in_bar, grid=grid, tiles=tiles))
    pages += pack_pages
    make = {"timers": _timers, "keys": _keys, "numpad": _numpad, "power": _power}
    pages += [dict(id=s, name=look[s][0], icon=look[s][1], nav=False, tiles=make[s](cols, rows)) for s in look if s in subs]
    for p in pages:
        for t in p["tiles"]:
            t.setdefault("id", _fresh(f"{p['id']}-{t['label'] or t['kind']}", used))
    return C.Layout.model_validate(dict(
        theme=choices.theme, grid=dict(cols=cols, rows=rows), pages=pages,
        settings=dict(weather=choices.weather and choices.weather.model_dump(), units=choices.units)))


def setup(choices: C.SetupChoices, refs: dict[str, C.AppRef]) -> C.Layout:
    """A full layout from the wizard's answers. Chosen apps that are not in refs are not installed, and are left out."""
    known = {a.id: a for a in _apps()}
    chosen = [known[i] for i in dict.fromkeys(choices.apps)]
    tiles = [_open(a.name, refs[a.id]) for a in chosen if a.id in refs]
    # A few chosen apps would leave Home with one or two huge tiles: the basics complete the row.
    same = {"file-explorer": "Files", "settings": "PC settings", "task-manager": "Task Manager"}
    have = {same.get(a.id) for a in chosen if a.id in refs}
    spare = [t for t in _basics() if t["label"] not in have]
    return _build(choices, tiles + spare[:max(0, GRIDS[choices.screen][0] - len(tiles))], refs)


def _basics() -> list[dict]:
    """What every Windows 10 and 11 PC can open. Links go to the default browser."""
    return [_open("Files", C.AppRef(target="Microsoft.Windows.Explorer", match="explorer.exe")),
            _open("Downloads", C.AppRef(kind="path", target="%USERPROFILE%\\Downloads"), "folder-open"),
            _open("Web", C.AppRef(kind="url", target="https://duckduckgo.com/"), "globe"),
            _open("YouTube", C.AppRef(kind="url", target="https://www.youtube.com/"), "video"),
            _open("PC settings", C.AppRef(kind="url", target="ms-settings:"), "settings"),
            _key("Task Manager", "gauge", "ctrl+shift+esc"), _key("Search PC", "search", "win+s"), _key("Start menu", "app", "win")]


def default_layout() -> C.Layout:
    return _build(C.SetupChoices(), _basics(), {})
