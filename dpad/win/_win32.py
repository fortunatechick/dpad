"""Small ctypes layer: input injection, window lookup and process facts. Nothing runs on import."""
from __future__ import annotations

import ctypes
import ntpath
from ctypes import wintypes as w
from functools import lru_cache

from dpad.contract import ActionError

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
dwmapi = ctypes.WinDLL("dwmapi")

ULONG_PTR = ctypes.c_size_t


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", w.LONG), ("dy", w.LONG), ("mouseData", w.DWORD), ("dwFlags", w.DWORD),
                ("time", w.DWORD), ("dwExtraInfo", ULONG_PTR)]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", w.WORD), ("wScan", w.WORD), ("dwFlags", w.DWORD), ("time", w.DWORD),
                ("dwExtraInfo", ULONG_PTR)]


class _U(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", w.DWORD), ("u", _U)]


WNDENUMPROC = ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)


def _sig(dll, name, res, *args):
    f = getattr(dll, name)
    f.restype, f.argtypes = res, args
    return f


SendInput = _sig(user32, "SendInput", w.UINT, w.UINT, ctypes.POINTER(INPUT), ctypes.c_int)
MapVirtualKey = _sig(user32, "MapVirtualKeyExW", w.UINT, w.UINT, w.UINT, w.HANDLE)
GetKeyboardLayout = _sig(user32, "GetKeyboardLayout", w.HANDLE, w.DWORD)
GetForegroundWindow = _sig(user32, "GetForegroundWindow", w.HWND)
SetForegroundWindow = _sig(user32, "SetForegroundWindow", w.BOOL, w.HWND)
BringWindowToTop = _sig(user32, "BringWindowToTop", w.BOOL, w.HWND)
ShowWindowAsync = _sig(user32, "ShowWindowAsync", w.BOOL, w.HWND, ctypes.c_int)
AttachThreadInput = _sig(user32, "AttachThreadInput", w.BOOL, w.DWORD, w.DWORD, w.BOOL)
AllowSetForegroundWindow = _sig(user32, "AllowSetForegroundWindow", w.BOOL, w.DWORD)
_IsIconic = _sig(user32, "IsIconic", w.BOOL, w.HWND)
_IsVisible = _sig(user32, "IsWindowVisible", w.BOOL, w.HWND)
_GetAncestor = _sig(user32, "GetAncestor", w.HWND, w.HWND, w.UINT)
_GetWindow = _sig(user32, "GetWindow", w.HWND, w.HWND, w.UINT)
_GetText = _sig(user32, "GetWindowTextW", ctypes.c_int, w.HWND, w.LPWSTR, ctypes.c_int)
_GetClass = _sig(user32, "GetClassNameW", ctypes.c_int, w.HWND, w.LPWSTR, ctypes.c_int)
_GetPid = _sig(user32, "GetWindowThreadProcessId", w.DWORD, w.HWND, ctypes.POINTER(w.DWORD))
_ExStyle = _sig(user32, "GetWindowLongW", w.LONG, w.HWND, ctypes.c_int)
_EnumWindows = _sig(user32, "EnumWindows", w.BOOL, WNDENUMPROC, w.LPARAM)
_EnumChildWindows = _sig(user32, "EnumChildWindows", w.BOOL, w.HWND, WNDENUMPROC, w.LPARAM)
PostMessage = _sig(user32, "PostMessageW", w.BOOL, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
SendMessageTimeout = _sig(user32, "SendMessageTimeoutW", w.LPARAM, w.HWND, w.UINT, w.WPARAM, w.LPCWSTR,
                          w.UINT, w.UINT, ctypes.POINTER(ctypes.c_size_t))
_SetWindowPos = _sig(user32, "SetWindowPos", w.BOOL, w.HWND, w.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                     ctypes.c_int, w.UINT)
LockWorkStation = _sig(user32, "LockWorkStation", w.BOOL)
GetCurrentThreadId = _sig(kernel32, "GetCurrentThreadId", w.DWORD)
SetThreadExecutionState = _sig(kernel32, "SetThreadExecutionState", w.DWORD, w.DWORD)
_OpenProcess = _sig(kernel32, "OpenProcess", w.HANDLE, w.DWORD, w.BOOL, w.DWORD)
CloseHandle = _sig(kernel32, "CloseHandle", w.BOOL, w.HANDLE)
_GetCurrentProcess = _sig(kernel32, "GetCurrentProcess", w.HANDLE)
_ImageName = _sig(kernel32, "QueryFullProcessImageNameW", w.BOOL, w.HANDLE, w.DWORD, w.LPWSTR,
                  ctypes.POINTER(w.DWORD))
_ProcAumid = _sig(kernel32, "GetApplicationUserModelId", w.LONG, w.HANDLE, ctypes.POINTER(w.UINT), w.LPWSTR)
_OpenToken = _sig(advapi32, "OpenProcessToken", w.BOOL, w.HANDLE, w.DWORD, ctypes.POINTER(w.HANDLE))
_TokenInfo = _sig(advapi32, "GetTokenInformation", w.BOOL, w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD,
                  ctypes.POINTER(w.DWORD))
_SubCount = _sig(advapi32, "GetSidSubAuthorityCount", ctypes.POINTER(ctypes.c_ubyte), ctypes.c_void_p)
_SubAuth = _sig(advapi32, "GetSidSubAuthority", ctypes.POINTER(w.DWORD), ctypes.c_void_p, w.DWORD)
_Cloaked = _sig(dwmapi, "DwmGetWindowAttribute", w.LONG, w.HWND, w.DWORD, ctypes.c_void_p, w.DWORD)

# Class names are the same in every language. The desktop, taskbars, tray overflow, and Task View (10, then 11).
SHELL_CLASSES = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd", "NotifyIconOverflowWindow",
                 "TopLevelWindowForOverflowXamlIsland", "TaskListThumbnailWnd", "MultitaskingViewFrame",
                 "XamlExplorerHostIslandWindow", "ForegroundStaging"}
