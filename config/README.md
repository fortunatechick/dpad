# Your settings

This folder holds your own files. Git ignores everything here except this note, and updates leave it alone.

| File | What it is |
| --- | --- |
| `layout.json` | Your pages, tiles, themes and settings. DPAD makes it; use the editor to change it |
| `host.json` | Optional. Port and name, for example `{"port": 7430, "name": "dpad-study"}` |
| `assets/` | Pictures you uploaded |

`host.json`: `port` is 1024 to 65535 (usually 7420). `name` is small letters, numbers and dashes, and gives the address `<name>.local` (usually `dpad`). After changing it, restart DPAD, run `scripts\firewall.ps1` again and pair the iPads again.

The `data` folder beside this one holds paired iPads, logs and earlier layouts.

`layout.json` can hold text you type with a button, links and file paths. Check it before sharing.
