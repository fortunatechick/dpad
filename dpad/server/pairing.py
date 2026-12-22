"""Pairing codes and pad tokens. Only token hashes are stored."""
import hashlib
import hmac
import json
import re
import secrets
import threading
import time
from pathlib import Path
from typing import Callable

from dpad.server.files import replace
from dpad.server.logs import failure

CODE_SECONDS = 300.0
MAX_TRIES = 5          # wrong codes from one address
MAX_TOTAL = 50         # wrong codes from all addresses together, before the code itself ends
# One device guesses a 6-digit code with a chance of 5 in 1,000,000. Someone who controls ten or more addresses gets 50 in 1,000,000,
# 1 in 20,000, and only while the owner shows a code. One device can lock out only itself. Many can end a code, not the next one.
FRESH = 120.0          # a code with less time left than this is not shown again
MAX_PADS = 50          # the one unused for longest makes room
SEEN_EVERY = 3600.0    # s between writes of when a pad was last seen


class PairError(Exception):
    def __init__(self, status: int, msg: str, tries_left: int | None = None):
        super().__init__(msg)
        self.status, self.tries_left = status, tries_left

    def body(self) -> dict:
        return {"err": str(self)} | ({} if self.tries_left is None else {"triesLeft": self.tries_left})


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8", "surrogatepass")).hexdigest()


def device_name(agent: str) -> str:
    """What to call a new pad, from its browser's User-Agent. An iPad with a recent Safari says it is a Mac."""
    if "iPhone" in agent or "iPod" in agent:
        return "iPhone"
    if "iPad" in agent or "Macintosh" in agent and "Safari" in agent and "Chrome" not in agent:
        return "iPad"
    if "Android" in agent:
        return "Android phone" if "Mobile" in agent else "Android tablet"
    return "Another device"


class Pairing:
    """Thread-safe: the tray thread makes codes, the server loop checks them."""

    def __init__(self, path: Path, clock: Callable[[], float] = time.monotonic):
        self.path, self.clock = path, clock
        self._lock = threading.Lock()
        self._code: str | None = None
        self._expires = 0.0
        self._tries: dict[str, int] = {}            # address -> wrong codes, for the code on show
        self._saved = float("-inf")
        self._pads: list[dict] = []     # {"id", "name", "hash", "seen"}
        try:
            found = json.loads(path.read_text("utf-8"))
        except FileNotFoundError:
            found = []
        except (OSError, ValueError) as e:
            failure("Reading the paired iPads", e)
            found = []
        for p in found if isinstance(found, list) else []:
            if isinstance(p, str):      # before pads had names there were only hashes
                p = {"id": _hash(p)[:12], "name": self._free_name("iPad"), "hash": p, "seen": None}
            if isinstance(p, dict) and re.fullmatch(r"[0-9a-f]{64}", str(p.get("hash"))) and re.fullmatch(r"[0-9a-f]{12}", str(p.get("id"))):
                seen = p.get("seen")
                self._pads.append({"id": p["id"], "name": str(p.get("name") or "iPad")[:40], "hash": p["hash"],
                                   "seen": seen if isinstance(seen, int) else None})

    def _free_name(self, name: str) -> str:
        used, n, out = {p["name"] for p in self._pads}, 1, name
        while out in used:
            n, out = n + 1, f"{name} {n + 1}"
        return out

    def new_code(self) -> str:
        with self._lock:
            return self._new()

    def _new(self) -> str:
        self._code = f"{secrets.randbelow(1_000_000):06d}"
        self._expires, self._tries = self.clock() + CODE_SECONDS, {}
        return self._code

    def code(self) -> tuple[str, float]:
        """The code on show and the seconds it has left; a new one if there is none, or it ends soon. The tray window and the
        setup page may both be open, and they must not cancel each other's code. Wrong tries keep counting. A device that
        is locked out may be the owner's, so asking for the code then gives a new one."""
        with self._lock:
            if self._code is None or self._expires - self.clock() < FRESH or max(self._tries.values(), default=0) >= MAX_TRIES:
                self._new()
            return self._code, self._expires - self.clock()

    def pair(self, code: str, agent: str = "", address: str = "") -> str:
        with self._lock:
            if self._code is None or self.clock() >= self._expires:
                self._code = None
                raise PairError(423, "No pairing code is active. Show a new one on the PC.")
            if self._tries.get(address, 0) >= MAX_TRIES:        # even the right code: it must not learn that it is
                raise PairError(423, "Too many wrong codes. Show a new one on the PC.")
            if not hmac.compare_digest(code.encode("utf-8", "surrogatepass"), self._code.encode()):
                tries = self._tries[address] = self._tries.get(address, 0) + 1
                if sum(self._tries.values()) >= MAX_TOTAL:
                    self._code = None
                if tries >= MAX_TRIES or self._code is None:
                    raise PairError(423, "Too many wrong codes. Show a new one on the PC.")
                raise PairError(403, "Wrong code", MAX_TRIES - tries)
            self._code = None   # single use
            token = secrets.token_hex(32)
            before = self._pads
            keep = sorted(before, key=lambda p: p["seen"] or 0, reverse=True)[:MAX_PADS - 1]
            self._pads = [p for p in before if p in keep] + [
                {"id": secrets.token_hex(6), "name": self._free_name(device_name(agent)), "hash": _hash(token), "seen": _now()}]
            try:
                self._save()
            except OSError as e:
                self._pads = before
                failure("Saving the paired iPad", e)
                raise PairError(500, "The PC could not save the pairing. Check that DPAD's folder is not read-only.") from None
            return token

    def verify(self, token: str) -> str | None:
        """The pad's id, or None."""
        h, found = _hash(token), None
        with self._lock:
            for p in self._pads:        # always compares with every one, so the time says nothing
                if hmac.compare_digest(h, p["hash"]):
                    found = p["id"]
        return found

    def seen(self, id: str) -> None:
        """Remember when a pad was last here. Written now and then only: it is not worth a disk write each time."""
        with self._lock:
            for p in self._pads:
                if p["id"] == id:
                    p["seen"] = _now()
            if self.clock() - self._saved >= SEEN_EVERY:
                try:
                    self._save()
                except OSError as e:
                    self._saved = self.clock()
                    failure("Saving when an iPad was seen", e)

    def pads(self) -> list[dict]:
        with self._lock:
            return [{"id": p["id"], "name": p["name"], "seen": p["seen"]} for p in self._pads]

    def paired(self) -> bool:
        with self._lock:
            return bool(self._pads)

    def rename(self, id: str, name: str) -> bool:
        with self._lock:
            pad = next((p for p in self._pads if p["id"] == id), None)
            if pad is None:
                return False
            before, pad["name"] = pad["name"], name
            try:
                self._save()
            except OSError:
                pad["name"] = before
                raise
            return True

    def forget(self, id: str) -> bool:
        with self._lock:
            keep = [p for p in self._pads if p["id"] != id]
            if len(keep) == len(self._pads):
                return False
            self._pads = keep           # it is out at once, even if the disk refuses
            self._save()
            return True

    def forget_all(self) -> None:
        with self._lock:
            self._pads, self._code = [], None
            self._save()

    def _save(self) -> None:
        replace(self.path, json.dumps(self._pads).encode())
        self._saved = self.clock()


def _now() -> int:
    return int(time.time() * 1000)
