"""Layout file: validated load, atomic save, last 10 versions, reload on change. A file that cannot be used is never lost
and never stops DPAD: it is copied aside, and the last good version or the default layout takes its place."""
import hashlib
import re
import time
from pathlib import Path
from typing import Callable

from pydantic import ValidationError

from dpad import contract as C
from dpad.server.files import replace as _replace
from dpad.server.logs import failure, log
from dpad.server.upgrade import upgrade

KEEP = 10
BURST = 300           # s; the editor saves as you go, and one sitting should not push out older versions


def parse(raw: bytes) -> C.Layout:
    """Raises ValidationError, also for text that is not JSON."""
    return C.Layout.model_validate_json(raw.removeprefix(b"\xef\xbb\xbf"))


def _dump(layout: C.Layout) -> bytes:
    return layout.model_dump_json(indent=1).encode("utf-8")


def _default() -> C.Layout:
    try:
        from dpad import catalog
        return catalog.default_layout()
    except Exception as e:
        failure("Making the first layout", e)
    return C.Layout(pages=[C.Page(id="home", name="Home", tiles=[
        C.Tile(id="now", kind="nowplaying", x=0, y=0, w=8, h=3), C.Tile(id="settings", kind="settings", x=0, y=3, w=8, h=3)])])


class LayoutStore:
    def __init__(self, path: Path, history: Path):
        self.path, self.history = path, history
        self.errors: list[dict] = []                 # why the file on disk is not in use
        self.notice: str | None = None               # the same for the person at the PC; stays until the editor saves
        self.first_run = False                       # no layout was ever saved
        self.on_change: Callable[[C.Layout], None] = lambda layout: None
        self._sitting: Path | None = None            # the version the current editor sitting writes to
        self._seen: bytes | None = None
        self.layout: C.Layout = self._open()

    def _open(self) -> C.Layout:
        try:
            self._seen = self.path.read_bytes()
        except FileNotFoundError:
            self.first_run = True
            return _default()
        except OSError as e:
            failure("Reading the layout", e)
            self.errors = [{"loc": "", "msg": "The file could not be read"}]
            layout, source = self._last_good()
            self.notice = f"The layout file could not be read, so DPAD uses {source}."
            return layout
        layout = self._parse(self._seen)
        if layout is None:
            kept = self._keep_aside(self._seen)
            layout, source = self._last_good()
            self.notice = f"The layout file has a mistake, so DPAD uses {source}." + (f" Your file is kept as {kept}." if kept else "")
            return layout
        self._remember(layout)
        return self._upgraded(layout)

    def _upgraded(self, layout: C.Layout) -> C.Layout:
        """The older version is already in the history."""
        new = upgrade(layout)
        if new is layout:
            return layout
        try:
            data = _dump(new)
            _replace(self.path, data)
            self._seen = data
            self._remember(new)
        except OSError as e:
            failure("Saving the upgraded layout", e)
        return new

    def _keep_aside(self, raw: bytes) -> str | None:
        """Named by its contents, so restarting with the same broken file does not fill the folder."""
        copy = self.path.with_name(f"{self.path.stem}.broken-{hashlib.sha256(raw).hexdigest()[:8]}.json")
        try:
            if not copy.exists():
                _replace(copy, raw)
            return copy.name
        except OSError as e:
            failure("Keeping the broken layout", e)
            return None

    def _read(self) -> bytes | None:
        try:
            return self.path.read_bytes()
        except OSError:
            return None

    def _parse(self, raw: bytes) -> C.Layout | None:
        try:
            layout = parse(raw)
        except ValidationError as e:
            self.errors = C.layout_errors(e)
            for x in self.errors[:20]:
                log.error("Invalid layout, keeping the previous one: %s: %s", x["loc"] or "(file)", x["msg"])
            return None
        self.errors = []
        return layout

    def versions(self) -> list[Path]:
        """Oldest first."""
        return sorted(self.history.glob("layout-*.json"))

    def backups(self) -> list[dict]:
        """Newest first; one that cannot be read is left out."""
        out = []
        for p in reversed(self.versions()):
            id = p.stem.removeprefix("layout-")
            layout = self.backup(id)
            if layout:
                try:
                    out.append({"id": id, "saved": int(p.stat().st_mtime * 1000), "pages": len(layout.pages), "tiles": sum(len(x.tiles) for x in layout.pages)})
                except OSError:
                    continue
        return out

    def backup(self, id: str) -> C.Layout | None:
        if not re.fullmatch(r"[0-9]{20}", id):
            return None
        try:
            return upgrade(parse((self.history / f"layout-{id}.json").read_bytes()))
        except (OSError, ValidationError):
            return None

    def _last_good(self) -> tuple[C.Layout, str]:
        for p in reversed(self.versions()):
            try:
                return upgrade(parse(p.read_bytes())), "the last version that worked"
            except (OSError, ValidationError):
                continue
        log.warning("No usable layout; starting with the default one")
        return _default(), "the default layout"

    def _remember(self, layout: C.Layout, burst: bool = False) -> None:
        data = _dump(layout)
        old = self.versions()
        try:
            if old and old[-1].read_bytes() == data:
                return
            self.history.mkdir(parents=True, exist_ok=True)
            stamp = time.time_ns()
            if burst and self._sitting and old and old[-1] == self._sitting and 0 <= stamp - int(old[-1].stem.split("-")[1]) < BURST * 1e9:
                return _replace(old[-1], data)
            if old:     # keep names increasing even if the clock does not move or goes back
                stamp = max(stamp, int(old[-1].stem.split("-")[1]) + 1)
            path = self.history / f"layout-{stamp:020d}.json"
            _replace(path, data)
            self._sitting = path if burst else None
            for p in self.versions()[:-KEEP]:
                p.unlink()
        except (OSError, ValueError, IndexError) as e:
            log.warning("Could not keep a layout version: %s", type(e).__name__)

    def end_sitting(self) -> None:
        """The next save gets a version of its own, so an import or restore never replaces the edits just before it."""
        self._sitting = None

    def pictures(self) -> set[str]:
        """Pictures that earlier versions use."""
        kept = (self.backup(p.stem.removeprefix("layout-")) for p in self.versions())
        return {id for layout in kept if layout for id in C.layout_assets(layout)}

    def save(self, layout: C.Layout, keep: bool = True, burst: bool = False) -> None:
        """keep=False for small choices such as the theme, so they do not push real edits out of the history.
        burst=True for the editor: saves within one sitting share a version."""
        data = _dump(layout)
        _replace(self.path, data)
        self._seen, self.errors, self.first_run = data, [], False
        if burst:
            self.notice = None
        self._apply(layout, keep, burst)

    def poll(self) -> None:
        """Pick up an edit made outside DPAD."""
        raw = self._read()
        if raw is None or raw == self._seen:
            return
        self._seen = raw
        layout = self._parse(raw)
        if layout is None:
            kept = self._keep_aside(raw)
            self.notice = "The layout file was changed and has a mistake, so DPAD keeps the version it had." + (f" That file is kept as {kept}." if kept else "")
            return
        self.first_run, self.notice = False, None
        self._remember(layout)
        self._apply(self._upgraded(layout))

    def _apply(self, layout: C.Layout, keep: bool = True, burst: bool = False) -> None:
        if keep:
            self._remember(layout, burst)
        if layout != self.layout:
            self.layout = layout
            self.on_change(layout)