# Start, Search, notifications, the emoji panel and the lock screen
SHELL_EXES = {"startmenuexperiencehost.exe", "searchhost.exe", "searchapp.exe", "searchui.exe", "shellexperiencehost.exe",
              "textinputhost.exe", "lockapp.exe", "logonui.exe"}
FRAME, CORE = "ApplicationFrameWindow", "Windows.UI.Core.CoreWindow"


def send_inputs(items: list[INPUT]) -> int:
    """How many events Windows accepted."""
    if not items:
        return 0
    return SendInput(len(items), (INPUT * len(items))(*items), ctypes.sizeof(INPUT))


def mouse(flags: int, dx: int = 0, dy: int = 0, data: int = 0) -> INPUT:
    i = INPUT(type=0)
    i.mi = MOUSEINPUT(dx, dy, data & 0xFFFFFFFF, flags, 0, 0)
    return i


# ---------------------------------------------------------------- processes
def process_path(pid: int) -> str:
    h = _OpenProcess(0x1000, False, pid)
    if not h:
        return ""
    try:
        buf, n = ctypes.create_unicode_buffer(32768), w.DWORD(32768)
        return buf.value if _ImageName(h, 0, buf, ctypes.byref(n)) else ""
    finally:
        CloseHandle(h)


def process_aumid(pid: int) -> str:
    """AppUserModelID of a packaged (Store) app, else ''."""
    h = _OpenProcess(0x1000, False, pid)
    if not h:
        return ""
    try:
        buf, n = ctypes.create_unicode_buffer(512), w.UINT(512)
        return buf.value if _ProcAumid(h, ctypes.byref(n), buf) == 0 else ""
    finally:
        CloseHandle(h)


