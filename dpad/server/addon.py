"""The Firefox add-on, put together by extension/firefox/build.py from the same code as the Chromium extension."""
import importlib.util

from dpad import contract as C
from dpad.server.logs import failure


def ensure() -> str:
    """The folder to load in Firefox, built again when the extension changed; "" if that failed. Blocking; call it in a thread."""
    source, out = C.ROOT / "extension", C.data_dir() / "firefox-addon"
    try:
        spec = importlib.util.spec_from_file_location("dpad_firefox_build", source / "firefox" / "build.py")
        maker = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(maker)
        maker.print = lambda *a: None       # there may be no console, or one that cannot show the folder's name
        pairs = [(source / "firefox" / "manifest.json", "manifest.json"), *((source / n, n) for n in maker.SHARED)]
        addon = out / "addon"
        if not (out / "dpad-tabs-firefox.zip").is_file() or any(
                not (addon / name).is_file() or (addon / name).read_bytes() != path.read_bytes() for path, name in pairs):
            maker.build(out)
        return str(addon)
    except Exception as e:
        failure("Building the Firefox add-on", e)
        return ""
