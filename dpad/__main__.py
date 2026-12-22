"""python -m dpad [--port N] [--host ADDR] [--no-tray] [--no-mdns]   (port and name can also be set in config/host.json)"""
import sys
from pathlib import Path

if not __package__:     # started as a script (the Windows startup entry)
    sys.path[0] = str(Path(__file__).resolve().parent.parent)

import argparse
import asyncio
import ctypes
import http.client
import msvcrt
import socket
import subprocess
import time

import uvicorn

from dpad import contract as C
from dpad.server import config, files, logs, net, startup
from dpad.server.app import create_app
from dpad.server.status import elevated


WS_MAX = 4_000_000      # a tab list with icons is large; the hub holds pads to MAX_PAD_MESSAGE
RUNNING = "DPAD is already running. Look for its icon near the clock, behind the ^ arrow."


def say(text: str) -> None:
    if sys.stdout is not None:      # never through logging: this carries the pairing code
        try:
            print(text, flush=True)
        except (OSError, ValueError):   # a closed or very old console
            pass


def alert(text: str) -> None:
    """pythonw has no console, so a refusal to start must be shown some other way."""
    logs.log.error("%s", text)
    if sys.stdout is None and not C.dry_run():
        ctypes.windll.user32.MessageBoxW(None, text, "DPAD", 0x40040)   # information, topmost


# ---------------------------------------------------------------- one copy, one port
class Lock:
    """Two copies on different ports would still fight over the same tokens, layout and log. Windows drops the lock if DPAD dies."""

    def __init__(self):
        self.file = None

    def take(self) -> bool:
        """False only when another copy holds it."""
        try:
            self.file = open(C.data_dir() / "dpad.lock", "a+b")
        except OSError:
            return True             # a folder that cannot be written to is reported on its own
        try:
            self.file.seek(0)
            msvcrt.locking(self.file.fileno(), msvcrt.LK_NBLCK, 1)
            return True
        except OSError:
            self.drop()
            return False

    def drop(self) -> None:
        if self.file:
            self.file.close()
            self.file = None


def bind(host: str, port: int) -> socket.socket:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)      # or another program could share the port
        s.bind((host, port))
    except OSError:
        s.close()
        raise
    return s


def is_dpad(port: int) -> bool:
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
    try:
        c.request("GET", "/")
        r = c.getresponse()
        return r.getheader("X-Dpad") is not None or b"<title>DPAD" in r.read(4000)
    except (OSError, http.client.HTTPException):
        return False
    finally:
        c.close()


def owner(port: int) -> str | None:
    """The program that listens on a port, if Windows tells."""
    import psutil
    try:
        pid = next(c.pid for c in psutil.net_connections("tcp") if c.laddr and c.laddr.port == port and c.status == psutil.CONN_LISTEN)
        return psutil.Process(pid).name() if pid else None
    except (StopIteration, psutil.Error, OSError):
        return None


def free_port(host: str, port: int) -> int:
    for n in range(port + 10, port + 200, 10):
        if n < 65536:
            try:
                bind(host, n).close()
                return n
            except OSError:
                continue
    return port + 1 if port < 65535 else port - 1


def taken(host: str, port: int) -> str:
    who = owner(port)
    return (f"DPAD cannot start, because port {port} is {'used by ' + who if who else 'used by another program or kept by Windows'}.\n\n"
            f"To use another port, save this text in the file {config.host_file()}:\n"
            f'{{"port": {free_port(host, port)}}}\n\n'
            "Then run scripts\\firewall.ps1 again, start DPAD, and open the new address on the iPad.")


def claim(host: str, port: int, patience: float = 4.0) -> socket.socket | str:
    """The port, or why not. After a restart Windows may need a moment to let go of it."""
    end = time.monotonic() + patience
    while True:
        try:
            return bind(host, port)
        except OSError:
            if is_dpad(port):
                return RUNNING
            if owner(port) or time.monotonic() >= end:
                return taken(host, port)
            time.sleep(0.25)