def _integrity(process) -> int | None:
    token = w.HANDLE()
    if not _OpenToken(process, 0x8, ctypes.byref(token)):
        return None
    try:
        buf, n = ctypes.create_string_buffer(256), w.DWORD()
        if not _TokenInfo(token, 25, buf, 256, ctypes.byref(n)):
            return None
        sid = ctypes.cast(buf, ctypes.POINTER(ctypes.c_void_p))[0]
        return _SubAuth(sid, _SubCount(sid)[0] - 1)[0]
    finally:
        CloseHandle(token)


@lru_cache(1)
def _own_integrity() -> int:
    return _integrity(_GetCurrentProcess()) or 0x2000


def check_reachable(hwnd: int | None = None, why: str = "An administrator app is in front; Windows blocks DPAD there") -> None:
    """SendInput into an administrator app fails silently, so ask first."""
    hwnd = hwnd or GetForegroundWindow()
    if not hwnd:
        return
    level, h = None, _OpenProcess(0x1000, False, window_pid(hwnd))
    if h:
        try:
            level = _integrity(h)
        finally:
            CloseHandle(h)
    if level is None or level > _own_integrity():
        raise ActionError(why)


# ---------------------------------------------------------------- windows
def window_pid(hwnd) -> int:
    pid = w.DWORD()
    _GetPid(hwnd, ctypes.byref(pid))
    return pid.value


def window_thread(hwnd) -> int:
    return _GetPid(hwnd, None)


def window_title(hwnd) -> str:
    buf = ctypes.create_unicode_buffer(512)
    _GetText(hwnd, buf, 512)
    return buf.value


def window_class(hwnd) -> str:
    buf = ctypes.create_unicode_buffer(256)
    _GetClass(hwnd, buf, 256)
    return buf.value


def is_iconic(hwnd) -> bool:
    return bool(_IsIconic(hwnd))


def show_behind(hwnd) -> None:
    """Un-minimise without focus, at the back."""
    ShowWindowAsync(hwnd, 4)
    _SetWindowPos(hwnd, 1, 0, 0, 0, 0, 0x4013)      # bottom; keep size, place and focus; asynchronous


def root_owner(hwnd) -> int | None:
    return _GetAncestor(hwnd, 3)


def app_pid(hwnd) -> int:
    """The process behind a window, looking through the frame that hosts Store apps."""
    pid = window_pid(hwnd)
    if window_class(hwnd) != FRAME:
        return pid
    found = []

    def cb(child, _):
        p = window_pid(child)
        if p != pid:
            found.append(p)
        return not found

    _EnumChildWindows(hwnd, WNDENUMPROC(cb), 0)
    return found[0] if found else pid


def process_exe(pid: int) -> str:
    """'Spotify.exe', as the file is named. Protected processes hide their path but not their name."""
    if path := process_path(pid):
        return ntpath.basename(path)
    try:
        import psutil
        return psutil.Process(pid).name() if pid else ""
    except Exception:
        return ""


def window_exe(hwnd) -> str:
    return process_exe(app_pid(hwnd)).lower()


def is_shell(hwnd) -> bool:
    """The desktop, taskbar, Start and the like: never something to close, move or type in."""
    return window_class(hwnd) in SHELL_CLASSES or window_exe(hwnd) in SHELL_EXES


def app_windows() -> list[int]:
    """Normal app windows, front to back; those on other virtual desktops come last."""
    here, elsewhere = [], []

    def cb(hwnd, _):
        ex = _ExStyle(hwnd, -20)
        if not _IsVisible(hwnd) or ex & 0x80 or (_GetWindow(hwnd, 4) and not ex & 0x40000):
            return True
        cls = window_class(hwnd)
        if cls in SHELL_CLASSES or cls == CORE or not window_title(hwnd):
            return True
        c = w.DWORD()
        _Cloaked(hwnd, 14, ctypes.byref(c), 4)
        if not c.value:
            here.append(hwnd)
        elif c.value == 2 and cls != FRAME:
            elsewhere.append(hwnd)
        return True

    _EnumWindows(WNDENUMPROC(cb), 0)
    return here + elsewhere
