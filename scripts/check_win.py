"""Self test: what DPAD can do on this PC. Paste the result into a bug report.

  .venv\\Scripts\\python scripts\\check_win.py

It only reads. It changes nothing, sends no keys and uses no internet, and it prints no names of people, devices,
networks, apps or songs."""
import asyncio
import os
import platform
import struct
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ["DPAD_DRY_RUN"] = "1"        # no action can run, and the weather is not fetched
WAIT = 6.0
problems = 0


def line(mark: str, name: str, detail: object = "") -> None:
    print(f"{mark:<8}{name}{': ' + str(detail) if detail != '' else ''}")


def check(name: str, ok: bool, detail: object = "") -> None:
    global problems
    problems += not ok
    line("ok" if ok else "PROBLEM", name, detail)


def have(name: str, there: bool, detail: object = "", without: str = "none on this PC") -> None:
    """Something a PC may well lack."""
    line("ok" if there else "none", name, detail if there else without)


async def main() -> None:
    try:
        from dpad import contract as C, win
        from dpad.win import _win32, caps, openapps, system
    except ImportError as e:
        return check("DPAD loads", False, f"{e.name} is missing. Run the installer again")

    store = "windowsapps" in getattr(sys, "_base_executable", sys.executable).lower()
    check("Windows", caps.supported(), caps.name() + ("" if caps.supported() else ". DPAD needs Windows 10 1809 or later"))
    check("Python", (3, 11) <= sys.version_info[:2] <= (3, 13) and not store,
          f"{platform.python_version()}, {struct.calcsize('P') * 8}-bit{', from the Microsoft Store' if store else ''}")
    for feature, there in caps.features().items():
        check(f"parts for {feature}", there, "" if there else "missing. Run the installer again")

    state, bad = {}, []

    def publish(patch: dict) -> None:
        for key, value in patch.items():
            try:
                state.update(C.validate_patch({key: value}))
            except ValueError:
                bad.append(key)

    win.configure(C.Settings())
    running, slow = [], []
    for p in win.PROVIDERS:
        name = f"{type(p).__module__.rsplit('.', 1)[-1]}.{type(p).__name__}"
        start = time.perf_counter()
        try:
            await p.start(publish)
            running.append(p)
        except Exception as e:
            check(f"{name} starts", False, type(e).__name__)
        if time.perf_counter() - start > 2:
            slow.append(f"{name} {time.perf_counter() - start:.1f} s")
    try:
        for p in running:
            await p.set_active(True)
        await asyncio.sleep(WAIT)
        cpu, start = time.process_time(), time.perf_counter()
        await asyncio.sleep(WAIT)
        used = (time.process_time() - cpu) / (time.perf_counter() - start)

        check("state is valid", not bad, ", ".join(sorted(set(bad))))
        check("starts quickly", not slow, ", ".join(slow))
        check("work while a pad watches", used < 0.1, f"{used:.1%} of one processor core")
        get = state.get
        have("sound output", bool(get("audio.devices")), f"{len(get('audio.devices') or [])} connected")
        line("ok", "apps playing sound", len(get("audio.sessions") or []))
        have("microphone", bool(getattr(win.audio.provider, "mics", None)))
        line("ok", "media sessions", len(get("media.sessions") or []))
        have("brightness", "display.brightness" in state, {"wmi": "built-in screen", "vcp": "external monitor"}.get(system.brightness._method, ""),
             "no display here can be adjusted")
        have("battery", bool(get("stats.battery")))
        check("system stats", all(k in state for k in ("stats.cpu", "stats.ram", "stats.disk", "stats.net")))
        wifi, tooth = get("wifi.now") or {}, get("bluetooth.now") or {}
        have("Wi-Fi", bool(wifi.get("on")), "names hidden, because Location is off in Windows' privacy settings" if wifi.get("blocked") else "on",
             "no adapter, or switched off")
        have("Bluetooth", tooth.get("on") is not None, "on" if tooth.get("on") else "off")
        line("ok", "dark mode", "on" if get("system.darkMode") else "off")
        line("ok", "hibernate", "on" if caps.can_hibernate() else "off")
        line("ok", "sleep", "modern standby" if caps.modern_standby() else "classic")
        line("ok", "displays", caps.displays())
        check("windows can be seen", isinstance(_win32.app_windows(), list), len(_win32.app_windows()))
        check("the app in front is known", openapps.focus._seen is not None or not _win32.GetForegroundWindow())
        try:
            apps = len(await asyncio.to_thread(win.list_apps))
        except Exception as e:
            apps = type(e).__name__
        check("Start menu can be read", isinstance(apps, int) and apps > 0, apps)
    finally:
        for p in running:
            try:
                await p.stop()
            except Exception as e:
                check(f"{type(p).__name__} stops", False, type(e).__name__)


if __name__ == "__main__":
    print("DPAD self test")
    asyncio.run(main())
    print(f"{problems} problem{'s' * (problems != 1)} found" if problems else "Everything DPAD needs is here")
    sys.exit(bool(problems))