# ---------------------------------------------------------------- run
async def serve(args, sock: socket.socket, win, tabs, notice: str | None = None) -> bool:
    """Run until quit. True if a restart was asked for."""
    app = create_app(win, tabs, port=args.port, name=args.name, notices=[notice] if notice else [], fixed_port=args.fixed)
    hub, pairing, store = app.state.hub, app.state.pairing, app.state.store
    # A pad that lost its Wi-Fi is noticed within the ping time, and whatever it held is let go.
    # No compression: older iPads are reported to drop compressed sockets.
    server = uvicorn.Server(uvicorn.Config(app, log_config=None, access_log=False, proxy_headers=False, server_header=False, ws_max_size=WS_MAX,
                                           ws_ping_interval=10, ws_ping_timeout=10, ws_per_message_deflate=False, timeout_graceful_shutdown=2))
    loop = asyncio.get_running_loop()
    restart = False
    icon = None

    def stop(again: bool = False) -> None:
        nonlocal restart
        restart = again
        server.should_exit = True
    app.state.restart = lambda: stop(True)

    def forget() -> None:
        try:
            pairing.forget_all()
        finally:
            loop.call_soon_threadsafe(hub.disconnect_all, C.CLOSE_BAD_TOKEN)

    def show() -> None:
        from dpad.server import tray
        tray.show_pairing(*pairing.code(), net.urls(args.name, args.port))

    async def welcome() -> None:
        """First run: show that DPAD started, and what to do next. The setup page holds the pairing code too."""
        from dpad.server import tray
        while not server.started:
            await asyncio.sleep(0.1)
        try:
            if not (store.first_run and await asyncio.to_thread(tray.open_editor, args.port, True)):
                await asyncio.to_thread(show)
        except Exception as e:
            logs.failure("Showing the first steps", e)

    tasks = []
    if not args.no_tray:
        try:
            from dpad.server import tray
            icon = tray.create(tray.Controls(
                show_pairing=show, open_editor=lambda: tray.open_editor(args.port),
                startup_enabled=startup.enabled, toggle_startup=lambda: startup.set_enabled(not startup.enabled()),
                restart=lambda: loop.call_soon_threadsafe(stop, True), forget_all=forget,
                quit=lambda: loop.call_soon_threadsafe(stop)))
            icon.run_detached()
        except Exception as e:      # the pad and the editor work without it
            logs.failure("Showing the tray icon", e)
            icon = None
        if not pairing.paired():
            tasks.append(asyncio.create_task(welcome()))
    else:
        say(f"Pairing code (5 minutes, one use): {pairing.code()[0]}")
    say(f"DPAD on {net.urls(args.name, args.port, [])[0]}  editor http://127.0.0.1:{args.port}/editor")

    if not args.no_mdns:
        tasks.append(asyncio.create_task(net.Advertiser(args.port, args.name).run()))
    try:
        await server.serve(sockets=[sock])
    finally:
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        if icon:
            icon.stop()
    return restart


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="dpad")
    ap.add_argument("--port", type=int)
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--no-tray", action="store_true")
    ap.add_argument("--no-mdns", action="store_true")
    argv = sys.argv[1:] if argv is None else argv
    args = ap.parse_args(argv)
    logs.setup()
    if elevated():      # apps it opens would be administrators too
        alert("DPAD must not run as administrator. Start it from the DPAD shortcut or a normal window.")
        return 1
    for folder in (C.data_dir(), C.config_dir()):
        if not files.writable(folder):
            alert(f"DPAD cannot save files in this folder:\n{folder}\n\nMove the DPAD folder to a place you own, such as Documents, then start it again.")
            return 1
    settings, notice = config.load()
    args.fixed = args.port is not None
    args.port, args.name = args.port or settings.port, settings.name
    lock = Lock()
    if not lock.take():
        alert(RUNNING)
        return 1
    sock = None
    try:
        sock = claim(args.host, args.port)
        if isinstance(sock, str):
            alert(sock)
            return 1
        from dpad import win
        from dpad.server import tabs
        restart = asyncio.run(serve(args, sock, win, tabs, notice))
    except KeyboardInterrupt:
        return 0
    except Exception as e:
        logs.failure("DPAD", e)
        alert(f"DPAD stopped because of a problem. Start it again. If it keeps happening, look in:\n{C.data_dir() / 'logs' / 'dpad.log'}")
        return 1
    finally:
        if isinstance(sock, socket.socket):
            sock.close()
        lock.drop()         # before a new copy starts
    if restart:
        subprocess.Popen([startup.pythonw() if sys.stdout is None else sys.executable, "-m", "dpad", *argv], cwd=C.ROOT)
    return 0


if __name__ == "__main__":
    sys.exit(main())
