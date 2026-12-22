# DPAD design

DPAD turns an old or new iPad into a touch control pad for a Windows PC. The iPad only opens a web page; every action runs on the PC. No account, no cloud, no telemetry. `dpad/contract.py` is the single source of truth for messages, layout, actions and the HTTP surface.

## Targets
| | Supported |
| --- | --- |
| PC | Windows 10 (1809 and later) and Windows 11, 64-bit. Python 3.11 to 3.13 from python.org or winget, not the Microsoft Store build |
| iPad, modern page | iPadOS 15.4 and later: ES modules from `web/pad` |
| iPad, legacy page | iOS 9.3 to iPadOS 15.3: one prebuilt ES5 bundle in `web/legacy`, committed, so users never need Node |
| Other screens | Any tablet or phone browser; both orientations; from 320 px wide |
| Browsers for the tab list | Chrome, Brave, Edge, Opera, Vivaldi and other Chromium browsers; Firefox as a separate add-on build |

## Parts
```
dpad/contract.py     messages, layout, actions, HTTP surface
dpad/server/         HTTP, sockets, pairing, storage, tray, startup, setup, uploads, status
dpad/win/            actions and state on Windows; players/ holds one adapter per music app
dpad/catalog.py      reads packs/, finds installed apps, builds pages and first layouts
packs/               apps.json and one JSON page per app. Data only: the easiest thing to contribute
web/pad/             the pad page (modern source, also the input of the legacy build)
web/legacy/          loader, polyfills, old-Safari CSS and the built bundle
web/editor/          layout editor, setup wizard, theme builder (this PC only)
extension/           tab list for browsers
tools/               developer-only build scripts (Node)
scripts/, install.ps1   install, update, uninstall, firewall
```

## Rules that keep it safe
- Actions run only from targets saved in the layout, as an argument list. Never a shell, never a script file, never `shell=True`.
- A pad sends tile ids, bounded values and known ops. It can never send a path, command, link, shortcut or text. The one exception is single keys, and only while the layout has a keyboard tile.
- The editor and `/api` answer loopback only. `Host` and `Origin` are checked on every request and socket.
- Pads need a token, given once for a 6-digit code that expires. Tokens are stored hashed.
- DPAD refuses to run as administrator. The firewall rule covers Private networks only.
- Never logged: tokens, codes, typed keys, snippets, tab titles and addresses, song and playlist names, device and network names.
- Uploaded pictures are decoded and re-encoded; SVG is refused.
- Layouts and packs from other people are data: the editor lists what they would open or type before importing.

## The two pages
`web/pad` is written for current Safari. `tools/build-legacy.mjs` turns the same source into `web/legacy/app.js` (ES5, one file) and `web/legacy/app.css`. `web/pad/index.html` runs a small ES5 check and loads one or the other. To keep the build possible, `web/pad`:
- positions tiles from JavaScript with percentages, not CSS grid, and never relies on `:has()`, container queries, `color-mix()`, nesting or `aspect-ratio`;
- uses flexbox with `gap` freely (the build turns it into margins) and avoids CSS grid elsewhere, except behind `@supports (display:grid)` with a flex fallback;
- uses no dynamic `import()`, top-level `await`, generators, `Proxy`, private class fields or regex lookbehind;
- must stay usable when `mix-blend-mode`, `clip-path`, `position: sticky` or `backdrop-filter` do nothing.
