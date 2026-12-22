"""Opening and focusing apps, browser and YouTube keys, window and desktop commands, macros."""
from __future__ import annotations

import asyncio
import ctypes
import ntpath
import os
import re
import subprocess
from functools import lru_cache

from dpad.contract import ActionError, AppInfo, AppRef

from . import _win32, caps, keys
from .base import dry, exe_key, log

# Process names. Firefox and Chromium relatives share their parent's shortcuts.
BROWSERS = {
    "chrome": {"chrome.exe"}, "brave": {"brave.exe"}, "edge": {"msedge.exe"}, "opera": {"opera.exe"}, "vivaldi": {"vivaldi.exe"},
    "firefox": {"firefox.exe", "librewolf.exe", "waterfox.exe", "floorp.exe", "zen.exe"},
    "chromium": {"chromium.exe", "arc.exe", "thorium.exe", "comet.exe", "whale.exe", "ulaa.exe", "iridium.exe", "iron.exe",
                 "slimjet.exe", "sidekick.exe", "wavebox.exe", "maxthon.exe", "duckduckgo.exe"},
}
BROWSER_OF = {exe: id for id, exes in BROWSERS.items() for exe in exes}
# Browsers that keep a common file name but live in their own folder
BY_FOLDER = {"chrome.exe": ("\\chromium\\", "\\centbrowser\\", "\\helium\\", "\\supermium\\"),
             "browser.exe": ("\\yandexbrowser\\", "\\coccoc\\")}
BROWSER_NAMES = {"edge": "Edge", "chromium": "That browser"}
# Programs that run whatever they are given: with arguments they would be a way around "no scripts, no shell"
INTERPRETERS = {"cmd.exe", "powershell.exe", "powershell_ise.exe", "pwsh.exe", "wscript.exe", "cscript.exe", "mshta.exe",
                "rundll32.exe", "regsvr32.exe", "wsl.exe", "wslg.exe", "bash.exe", "sh.exe", "msiexec.exe", "wt.exe", "conhost.exe",
                "openconsole.exe", "python.exe", "pythonw.exe", "py.exe", "pyw.exe", "node.exe", "deno.exe", "bun.exe", "perl.exe",
                "ruby.exe", "php.exe", "java.exe", "javaw.exe", "autohotkey.exe", "forfiles.exe", "pcalua.exe", "msbuild.exe",
                "installutil.exe", "regasm.exe", "regsvcs.exe", "cmstp.exe", "hh.exe", "control.exe", "schtasks.exe", "reg.exe",
                "regedit.exe", "sc.exe", "net.exe", "netsh.exe", "wmic.exe", "certutil.exe", "bitsadmin.exe", "curl.exe", "ssh.exe",
                "runas.exe", "mmc.exe", "at.exe", "ftp.exe", "odbcconf.exe", "scriptrunner.exe"}
# Never asked to close, along with DPAD itself
KEEP = _win32.SHELL_EXES | {"explorer.exe", "applicationframehost.exe", "sihost.exe", "dwm.exe", "csrss.exe", "winlogon.exe",
                            "wininit.exe", "services.exe", "lsass.exe", "svchost.exe", "smss.exe", "taskhostw.exe",
                            "runtimebroker.exe", "ctfmon.exe", "conhost.exe", "system"}
ADMIN = "{} runs as administrator, so Windows blocks DPAD there"
LAUNCH_WAIT = 15.0    # a cold start on a busy PC can take several seconds
UNINSTALLER = re.compile(r"\bunins\w*\.exe$", re.I)       # whatever the shortcut is called in the user's language
_tasks: set[asyncio.Task] = set()


# ---------------------------------------------------------------- focus
def _in_front(hwnd: int) -> bool:
    fg = _win32.GetForegroundWindow()
    return bool(fg) and (fg == hwnd or _win32.root_owner(fg) == hwnd)


def _nudge() -> None:
    """An empty mouse event: Windows lets the process that sent the last input change the front window."""
    _win32.send_inputs([_win32.mouse(0)])


