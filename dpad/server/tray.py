"""Tray icon. Its callbacks run on the tray thread and hop to the server loop where needed."""
import json
import os
import subprocess
import webbrowser
from dataclasses import dataclass
from typing import Callable

import pystray
from PIL import Image, ImageDraw

from dpad import contract as C
from dpad.server import startup
from dpad.server.logs import failure, log


@dataclass
class Controls:
    show_pairing: Callable[[], None]
    open_editor: Callable[[], None]
    startup_enabled: Callable[[], bool]
    toggle_startup: Callable[[], None]
    restart: Callable[[], None]
    forget_all: Callable[[], None]
    quit: Callable[[], None]


def _safe(what: str, fn: Callable[[], None]):
    def clicked(icon=None, item=None):
        try:
            fn()
        except Exception as e:
            failure(what, e)
    return clicked


def menu(c: Controls) -> pystray.Menu:
    item = pystray.MenuItem
    return pystray.Menu(
        item("Show QR and pairing code", _safe("Showing the code", c.show_pairing), default=True),
        item("Open editor", _safe("Opening the editor", c.open_editor)),
        item("Start with Windows", _safe("Changing startup", c.toggle_startup),
             checked=lambda _: c.startup_enabled()),
        item("Restart", _safe("Restarting", c.restart)),
        item("Forget all pads", _safe("Forgetting pads", c.forget_all)),
        item("Quit", _safe("Quitting", c.quit)),
    )


def image() -> Image.Image:
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((2, 2, 61, 61), 12, fill=(32, 36, 44, 255))
    for x in (12, 36):
        for y in (12, 36):
            d.rounded_rectangle((x, y, x + 16, y + 16), 4, fill=(110, 190, 255, 255))
    return img


def show_pairing(code: str, seconds: float, urls: list[str]) -> None:
    """urls: the best address first, then the others."""
    info = {"code": code, "seconds": seconds, "url": urls[0], "others": urls[1:4]}
    if C.dry_run():
        log.info("Dry run: pairing window")
        return
    p = subprocess.Popen([startup.pythonw(), "-m", "dpad.server.pairwindow"], cwd=C.ROOT, stdin=subprocess.PIPE,
                         env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    p.stdin.write(json.dumps(info).encode())
    p.stdin.close()


def open_editor(port: int, setup: bool = False) -> bool:
    """False if there is no browser to open it in."""
    if C.dry_run():
        log.info("Dry run: open %s", "setup" if setup else "editor")
        return True
    return webbrowser.open(f"http://127.0.0.1:{port}/editor/" + ("#setup" if setup else ""))


def create(controls: Controls) -> pystray.Icon:
    return pystray.Icon("dpad", image(), "DPAD", menu(controls))
