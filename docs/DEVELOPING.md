# Developing

Read [DESIGN.md](DESIGN.md) first. `dpad/contract.py` is the single source of truth for messages, layout, actions and the HTTP surface.

## Set up

With 64-bit Python 3.11, 3.12 or 3.13, from the project folder:

```
python -m venv .venv
.venv\Scripts\python -m pip install --require-hashes --only-binary=:all: -r requirements-dev.txt
.venv\Scripts\python -m pytest
```

`requirements.lock.txt` is what users get. `requirements.txt` is only for trying newer versions.

## Run safely

`DPAD_DRY_RUN=1` stops actions from touching the PC. Use separate folders so you do not disturb your own install. In PowerShell:

```
$env:DPAD_DRY_RUN='1'; $env:DPAD_DATA_DIR="$env:TEMP\dpad-dev\data"; $env:DPAD_CONFIG_DIR="$env:TEMP\dpad-dev\config"
.venv\Scripts\python -m dpad --port 7430 --host 127.0.0.1 --no-tray --no-mdns
```

With `--no-tray` the pairing code is printed. The editor is at `http://127.0.0.1:7430/editor/`.

For pad and editor work without a real host, `scripts\fake_host.py` serves changing made-up state and saves nothing. Its options and test hooks are at the top of the file.

## Where things are

| | |
| --- | --- |
| `dpad/server/` | HTTP, sockets, pairing, storage, tray, status |
| `dpad/win/` | actions and state on Windows; `players/` for music apps |
| `dpad/catalog.py`, `packs/` | known apps and ready-made pages ([PACKS.md](PACKS.md)) |
| `web/pad/`, `web/editor/` | the pad page and the editor, plain JavaScript |
| `web/legacy/` | built page for old Safari, committed |
| `extension/` | the browser extension ([EXTENSION.md](EXTENSION.md)) |

After any change in `web/pad`, rebuild `web/legacy` with Node ([tools](../tools/README.md)) and commit both.

CI runs the tests on Python 3.11 to 3.13, checks that the PowerShell scripts parse in Windows PowerShell 5.1, and checks that `web/legacy` is up to date. Keep `.ps1` files plain ASCII.
