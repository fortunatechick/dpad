"""Real app logos, as PNG, from the same Windows source the Start menu uses."""
from __future__ import annotations

import ctypes
import io
from ctypes import POINTER, byref, c_int, c_void_p, wintypes
from functools import lru_cache

from dpad.contract import AppRef

from .base import log

SIZE = 128
ICON_ONLY = 0x4            # SIIGBF_ICONONLY: never a thumbnail of a document
FACTORY = "{bcc18b79-ba16-442f-80c4-8a59c30c463b}"   # IShellItemImageFactory


class _Size(ctypes.Structure):
    _fields_ = [("cx", c_int), ("cy", c_int)]


class _Bitmap(ctypes.Structure):
    _fields_ = [("type", c_int), ("width", c_int), ("height", c_int), ("stride", c_int),
                ("planes", wintypes.WORD), ("bpp", wintypes.WORD), ("bits", c_void_p)]


def _png(path: str) -> bytes:
    from uuid import UUID
    from PIL import Image
    shell32, gdi32 = ctypes.OleDLL("shell32"), ctypes.WinDLL("gdi32")
    gdi32.GetObjectW.argtypes = [c_void_p, c_int, c_void_p]
    gdi32.GetBitmapBits.argtypes = [c_void_p, c_int, c_void_p]
    gdi32.DeleteObject.argtypes = [c_void_p]
    shell32.SHCreateItemFromParsingName.argtypes = [wintypes.LPCWSTR, c_void_p, c_void_p, POINTER(c_void_p)]
    item, bitmap = c_void_p(), c_void_p()
    shell32.SHCreateItemFromParsingName(path, None, UUID(FACTORY).bytes_le, byref(item))
    table = ctypes.cast(item, POINTER(POINTER(c_void_p))).contents
    release = ctypes.WINFUNCTYPE(ctypes.c_ulong, c_void_p)(table[2])
    get_image = ctypes.WINFUNCTYPE(ctypes.HRESULT, c_void_p, _Size, c_int, POINTER(c_void_p))(table[3])
    try:
        get_image(item, _Size(SIZE, SIZE), ICON_ONLY, byref(bitmap))
        try:
            b = _Bitmap()
            if not gdi32.GetObjectW(bitmap, ctypes.sizeof(b), byref(b)) or b.bpp != 32:
                raise OSError("unexpected bitmap")
            raw = ctypes.create_string_buffer(b.stride * b.height)
            gdi32.GetBitmapBits(bitmap, len(raw), raw)
            size = b.width, b.height, b.stride
        finally:
            gdi32.DeleteObject(bitmap)
    finally:
        release(item)
    # Windows hands over premultiplied BGRA ("BGRa"); a browser expects straight alpha.
    image = Image.frombuffer("RGBA", size[:2], raw.raw, "raw", "BGRa", size[2], 1)
    if not image.getbbox():
        raise OSError("empty logo")
    out = io.BytesIO()
    image.save(out, "PNG")
    return out.getvalue()


@lru_cache(256)
def _load(path: str) -> bytes:
    return _png(path)


def get_logo(ref: AppRef) -> bytes | None:
    """PNG bytes, or None when there is no logo. Blocking; call it in a thread."""
    if ref.kind == "url":
        return None
    path = "shell:AppsFolder\\" + ref.target if ref.kind == "app" else ref.where()
    ole = ctypes.WinDLL("ole32")
    started = ole.CoInitializeEx(None, 2) >= 0
    try:
        return _load(path)
    except (OSError, ValueError) as e:
        log.info("No logo for an app: %s", type(e).__name__)
        return None
    finally:
        if started:
            ole.CoUninitialize()
