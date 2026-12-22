"""config/host.json (port and .local name) and where the user's layout lives."""
import os
from pathlib import Path

from pydantic import ValidationError

from dpad import contract as C
from dpad.server.files import replace
from dpad.server.logs import log


def layout_file() -> Path:
    return Path(os.environ.get("DPAD_LAYOUT") or C.config_dir() / "layout.json")


def host_file() -> Path:
    return C.config_dir() / "host.json"


def load() -> tuple[C.HostConfig, str | None]:
    """The settings, and a sentence about what is wrong with the file. A bad file never stops DPAD."""
    try:
        raw = host_file().read_bytes()
    except FileNotFoundError:
        return C.HostConfig(), None
    except OSError:
        return C.HostConfig(), "host.json could not be read, so the usual port and name are used."
    try:
        return C.HostConfig.model_validate_json(raw.removeprefix(b"\xef\xbb\xbf")), None
    except ValidationError as e:
        x = C.layout_errors(e)[0]
        log.error("Ignoring host.json: %s: %s", x["loc"] or "(file)", x["msg"])
        return C.HostConfig(), f"host.json has a mistake{' at ' + x['loc'] if x['loc'] else ''}, so the usual port and name are used."


def save(new: C.HostConfig) -> None:
    replace(host_file(), (new.model_dump_json(indent=1) + "\n").encode())


def advice(old: C.HostConfig, new: C.HostConfig) -> str:
    """What a new port or name means for the iPads. A pairing belongs to an address, so a new address needs a new one."""
    if new == old:
        return ""
    text = f"Restart DPAD, then open http://{new.name}.local:{new.port} on each iPad, pair it again and add it to the Home Screen again."
    if new.port != old.port:
        return text + " Also run scripts\\firewall.ps1 once more, so that Windows lets the new port through."
    return text + " The old name stops working."
