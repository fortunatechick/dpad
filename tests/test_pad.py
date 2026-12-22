"""Static checks on the pad files, and that the stand-in host serves them."""
import json
import re
import shutil
import subprocess
import sys

import pytest
from fastapi.testclient import TestClient

from dpad import contract as C

PAD = C.WEB_DIR / "pad"
FILES = {p.name: p.read_text("utf-8") for p in PAD.glob("*") if p.suffix in (".js", ".css", ".html")}
JS = "".join(v for k, v in FILES.items() if k.endswith(".js"))


def test_icon_for_every_name():
    body = FILES["icons.js"].split("export const ICONS = {")[1].split("\n};")[0]
    names = [a or b for a, b in re.findall(r"^  (?:'([\w-]+)'|(\w+))(?::|,$)", body, re.M)]
    assert sorted(names) == sorted(C.ICONS)
    assert (PAD / "icons-LICENSE.txt").exists()


def test_every_tile_kind_has_a_renderer():
    line = FILES["tiles.js"].split("export const KINDS = {")[1].split("}")[0]
    kinds = {p.split(":")[0].strip() for p in line.split(",") if p.strip()}
    assert kinds == set(C.TILE_OPTIONS)
    assert "export function mountTabs" in FILES["tabs.js"]


def test_ops_are_in_the_allowlist():
    used = set(re.findall(r"ctx\.op\((?:[\w?.]+ === 'running' \? )?'([\w.]+)'", JS))
    used |= set(re.findall(r": '((?:stopwatch|pomodoro)\.\w+)'\)", JS))
    used = {u for u in used if not u.endswith(".")}
    assert used and used <= set(C.OP_ARGS), used - set(C.OP_ARGS)


def test_weight_and_no_outside_resources():
    assert sum(p.stat().st_size for p in PAD.iterdir()) < 300 * 1024
    for name, text in FILES.items():
        assert not re.search(r"""(src|href|from|url\()\s*[=(]?\s*['"]?https?://""", text), name


def test_text_is_at_least_13px():
    css = FILES["pad.css"]
    sizes = [float(n) * (16 if unit == "rem" else 1) for n, unit in re.findall(r"font-size:([\d.]+)(rem|px)", css)]
    assert len(sizes) > 40 and min(sizes) >= 13


def test_source_can_be_built_for_old_ipads():
    css = FILES["pad.css"] + FILES["themes.css"]
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    for word in (":where(", ":is(", ":has(", "@container", "cqw", "cqh", "cqmin", "color-mix(", "aspect-ratio", "display:grid", "clamp("):
        assert word not in css, word
    for word in ("import(", "new Proxy", "(?<=", "(?<!", ".flatMap("):
        assert word not in JS, word


def test_stand_in_host_serves_the_pad():
    sys.path.insert(0, str(C.ROOT / "scripts"))
    import fake_host
    with TestClient(fake_host.app) as client:
        assert "/pad/app.js" in client.get("/").text
        for p in PAD.iterdir():
            assert client.get(f"/pad/{p.name}").status_code == 200, p.name


def test_tabs_are_grouped_by_browser():
    js = FILES["tabs.js"]
    assert "tabs.filter((t) => t.browser === browser)" in js and "byBrowser" in js


def _themes():
    css = FILES["pad.css"] + FILES["themes.css"]
    return {n: dict(re.findall(r"--([\w-]+):(#[0-9a-fA-F]{3,6})[;}]", body))
            for n, body in re.findall(r"^(?::root,)?\[data-theme=(\w+)\](\{.*\})", css, re.M)}


def _contrast(a, b):
    def lum(h):
        h = h[1:] if len(h) == 7 else "".join(c * 2 for c in h[1:])
        r, g, b = (((v := int(h[i:i + 2], 16) / 255) <= .03928 and v / 12.92) or ((v + .055) / 1.055) ** 2.4 for i in (0, 2, 4))
        return .2126 * r + .7152 * g + .0722 * b
    x, y = sorted((lum(a), lum(b)), reverse=True)
    return (x + .05) / (y + .05)


