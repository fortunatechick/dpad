"""How far the evening has come, for the pad's night light. Sunset is worked out here, so it needs no internet."""
from __future__ import annotations

import math
import time
from datetime import datetime, timedelta

from dpad.contract import Place

from .base import Poller

DAY = 86400
FADE = 30 * 60              # s: warms up over this long after sunset, and cools down as long before sunrise
USUAL = (6.5, 18.5)         # sunrise and sunset by this PC's clock while no city is set


def sun(place: Place, day: float) -> tuple[float, float] | None:
    """Sunrise and sunset (Unix seconds) around `day`. None: the sun does not cross the horizon."""
    rad, deg = math.radians, math.degrees
    n = round(day / DAY + 2440587.5 - 2451545.0 + place.lon / 360) - place.lon / 360    # the solar noon nearest `day`
    m = (357.5291 + 0.98560028 * n) % 360
    centre = 1.9148 * math.sin(rad(m)) + 0.02 * math.sin(rad(2 * m)) + 0.0003 * math.sin(rad(3 * m))
    lam = (m + centre + 282.9372) % 360
    noon = 2451545.0 + n + 0.0053 * math.sin(rad(m)) - 0.0069 * math.sin(rad(2 * lam))
    dec = math.asin(math.sin(rad(lam)) * math.sin(rad(23.44)))
    lat = rad(max(-89.9, min(89.9, place.lat)))
    c = (math.sin(rad(-0.833)) - math.sin(lat) * math.sin(dec)) / (math.cos(lat) * math.cos(dec))
    if abs(c) > 1:
        return None
    half = deg(math.acos(c)) / 360
    unix = lambda j: (j - 2440587.5) * DAY
    return unix(noon - half), unix(noon + half)


def usual(day: float) -> tuple[float, float]:
    midnight = datetime.fromtimestamp(day).replace(hour=0, minute=0, second=0, microsecond=0)
    return tuple((midnight + timedelta(hours=h)).timestamp() for h in USUAL)


def evening(place: Place | None, now: float) -> dict:
    """The night.now state: this night's times, or the coming one's by day."""
    days = [sun(place, now + d * DAY) if place else usual(now + d * DAY) for d in (-1, 0, 1, 2)]
    nights = [(a[1], b[0]) for a, b in zip(days, days[1:]) if a and b]
    found = next(((s, r) for s, r in nights if now < r), None)
    level, name = 0.0, place.name if place else None
    if found is None:           # polar day or night
        return dict(level=level, sunset=None, sunrise=None, place=name)
    s, r = found
    level = max(0.0, min(1.0, (now - s) / FADE, (r - now) / FADE))
    return dict(level=round(level, 2), sunset=int(s * 1000), sunrise=int(r * 1000), place=name)


class Night(Poller):
    EVERY = 30

    def __init__(self, clock=time.time):
        self.clock, self.place = clock, None

    def _tell(self) -> None:
        self._emit({"night.now": evening(self.place, self.clock())})

    async def poll(self) -> None:
        self._tell()

    def configure(self, place: Place | None) -> None:
        self.place = place
        if self._publish:
            self._tell()

    async def start(self, publish) -> None:
        self._begin(publish)
        self._tell()


provider = Night()
