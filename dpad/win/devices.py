"""Paired Bluetooth devices and saved Wi-Fi networks: what is connected, and connecting to another.

Device and network names go to the pads only, never to the log."""
from __future__ import annotations

import asyncio
import ctypes as c
import hashlib
import re
import sys
import time
from ctypes import wintypes as w

from dpad.contract import ActionError

from . import audio
from .base import LoopThread, Poller, dry, log
from .wlan import DENIED, Refused, Wlan

PAIRED_EVERY = 20.0  # s between looks for newly paired devices
CONNECT_WAIT = 15.0
RECONNECT, DISCONNECT = 0, 1
RENDER, ACTIVE = 0, 1
SILENCE = "It did not answer. Check that it is on and near the PC."


def short_id(text: str) -> str:
    """Pads get this instead of a Bluetooth address or a profile name."""
    return hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()[:12]


def address_in(id: str) -> str | None:
    """'...\\bthenum#{0000110b-...}_vid&...#7&..&0&aabbccddeeff_c00000000#...' -> 'aabbccddeeff'"""
    found = re.search(r"[&_#]([0-9a-f]{12})[_&#]", id.lower())
    return found[1] if found else None


def merge(classic: list[dict], low_energy: list[dict]) -> list[dict]:
    """Earbuds often pair twice, once per kind of Bluetooth: one entry per name. Connected first, then sound devices."""
    out = {d["name"]: dict(d) for d in low_energy}
    for d in classic:
        twin = out.get(d["name"])
        out[d["name"]] = {**d, "connected": d["connected"] or bool(twin and twin["connected"])}
    return sorted(out.values(), key=lambda d: (not d["connected"], d["kind"] != "audio", d["name"].casefold()))


def wifi_state(read: dict | None) -> dict:
    """What pads see of Wlan.read()."""
    if read is None:
        return dict(on=False, name=None, signal=None, networks=[], blocked=False)
    level = lambda q: round(min(100, max(0, q)) / 100 * 20) / 20       # steps of 5%, so it does not change all the time
    current, best = read["current"], {}
    for profile, (name, quality, secure) in read["saved"].items():
        if name not in best or quality > best[name][1]:
            best[name] = profile, quality, secure
    nets = [dict(id=short_id(p), name=n, signal=level(q), secure=s, current=bool(current and current[0] == n))
            for n, (p, q, s) in best.items()]
    nets.sort(key=lambda x: (not x["current"], -x["signal"], x["name"].casefold()))
    return dict(on=True, name=current[0] if current else None, signal=level(current[1]) if current else None,
                networks=nets[:30], blocked=False)