async def activate(hwnd: int, name: str) -> None:
    """Bring a window to the front and confirm it, or raise."""
    if _win32.is_iconic(hwnd):
        _win32.ShowWindowAsync(hwnd, 9)
    for attempt in range(3):
        if _in_front(hwnd):
            return
        _nudge()
        if attempt < 2:
            _win32.SetForegroundWindow(hwnd)
        else:
            me, other = _win32.GetCurrentThreadId(), _win32.window_thread(_win32.GetForegroundWindow())
            joined = other and other != me and _win32.AttachThreadInput(me, other, True)
            try:
                _win32.BringWindowToTop(hwnd)
                _win32.SetForegroundWindow(hwnd)
            finally:
                if joined:
                    _win32.AttachThreadInput(me, other, False)
        for _ in range(25):
            if _in_front(hwnd):
                return
            await asyncio.sleep(0.01)
    _win32.check_reachable(hwnd, ADMIN.format(name))
    raise ActionError(f"Windows would not bring {name} to the front")


def _exe_of(ref: AppRef) -> str | None:
    if ref.match:
        return ref.match.lower()
    target = ref.where()
    return ntpath.basename(target).lower() if ref.kind != "url" and target.lower().endswith(".exe") else None


def find_window(ref: AppRef) -> int | None:
    exe = _exe_of(ref)
    if exe is None and ref.kind != "app":
        return None
    for hwnd in _win32.app_windows():
        if exe:
            if _win32.window_exe(hwnd) == exe:
                return hwnd
        elif _win32.process_aumid(_win32.app_pid(hwnd)).lower() == ref.target.lower():
            return hwnd
    return None


@lru_cache(256)
def app_name(aumid: str) -> str:
    """Start-menu name for an AppUserModelID. Needs COM on the calling thread."""
    try:
        from win32com.shell import shell
        item = shell.SHCreateItemFromParsingName("shell:AppsFolder\\" + aumid, None, shell.IID_IShellItem)
        return item.GetDisplayName(0)
    except Exception:
        stem = ntpath.basename(aumid).split("!")[0].split("_")[0]
        return stem.removesuffix(".exe").split(".")[-1] or "App"


def _label(ref: AppRef) -> str:
    if exe := _exe_of(ref):
        return exe.removesuffix(".exe")
    if ref.kind == "app":           # "Maker.TheApp_1a2b3c!App" -> "TheApp"
        return ntpath.basename(ref.target).split("!")[0].split("_")[0].split(".")[-1] or "That app"
    return "The link" if ref.kind == "url" else ntpath.basename(ref.target.rstrip("\\/")) or "That drive"


async def focus_app(ref: AppRef) -> None:
    if dry(f"focus {ref.kind} {ref.target}"):
        return
    hwnd = find_window(ref)
    if hwnd is None:
        raise ActionError(f"{_label(ref)} is not open")
    await activate(hwnd, _label(ref))


# ---------------------------------------------------------------- open
def _installed(aumid: str) -> bool:
    """Ask before opening: for an unknown app Windows may show an unrelated folder instead of failing."""
    try:
        import pythoncom
        from win32com.shell import shell
    except ImportError:
        return True
    try:
        shell.SHCreateItemFromParsingName("shell:AppsFolder\\" + aumid, None, shell.IID_IShellItem)
        return True
    except pythoncom.com_error:
        return False


def _why(e: OSError, ref: AppRef) -> str:
    if e.winerror == 740:
        return f"{_label(ref)} needs to run as administrator, so DPAD cannot open it"
    if e.winerror == 1223:
        return "It was cancelled on the PC"
    if e.winerror == 1155:
        return "No app on this PC opens that"
    return f"Could not open {_label(ref)}"


def _launch(ref: AppRef) -> None:
    """Blocking. Opens through Windows itself or as an argument list, never a command line."""
    target = ref.where()
    try:
        AppRef.model_validate(ref.model_dump())     # again: a variable in the path may have changed since it was saved
    except ValueError:
        raise ActionError(f"DPAD cannot open {_label(ref)}") from None
    if ref.args and ntpath.basename(target).lower() in INTERPRETERS:
        raise ActionError("DPAD does not run commands or scripts")
    ole = ctypes.WinDLL("ole32")
    started = ole.CoInitializeEx(None, 2) >= 0
    try:
        if ref.kind == "path" and not os.path.lexists(target):       # lexists: Store apps' .exe links cannot be followed
            raise ActionError(f"{_label(ref)} was not found on this PC")
        if ref.kind == "app":
            if not _installed(target):
                raise ActionError(f"{_label(ref)} is not installed on this PC")
            os.startfile("shell:AppsFolder\\" + target)
        elif ref.args:
            subprocess.Popen([target, *ref.args], cwd=ntpath.dirname(target), close_fds=True,
                             creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP)
        elif ref.kind == "path" and target.lower().endswith(".exe"):
            os.startfile(target, cwd=ntpath.dirname(target))
        else:
            os.startfile(target)
    except OSError as e:
        log.warning("open failed: Windows error %s", e.winerror)
        raise ActionError(_why(e, ref)) from None
    finally:
        if started:
            ole.CoUninitialize()


