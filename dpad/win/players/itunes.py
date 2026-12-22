"""iTunes through its COM automation, which every copy of iTunes has switched on.

iTunes warns on closing while a program still holds one of its objects, so nothing is kept between calls."""
from __future__ import annotations

import hashlib
import os
import tempfile
import time

from dpad.contract import ActionError, data_dir

from .base import CLOSED, Player

MAX_TRACKS, READ_FOR = 300, 3.0      # rows, seconds
USER = 2                             # ITPlaylistKind
SPECIAL = (0, 6)                     # ITUserPlaylistSpecialKind: made by the user, and the whole music library
REPEAT = {0: "off", 1: "one", 2: "all"}
NEXT_REPEAT = {0: 2, 2: 1, 1: 0}


class ITunes(Player):
    reads = True
    cmds = frozenset(("playPause", "next", "previous", "stop", "seek", "shuffle", "repeat"))

    def __init__(self, id: str = "itunes", name: str = "iTunes"):
        super().__init__(id, name)
        self.ids: dict[str, tuple[int, int]] = {}         # our id -> (source, playlist)
        self.cover: tuple[object, bytes | None] = (None, None)

    def _running(self) -> bool:
        import psutil
        return any((p.info["name"] or "").lower() == "itunes.exe" for p in psutil.process_iter(["name"]))

    def _app(self):
        """Asking for iTunes starts it, so only ask while it runs."""
        if not self._running():
            raise ActionError("Open iTunes first")
        import win32com.client
        return win32com.client.Dispatch("iTunes.Application")

    def _forget(self) -> None:
        self.cover = None, None

    # ---- playing
    def _read(self) -> dict | None:
        if not self._running():
            return None
        app = self._app()
        t = app.CurrentTrack
        if t is None:
            return None
        length, p = t.Duration or 0, app.CurrentPlaylist
        return dict(title=t.Name or "", artist=t.Artist or "", playing=app.PlayerState == 1, position=app.PlayerPosition,
                    duration=length, shuffle=bool(p.Shuffle) if p is not None else None,
                    repeat=REPEAT.get(p.SongRepeat) if p is not None else None, canSeek=length > 0, art=self._art(t))

    def _art(self, track) -> bytes | None:
        """iTunes only writes covers to a file, so it goes through a temporary one."""
        key = track.TrackDatabaseID, track.Name
        if self.cover[0] == key:
            return self.cover[1]
        data = None
        try:
            if track.Artwork.Count:
                data_dir().mkdir(parents=True, exist_ok=True)
                handle, path = tempfile.mkstemp(".img", "cover-", data_dir())
                os.close(handle)
                try:
                    track.Artwork.Item(1).SaveArtworkToFile(path)
                    with open(path, "rb") as f:
                        data = f.read() or None
                finally:
                    os.unlink(path)
        except Exception:
            pass          # a track without a readable cover
        self.cover = key, data
        return data

    def _control(self, cmd: str, value: float = 0) -> None:
        app = self._app()
        if cmd == "playPause":
            app.PlayPause()
        elif cmd == "next":
            app.NextTrack()
        elif cmd == "previous":
            app.BackTrack()          # to the start of this track first, like the button in iTunes
        elif cmd == "stop":
            app.Stop()
        elif app.CurrentTrack is None:
            raise ActionError("Start a playlist first")
        elif cmd == "seek":
            app.PlayerPosition = int(value)
        else:
            p = app.CurrentPlaylist
            if p is None:
                raise ActionError("Start a playlist first")
            if cmd == "shuffle":
                p.Shuffle = not p.Shuffle
            else:
                p.SongRepeat = NEXT_REPEAT.get(p.SongRepeat, 0)

    # ---- library
    def _check(self) -> None:
        if not self._running():
            if self.library["open"]:
                self._set(**CLOSED)
            return
        if not self.library["playlists"]:
            self._playlists(self._app())

    def _refresh(self) -> None:
        self._playlists(self._app())

    def _playlists(self, app) -> None:
        found, ids, all = [], {}, app.LibrarySource.Playlists
        for i in range(1, all.Count + 1):
            p = all.Item(i)
            try:
                if p.Kind != USER or not p.Visible or p.SpecialKind not in SPECIAL:
                    continue
                where = p.SourceID, p.PlaylistID
            except Exception:
                continue             # a kind of list this copy of iTunes describes differently
            key = hashlib.sha256(f"itunes:{where}".encode()).hexdigest()[:12]
            ids[key] = where
            found.append(dict(id=key, name=p.Name or "Untitled"))
        self.ids = ids
        self._set(open=True, playlists=found)

    def _find(self, app, playlist: str):
        if playlist not in self.ids:
            raise ActionError("That playlist is no longer in iTunes")
        p = app.GetITObjectByID(*self.ids[playlist], 0, 0)
        if p is None:
            raise ActionError("That playlist is no longer in iTunes")
        return p

    def _tell(self, playlist: str, p) -> None:
        tracks, total, end = [], p.Tracks.Count, time.monotonic() + READ_FOR
        for i in range(1, min(total, MAX_TRACKS) + 1):
            t = p.Tracks.Item(i)
            tracks.append(dict(title=t.Name or "", artist=t.Artist or "", time=t.Time or ""))
            if time.monotonic() > end:
                break
        detail = f"{total} item{'' if total == 1 else 's'}" + (f", {p.Time}" if p.Time else "")
        self._set(open=True, current=dict(id=playlist, name=p.Name or "Untitled", detail=detail, tracks=tracks, total=total))

    def _open(self, playlist: str) -> None:
        self._tell(playlist, self._find(self._app(), playlist))

    def _play(self, playlist: str, shuffle: bool) -> None:
        p = self._find(self._app(), playlist)
        p.Shuffle = shuffle
        p.PlayFirstTrack()
        self._tell(playlist, p)
