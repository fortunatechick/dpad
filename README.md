# DPAD

DPAD turns an iPad, old or new, into a touch control pad for your Windows PC. The iPad only opens a web page from your PC over your home network, so there is nothing to install on it.

![The pad on an iPad](docs/images/home.png)

## What you can do with it

- Open apps, folders and websites with big buttons that show the app's real icon.
- Control music and video, choose where sound plays, and set each app's volume.
- Use the iPad as a trackpad, keyboard or number pad.
- See and switch your browser tabs (needs a small browser extension).
- Send keyboard shortcuts, type saved snippets, run a few steps in a row, hold a key to talk.
- Keep an eye on the clock, weather, timers, Pomodoro and how busy the PC is.
- Lock, sleep or shut down the PC (the risky ones ask for a second tap).

## What you need

- A PC with Windows 10 (version 1809 or later) or Windows 11, 64-bit.
- An iPad with iOS 9.3 or later. Most other tablets and phones work too, in their web browser.
- Both on the same home network.
- Python 3.11, 3.12 or 3.13 (not the Microsoft Store one). The installer offers to get it for you if it can.

## Quick start

1. Download DPAD: on this page choose **Code**, then **Download ZIP**. (Or `git clone https://github.com/fortunatechick/dpad`.)
2. Put the files in `%LOCALAPPDATA%\DPAD` (paste that into the File Explorer address bar). Never put them at the top of a drive.
3. Double-click **install.cmd**. Answer the questions by typing `y`. Say yes to the firewall step, or the iPad cannot connect.
4. A setup page opens on the PC. Answer its questions, or skip them. It shows a code and an address.
5. On the iPad, open that address in Safari. It is usually `http://dpad.local:7420`.
6. Tap **Share**, then **Add to Home Screen**. Do this before you type the code.
7. Open the new DPAD icon and type the code there. Safari and the icon do not share the pairing.

For a docked iPad, set **Settings > Display & Brightness > Auto-Lock** to **Never**.

More detail: [installing](docs/INSTALL.md), [setting up the iPad](docs/IPAD.md).

## Music players

Play, pause, next and previous work with most players and with video in a browser, through Windows' own media controls. Only **Apple Music** and **iTunes** let DPAD read playlists. For other apps, add favourites (playlist, album or radio links) in the editor.

| Player | What works |
| --- | --- |
| Apple Music, iTunes | Playlists (play or shuffle a whole list, not one song from it), seek, shuffle, repeat |
| Spotify | Basic controls, seek, favourites |
| Winamp or WACUP, AIMP | Basic controls, seek, shuffle, repeat |
| foobar2000 | Basic controls and the track name |
| VLC, MusicBee | Basic controls and the track name |
| YouTube Music, TIDAL, Deezer, Amazon Music, Qobuz, SoundCloud, Plexamp, Cider, Pandora, MediaMonkey, Windows media players, others | Basic controls, plus whatever the app reports to Windows |

What a player shows depends on the player. Seek, shuffle and repeat appear only when it offers them.

## Browsers

The tab list works with Chrome, Edge, Brave, Opera, Vivaldi and other Chromium browsers (version 120 or later), and with Firefox 140 or later. Firefox takes a few more steps. See [the extension guide](docs/EXTENSION.md). Everything else in DPAD works without the extension.

## Make it yours

Open the editor from the DPAD icon near the clock (it may be behind the **^** arrow). Move and resize tiles, add pages, choose from ready-made pages of shortcuts, pick one of 17 themes or build your own, and use your own pictures as icons. You can export your layout to a file and import it again. See [customising](docs/CUSTOMISE.md).

![The editor on the PC](docs/images/editor.png)

![Six of the 17 themes](docs/images/themes.png)

## Safety, please read

- **The iPad and the PC talk without encryption.** Anyone who can watch your network can read what is sent, including what you type. Use DPAD only on your own trusted home Wi-Fi. Never use it on public or shared networks.
- **Anyone who is paired can control your PC.** Pair only your own devices.
- To remove an iPad: in the editor choose **Health**, then **Forget** beside it. Or choose **Forget all pads** from the DPAD icon near the clock.
- DPAD never runs as administrator, and its firewall rule is for Private (home) networks only.

The full picture is in [SECURITY.md](SECURITY.md).

## Privacy and the internet

There is no account, no cloud and no telemetry. DPAD itself uses the internet only for:

- **Weather and city search**, from [Open-Meteo](https://open-meteo.com/). The city name you search for, and the chosen city's position, are sent to it. The free service is for non-commercial use ([terms](https://open-meteo.com/en/terms)). Weather data by [Open-Meteo.com](https://open-meteo.com/), licensed [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Place names are based on [GeoNames](https://www.geonames.org/).

Also: installing and updating download software, links you tap open in your browser, and the tab list may load website icons directly from those websites.

## Tested or not

| | Status |
| --- | --- |
| Windows 11 with Python 3.12 | Tested |
| Windows 10 | Simulated only |
| Old iPads (iOS 9.3 to 15.3) | Simulated only |
| Most music players | Simulated only |
| Firefox, Opera, Vivaldi | Not tested |
| ARM PCs | Not tested |

Please tell us what works and what does not: open an issue on the project page. Run `scripts\check_win.py` first ([how](docs/TROUBLESHOOTING.md#sending-a-bug-report)).

## Help

- [Troubleshooting](docs/TROUBLESHOOTING.md)
- [Contributing](CONTRIBUTING.md), [developing](docs/DEVELOPING.md), [changes](CHANGELOG.md)

## Licence

[MIT](LICENSE). Third-party software is listed in [THIRD_PARTY.md](THIRD_PARTY.md).

DPAD is not affiliated with or endorsed by Apple, Microsoft, Google, Mozilla, Spotify or any other company or product named here. Names and logos belong to their owners. App logos are read from your own PC and are never shipped with DPAD.
