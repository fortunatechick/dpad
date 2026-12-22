"""The music apps DPAD knows and how to recognise them. Data and pure functions: importing this touches nothing."""
from __future__ import annotations

import hashlib
import ntpath
import re
import unicodedata
from dataclasses import dataclass


@dataclass(frozen=True)
class PlayerInfo:
    id: str
    name: str
    library: bool = False                # playlists can be read and played
    seek: bool = False                   # it can always seek; others may still allow it, which their media session tells
    targets: tuple[str, ...] = ()        # how its AppUserModelIDs start (Store packages, or ids its installer sets)
    exes: tuple[str, ...] = ()           # process names, lower case, the usual one first
    names: tuple[str, ...] = ()          # other Start-menu names, lower case
    lingers: bool = False                # its process stays after its window closed, so only a window means it is open


KNOWN: tuple[PlayerInfo, ...] = (
    PlayerInfo("spotify", "Spotify", seek=True, targets=("SpotifyAB.SpotifyMusic_",), exes=("spotify.exe",)),
    PlayerInfo("apple-music", "Apple Music", library=True, seek=True, targets=("AppleInc.AppleMusicWin_", "AppleInc.AppleMusic"),
               exes=("applemusic.exe",), lingers=True),
    PlayerInfo("itunes", "iTunes", library=True, seek=True, targets=("AppleInc.iTunes_", "Apple.iTunes"), exes=("itunes.exe",)),
    PlayerInfo("youtube-music", "YouTube Music", targets=("com.github.th-ch.youtube-music", "music.youtube.com-", "ytmdesktop"),
               exes=("youtube music.exe", "youtube-music.exe", "youtube-music-desktop-app.exe", "youtubemusic.exe"),
               names=("youtube music desktop app",)),
    PlayerInfo("tidal", "TIDAL", targets=("com.squirrel.TIDAL", "WiMPMusic."), exes=("tidal.exe",)),
    PlayerInfo("deezer", "Deezer", targets=("Deezer.", "com.deezer."), exes=("deezer.exe",), names=("deezer music",)),
    PlayerInfo("amazon-music", "Amazon Music", targets=("AmazonMobileLLC.AmazonMusic_", "Amazon.Music"), exes=("amazon music.exe",)),
    PlayerInfo("qobuz", "Qobuz", targets=("com.squirrel.Qobuz",), exes=("qobuz.exe",)),
    PlayerInfo("soundcloud", "SoundCloud", targets=("SoundcloudLtd.", "soundcloud.com-"), exes=("soundcloud.exe",)),
    PlayerInfo("foobar2000", "foobar2000", exes=("foobar2000.exe",)),
    PlayerInfo("musicbee", "MusicBee", targets=("50072StevenMayall.MusicBee_",), exes=("musicbee.exe",)),
    PlayerInfo("aimp", "AIMP", seek=True, exes=("aimp.exe", "aimp3.exe", "aimp4.exe")),
    PlayerInfo("winamp", "Winamp", seek=True, exes=("winamp.exe", "wacup.exe"), names=("wacup",)),
    PlayerInfo("plexamp", "Plexamp", targets=("tv.plex.plexamp",), exes=("plexamp.exe",)),
    PlayerInfo("mediamonkey", "MediaMonkey", exes=("mediamonkey.exe",), names=("mediamonkey 4", "mediamonkey 5", "mediamonkey 2024")),
    PlayerInfo("cider", "Cider", targets=("CiderCollective.", "sh.cider."), exes=("cider.exe",), names=("cider 2",)),
    PlayerInfo("pandora", "Pandora", targets=("PandoraMediaInc.",), exes=("pandora.exe",)),
    PlayerInfo("vlc", "VLC media player", targets=("VideoLAN.VLC",), exes=("vlc.exe",), names=("vlc",)),
    # Almost every PC has one of these two, so they come last.
    PlayerInfo("media-player", "Media Player", seek=True, targets=("Microsoft.ZuneMusic_",), exes=("microsoft.media.player.exe",), lingers=True),
    PlayerInfo("windows-media-player", "Windows Media Player", targets=("Microsoft.Windows.MediaPlayer32",), exes=("wmplayer.exe",),
               names=("windows media player legacy",)),
)
BY_ID = {p.id: p for p in KNOWN}
RANK = {p.id: n for n, p in enumerate(KNOWN)}

# Browsers name their media session freely. These are the names the volume mixer shows, so the pad can pair the two.
BROWSERS = {"chrome": "Google Chrome", "msedge": "Microsoft Edge", "brave": "Brave Browser", "firefox": "Firefox",
            "opera": "Opera Internet Browser", "operasoftware": "Opera Internet Browser", "vivaldi": "Vivaldi", "chromium": "Chromium"}


def _parts(app: str) -> tuple[str, str]:
    """(file name in lower case, the name an app's framework hides in its id). 'electron.app.Cider' -> 'cider'."""
    low = app.lower()
    for start in ("electron.app.", "com.squirrel."):
        if low.startswith(start):
            return low, low[len(start):].split(".")[-1]
    return ntpath.basename(low), ""


def identify(app: str = "", exe: str = "", name: str = "") -> PlayerInfo | None:
    """The known player behind a media session or Start-menu id, a process name, or a Start-menu name."""
    low, (base, inner) = app.lower(), _parts(app)
    for p in KNOWN:
        if any(low.startswith(t.lower()) for t in p.targets) or base in p.exes or exe.lower() in p.exes:
            return p
    names = {n.casefold().strip() for n in (name, inner, base) if n}
    return next((p for p in KNOWN if names & {p.name.casefold(), *p.names}), None)


def display_name(app: str, look_up=lambda app: "") -> str:
    """A readable name for a media session's app id. `look_up` asks the Start menu."""
    if p := identify(app):
        return p.name
    base, inner = _parts(app)
    stem = base.removesuffix(".exe")
    if "_crx_" not in app.lower() and "!" not in app and (b := BROWSERS.get(stem.split(".")[0])):
        return b
    found = look_up(app)
    if re.fullmatch(r"[0-9A-Fa-f]{16}", found or app):       # Firefox signs itself with a hash of its folder
        return "Firefox"
    if p := identify(name=found):
        return p.name
    return found or inner.title() or stem or "App"


def slug(name: str) -> str:
    """A player id for an app DPAD does not know, from its name."""
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    id = re.sub(r"[^a-z0-9]+", "-", plain).strip("-")[:32].strip("-") or "app-" + hashlib.sha256(name.encode()).hexdigest()[:8]
    return f"{id}-app" if id in BY_ID or id == "auto" else id
