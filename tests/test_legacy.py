"""The built page for older iPads. Needs no Node: a stale or modern bundle is caught here, the build itself is checked in tools."""
import hashlib
import re

from dpad import contract as C

LEGACY, PAD, TOOLS = C.WEB_DIR / "legacy", C.WEB_DIR / "pad", C.ROOT / "tools"
read = lambda p: p.read_bytes().decode("utf-8").replace("\r\n", "\n")


def _inputs() -> str:
    """The same sum as tools/build-legacy.mjs."""
    files = [p for p in PAD.rglob("*") if p.suffix in (".js", ".css")] + [PAD / "index.html"]
    files += [p for p in (TOOLS / "legacy").rglob("*") if p.suffix in (".js", ".css")]
    files += [TOOLS / n for n in ("build-legacy.mjs", "css.mjs", "scan.mjs", "package-lock.json")]
    total = hashlib.sha256()
    for name, path in sorted((p.relative_to(C.ROOT).as_posix(), p) for p in files):
        total.update(f"{name}\0{read(path)}\0".encode())
    return total.hexdigest()


def test_bundle_is_up_to_date():
    want = _inputs()
    for name in ("app.js", "app.css"):
        found = re.search(r"inputs ([0-9a-f]{64})", read(LEGACY / name)[:400])
        assert found and found[1] == want, f"web/legacy/{name} is stale: run npm run build in tools"
    assert "Babel" in read(LEGACY / "LICENSES.txt")


def test_no_modern_javascript():
    for name in ("app.js", "loader.js"):
        code = re.sub(r"/\*.*?\*/|^\s*//.*$", "", read(LEGACY / name), flags=re.S | re.M)
        code = re.sub(r'"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\'', '""', code)
        for bad in (r"=>", r"\b(let|const|class|async|await)\s+[\w{\[]", r"`", r"\?\.[a-zA-Z_(\[]", r"\?\?", r"\.\.\.", r"\bimport\s*[({]"):
            assert not re.search(bad, code), (name, bad)


def test_css_that_old_safari_reads():
    css = read(LEGACY / "app.css")
    assert not re.search(r"(?<![\w-])(gap|inset|contain|container-type)\s*:", css.replace("grid-gap", "gridgap"))
    assert not re.search(r":(is|where|has)\(|#[0-9a-fA-F]{8}\b|\benv\((?!safe-area)", css)
    assert "--sa-top:20px" in css


def test_loader_comes_first_and_nothing_is_inline():
    page = read(PAD / "index.html")
    scripts = re.findall(r"<script([^>]*)>(.*?)</script>", page, re.S)
    assert len(scripts) == 1 and not scripts[0][1].strip() and "module" not in scripts[0][0]
    assert page.index("boot.css") < page.index("loader.js") < page.index("<body")
    assert not re.search(r"\son\w+=|style=", page)
    for path in re.findall(r"/(?:pad|legacy)/[\w.-]+", page):
        assert (C.WEB_DIR / path[1:]).is_file(), path
    assert 'id="boot"' in page and "legacy=" in read(LEGACY / "loader.js")