class Devices(Poller):
    EVERY = 3.0

    def __init__(self):
        self.worker = LoopThread("dpad-devices")
        self.wlan: Wlan | None = None
        self.radio = None
        self.paired: list[dict] = []       # {id, name, kind, address, device}
        self.looked = 0.0
        self.fails, self.rest = 0, 0.0     # Bluetooth errors in a row, and when to try again

    # ---- Bluetooth (worker thread)
    async def _look(self) -> None:
        """Read the list of paired devices. The objects kept here know their own connection state."""
        from winrt.windows.devices.bluetooth import BluetoothDevice, BluetoothLEDevice
        from winrt.windows.devices.enumeration import DeviceInformation
        from winrt.windows.devices.radios import Radio, RadioKind
        self.radio = next((r for r in await Radio.get_radios_async() if r.kind == RadioKind.BLUETOOTH), None)
        found = []
        for cls, le in ((BluetoothDevice, False), (BluetoothLEDevice, True)):
            for info in await DeviceInformation.find_all_async_aqs_filter(cls.get_device_selector_from_pairing_state(True)):
                try:
                    dev = await cls.from_id_async(info.id)
                    name = " ".join((info.name or "").split())[:80]
                    if dev is None or not name:
                        continue
                    major = 0 if le else int(dev.class_of_device.major_class)
                    found.append(dict(id=short_id(f"{dev.bluetooth_address:012x}"), name=name, le=le, device=dev,
                                      address=f"{dev.bluetooth_address:012x}", kind={4: "audio", 2: "phone"}.get(major, "other")))
                except Exception as e:
                    log.debug("bluetooth device skipped: %s", type(e).__name__)
        self.paired, self.looked = found, time.monotonic()

    def _endpoints(self):
        """(render?, state, endpoint id, friendly name getter, control, address) for every Bluetooth sound endpoint."""
        from pycaw.utils import AudioUtilities
        from .btaudio import IDeviceTopology, IKsControl
        en = AudioUtilities.GetDeviceEnumerator()
        for flow in (RENDER, 1):
            col = en.EnumAudioEndpoints(flow, 15)
            for i in range(col.GetCount()):
                dev = col.Item(i)
                try:
                    top = dev.Activate(IDeviceTopology._iid_, 23, None).QueryInterface(IDeviceTopology)
                    far = top.GetConnector(0).GetDeviceIdConnectedTo() or ""
                except Exception:
                    continue
                if "bth" in far.lower():
                    yield dict(render=flow == RENDER, active=dev.GetState() == ACTIVE, id=dev.GetId(), address=address_in(far),
                               name=lambda d=dev: AudioUtilities.CreateDevice(d).FriendlyName or "",
                               control=lambda f=far: en.GetDevice(f).Activate(IKsControl._iid_, 23, None).QueryInterface(IKsControl))

    async def _bluetooth(self) -> dict:
        if time.monotonic() < self.rest:
            return dict(on=None, devices=[])
        from winrt.windows.devices.bluetooth import BluetoothConnectionStatus
        from winrt.windows.devices.radios import RadioState
        if time.monotonic() - self.looked > PAIRED_EVERY or not self.looked:
            await self._look()
        on = None if self.radio is None else self.radio.state == RadioState.ON
        rows = [dict(id=d["id"], name=d["name"], kind=d["kind"], address=d["address"], le=d["le"],
                     connected=d["device"].connection_status == BluetoothConnectionStatus.CONNECTED) for d in self.paired]
        outputs = {}
        if any(r["connected"] and r["kind"] == "audio" for r in rows):
            outputs = {e["address"]: e["id"] for e in self._endpoints() if e["render"] and e["active"] and e["address"]}
        out = merge([r for r in rows if not r["le"]], [r for r in rows if r["le"]])
        return dict(on=on, devices=[dict(id=r["id"], name=r["name"], kind=r["kind"], connected=r["connected"],
                                         output=outputs.get(r["address"])) for r in out[:30]])

    def _signal(self, device: dict, what: int) -> None:
        """Ask the headset's sound services to connect or let go."""
        from .btaudio import BT_AUDIO, KsProperty
        asked, tail = 0, f"({device['name']})".casefold()
        for e in self._endpoints():
            if e["address"] != device["address"] and not (e["address"] is None and e["name"]().casefold().endswith(tail)):
                continue
            try:
                prop, size = KsProperty(BT_AUDIO, what, 1), w.ULONG()
                e["control"]().KsProperty(c.byref(prop), c.sizeof(prop), None, 0, c.byref(size))
                asked += 1
            except Exception as x:
                log.info("bluetooth sound service refused: %s", type(x).__name__)
        if not asked:
            raise ActionError("Windows could not reach that device")

    # ---- Wi-Fi (worker thread)
    def _wifi(self) -> dict:
        try:
            self.wlan = self.wlan or Wlan()
            return wifi_state(self.wlan.read())
        except Refused as e:
            if e.code == DENIED:
                return dict(on=True, name=None, signal=None, networks=[], blocked=True)
            self._drop_wlan()
            return wifi_state(None)
        except OSError:
            return wifi_state(None)

    def _drop_wlan(self) -> None:
        if self.wlan:
            self.wlan.close()
        self.wlan = None

    # ---- reading
    async def read(self) -> dict:
        async def go() -> dict:
            out = {"wifi.now": self._wifi()}
            try:
                out["bluetooth.now"] = await self._bluetooth()
                if time.monotonic() >= self.rest:
                    self.fails = 0
            except Exception as e:
                self.fails += 1
                self.rest = time.monotonic() + min(60, self.EVERY * 2 ** min(self.fails, 6))
                if self.fails == 1:
                    log.info("Bluetooth is not readable: %s", type(e).__name__)
                self.looked = 0.0
                out["bluetooth.now"] = dict(on=None, devices=[])
            return out
        got = await self.worker.run(go())
        self._emit(got)
        return got

    async def poll(self) -> None:
        await self.read()

    async def start(self, publish) -> None:
        self._begin(publish)
        self._emit({"wifi.now": wifi_state(None), "bluetooth.now": dict(on=None, devices=[])})
        sys.coinit_flags = 0         # comtypes must join the worker's multithreaded apartment
        self.worker.start()

    async def stop(self) -> None:
        await super().stop()
        if self.worker.loop:
            await self.worker.call(self._drop_wlan)
            await self.worker.stop()

    # ---- changing
    async def _until(self, wait: float, ready):
        """The first truthy ready(state) within the time, else None."""
        end = time.monotonic() + wait
        while True:
            if found := ready(await self.read()):
                return found
            if time.monotonic() > end:
                return None
            await asyncio.sleep(0.5)

    def _device(self, id: str) -> dict:
        device = next((d for d in self.paired if d["id"] == id and d["kind"] == "audio"), None)
        if device is None:
            raise ActionError("That device is no longer paired")
        return device

    async def _ask(self, device: dict, what: int) -> None:
        try:
            await self.worker.call(self._signal, device, what)
        except ActionError:
            raise
        except Exception as e:
            log.info("bluetooth: %s", type(e).__name__)
            raise ActionError("Windows could not reach that device") from None

    async def connect(self, id: str) -> None:
        """Connect a paired speaker or headset and play the PC's sound on it."""
        if dry(f"bluetooth connect {id}"):
            return
        device = self._device(id)
        mine = lambda s: next((d for d in s["bluetooth.now"]["devices"] if d["id"] == id), {})
        now = await self.read()
        if now["bluetooth.now"]["on"] is False:
            raise ActionError("Bluetooth is off on the PC")
        output = mine(now).get("output")
        if not output:
            await self._ask(device, RECONNECT)
            output = await self._until(CONNECT_WAIT, lambda s: mine(s).get("output"))
        if not output:
            raise ActionError(SILENCE)
        await audio.provider.do("output", audio.provider._set_output, output)

    async def disconnect(self, id: str) -> None:
        if dry(f"bluetooth disconnect {id}"):
            return
        await self._ask(self._device(id), DISCONNECT)
        gone = lambda s: not any(d["id"] == id and d["output"] for d in s["bluetooth.now"]["devices"])
        if not await self._until(6, gone):
            raise ActionError("It is still connected")

    async def join(self, id: str) -> None:
        if dry(f"wifi connect {id}"):
            return

        def begin() -> None:
            self.wlan = self.wlan or Wlan()
            read = self.wlan.read()
            profile = next((p for p in read["saved"] if short_id(p) == id), None) if read else None
            if profile is None:
                raise ActionError("That network is out of range")
            if not read["current"] or read["current"][0] != read["saved"][profile][0]:
                self.wlan.connect(profile)
        try:
            await self.worker.call(begin)
        except (Refused, OSError):
            raise ActionError("Windows could not switch to that network") from None
        if not await self._until(CONNECT_WAIT, lambda s: any(n["id"] == id and n["current"] for n in s["wifi.now"]["networks"])):
            raise ActionError("The PC could not join that network")

    async def scan(self) -> None:
        if dry("wifi scan"):
            return
        try:
            await self.worker.call(lambda: self.wlan and self.wlan.scan())
        except Refused:
            raise ActionError("Windows could not look for networks") from None
        await asyncio.sleep(4)           # Windows gives a scan up to four seconds
        self.looked = 0.0
        await self.read()


provider = Devices()


async def _connect(a: dict) -> None:
    await provider.connect(a["device"])


async def _disconnect(a: dict) -> None:
    await provider.disconnect(a["device"])


async def _join(a: dict) -> None:
    await provider.join(a["network"])


async def _scan(a: dict) -> None:
    await provider.scan()


OPS = {"bluetooth.connect": _connect, "bluetooth.disconnect": _disconnect, "wifi.connect": _join, "wifi.scan": _scan}
