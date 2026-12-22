""""Start with Windows": a per-user Run entry that uses pythonw, so no console appears."""
import sys
from pathlib import Path

from dpad import contract as C
from dpad.server.logs import log

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
NAME = "DPAD"


def pythonw() -> str:
    exe = Path(sys.executable).with_name("pythonw.exe")
    return str(exe if exe.is_file() else sys.executable)


def command() -> str:
    # A Run entry has no working directory, so name the script by full path.
    return f'"{pythonw()}" "{C.ROOT / "dpad" / "__main__.py"}"'


class Registry:
    """HKEY_CURRENT_USER only."""

    def get(self) -> str | None:
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
                return winreg.QueryValueEx(k, NAME)[0]
        except FileNotFoundError:
            return None

    def set(self, value: str | None) -> None:
        import winreg
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
            if value is not None:
                winreg.SetValueEx(k, NAME, 0, winreg.REG_SZ, value)
                return
            try:
                winreg.DeleteValue(k, NAME)
            except FileNotFoundError:
                pass


def enabled(registry=None) -> bool:
    return (registry or Registry()).get() is not None


def set_enabled(on: bool, registry=None) -> None:
    if registry is None and C.dry_run():
        log.info("Dry run: start with Windows %s", "on" if on else "off")
        return
    (registry or Registry()).set(command() if on else None)
