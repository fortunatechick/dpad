"""Choices made on the pad's Settings page, saved into the layout, and the music tile's favourites. A pad only ever names things
that are already in the layout."""
from typing import Awaitable, Callable, Mapping

from pydantic import ValidationError

from dpad import contract as C
from dpad.server.logs import log
from dpad.server.store import LayoutStore


def ops(store: LayoutStore, actions: Mapping[str, C.Action] | None = None,
        has_asset: Callable[[str], bool] = lambda id: True) -> dict[str, Callable[[dict], Awaitable[None]]]:
    def save(change: Callable[[dict], None], keep: bool) -> None:
        data = store.layout.model_dump()
        change(data)
        try:
            store.save(C.Layout.model_validate(data), keep=keep)
        except (OSError, ValidationError) as e:
            log.error("Could not save a pad setting: %s", type(e).__name__)
            raise C.ActionError("Could not save that") from None

    async def theme(a: dict) -> None:
        if a["theme"] not in C.THEMES and a["theme"] not in [t.id for t in store.layout.customThemes]:
            raise C.ActionError("That theme is not in the layout")
        save(lambda d: d.update(theme=a["theme"]), keep=False)

    def setting(name: str) -> Callable[[dict], Awaitable[None]]:
        async def run(a: dict) -> None:
            save(lambda d: d["settings"].update({name: a}), keep=False)
        return run

    async def icon(a: dict) -> None:
        if (a["icon"] or "").startswith("asset:") and not has_asset(a["icon"][6:]):
            raise C.ActionError("That picture is no longer on the PC")

        def change(d: dict) -> None:
            tile = next((t for p in d["pages"] for t in p["tiles"] if t["id"] == a["tile"]), None)
            if tile is None or tile["kind"] not in ("button", "folder", "slider"):
                raise C.ActionError("That tile has no icon to change")
            tile["customIcon"] = a["icon"]
        save(change, keep=False)

    async def favourite(a: dict) -> None:
        """The pad sends a position; the link comes from the saved layout and is never logged."""
        tile = next((t for p in store.layout.pages for t in p.tiles if t.id == a["tile"] and t.kind == "music"), None)
        links = tile.options["favourites"] if tile else []
        if a["index"] >= len(links):
            raise C.ActionError("That favourite is no longer in the layout")
        ref = C.AppRef(kind="url", target=links[a["index"]]["url"])
        await (actions or {})["app.open"].run(ref.model_dump(), "up")

    return {"settings.theme": theme, "settings.icon": icon, "music.favourite": favourite,
            **{"settings." + name: setting(name) for name in ("trackpad", "night", "interface")}}
