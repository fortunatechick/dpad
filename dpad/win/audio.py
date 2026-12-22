"""Master volume, microphone, per-app mixer and output switching.

All Core Audio work happens on one thread. Windows calls back on its own threads; those callbacks only
queue a re-read on ours."""
from __future__ import annotations

import ntpath
import sys

from dpad.contract import ActionError

from . import _win32
from .base import BaseProvider, LoopThread, dry, exe_key, log
from .caps import MISSING

RENDER, CAPTURE = 0, 1
MULTIMEDIA, COMMUNICATIONS = 1, 2
RESYNC = 20.0     # s between safety re-reads while a pad is connected (audio service restarts send no event)

RETRY, RETRY_MAX = 3.0, 30.0
NOTHING = {"audio.volume": 0.0, "audio.muted": False, "audio.devices": [], "audio.sessions": [], "mic.level": 0.0, "mic.muted": False}

# Some apps play their sound from a helper process, or show it as a second app: process -> (app id, name, process name).
_APPLE, _TIDAL = ("applemusic.exe", "Apple Music", "AppleMusic.exe"), ("tidal.exe", "TIDAL", "TIDAL.exe")
_AMAZON, _STEAM = ("amazon music.exe", "Amazon Music", "Amazon Music.exe"), ("steam.exe", "Steam", "steam.exe")
SAME_APP = {"applemusic.exe": _APPLE, "amplibraryagent.exe": _APPLE, "tidal.exe": _TIDAL, "tidalplayer.exe": _TIDAL,
            "amazon music.exe": _AMAZON, "amazon music helper.exe": _AMAZON, "steam.exe": _STEAM, "steamwebhelper.exe": _STEAM}
WEBVIEW = "msedgewebview2.exe"      # plays the sound of Teams, WhatsApp and others; the app is the process that started it


def app_id(match: str) -> str:
    """The mixer id of a process name."""
    id = exe_key(match)
    return SAME_APP[id][0] if id in SAME_APP else id


def friendly_name(path: str) -> str:
    """'C:\\...\\chrome.exe' -> 'Google Chrome'."""
    stem = ntpath.splitext(ntpath.basename(path))[0]
    try:
        import win32api
        lang, page = win32api.GetFileVersionInfo(path, r"\VarFileInfo\Translation")[0]
        name = win32api.GetFileVersionInfo(path, rf"\StringFileInfo\{lang:04X}{page:04X}\FileDescription")
        if name and name.strip():
            return name.strip()[:60]
    except Exception:
        pass
    return stem[:1].upper() + stem[1:]


def group_sessions(rows: list[tuple[str, str, float, bool]], exes: dict[str, str] | None = None) -> list[dict]:
    """(app id, name, volume, muted) per Windows session -> one entry per app. exes: app id -> process name."""
    apps: dict[str, dict] = {}
    for id, name, volume, muted in rows:
        a = apps.setdefault(id, dict(id=id, name=name, volume=0.0, muted=True, exe=(exes or {}).get(id, "")))
        a["volume"] = max(a["volume"], round(volume, 3))
        a["muted"] = a["muted"] and muted
    return sorted(apps.values(), key=lambda a: (a["id"] == "system", a["name"].casefold()))


