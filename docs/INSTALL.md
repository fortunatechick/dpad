# Installing, updating and removing DPAD

## Before you start

- Windows 10 version 1809 or later, or Windows 11, 64-bit.
- Python 3.11, 3.12 or 3.13, 64-bit, from [python.org](https://www.python.org/downloads/windows/) or winget. Not the Microsoft Store one. Leave "tcl/tk" ticked. If none is found, the installer offers to install it with winget.
- An internet connection for the first install, to download DPAD's packages.

## Where to put it

Put DPAD in a folder that only you can change. `%LOCALAPPDATA%\DPAD` is a good choice. Not a drive root, not inside the ZIP, not a network drive. OneDrive and Program Files are poor places.

With the ZIP: right-click it, choose **Extract All**, then move the extracted files to that folder. With git:

```
git clone <the project's address> "%LOCALAPPDATA%\DPAD"
```

## Install

Double-click **install.cmd**. Do not "Run as administrator". It:

1. checks Windows and Python;
2. makes a private Python folder (`.venv`) and installs the pinned, checked packages;
3. adds a Start menu shortcut, and offers a desktop one;
4. asks whether to start DPAD when you sign in;
5. asks to set up the firewall. This is the only step that needs administrator permission;
6. starts DPAD.

Questions need `y` or `yes`. Anything else means no. Running it again is safe and repairs a broken install. Its record is in `data\install.log`.

If other users of this PC could change the folder, the installer says so and offers to restrict it.

Options, for a command window: `install.cmd -WhatIf` (show the steps, change nothing), `-Quiet`, `-Desktop`, `-Startup`, `-Firewall`, `-Hotspot` (with `-Firewall`), `-NoStart`.

## The firewall

The rules allow DPAD on **Private** networks and block it on Public ones. Run install.cmd again, or:

```
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\firewall.ps1
```

Add `-Hotspot` if the iPad will use this PC's Mobile Hotspot. Add `-Remove` to take the rules away. Run it again after moving the folder, changing Python or changing the port.

## Another port or name

Change them in the editor under **Settings > PC settings**, or create `config\host.json`:

```json
{"port": 7430, "name": "dpad-study"}
```

Then restart DPAD, run the firewall step again, and pair the iPads again at the new address. See [config](../config/README.md).

## Update

Double-click **update.cmd**. A git clone is updated with git. For a ZIP install, download the new ZIP and give its path when asked. Your `config` and `data` folders are kept, and a copy of your settings goes to `data\backup`. If the iPad cannot connect afterwards, run install.cmd and say yes to the firewall step. Reload the browser extension on its extensions page.

## Remove

Double-click **uninstall.cmd**. It removes the shortcuts, the start-with-Windows entry, the firewall rules and `.venv`. Your layouts and paired iPads are deleted only if you say yes. Then delete the folder, and remove the browser extension if you added it. Python stays installed.
