# Tools for developers

People who use DPAD never need this folder. It turns the modern pad page (`web/pad`) into the one for older iPads (`web/legacy`), iOS 9.3 to iPadOS 15.3.

## Rebuild after any change in web/pad
Needs Node 20 or later.
```
cd tools
npm ci --ignore-scripts      once; then again when package-lock.json changes
npm run build                writes web/legacy/app.js, app.css and LICENSES.txt
npm run check                fails when those files are stale or use something old Safari lacks
```
esbuild works without its install script. Commit `web/legacy` together with the change. The same source always gives the same files; the header holds a hash of everything they were built from, and `tests/test_legacy.py` compares it without Node.

A line that starts with `PROBLEM` must be fixed in `web/pad`, or with a shim. A `note` is something old Safari ignores: make sure the page still works without it.

## Files
| | |
| --- | --- |
| `build-legacy.mjs` | bundle, ES5, CSS, licences, hash |
| `css.mjs` | `gap` in flexbox to margins, `inset`, `:is()` and `:where()` with their weight kept, `min()` `max()` `clamp()`, `env()`, 8-digit colours, gradient stops, `touch-action`, prefixes |
| `scan.mjs` | compares the output with MDN's browser data, and refuses habits that cannot be translated |
| `legacy/shims.js`, `legacy/pointer.js` | what Safari lacks; pointer events from touch events |
| `legacy/head.css`, `legacy/extra.css` | rules before and after the pad's own |
| `web/legacy/loader.js`, `boot.css` | written by hand: choose the page, and say something when nothing loads |

## Things to know when writing web/pad
- Buttons made with `document.createElement('button')` become `<x-button role="button">` in the old page, because Safari before iOS 11 cannot use flexbox inside a button. Style them with `button` or a class; do not look for `button` in a JavaScript selector.
- The order of two class names in one string (`'row ctl'`) tells the build which rules meet on one element. Put classes that belong together in one string.
- A percentage height inside a `flex:1` item counts as `auto` before iOS 11. Stretch it, or pin it with `position:absolute`.
- `html.legacy` is set on the old page, and `html.slow` as well below iOS 13. Use `.slow` to leave out effects.

## Try it without an old iPad
```
.venv\Scripts\python tools\old_safari.py --port 7436
```
- `/old?legacy=1` removes the modern functions first; run `await oldSafariTest()` in the console. Pairing code 123456.
- `/compare`: `await compare()` lists elements that sit elsewhere in the built page. Offscreen songs and tabs may differ by a few pixels: the modern page uses a placeholder height there.
- `/?legacy=1` and `/?legacy=0` force a page; this also works on a real pad.

This does not prove how old Safari itself draws, scrolls or runs out of memory. Only a real iPad does.
