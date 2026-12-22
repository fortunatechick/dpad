"""Pictures the user uploads as icons and backgrounds. Every one is decoded and written again as a small PNG, so what a pad
receives is never the uploaded file. The id is a hash of that PNG."""
import hashlib
import io
import re
import struct
import threading
from pathlib import Path

from dpad import contract as C
from dpad.server.files import replace
from dpad.server.logs import log

MAX_UPLOAD = 15_000_000                 # bytes
MAX_PIXELS = 50_000_000                 # more than any phone's usual photo; checked before anything is decoded
SIDE = 1024
QUOTA = 100_000_000                     # bytes, all pictures together
MAX_COUNT = 300
FORMATS = ("PNG", "JPEG", "WEBP", "GIF", "BMP")
ID = re.compile(r"[0-9a-f]{20}")


def convert(raw: bytes) -> bytes:
    """Any supported picture -> PNG. Raises ActionError with a sentence for the user."""
    from PIL import Image, ImageOps
    start = raw[:1000].lstrip(b"\xef\xbb\xbf \t\r\n").lower()
    if start.startswith((b"<svg", b"<?xml", b"<!doctype svg")) or b"<svg" in start:
        raise C.ActionError("SVG pictures are not supported. Save it as a PNG first.")
    if raw[4:12] in (b"ftypheic", b"ftypheix", b"ftypmif1", b"ftyphevc", b"ftypavif"):
        raise C.ActionError("This kind of photo is not supported. Save it as a JPEG or PNG first.")
    try:
        with Image.open(io.BytesIO(raw), formats=FORMATS) as img:
            if img.width * img.height > MAX_PIXELS:
                raise C.ActionError("This picture is too large. Make it smaller first.")
            img.draft("RGB", (SIDE, SIDE))          # a JPEG is then decoded close to the size it is needed in
            img = ImageOps.exif_transpose(img)
            img = img.convert("RGBA" if img.has_transparency_data else "RGB")
            img.thumbnail((SIDE, SIDE))
            img.info.clear()                        # where and when a photo was taken, colour profile, comments
            out = io.BytesIO()
            img.save(out, "PNG", optimize=True)
            return out.getvalue()
    except C.ActionError:
        raise
    except MemoryError:
        raise C.ActionError("This picture is too large. Make it smaller first.") from None
    except Exception as e:                          # a broken file can fail anywhere in the decoder
        log.info("Refused a picture: %s", type(e).__name__)
        raise C.ActionError("That is not a picture DPAD can read. Use a PNG or JPEG.") from None


class Assets:
    def __init__(self, folder: Path):
        self.folder = folder
        self._lock = threading.Lock()               # one at a time: decoding needs memory

    def _files(self) -> list[Path]:
        return [p for p in self.folder.glob("*.png") if ID.fullmatch(p.stem)] if self.folder.is_dir() else []

    def path(self, id: str) -> Path | None:
        p = self.folder / f"{id}.png"
        return p if ID.fullmatch(id) and p.is_file() else None

    def list(self) -> list[dict]:
        """Newest first."""
        out = []
        for p in sorted(self._files(), key=lambda p: p.stat().st_mtime, reverse=True):
            with open(p, "rb") as f:
                head = f.read(24)
            if len(head) == 24:
                w, h = struct.unpack(">II", head[16:24])
                out.append({"id": p.stem, "w": w, "h": h})
        return out

    def add(self, raw: bytes) -> str:
        """Blocking; call it in a thread."""
        with self._lock:
            data = convert(raw)
            id = hashlib.sha256(data).hexdigest()[:20]
            if self.path(id) is None:
                files = self._files()
                if len(files) >= MAX_COUNT or sum(p.stat().st_size for p in files) + len(data) > QUOTA:
                    raise C.ActionError("There is no room for more pictures. Delete some you do not use first.")
                replace(self.folder / f"{id}.png", data)
            return id

    def remove(self, id: str) -> bool:
        p = self.path(id)
        if p is None:
            return False
        p.unlink()
        return True
