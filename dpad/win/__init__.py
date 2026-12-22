"""Actions and state providers for Windows. Importing this touches nothing; providers begin in start()."""
from dpad.contract import AppRef, Settings, Tile

from . import audio, devices, keys, media, music, night, openapps, pointer as _pointer, stats, system, timers, weather, windows
from .base import FnAction
from .logos import get_logo
from .media import get_artwork
from .music import logo_ref
from .pointer import pointer
from .weather import find_places
from .windows import list_apps

ACTIONS = {id: FnAction(id, fn) for m in (audio, media, keys, windows, system) for id, fn in m.ACTIONS.items()}
SETTERS = {**audio.SETTERS, **system.SETTERS}
OPS = {**audio.OPS, **media.OPS, **keys.OPS, **timers.OPS, **music.OPS, **devices.OPS}
PROVIDERS = [audio.provider, media.provider, system.brightness, system.desk, stats.provider, weather.provider, night.provider,
             timers.provider, openapps.provider, openapps.focus, music.provider, devices.provider]


def release_all() -> None:
    """Let go of every key and mouse button DPAD is holding."""
    keys.release_all()
    _pointer.release_all()


def configure(settings: Settings) -> None:
    weather.provider.configure(settings.weather)
    night.provider.configure(settings.weather)
    timers.provider.configure(settings.pomodoro)
    _pointer.configure(settings.trackpad)


def watch_apps(refs: dict[str, AppRef]) -> None:
    openapps.provider.watch(refs)


def watch_music(tiles: list[Tile]) -> None:
    """The layout's music tiles, whose options name the player to follow. Called with configure()."""
    if hook := getattr(music, "watch", None):
        hook(tiles)


__all__ = ["ACTIONS", "SETTERS", "OPS", "PROVIDERS", "pointer", "release_all", "configure", "watch_apps", "watch_music", "get_artwork", "get_logo",
           "list_apps", "find_places", "logo_ref"]