async def _bring_up(ref: AppRef, before: int | None) -> None:
    """After a launch, put the new window in front unless the user has moved to another one."""
    for _ in range(int(LAUNCH_WAIT / 0.1)):
        await asyncio.sleep(0.1)
        hwnd = find_window(ref)
        if hwnd is None:
            continue
        if not _in_front(hwnd) and _win32.GetForegroundWindow() in (before, None):
            try:
                await activate(hwnd, _label(ref))
            except ActionError as e:
                log.info("%s", e)
        return


async def open_app(ref: AppRef, wait: bool = False) -> None:
    if dry(f"open {ref.kind} {ref.target}"):
        return
    hwnd = find_window(ref)
    if hwnd is not None:
        return await activate(hwnd, _label(ref))
    before = _win32.GetForegroundWindow()
    _nudge()
    _win32.AllowSetForegroundWindow(0xFFFFFFFF)
    await asyncio.to_thread(_launch, ref)
    if ref.kind == "app" or _exe_of(ref):
        task = asyncio.ensure_future(_bring_up(ref, before))
        if wait:
            await task
        else:
            _tasks.add(task)
            task.add_done_callback(_tasks.discard)


async def close_app(match: str) -> None:
    """Ask every window of an app to close, as its X does. An app with unsaved work may ask first; nothing is killed."""
    exe = exe_key(match)
    if dry(f"close app {exe}"):
        return
    name = exe.removesuffix(".exe")
    if exe in KEEP:
        raise ActionError("That is a part of Windows, so DPAD leaves it open")
    windows = [h for h in _win32.app_windows() if _win32.window_exe(h) == exe]
    if not windows:
        raise ActionError(f"{name} is not open")
    windows = [h for h in windows if _win32.app_pid(h) != os.getpid()]
    if not windows:
        raise ActionError("DPAD cannot close itself")
    asked = sum(bool(_win32.PostMessage(h, 0x10, 0, 0)) for h in windows)       # WM_CLOSE
    if not asked:
        _win32.check_reachable(windows[0], ADMIN.format(name))
        raise ActionError(f"{name} did not accept that")


def list_apps() -> list[AppInfo]:
    """Everything in the Start menu. Blocking."""
    import pythoncom
    import win32com.client
    from pydantic import ValidationError
    try:
        pythoncom.CoInitialize()
        started = True
    except pythoncom.com_error:
        started = False
    try:
        found = {}
        for item in win32com.client.Dispatch("Shell.Application").NameSpace("shell:AppsFolder").Items():
            name, target = item.Name, item.Path
            if not name or name.lower().startswith("uninstall") or UNINSTALLER.search(target or ""):
                continue
            try:
                AppRef(target=target)
            except ValidationError:
                continue
            found[target] = AppInfo(name=name, target=target)
        item = None
        return sorted(found.values(), key=lambda a: a.name.casefold())
    finally:
        if started:
            pythoncom.CoUninitialize()


# ---------------------------------------------------------------- browsers
def browser_of(hwnd) -> str | None:
    """Which of BROWSERS a window belongs to."""
    exe = _win32.window_exe(hwnd)
    if exe in BY_FOLDER:
        path = _win32.process_path(_win32.app_pid(hwnd)).lower()
        if any(folder in path for folder in BY_FOLDER[exe]):
            return "chromium"
    return BROWSER_OF.get(exe)


async def focus_browser(which: str) -> str | None:
    """Bring it to the front and say which one it is. auto: the one in front, else the last used."""
    if dry(f"focus browser {which}"):
        return None if which == "auto" else which
    fits = lambda hwnd: (id := browser_of(hwnd)) and which in ("auto", id) and id
    fg = _win32.GetForegroundWindow()
    if fg and (id := fits(fg)):
        return id
    for hwnd in _win32.app_windows():      # front to back, so the first is the most recently used
        if id := fits(hwnd):
            await activate(hwnd, "the browser")
            return id
    raise ActionError("No browser is open" if which == "auto" else f"{BROWSER_NAMES.get(which, which.title())} is not open")


