"""Brings older layouts up to version 3. Nothing the user made is removed or moved to another page.

1 -> 2: a Devices page, and a keyboard under the trackpad.
2 -> 3: everything new has a default. Only the music tile needs help: it used to mean Apple Music."""
from dpad import contract as C
from dpad.server.logs import log

NAME = "Touch & Type"
SIDE = ["Copy", "Paste", "Back", "Forward", "Volume down", "Volume up"]     # kept beside the shorter trackpad
ROWS = 3                                                                  # rows left above the keyboard


def _id(want: str, used: set[str]) -> str:
    n, id = 1, want
    while id in used:
        n, id = n + 1, f"{want}{n}"
    used.add(id)
    return id


def _keyboard(pages: list[dict], page: dict, ids: set[str]) -> None:
    pad = next(t for t in page["tiles"] if t["kind"] == "trackpad")
    side = [next((t for t in page["tiles"] if t["label"] == name and t["kind"] == "button"), None) for name in SIDE]
    side = [t for t in side if t]
    if len(side) + 1 != len(page["tiles"]):     # there are tiles here that would have no place: leave the page alone
        if len(pages) < 30:
            pages.insert(pages.index(page) + 1, dict(id=_id("typing", ids), name="Keyboard", nav=True, tiles=[
                dict(id=_id("keyboard", ids), kind="keyboard", x=0, y=0, w=8, h=6, label="Keyboard")]))
        return
    pad.update(x=0, y=0, w=6 if side else 8, h=ROWS)
    for i, t in enumerate(side):
        t.update(x=6 + i % 2, y=i // 2, w=1, h=1)
    page["tiles"] = [pad, *side, dict(id=_id("keyboard", ids), kind="keyboard", x=0, y=ROWS, w=8, h=6 - ROWS, label="Keyboard")]
    if page["name"] == "Trackpad":
        page["name"] = NAME


def _to_2(data: dict) -> None:
    pages = data["pages"]
    ids = {p["id"] for p in pages} | {t["id"] for p in pages for t in p["tiles"]}
    kinds = {t["kind"] for p in pages for t in p["tiles"]}
    if (data["grid"]["cols"], data["grid"]["rows"]) != (8, 6):
        return
    page = next((p for p in pages if any(t["kind"] == "trackpad" for t in p["tiles"])), None)
    if page and "keyboard" not in kinds:
        _keyboard(pages, page, ids)
    if "devices" not in kinds and len(pages) < 30:
        at = next((i for i, p in enumerate(pages) if i and any(t["kind"] == "settings" for t in p["tiles"])), len(pages))
        pages.insert(at, dict(id=_id("devices", ids), name="Devices", nav=True, tiles=[
            dict(id=_id("devices-tile", ids), kind="devices", x=0, y=0, w=8, h=6, label="Devices")]))


def _to_3(data: dict) -> None:
    for tile in (t for p in data["pages"] for t in p["tiles"]):
        if tile["kind"] == "music" and tile["options"].get("player", "auto") == "auto":
            tile["options"]["player"] = "apple-music"


def upgrade(layout: C.Layout) -> C.Layout:
    for step in ((_to_2,) if layout.version == 1 else ()) + ((_to_3,) if layout.version < 3 else ()):
        data = layout.model_dump()
        step(data)
        try:
            layout = C.Layout.model_validate(data)
        except ValueError as e:
            log.error("Could not add what is new in this version: %s", type(e).__name__)
    return layout if layout.version == 3 else layout.model_copy(update={"version": 3})
