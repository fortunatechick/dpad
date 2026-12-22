"""Rotating log file, and exception logging that never records messages (they may hold snippet text)."""
import logging
import os
import sys
import time
import traceback
from logging.handlers import RotatingFileHandler

from dpad import contract as C

log = logging.getLogger("dpad")


class LogFile(RotatingFileHandler):
    """Windows cannot rename a file that another program has open. Then keep writing to it and try again later."""
    later = 0.0

    def shouldRollover(self, record) -> bool:
        return time.monotonic() >= self.later and bool(super().shouldRollover(record))

    def doRollover(self) -> None:
        if self.stream:
            self.stream.close()
            self.stream = None
        aside = self.baseFilename + ".tmp"
        try:
            os.replace(self.baseFilename, aside)        # first, so that a refusal has not moved the older ones
            for i in range(self.backupCount, 0, -1):
                old = aside if i == 1 else f"{self.baseFilename}.{i - 1}"
                if os.path.exists(old):
                    os.replace(old, f"{self.baseFilename}.{i}")
        except OSError:
            self.later = time.monotonic() + 60
        self.stream = self._open()


def setup() -> None:
    handlers: list[logging.Handler] = []
    try:
        folder = C.data_dir() / "logs"
        folder.mkdir(parents=True, exist_ok=True)
        handlers.append(LogFile(folder / "dpad.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8"))
    except OSError:                     # the start says so in words
        pass
    if sys.stderr is not None:          # pythonw has no console
        handlers.append(logging.StreamHandler())
    if not handlers:
        handlers.append(logging.NullHandler())
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s",
                        handlers=handlers, force=True)
    for noisy in ("websockets", "uvicorn", "zeroconf", "comtypes", "PIL", "httpx"):   # their debug output includes message bodies
        logging.getLogger(noisy).setLevel(logging.WARNING)


def failure(what: str, e: BaseException) -> None:
    log.error("%s failed: %s\n%s", what, type(e).__name__, "".join(traceback.format_tb(e.__traceback__)))