def test_every_theme_exists_and_is_readable():
    themes = _themes()
    assert set(themes) == set(C.THEMES)
    listed = FILES["theme.js"].split("export const THEMES = {")[1].split("\n};")[0]
    assert re.findall(r"(\w+): \['", listed) == list(C.THEMES)
    for name, t in themes.items():
        for text, back in (("text", "tile"), ("text", "tile2"), ("dim", "tile"), ("dim", "tile2"), ("on-accent", "accent"),
                           ("bar" if "bar" in t else "dim", "bg"), ("text", "tile")):
            assert _contrast(t[text], t[back]) >= 4.5, (name, text, back, round(_contrast(t[text], t[back]), 2))


def test_custom_theme_fonts_are_all_known():
    fonts = FILES["theme.js"].split("export const FONTS = {")[1].split("\n};")[0]
    assert tuple(re.findall(r"^  (\w+): '", fonts, re.M)) == C.FONTS


def _node(code):
    node = shutil.which("node")
    if not node:
        pytest.skip("Node is only on developers' PCs")
    run = subprocess.run([node, "--input-type=module"], input=code, capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert run.returncode == 0, run.stderr[-800:]
    return json.loads(run.stdout)


SCREENS = ((1080, 810), (1024, 768), (810, 1080), (1366, 1024), (375, 667), (667, 375), (320, 568), (507, 768))
MIXED = [dict(id="np", kind="nowplaying", x=0, y=0, w=4, h=2), dict(id="clock", kind="clock", x=4, y=0, w=2, h=1), dict(id="wx", kind="weather", x=6, y=0, w=2, h=1),
         *(dict(id=f"b{i}", kind="button", x=4 + i % 4, y=1, w=1, h=1) for i in range(4)),
         *(dict(id=f"a{i}", kind="button", x=i % 8, y=2 + i // 8, w=1, h=1, onlyOpen=True) for i in range(16)),
         dict(id="kb", kind="keyboard", x=0, y=4, w=8, h=2)]


def test_tiles_never_overlap_shrink_or_leave_the_page():
    opened = [f"a{i}" for i in range(0, 16, 3)]
    out = _node(f"""import {{ plan }} from {json.dumps((PAD / 'place.js').as_uri())};
      const page = {{ tiles: {json.dumps(MIXED)} }}, open = new Set({json.dumps(opened)});
      console.log(JSON.stringify({json.dumps(SCREENS)}.map(([w, h]) => {{
        const p = plan(page, {{ cols: 8, rows: 6 }}, {{ w: w - 16, h: h - 68 }}, 8, open, false);
        return {{ ...p, at: [...p.at] }}; }})));""")
    want = {t["id"] for t in MIXED if not t.get("onlyOpen")} | set(opened)
    for screen, p in zip(SCREENS, out):
        assert {i for i, _ in p["at"]} == want, screen
        assert p["flow"] == (screen not in ((1080, 810), (1024, 768), (1366, 1024))), screen
        rects = [r for _, r in p["at"]]
        for i, a in enumerate(rects):
            assert a["x"] >= 0 and a["x"] + a["w"] <= p["cols"] + .01 and a["y"] + a["h"] <= p["rows"] + .01, screen
            assert a["w"] * p["cw"] - 8 >= 60 and a["h"] * p["ch"] - 8 >= 60, (screen, a)
            for b in rects[i + 1:]:
                assert (a["x"] + a["w"] <= b["x"] + .01 or b["x"] + b["w"] <= a["x"] + .01
                        or a["y"] + a["h"] <= b["y"] + .01 or b["y"] + b["h"] <= a["y"] + .01), (screen, a, b)
        if not p["flow"]:       # the closed apps leave no hole: rows 2 and 3 are full
            area = sum(r["w"] * r["h"] for i, r in p["at"] if i in opened)
            assert abs(area - 16) < .01
