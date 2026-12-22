"""Test only: the pad page from scripts/fake_host.py, in a browser that pretends to be Safari 9.3.

  python tools/old_safari.py --port 7436
  http://127.0.0.1:7436/old?legacy=1      the built page with modern functions removed first (old-safari.js)
                                          then run  await oldSafariTest()  in the console
  add &broken=1 for a script that does not load, &ancient=1 for a browser below iOS 9.3
  http://127.0.0.1:7436/compare           await compare()  lists elements that sit elsewhere in the built page
  http://127.0.0.1:7436/?legacy=1         the built page in a normal browser; / alone gives the modern page
"""
import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
import fake_host
import uvicorn
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles

app = fake_host.app


@app.get("/old")
def old(broken: bool = False):
    page = (ROOT / "web" / "pad" / "index.html").read_text("utf-8")
    if broken:      # the main script is missing
        page = page.replace("/legacy/app.js", "/legacy/none.js")
    return HTMLResponse(page.replace("<link rel=\"stylesheet\"", "<script src=\"/old-safari.js\"></script>\n<link rel=\"stylesheet\"", 1), headers={"Cache-Control": "no-store"})


@app.get("/compare")
def compare():
    return HTMLResponse('<!doctype html><meta charset="utf-8"><title>Compare</title><script src="/compare.js"></script>')


@app.get("/{name}.js")
def script(name: str):
    if name not in ("old-safari", "compare"):
        return HTMLResponse("", 404)
    return FileResponse(ROOT / "tools" / f"{name}.js", headers={"Cache-Control": "no-store"})


if not any(getattr(r, "path", "") == "/legacy" for r in app.routes):
    app.mount("/legacy", StaticFiles(directory=ROOT / "web" / "legacy"), name="legacy")

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=7436)
    uvicorn.run(app, host="127.0.0.1", port=ap.parse_args().port, log_level="warning")
