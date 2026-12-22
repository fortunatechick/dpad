"""CPU, memory, disk, battery and network speed, every 2 s while a pad is connected."""
from __future__ import annotations

import asyncio
import os
import time

from .base import Poller, log


class Stats(Poller):
    def __init__(self):
        self._net: tuple[float, int, int] | None = None

    def _speed(self, psutil) -> dict:
        own = {k for k, v in psutil.net_if_addrs().items() if any(a.address in ("127.0.0.1", "::1") for a in v)}
        nics = [v for k, v in psutil.net_io_counters(pernic=True).items() if k not in own]
        now, down, up = time.monotonic(), sum(n.bytes_recv for n in nics), sum(n.bytes_sent for n in nics)
        net = dict(down=0.0, up=0.0)
        if self._net and now > self._net[0]:
            dt = now - self._net[0]
            net = dict(down=round(max(0, down - self._net[1]) / dt), up=round(max(0, up - self._net[2]) / dt))
        self._net = now, down, up
        return net

    @staticmethod
    def _battery(psutil) -> dict | None:
        b = psutil.sensors_battery()
        return None if b is None else dict(percent=min(100, max(0, b.percent)), plugged=bool(b.power_plugged))

    def read(self) -> dict:
        """What can be read; a PC with broken counters still shows the rest."""
        import psutil
        out = {}
        for key, get in {
            "stats.cpu": lambda: round(min(psutil.cpu_percent(None) / 100, 1), 2),
            "stats.ram": lambda: round(psutil.virtual_memory().percent / 100, 2),
            "stats.disk": lambda: round(psutil.disk_usage(os.environ.get("SystemDrive", "C:") + "\\").percent / 100, 2),
            "stats.battery": lambda: self._battery(psutil),
            "stats.net": lambda: self._speed(psutil),
        }.items():
            try:
                out[key] = get()
            except Exception as e:
                log.debug("%s: %s", key, type(e).__name__)
        return out

    async def poll(self) -> None:
        self._emit(await asyncio.to_thread(self.read))

    async def start(self, publish) -> None:
        self._begin(publish)
        self._emit({"stats.battery": None})
        try:
            await self.poll()
        except ImportError:
            log.warning("No system stats: psutil is missing")


provider = Stats()
