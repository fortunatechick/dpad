# Adding an app or a page

Everything here is data in `packs/`. No Python is needed.

- `packs/apps.json`: the apps DPAD recognises on a PC.
- `packs/<id>.json`: one ready page of tiles. The file name is its id.

Check your work with `python -m pytest tests/test_catalog.py`.

## Add an app

Add one line to `packs/apps.json`:

```json
{"id": "vlc", "name": "VLC", "category": "video", "names": ["VLC media player", "VLC"], "targets": ["VideoLAN.VLC_*"], "match": ["vlc.exe"], "pack": "vlc"}
```

| Field | Meaning |
| --- | --- |
| `id` | Lower-case letters, digits and dashes. Never change it later |
| `name` | Short; it becomes the label of the tile |
| `category` | browser, music, video, chat, meeting, office, notes, code, design, game, creator, files or utility |
| `names` | The exact names in the Start menu. Capitals do not matter; a version number or "(64-bit)" at the end is ignored |
| `targets` | App ids, if you are sure of them. `*` at the end matches any ending. They are the same in every language |
| `match` | The process that owns the window (Task Manager, Details). The usual one first |
| `pack` | The page that belongs to it |
| `player` | For music apps: the id of its adapter |
| `browser` | For browsers: chrome, brave, edge, firefox, opera, vivaldi, or chromium for any other Chromium browser |
| `popular` | `true`: offered first in setup |

Leave a field out if you do not know it. A wrong id is worse than none. To see the names and ids on your own PC, run this in PowerShell:

```powershell
Get-StartApps
```

If Windows 10 and 11 use different ids, list both.

## Add a page

The easiest way is to build the page in the DPAD editor, then copy it from your `config/layout.json`. Remove the page's `id` and `nav`, every tile's `id`, and anything private.

```json
{
  "name": "Example app",
  "apps": ["example"],
  "about": "What the page is for, and what it assumes.",
  "page": {
    "name": "Example",
    "icon": "note",
    "grid": {"cols": 8, "rows": 6},
    "autoOpen": ["example.exe"],
    "tiles": [
      {"kind": "button", "label": "Save", "x": 0, "y": 0, "w": 2, "h": 1, "icon": "save", "action": {"id": "key.shortcut", "args": {"keys": "ctrl+s"}}}
    ]
  }
}
```

- `apps` holds ids from `apps.json`, the main one first. It may be empty.
- `autoOpen` lists the processes that bring the page up. Leave it empty for a page that should only open by hand.
- When exactly one of the `apps` is installed, DPAD brings it to the front before it sends a shortcut. Add `"focus": false` beside `name` when the keys are meant for another window, such as a game.
- Actions, icons and keys are listed in `dpad/contract.py` (`ACTION_SPECS`, `ICONS`, `KEYS`).
- A shortcut in two steps, such as Ctrl+K then Ctrl+C, is a `macro.run` with two `key.shortcut` steps.

Rules for a page that ships with DPAD:

1. Use only shortcuts from the app's own documentation. If you cannot confirm one, leave it out.
2. Fill the grid with no gaps: 12 to 30 tiles, no more than 8 columns and 6 rows.
3. Put the most used tiles at the top. Labels have at most 16 letters, and no two tiles share one. The page name has at most 11.
4. Say in `about` if the shortcuts assume a US keyboard, a setting or a version.
5. No private paths, names, addresses or text.