class Audio(BaseProvider):
    def __init__(self):
        self.worker = LoopThread("dpad-audio")
        self._clear()
        self._apps: dict[int, tuple[str, str]] = {}      # pid -> (app id, name)
        self._names: dict[str, str] = {}                 # device id -> name
        self._exes: dict[str, str] = {}                  # app id -> process name
        self._fails = 0

    def _clear(self) -> None:
        self.enum = self.events = None
        self.speaker = None                              # (device id, endpoint volume)
        self.mics: list[tuple] = []
        self.watched: dict[str, tuple] = {}              # device id -> (endpoint volume, callback)
        self.managers: dict[str, tuple] = {}             # device id -> (session manager, callback)
        self.sessions: dict[str, tuple] = {}             # session instance -> (AudioSession, app id, name)
        self.pending: dict[str, object] = {}
        self.timer = None

    # ---- lifecycle
    async def start(self, publish) -> None:
        self._begin(publish)
        self.worker.start()
        await self.worker.call(self._rebuild)

    async def stop(self) -> None:
        if self.worker.loop:
            await self.worker.call(self._close)
            await self.worker.stop()
        await super().stop()

    async def set_active(self, active: bool) -> None:
        await super().set_active(active)
        if self.worker.loop:
            await self.worker.call(self._set_timer, active)

    def _set_timer(self, active: bool) -> None:
        if self.timer:
            self.timer.cancel()
            self.timer = None
        if active:
            if waiting := self.pending.pop("rebuild", None):       # a retry after an error may be far off
                waiting.cancel()
            self._soon("rebuild", 0)
            self.timer = self.worker.loop.call_later(RESYNC, self._set_timer, True)

    def _soon(self, what: str, delay: float) -> None:
        """Worker thread: run _rebuild or _levels once, shortly, however many events arrive."""
        if what not in self.pending:
            def go():
                self.pending.pop(what, None)
                getattr(self, "_" + what)()
            self.pending[what] = self.worker.loop.call_later(delay, go)

    def _poke(self, what: str, delay: float) -> None:
        self.worker.post(self._soon, what, delay)

    def _open(self) -> None:
        sys.coinit_flags = 0      # comtypes reads this on import: join the multithreaded apartment
        from pycaw.callbacks import MMNotificationClient
        from pycaw.utils import AudioUtilities
        poke = self._poke

        class DeviceEvents(MMNotificationClient):
            def on_default_device_changed(self, *a): poke("rebuild", 0.15)
            def on_device_added(self, *a): poke("rebuild", 0.15)
            def on_device_removed(self, *a): poke("rebuild", 0.15)
            def on_device_state_changed(self, *a): poke("rebuild", 0.15)

        enum = AudioUtilities.GetDeviceEnumerator()
        events = DeviceEvents()
        enum.RegisterEndpointNotificationCallback(events)
        self.enum, self.events = enum, events

    def _close(self) -> None:
        self._set_timer(False)
        for h in self.pending.values():
            h.cancel()
        for s in list(self.sessions):
            self._drop_session(s)
        for ep, cb in self.watched.values():
            self._quiet(ep.UnregisterControlChangeNotify, cb)
        for m, cb in self.managers.values():
            self._quiet(m.UnregisterSessionNotification, cb)
        if self.enum:
            self._quiet(self.enum.UnregisterEndpointNotificationCallback, self.events)
        self._clear()

    @staticmethod
    def _quiet(fn, *args) -> None:
        try:
            fn(*args)
        except Exception:
            pass      # the device or app is already gone

    # ---- reading (worker thread)
    def _default(self, flow: int, role: int):
        try:
            return self.enum.GetDefaultAudioEndpoint(flow, role)
        except Exception:
            return None

    def _watch(self, dev) -> tuple:
        """Endpoint volume with change events, kept while the device is a default."""
        id = dev.GetId()
        if id not in self.watched:
            from pycaw.callbacks import AudioEndpointVolumeCallback
            from pycaw.utils import AudioDevice
            poke = self._poke

            class VolumeEvents(AudioEndpointVolumeCallback):
                def on_notify(self, *a): poke("levels", 0.02)

            ep, cb = AudioDevice(id, None, {}, dev).EndpointVolume, VolumeEvents()
            ep.RegisterControlChangeNotify(cb)
            self.watched[id] = ep, cb
        return id, self.watched[id][0]

    def _outputs(self) -> list[tuple[str, object]]:
        from pycaw.utils import AudioUtilities
        col = self.enum.EnumAudioEndpoints(RENDER, 1)      # 1: active devices only
        out = []
        for i in range(col.GetCount()):
            dev = col.Item(i)
            id = dev.GetId()
            if id not in self._names:
                self._names[id] = AudioUtilities.CreateDevice(dev).FriendlyName or "Output"
            out.append((id, dev))
        return out

    def _rebuild(self) -> None:
        """Bind to the current devices and apps, then publish everything. Retries if Windows is not ready."""
        try:
            if self.enum is None:
                self._open()
            speaker = self._default(RENDER, MULTIMEDIA)
            self.speaker = self._watch(speaker) if speaker else None
            mics = {}
            for role in (MULTIMEDIA, COMMUNICATIONS):
                if dev := self._default(CAPTURE, role):
                    id, ep = self._watch(dev)
                    mics[id] = ep
            self.mics = list(mics.items())
            live = {i for i, _ in self.mics} | ({self.speaker[0]} if self.speaker else set())
            for id in set(self.watched) - live:
                ep, cb = self.watched.pop(id)
                self._quiet(ep.UnregisterControlChangeNotify, cb)
            outputs = self._outputs()
            current = self.speaker and self.speaker[0]
            self.emit({"audio.devices": [dict(id=i, name=self._names[i], active=i == current) for i, _ in outputs]})
            self._scan_sessions(outputs)
            self._levels()
            self._fails = 0
        except Exception as e:
            if not self._fails:
                log.warning("Sound could not be read: %s", type(e).__name__)
                self.emit(NOTHING)
            self._fails += 1
            self._close()
            if self._publish:
                self._soon("rebuild", RETRY_MAX if isinstance(e, ImportError) else min(RETRY_MAX, RETRY * 2 ** min(self._fails - 1, 6)))
                if self.active:
                    self.timer = self.worker.loop.call_later(RESYNC, self._set_timer, True)

    @staticmethod
    def _owner(pid: int) -> int:
        """The app behind a web view, else the process itself."""
        if ntpath.basename(_win32.process_path(pid)).lower() == WEBVIEW:
            import psutil
            try:
                for p in psutil.Process(pid).parents()[:4]:
                    if p.name().lower() != WEBVIEW:
                        return p.pid
            except psutil.Error:
                pass
        return pid

    def _app(self, pid: int) -> tuple[str, str]:
        if pid == 0:
            return "system", "System sounds"
        pid = self._owner(pid)
        exe = _win32.process_exe(pid)
        if not exe:
            import psutil
            if not psutil.pid_exists(pid):
                raise LookupError(f"process {pid} has ended")      # its session lingers in Windows
        id = exe.lower() or f"pid{pid}"
        if id in SAME_APP:
            id, name, self._exes[id] = SAME_APP[id]
            return id, name
        self._exes[id] = exe
        known = self._apps.get(pid)
        if known is None or known[0] != id:                # a new app, or a reused process number
            self._apps[pid] = known = id, friendly_name(_win32.process_path(pid) or exe) if exe else "Unknown app"
        return known

    def _drop_session(self, key: str) -> None:
        s = self.sessions.pop(key)[0]
        self._quiet(s.unregister_notification)

    def _scan_sessions(self, outputs) -> None:
        from pycaw.api.audiopolicy import IAudioSessionControl2
        from pycaw.callbacks import AudioSessionEvents, AudioSessionNotification
        from pycaw.utils import AudioDevice, AudioSession
        poke = self._poke

        class Created(AudioSessionNotification):
            def OnSessionCreated(self, new): poke("rebuild", 0.15)

        class Events(AudioSessionEvents):
            def on_simple_volume_changed(self, *a): poke("levels", 0.03)
            def on_state_changed(self, state, id): poke("rebuild", 0.15) if id == 2 else None
            def on_session_disconnected(self, *a): poke("rebuild", 0.15)

        for id in set(self.managers) - {i for i, _ in outputs}:
            m, cb = self.managers.pop(id)
            self._quiet(m.UnregisterSessionNotification, cb)
        seen = set()
        for id, dev in outputs:
            if id not in self.managers:
                try:
                    m, cb = AudioDevice(id, None, {}, dev).AudioSessionManager, Created()
                    m.RegisterSessionNotification(cb)
                except Exception as e:
                    log.info("no app volumes on one output: %s", type(e).__name__)
                    continue
                self.managers[id] = m, cb
            en = self.managers[id][0].GetSessionEnumerator()
            for i in range(en.GetCount()):
                try:
                    s = AudioSession(en.GetSession(i).QueryInterface(IAudioSessionControl2))
                    if s.State == 2:
                        continue
                    key = s.InstanceIdentifier
                    seen.add(key)
                    if key not in self.sessions:
                        app = self._app(s.ProcessId)
                        s.register_notification(Events())
                        self.sessions[key] = s, *app
                except Exception as e:
                    log.debug("session skipped: %s", e)
        for key in set(self.sessions) - seen:
            self._drop_session(key)

    def _levels(self) -> None:
        patch: dict = {}
        try:
            if self.speaker:
                ep = self.speaker[1]
                patch["audio.volume"] = round(min(1, max(0, ep.GetMasterVolumeLevelScalar())), 3)
                patch["audio.muted"] = bool(ep.GetMute())
            else:
                patch.update({"audio.volume": 0.0, "audio.muted": False})
            if self.mics:
                patch["mic.level"] = round(min(1, max(0, self.mics[0][1].GetMasterVolumeLevelScalar())), 3)
                patch["mic.muted"] = self._mic_muted()
            else:
                patch.update({"mic.level": 0.0, "mic.muted": False})
        except Exception as e:
            log.info("audio device lost: %s", type(e).__name__)
            self._soon("rebuild", 0.5)
        rows = []
        for s, id, name in self.sessions.values():
            try:
                v = s.SimpleAudioVolume
                rows.append((id, name, v.GetMasterVolume(), bool(v.GetMute())))
            except Exception:
                self._soon("rebuild", 0.5)
        patch["audio.sessions"] = group_sessions(rows, self._exes)
        self.emit(patch)

    def _mic_muted(self) -> bool:
        """Muted only when every default microphone is: calls often use a different one from other apps."""
        return all(bool(ep.GetMute()) for _, ep in self.mics)

    # ---- changing (worker thread)
    def _speaker(self):
        if not self.speaker:
            raise ActionError("No sound output device")
        return self.speaker[1]

    def _set_volume(self, v: float) -> None:
        self._speaker().SetMasterVolumeLevelScalar(min(1.0, max(0.0, v)), None)

    def _step(self, d: float) -> None:
        ep = self._speaker()
        if d > 0 and ep.GetMute():
            ep.SetMute(0, None)
        self._set_volume(ep.GetMasterVolumeLevelScalar() + d)

    def _toggle_mute(self) -> None:
        ep = self._speaker()
        ep.SetMute(0 if ep.GetMute() else 1, None)

    def _need_mic(self) -> None:
        if not self.mics:
            raise ActionError("No microphone")

    def _toggle_mic(self) -> None:
        self._need_mic()
        mute = 0 if self._mic_muted() else 1
        for _, ep in self.mics:
            ep.SetMute(mute, None)

    def _set_mic(self, v: float) -> None:
        self._need_mic()
        for _, ep in self.mics:
            ep.SetMasterVolumeLevelScalar(v, None)

    def _set_output(self, id: str) -> None:
        from pycaw.constants import ERole
        from pycaw.utils import AudioUtilities
        if id not in {i for i, _ in self._outputs()}:
            raise ActionError("That output device is not connected")
        AudioUtilities.SetDefaultDevice(id, [ERole.eConsole, ERole.eMultimedia, ERole.eCommunications])
        self._soon("rebuild", 0.05)

    def _next_output(self) -> None:
        ids = [i for i, _ in self._outputs()]
        if len(ids) < 2:
            raise ActionError("There is only one output device")
        here = self.speaker and self.speaker[0]
        self._set_output(ids[(ids.index(here) + 1) % len(ids)] if here in ids else ids[0])

    def _app_volume(self, app: str, volume: float | None = None, muted: bool | None = None) -> None:
        found = False
        for s, id, _ in list(self.sessions.values()):
            if id == app:
                found = True
                if volume is not None:
                    s.SimpleAudioVolume.SetMasterVolume(volume, None)
                if muted is not None:
                    s.SimpleAudioVolume.SetMute(int(muted), None)
        if not found:
            raise ActionError("That app is no longer playing")

    def _app_sessions(self, match: str) -> list:
        id = app_id(match)
        found = [s.SimpleAudioVolume for s, i, _ in self.sessions.values() if i == id]
        if not found:
            raise ActionError(f"{exe_key(match).removesuffix('.exe')} is not playing any sound")
        return found

    def _app_step(self, match: str, d: float) -> None:
        found = self._app_sessions(match)
        level = min(1.0, max(0.0, max(v.GetMasterVolume() for v in found) + d))
        for v in found:
            if d > 0 and v.GetMute():
                v.SetMute(0, None)
            v.SetMasterVolume(level, None)

    def _app_toggle_mute(self, match: str) -> None:
        found = self._app_sessions(match)
        mute = 0 if all(v.GetMute() for v in found) else 1
        for v in found:
            v.SetMute(mute, None)

    async def do(self, what: str, fn, *args) -> None:
        if dry(what):
            return
        try:
            await self.worker.call(fn, *args)
        except ActionError:
            raise
        except ImportError:
            raise ActionError(MISSING) from None
        except Exception as e:
            log.warning("%s: %s", what, type(e).__name__)
            self._poke("rebuild", 0)
            raise ActionError("The sound device did not respond; try again") from None


