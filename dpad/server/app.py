"""HTTP and WebSocket surface described at the top of dpad/contract.py."""
import asyncio
import base64
import hashlib
import io
import json
import platform
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Callable, Iterable

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import ValidationError

from dpad import contract as C
from dpad.server import addon, apps as discovery, config, net, prefs, status
from dpad.server.assets import MAX_UPLOAD, Assets
from dpad.server.files import Static
from dpad.server.hub import Hub, parse_pad
from dpad.server.logs import failure
from dpad.server.pairing import PairError, Pairing
from dpad.server.security import Guard
from dpad.server.store import LayoutStore, parse
from dpad.server.upgrade import upgrade

MAX_BODY = 2_000_000
HELLO_TIMEOUT = 5.0
WATCH_EVERY = 1.0
MAX_PADS = 40           # sockets open at once
MAX_NEW = 40            # sockets that have not said who they are yet
MAX_NEW_EACH = 6        # the same, from one address


def qr(text: str) -> str:
    import qrcode
    out = io.BytesIO()
    qrcode.make(text, box_size=8, border=3).save(out)
    return "data:image/png;base64," + base64.b64encode(out.getvalue()).decode()


def create_app(win: Any, tabs: Any, *, port: int = C.PORT, name: str = "dpad", store: LayoutStore | None = None,
               pairing: Pairing | None = None, ips: Callable[[], Iterable[str]] = net.lan_ips, catalog: Any = None, assets: Assets | None = None,
               checks: status.Checks | None = None, notices: Iterable[str] = (), fixed_port: bool = False,
               manifest: Path = C.ROOT / "extension" / "manifest.json", hello_timeout: float = HELLO_TIMEOUT,
               **hub_options) -> FastAPI:
    """fixed_port: it came from the command line, which wins over host.json. app.state.restart is set by whoever runs the server."""
    store = store or LayoutStore(config.layout_file(), C.data_dir() / "history")
    pairing = pairing or Pairing(C.data_dir() / "tokens.json")
    assets = assets or Assets(C.config_dir() / "assets")
    checks = checks or status.Checks(port)
    apps = discovery.Apps(win.list_apps, catalog) if hasattr(win, "list_apps") else discovery.Apps(lambda: [], catalog)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        hub = app.state.hub
        app.state.firefox = asyncio.create_task(asyncio.to_thread(addon.ensure))
        await hub.start()
        if store.first_run:         # the setup page is next, and it wants to know
            apps.refresh()

        async def watch() -> None:
            while True:
                await asyncio.sleep(WATCH_EVERY)
                try:
                    store.poll()
                except Exception as e:
                    failure("Reloading the layout", e)

        task = asyncio.create_task(watch())
        try:
            yield
        finally:
            task.cancel()
            await hub.stop()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    hub = Hub(store.layout, win, tabs, **hub_options)
    hub.ops.update(prefs.ops(store, win.ACTIONS, lambda id: assets.path(id) is not None))
    store.on_change = hub.set_layout
    app.state.restart = app.state.firefox = None
    app.state.hub, app.state.store, app.state.pairing, app.state.apps = hub, store, pairing, apps
    app.add_middleware(Guard, port=port, ips=ips, manifest=manifest, mdns_name=f"{name}.local",
                       firefox=hasattr(tabs, "answer"))

    async def body(request: Request, limit: int = MAX_BODY) -> bytes | None:
        data = bytearray()
        async for chunk in request.stream():
            data += chunk
            if len(data) > limit:
                return None
        return bytes(data)

    def too_big() -> JSONResponse:
        return JSONResponse({"err": "Request too large"}, 413)

    @app.get("/")
    def index():
        page = C.WEB_DIR / "pad" / "index.html"
        return FileResponse(page) if page.is_file() else Response("The pad UI is not installed", 404)

    @app.get("/editor/live")
    def live():
        return index()

    @app.get("/editor")
    @app.get("/editor/")
    def editor():
        page = C.WEB_DIR / "editor" / "index.html"
        return FileResponse(page) if page.is_file() else Response("The editor is not installed", 404)

    @app.post("/api/pair")
    async def pair(request: Request):
        raw = await body(request)
        if raw is None:
            return too_big()
        try:
            code = json.loads(raw)["code"]
            assert isinstance(code, str)
        except (ValueError, KeyError, TypeError, AssertionError, RecursionError):
            return JSONResponse({"err": "Send a code"}, 400)
        try:
            return {"token": pairing.pair(code, request.headers.get("user-agent", ""),
                                          request.client.host if request.client else "")}
        except PairError as e:
            return JSONResponse(e.body(), e.status)

    def paired(request: Request) -> bool:
        scheme, _, token = request.headers.get("authorization", "").partition(" ")
        return scheme.lower() == "bearer" and pairing.verify(token) is not None

    @app.get("/art/{key}")
    def art(key: str, request: Request):
        return cover(key) if paired(request) else Response(status_code=401)

    @app.get("/asset/{id}")
    def asset(id: str, request: Request):
        return stored(id) if paired(request) else Response(status_code=401)

    @app.get("/editor/asset/{id}")
    @app.get("/api/assets/{id}")
    def stored(id: str):
        path = assets.path(id)
        if path is None:
            return Response(status_code=404)
        return FileResponse(path, media_type="image/png", headers={"Cache-Control": "private, max-age=31536000, immutable"})

    @app.get("/editor/art/{key}")
    def live_art(key: str):
        return cover(key)

    def cover(key: str) -> Response:
        found = win.get_artwork(key)
        if found is None:
            return Response(status_code=404)
        return Response(found[0], media_type=found[1])

    def png(ref: C.AppRef | None) -> Response:
        data = win.get_logo(ref) if ref else None
        return Response(data, media_type="image/png") if data else Response(status_code=404)

    @app.get("/logo/{key}")
    def logo(key: str, request: Request):
        return live_logo(key) if paired(request) else Response(status_code=401)

    @app.get("/editor/logo/{key}")
    def live_logo(key: str):
        tile = next((t for t in list(hub.tiles.values()) if C.logo_key(t) == key), None)
        return png(C.AppRef.model_validate(tile.action.args) if tile else win.logo_ref(key))

    @app.get("/api/logo")
    def any_logo(kind: str = "", target: str = ""):
        try:
            return png(C.AppRef.model_validate({"kind": kind, "target": target}))
        except ValidationError:
            return Response(status_code=404)

    def tag() -> str:
        return '"' + hashlib.sha256(store.layout.model_dump_json().encode()).hexdigest()[:20] + '"'

    @app.get("/api/layout")
    async def get_layout():
        extra = {"X-Dpad-Notice": store.notice.encode("ascii", "replace").decode()} if store.notice else {}
        return JSONResponse(store.layout.model_dump(mode="json"), headers={"ETag": tag(), "X-Dpad-Web": C.web_version(), **extra})

    async def checked(request: Request, save: bool):
        raw = await body(request)
        if raw is None:
            return too_big()
        try:
            layout = parse(raw)
        except ValidationError as e:
            return JSONResponse({"errors": C.layout_errors(e)}, 422)
        if save:
            sent = request.headers.get("if-match")
            if sent is None:        # an editor tab from before an update: it would put the old layout back
                return JSONResponse({"err": "This editor page is out of date. Reload it, then try again."}, 409)
            if sent != tag():
                return JSONResponse({"err": "The layout changed on the iPad"}, 409)
            try:
                if request.headers.get("x-dpad-whole"):      # an import, a restore or setup, not one more small edit
                    store.end_sitting()
                store.save(upgrade(layout), burst=True)        # an imported file may be from an older version
            except OSError as e:
                failure("Saving the layout", e)
                return JSONResponse({"errors": [{"loc": "", "msg": "Could not write the layout file"}]}, 500)
            return JSONResponse({"ok": True}, headers={"ETag": tag()})
        return {"ok": True}

    @app.put("/api/layout")
    async def put_layout(request: Request):
        return await checked(request, True)

    @app.post("/api/layout/validate")
    async def validate_layout(request: Request):
        return await checked(request, False)

    @app.get("/api/actions")
    async def actions():
        catalog = C.action_catalog()
        devices = [{"id": d["id"], "name": d["name"]} for d in hub.state.get("audio.devices", [])]
        for a in catalog:       # device IDs are unreadable, so the editor offers names
            if a["id"] == "audio.output.set":
                a["args"]["properties"]["device"]["options"] = devices
        return catalog

    @app.get("/api/apps")
    async def list_apps():
        found = await apps.get()
        if found is None:
            return JSONResponse({"err": "Could not list installed apps"}, 500)
        return [a.model_dump() for a in found]

    @app.get("/api/catalog")
    async def get_catalog():
        await apps.get()
        try:
            return {"apps": [{**a.model_dump(), "installed": a.id in apps.refs} for a in apps.catalog.apps()],
                    "packs": apps.catalog.packs(), "players": discovery.players()}
        except Exception as e:
            failure("Reading the app list", e)
            return JSONResponse({"err": "The files in the packs folder could not be read"}, 500)

    @app.get("/api/packs/{id}")
    async def pack(id: str):
        await apps.get()
        try:
            return apps.catalog.page(id, store.layout, apps.refs).model_dump(mode="json")
        except KeyError:
            return JSONResponse({"err": "That page does not exist"}, 404)
        except Exception as e:
            failure("Making a ready page", e)
            return JSONResponse({"err": "That page could not be made"}, 500)

    @app.post("/api/setup")
    async def setup(request: Request):
        raw = await body(request)
        if raw is None:
            return too_big()
        try:
            choices = C.SetupChoices.model_validate_json(raw)
        except ValidationError as e:
            return JSONResponse({"errors": C.layout_errors(e)}, 422)
        await apps.get()
        try:
            return apps.catalog.setup(choices, apps.refs).model_dump(mode="json")
        except KeyError:
            return JSONResponse({"errors": [{"loc": "", "msg": "One of the chosen apps or pages does not exist"}]}, 422)
        except Exception as e:
            failure("Making a layout", e)
            return JSONResponse({"errors": [{"loc": "", "msg": "The layout could not be made"}]}, 500)

    @app.get("/api/assets")
    def list_assets():
        return assets.list()

    @app.post("/api/assets")
    async def add_asset(request: Request):
        raw = await body(request, MAX_UPLOAD)
        if raw is None:
            return JSONResponse({"err": "This picture is too large. Make it smaller first."}, 413)
        try:
            return {"id": await asyncio.to_thread(assets.add, raw)}
        except C.ActionError as e:
            return JSONResponse({"err": str(e)}, 422)
        except OSError as e:
            failure("Saving a picture", e)
            return JSONResponse({"err": "Could not save the picture"}, 500)

    @app.delete("/api/assets/{id}")
    async def delete_asset(id: str, anyway: bool = False):
        if id in C.layout_assets(store.layout):
            return JSONResponse({"err": "The layout still uses this picture"}, 409)
        if not anyway and assets.path(id) and id in store.pictures():
            return JSONResponse({"err": "An earlier version of the layout uses this picture", "earlier": True}, 409)
        try:
            return {"ok": True} if assets.remove(id) else JSONResponse({"err": "That picture is already gone"}, 404)
        except OSError as e:
            failure("Deleting a picture", e)
            return JSONResponse({"err": "Could not delete the picture"}, 500)

    def browsers() -> list[str]:
        return tabs.connected() if hasattr(tabs, "connected") else []

    async def firefox() -> str:
        task = app.state.firefox
        if task is None:
            return ""
        await asyncio.wait([task], timeout=status.PATIENCE)
        return task.result() if task.done() and not task.cancelled() else ""

    @app.get("/api/status")
    async def get_status():
        connected = browsers()
        found = await checks.list([*notices, store.notice], bool(connected))
        return C.HostStatus(
            version=status.version(), port=port, urls=net.urls(name, port, list(ips())), windows=status.windows(), python=platform.python_version(),
            paired=len(pairing.pads()), connected=len(hub.connected()), browsers=connected,
            waitingBrowsers=tabs.waiting() if hasattr(tabs, "waiting") else [], firstRun=store.first_run, checks=found,
            extensionPath=str(C.ROOT / "extension"), firefoxPath=await firefox())

    @app.post("/api/pairing")
    async def show_pairing():
        code, left = pairing.code()
        urls = net.urls(name, port, list(ips()))
        return {"code": code, "expires": int((time.time() + left) * 1000), "urls": urls, "qr": qr(urls[0])}

    @app.get("/api/pads")
    async def pads():
        here = hub.connected()
        return [{**p, "connected": p["id"] in here} for p in pairing.pads()]

    @app.delete("/api/pads/{id}")
    async def forget_pad(id: str):
        try:
            found = pairing.forget(id)
        except OSError as e:
            failure("Forgetting an iPad", e)
            found = None
        hub.disconnect(id, C.CLOSE_BAD_TOKEN)
        if found is None:
            return JSONResponse({"err": "It is disconnected, but that could not be saved. After a restart it could connect again."}, 500)
        return {"ok": True} if found else JSONResponse({"err": "That iPad is already forgotten"}, 404)

    @app.post("/api/pads/{id}")
    async def rename_pad(id: str, request: Request):
        raw = await body(request)
        if raw is None:
            return too_big()
        try:
            new = json.loads(raw)["name"].strip()
        except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
            new = ""
        if not (1 <= len(new) <= 40 and new.isprintable()):
            return JSONResponse({"err": "Use a name of 1 to 40 characters"}, 400)
        try:
            return {"ok": True} if pairing.rename(id, new) else JSONResponse({"err": "That iPad is no longer paired"}, 404)
        except OSError as e:
            failure("Renaming an iPad", e)
            return JSONResponse({"err": "Could not save the name"}, 500)

    running = C.HostConfig.model_construct(port=port, name=name)        # a command-line port may be outside the usual range

    @app.get("/api/config")
    async def get_config():
        saved = config.load()[0].model_dump()
        return {**saved, "port": port} if fixed_port else saved

    @app.put("/api/config")
    async def put_config(request: Request):
        raw = await body(request)
        if raw is None:
            return too_big()
        try:
            new = C.HostConfig.model_validate_json(raw)
        except ValidationError as e:
            return JSONResponse({"errors": C.layout_errors(e)}, 422)
        if fixed_port and new.port != port:
            return JSONResponse({"err": f"DPAD was started with --port {port}, which wins over this setting. Start it without that option first."}, 409)
        if new.port != port and not net.port_free(new.port):
            return JSONResponse({"errors": [{"loc": "port", "msg": "Another program uses this port, or Windows keeps it. Choose another."}]}, 422)
        try:
            config.save(new.model_copy(update={"port": config.load()[0].port}) if fixed_port else new)
        except OSError as e:
            failure("Saving host.json", e)
            return JSONResponse({"err": "Could not save the settings"}, 500)
        note = config.advice(running, new)
        return {"ok": True, "restart": bool(note), "note": note}

    @app.post("/api/restart")
    async def restart():
        if app.state.restart is None:
            return JSONResponse({"err": "Quit DPAD and start it again"}, 503)
        asyncio.get_running_loop().call_later(0.3, app.state.restart)       # let this answer out first
        return {"ok": True}

    @app.get("/api/backups")
    def backups():
        return store.backups()

    @app.get("/api/backups/{id}")
    def backup(id: str):
        layout = store.backup(id)
        return layout.model_dump(mode="json") if layout else JSONResponse({"err": "That version is gone"}, 404)

    @app.post("/api/browsers/{id}")
    async def answer_browser(id: str, request: Request):
        raw = await body(request)
        if raw is None:
            return too_big()
        try:
            allow = json.loads(raw)["allow"]
        except (ValueError, KeyError, TypeError, RecursionError):
            allow = None
        if not isinstance(allow, bool):
            return JSONResponse({"err": "Say yes or no"}, 400)
        try:
            tabs.answer(id, allow)
        except (KeyError, AttributeError):
            return JSONResponse({"err": "That browser is not waiting any more"}, 404)
        return {"ok": True}

    @app.get("/api/places")
    async def places(q: str = ""):
        q = q.strip()
        if not 2 <= len(q) <= 60:
            return JSONResponse({"err": "Type a city name first"}, 400)
        try:
            return await win.find_places(q)
        except Exception as e:
            failure("Finding a city", e)
            return JSONResponse({"err": "Could not search. Check the internet connection."}, 502)

    @app.post("/api/test")
    async def test_action(request: Request):
        raw = await body(request)
        if raw is None:
            return too_big()
        try:
            ref = C.ActionRef.model_validate(json.loads(raw)["action"])
        except ValidationError as e:
            return {"ok": False, "err": C.layout_errors(e)[0]["msg"]}
        except (ValueError, KeyError, TypeError, RecursionError):
            return JSONResponse({"ok": False, "err": "Send an action"}, 400)
        spec = C.ACTION_SPECS[ref.id]
        err = await hub.run_action(ref.id, ref.args, "down" if spec.repeat or spec.hold else "up")
        if spec.hold and err is None:
            err = await hub.run_action(ref.id, ref.args, "up")
        return {"ok": err is None, "err": err}

    async def receive(ws: WebSocket) -> str | None:
        """A text frame, or None for a binary one."""
        message = await ws.receive()
        if message["type"] == "websocket.disconnect":
            raise WebSocketDisconnect(message.get("code", 1000))
        return message.get("text")

    async def write(ws: WebSocket, pad) -> None:
        try:
            while True:
                msg = await pad.queue.get()
                if isinstance(msg, int):
                    return await ws.close(msg)
                await ws.send_json(msg)
        except Exception:       # the socket is gone
            hub.remove_pad(pad)

    @app.websocket("/editor/ws")
    async def ws_live(ws: WebSocket):
        """The editor's live screen: it hears everything a pad does and can do nothing."""
        await ws.accept()
        pad = hub.add_pad()
        writer = asyncio.create_task(write(ws, pad))
        try:
            while not pad.closed:
                await receive(ws)
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            hub.remove_pad(pad)
            writer.cancel()

    unknown: dict[WebSocket, str] = {}      # -> its address

    @app.websocket("/ws/pad")
    async def ws_pad(ws: WebSocket):
        await ws.accept()
        address = ws.client.host if ws.client else ""
        if len(unknown) >= MAX_NEW or list(unknown.values()).count(address) >= MAX_NEW_EACH:
            return await ws.close(1013)
        pad = writer = None
        unknown[ws] = address
        try:
            try:
                text = await asyncio.wait_for(receive(ws), hello_timeout)
            except asyncio.TimeoutError:
                text = None
            hello = parse_pad(text) if text is not None else None
            if not isinstance(hello, C.Hello) or hello.v != C.PROTOCOL_VERSION:
                return await ws.close(C.CLOSE_BAD_MESSAGE)
            id = pairing.verify(hello.token)
            if id is None:
                return await ws.close(C.CLOSE_BAD_TOKEN)
            if len(hub.pads) >= MAX_PADS:
                return await ws.close(1013)
            unknown.pop(ws)
            pairing.seen(id)
            pad = hub.add_pad(id)
            writer = asyncio.create_task(write(ws, pad))
            while True:
                text = await receive(ws)
                if pad.closed:          # forgotten or dropped: ignore whatever is still in flight
                    await writer
                    break
                msg = parse_pad(text) if text is not None else None
                if msg is None or isinstance(msg, C.Hello):
                    hub.drop(pad, C.CLOSE_BAD_MESSAGE)
                    await writer
                    break
                hub.handle(pad, msg)
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            unknown.pop(ws, None)
            if pad:
                hub.remove_pad(pad)
                pairing.seen(pad.id)
            if writer and not writer.done():
                writer.cancel()

    tabs.register(app)
    for folder in ("pad", "legacy", "editor"):
        app.mount("/" + folder, Static(C.WEB_DIR / folder), name=folder)
    return app
