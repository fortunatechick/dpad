"""Host, Origin and loopback checks on every HTTP and WebSocket request (pure ASGI, so sockets too)."""
import base64
import hashlib
import ipaddress
import json
import re
from pathlib import Path
from typing import Callable, Iterable

LOOPBACK_NAMES = ("127.0.0.1", "localhost", "[::1]")
FIREFOX = re.compile(r"moz-extension://[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}")     # random for each installation


def is_loopback(ip: str | None) -> bool:
    try:
        addr = ipaddress.ip_address(ip or "")
    except ValueError:
        return False
    return (getattr(addr, "ipv4_mapped", None) or addr).is_loopback


def extension_origin(manifest: Path) -> str | None:
    """Chrome derives an unpacked extension's ID from the manifest `key`."""
    try:
        der = base64.b64decode(json.loads(manifest.read_text("utf-8-sig"))["key"], validate=True)
    except (OSError, ValueError, KeyError, TypeError):
        return None
    digest = hashlib.sha256(der).hexdigest()[:32]
    return "chrome-extension://" + "".join(chr(ord("a") + int(c, 16)) for c in digest)


def local_only(path: str) -> bool:
    """The editor and its API. Everything under /api is, except pairing, so that a new endpoint starts out closed."""
    return path == "/editor" or path.startswith("/editor/") or path == "/ws/tabs" or (path.startswith("/api") and path != "/api/pair")


def page_headers(host: str) -> list[tuple[bytes, bytes]]:
    """Sent with every answer. `host` has passed the Guard. Old Safari does not count a WebSocket to this same address as 'self', so it is
    named. It ignores the newer directives and hashes, which is why pages must keep their scripts in files."""
    socket = "ws:" if host.startswith("[") else f"ws://{host}"      # an IPv6 address cannot be written in a policy
    policy = ("default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob: https:; "
              f"font-src 'self' data:; media-src 'self' data: blob:; connect-src 'self' {socket}; frame-src 'self'; manifest-src 'self'; "
              "base-uri 'none'; form-action 'none'; frame-ancestors 'self'")
    return [(b"x-content-type-options", b"nosniff"), (b"x-frame-options", b"SAMEORIGIN"), (b"referrer-policy", b"no-referrer"),
            (b"cross-origin-resource-policy", b"same-origin"),
            (b"content-security-policy", policy.encode("latin-1", "ignore")), (b"x-dpad", b"1")]


class Guard:
    def __init__(self, app, port: int, ips: Callable[[], Iterable[str]], manifest: Path, mdns_name: str, firefox: bool = False):
        """firefox: the tab bridge asks the user about each Firefox add-on, so their sockets may reach it."""
        self.app, self.port, self.ips, self.manifest, self.mdns_name, self.firefox = app, port, ips, manifest, mdns_name, firefox

    def allowed(self, scope) -> str | None:
        """The host this request may use, or None."""
        headers: dict[bytes, list[str]] = {}
        for k, v in scope.get("headers", []):
            headers.setdefault(k.lower(), []).append(v.decode("latin-1").strip().lower())
        hosts, origins = headers.get(b"host", []), headers.get(b"origin", [])
        if len(hosts) != 1 or len(origins) > 1:
            return None
        host, origin = hosts[0], origins[0] if origins else None
        path = scope["path"]
        loopback_hosts = {f"{n}:{self.port}" for n in LOOPBACK_NAMES}
        if local_only(path):
            client = scope.get("client")
            if not (client and is_loopback(client[0]) and host in loopback_hosts):
                return None
            # Another website can make this PC's browser ask without an Origin, by showing an "image" from here. Browsers say so in this header.
            # The extension's socket is exempt: its exact Origin is checked below.
            if path != "/ws/tabs" and any(v not in ("same-origin", "none") for v in headers.get(b"sec-fetch-site", [])):
                return None
        elif host not in loopback_hosts | {f"{n}:{self.port}" for n in (self.mdns_name, *self.ips())}:
            return None
        if path == "/ws/tabs":
            ok = origin is not None and (origin == extension_origin(self.manifest) or bool(self.firefox and FIREFOX.fullmatch(origin)))
        elif origin is None:      # browsers omit it only on plain same-origin reads
            ok = scope["type"] == "http" and scope["method"] in ("GET", "HEAD")
        else:
            ok = origin == f"http://{host}"
        return host if ok else None

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            return await self.app(scope, receive, send)
        host = self.allowed(scope)
        if host is None:
            if scope["type"] == "websocket":
                return await send({"type": "websocket.close", "code": 1008})
            await send({"type": "http.response.start", "status": 403,
                        "headers": [(b"content-type", b"text/plain")]})
            return await send({"type": "http.response.body", "body": b"Forbidden"})

        async def with_headers(message):
            if message["type"] == "http.response.start":
                sent = message.get("headers", [])
                extra = page_headers(host)
                if not any(k.lower() == b"cache-control" for k, _ in sent):
                    extra.append((b"cache-control", b"no-cache"))
                message = {**message, "headers": [*sent, *extra]}
            await send(message)

        await self.app(scope, receive, with_headers)