def _browser(shortcut: str, **other: str):
    """other: browsers whose own default differs."""
    async def run(a, phase):
        keys.tap(other.get(await focus_browser(a.browser), shortcut))
    return run


async def _jump(a, phase):
    await focus_browser(a.browser)
    keys.tap(f"ctrl+{a.index}")


def _youtube(shortcut: str):
    async def run(a, phase):
        if not dry("youtube key"):
            fg = _win32.GetForegroundWindow()       # the name is the same in every language, and part of every video's title
            if not fg or not browser_of(fg) or "youtube" not in _win32.window_title(fg).lower():
                raise ActionError("Bring the YouTube video to the front first")
        keys.tap(shortcut)
    return run


# ---------------------------------------------------------------- windows and desktops
def _keys(shortcut: str):
    async def run(a, phase):
        keys.tap(shortcut)
    return run


def _front() -> int:
    """The app window in front. Alt+F4 on the desktop or taskbar would offer to shut the PC down."""
    hwnd = _win32.GetForegroundWindow()
    if not hwnd or _win32.is_shell(hwnd):
        raise ActionError("No window is in front")
    _win32.check_reachable(hwnd)
    return hwnd


def _show(command: int, what: str):
    async def run(a, phase):
        if not dry(what):
            _win32.ShowWindowAsync(_front(), command)
    return run


def _window_keys(shortcut: str, monitors: int = 1):
    """Keys that only make sense with an app window in front."""
    async def run(a, phase):
        if not dry("window key"):
            if caps.displays() < monitors:
                raise ActionError("There is only one display")
            _front()
        keys.tap(shortcut)
    return run


# ---------------------------------------------------------------- macros
async def _macro(a, phase):
    from . import ACTIONS as ALL
    for n, step in enumerate(a.steps, 1):
        if step.delayMs:
            await asyncio.sleep(step.delayMs / 1000)
        try:
            if step.action.id == "app.open":
                await open_app(AppRef.model_validate(step.action.args), wait=True)
            else:
                await ALL[step.action.id].run(step.action.args, "up")
        except ActionError as e:
            raise ActionError(f"Step {n}: {e}") from None


async def _open(a, phase):
    await open_app(a)


async def _close(a, phase):
    await close_app(a.match)


ACTIONS = {
    "youtube.fullscreen": _youtube("f"), "youtube.captions": _youtube("c"),
    "youtube.faster": _youtube("shift+period"), "youtube.slower": _youtube("shift+comma"),
    # In Firefox and Vivaldi Ctrl+Tab may jump to the last used tab; these go by position.
    "browser.nextTab": _browser("ctrl+tab", firefox="ctrl+pagedown", vivaldi="ctrl+pagedown"),
    "browser.previousTab": _browser("ctrl+shift+tab", firefox="ctrl+pageup", vivaldi="ctrl+pageup"),
    "browser.newTab": _browser("ctrl+t"), "browser.closeTab": _browser("ctrl+w"),
    "browser.reopenTab": _browser("ctrl+shift+t"), "browser.reload": _browser("ctrl+r"),
    "browser.back": _browser("alt+left"), "browser.forward": _browser("alt+right"),
    "browser.zoomIn": _browser("ctrl+plus"), "browser.zoomOut": _browser("ctrl+minus"),
    "browser.zoomReset": _browser("ctrl+0"), "browser.find": _browser("ctrl+f"), "browser.jumpTab": _jump,
    "app.open": _open, "app.close": _close,
    "window.close": _window_keys("alt+f4"), "window.fullscreen": _window_keys("f11"),
    "window.nextMonitor": _window_keys("win+shift+right", 2), "window.previousMonitor": _window_keys("win+shift+left", 2),
    "window.snapLeft": _keys("win+left"), "window.snapRight": _keys("win+right"),
    "window.maximize": _show(3, "maximise window"), "window.minimize": _show(6, "minimise window"),
    "window.showDesktop": _keys("win+d"), "window.taskView": _keys("win+tab"),
    "window.appSwitcher": _keys("ctrl+alt+tab"),
    "desktop.next": _keys("win+ctrl+right"), "desktop.previous": _keys("win+ctrl+left"),
    "desktop.new": _keys("win+ctrl+d"), "desktop.close": _keys("win+ctrl+f4"),
    "screenshot.full": _keys("win+printscreen"), "screenshot.area": _keys("win+shift+s"),
    "clipboard.history": _keys("win+v"), "emoji.panel": _keys("win+period"),
    "macro.run": _macro,
}
