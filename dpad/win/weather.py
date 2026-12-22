"""Current weather from Open-Meteo (no key), refreshed only while a pad is connected."""
from __future__ import annotations

import asyncio
import time

from dpad.contract import Place, dry_run

from .base import BaseProvider, log

URL = "https://api.open-meteo.com/v1/forecast"
FIND = "https://geocoding-api.open-meteo.com/v1/search"
FRESH, RETRY = 15 * 60, 60


async def fetch(place: Place) -> dict:
    import httpx
    async with httpx.AsyncClient(timeout=10) as http:
        r = await http.get(URL, params={
            "latitude": place.lat, "longitude": place.lon, "timezone": "auto", "forecast_days": 1,
            "current": "temperature_2m,apparent_temperature,weather_code,is_day",
            "daily": "temperature_2m_max,temperature_2m_min"})
        r.raise_for_status()
        return r.json()


async def find_places(text: str) -> list[dict]:
    """Cities by name, for the editor: [{name, area, lat, lon}]."""
    import httpx
    async with httpx.AsyncClient(timeout=10) as http:
        r = await http.get(FIND, params={"name": text, "count": 8, "language": "en", "format": "json"})
        r.raise_for_status()
        return [dict(name=p["name"][:60], area=", ".join(x for x in (p.get("admin1"), p.get("country")) if x),
                     lat=round(p["latitude"], 3), lon=round(p["longitude"], 3)) for p in r.json().get("results", [])]


def parse(place: Place, d: dict, ts: int) -> dict:
    c, day = d["current"], d["daily"]
    return dict(place=place.name, temp=c["temperature_2m"], feels=c["apparent_temperature"],
                high=day["temperature_2m_max"][0], low=day["temperature_2m_min"][0],
                code=int(c["weather_code"]), day=bool(c["is_day"]), ts=ts)


class Weather(BaseProvider):
    def __init__(self, fetch=fetch, clock=time.time):
        self.fetch, self.clock = fetch, clock
        self.place: Place | None = None
        self._got = 0.0
        self._task: asyncio.Task | None = None

    async def refresh(self) -> float:
        """Fetch if stale. Returns the seconds until the next try."""
        place = self.place
        if place is None:
            return FRESH
        left = self._got + FRESH - self.clock()
        if 0 < left <= FRESH:
            return left
        try:
            now = self.clock()
            state = parse(place, await self.fetch(place), int(now * 1000))
        except Exception as e:
            log.info("weather: %s", type(e).__name__)
            return RETRY
        if place == self.place:
            self._got = now
            self._emit({"weather.now": state})
        return FRESH

    async def _poll(self) -> None:
        while True:
            await asyncio.sleep(min(await self.refresh(), FRESH) + 1)

    def _restart(self) -> None:
        if self._task:
            self._task.cancel()
            self._task = None
        if self.active and self.place and self._publish and not (dry_run() and self.fetch is fetch):
            self._task = self._loop.create_task(self._poll())

    def configure(self, place: Place | None) -> None:
        if place == self.place:
            return
        self.place, self._got = place, 0.0
        if self._publish:
            self._emit({"weather.now": None})   # never show the old city under a new name
            self._restart()

    async def start(self, publish) -> None:
        self._begin(publish)
        self._emit({"weather.now": None})
        self._restart()

    async def set_active(self, active: bool) -> None:
        await super().set_active(active)
        self._restart()

    async def stop(self) -> None:
        self.active = False
        self._restart()
        await super().stop()


provider = Weather()