provider = Audio()


async def _up(a, phase): await provider.do(f"volume +{a.step}", provider._step, a.step)
async def _down(a, phase): await provider.do(f"volume -{a.step}", provider._step, -a.step)
async def _mute(a, phase): await provider.do("toggle mute", provider._toggle_mute)
async def _mic(a, phase): await provider.do("toggle microphone", provider._toggle_mic)
async def _next(a, phase): await provider.do("next output", provider._next_output)
async def _output(a, phase): await provider.do("output", provider._set_output, a.device)
async def _app_up(a, phase): await provider.do(f"app volume +{a.step}", provider._app_step, a.match, a.step)
async def _app_down(a, phase): await provider.do(f"app volume -{a.step}", provider._app_step, a.match, -a.step)
async def _app_mute(a, phase): await provider.do("toggle app mute", provider._app_toggle_mute, a.match)
async def set_volume(v: float): await provider.do(f"volume {v:.3f}", provider._set_volume, v)
async def set_mic(v: float): await provider.do(f"mic level {v:.3f}", provider._set_mic, v)


async def _mixer_volume(a: dict):
    await provider.do(f"mixer {a['session']} {a['value']:.3f}", provider._app_volume, a["session"], a["value"])


async def _mixer_mute(a: dict):
    await provider.do(f"mixer {a['session']} muted={a['muted']}", provider._app_volume, a["session"], None, a["muted"])


async def _output_op(a: dict):
    await provider.do("output", provider._set_output, a["device"])


ACTIONS = {"audio.volumeUp": _up, "audio.volumeDown": _down, "audio.mute.toggle": _mute, "mic.toggle": _mic,
           "audio.output.next": _next, "audio.output.set": _output,
           "audio.app.volumeUp": _app_up, "audio.app.volumeDown": _app_down, "audio.app.mute.toggle": _app_mute}
SETTERS = {"audio.volume": set_volume, "mic.level": set_mic}
OPS = {"mixer.volume": _mixer_volume, "mixer.mute": _mixer_mute, "audio.output": _output_op}
