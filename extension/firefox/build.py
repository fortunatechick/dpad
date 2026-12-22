"""Puts the Firefox add-on together: python extension/firefox/build.py [out folder]

Writes <out>/addon (load it from about:debugging) and <out>/dpad-tabs-firefox.zip (for signing).
The code is the Chromium extension's own; only the manifest differs.
"""
import shutil
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SHARED = ("background.js", "popup.html", "popup.js")


def build(out: Path) -> None:
    addon = out / "addon"
    addon.mkdir(parents=True, exist_ok=True)
    for name in SHARED:
        shutil.copyfile(HERE.parent / name, addon / name)
    shutil.copyfile(HERE / "manifest.json", addon / "manifest.json")
    with zipfile.ZipFile(out / "dpad-tabs-firefox.zip", "w", zipfile.ZIP_DEFLATED) as z:
        for name in ("manifest.json", *SHARED):
            z.write(addon / name, name)
    print(f"Firefox add-on written to {addon}")


if __name__ == "__main__":
    build(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "build")
