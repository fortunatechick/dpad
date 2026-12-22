# Troubleshooting

First look at **Health** in the editor. It checks the network, firewall, Python and folder, and says what to do.

## The iPad cannot open the page

| Cause | What to do |
| --- | --- |
| DPAD is not running | Start it from the Start menu. |
| Windows calls the network Public | Settings > Network & internet > your network > **Private**. Only do this on your own home network. |
| The firewall step was skipped | Run install.cmd again and say yes to it. |
| The router keeps devices apart (guest Wi-Fi, "AP isolation", school or office) | Use your home Wi-Fi, not the guest one, or turn isolation off on your own router. Or use the hotspot below. |
| A VPN is on | Turn it off, or allow local network access in it. Use an address that belongs to your home network. |
| `dpad.local` does not resolve | Use the number address shown under the code, such as `http://192.168.1.20:7420`. |
| Another program uses the port | DPAD says so and suggests a free one. See [another port](INSTALL.md#another-port-or-name). |

**Hotspot fallback:** turn on Mobile hotspot in Windows, connect the iPad to it, run `scripts\firewall.ps1 -Hotspot` ([how](INSTALL.md#the-firewall)), and open `http://192.168.137.1:7420`. Turn off the hotspot's power saving.

## Other problems

| Symptom | What to do |
| --- | --- |
| Pairing is refused | Codes work once, last 5 minutes and stop after 5 wrong tries. Show a new one. Check the iPad is on the same network. |
| It asks for a code again | The Home Screen icon and Safari pair separately. A new address or port also needs a new pairing. |
| Tab list is empty | Add the [extension](EXTENSION.md) in each browser and profile, and check it is on. Give it half a minute. If you changed the port, set it in the extension too. Firefox must be allowed in the editor. |
| Music app is not found | Open it and start something playing. Some apps only appear while they play. Then pick it on the Music page. |
| No playlists | Only Apple Music and iTunes have them. Open the library in the app once, then tap reload. |
| Volume slider is missing | A single app's slider shows only while that app has sound open in Windows. Start it playing. |
| Brightness does nothing | Laptop screens usually work. An external monitor needs DDC/CI turned on in its own menu, and some monitors and docks do not support it. |
| Typed letters are wrong | Windows' keyboard language decides what is typed. Select the matching language in Windows, and set the keyboard tile to QWERTY, QWERTZ or AZERTY to match. Ready-made shortcuts may assume a US keyboard. |
| "runs as administrator" | Windows stops DPAD from controlling such apps. Close the app and start it normally. Do not run DPAD as administrator; it refuses. |
| The iPad sleeps | Settings > Display & Brightness > Auto-Lock > Never. |
| "The PC does not answer" | Wake the PC and check DPAD is running. |
| An old iPad is slow | Turn off Animations, use a plain theme such as Graphite, choose fewer, larger tiles, and avoid very full pages. |
| Gone after restarting Windows | Tick **Start with Windows** in the DPAD menu near the clock. You must be signed in. If you moved the folder, run install.cmd again. |
| DPAD will not start | Run install.cmd again; it repairs the install. |

## Sending a bug report

1. In the DPAD folder, type `cmd` in the File Explorer address bar and press Enter.
2. Run `.venv\Scripts\python scripts\check_win.py`. It only reads, and prints no names of people, devices, networks, apps or songs.
3. Look at `data\logs\dpad.log`. It does not record codes, typed keys, snippets or titles, but read it before you share it. It can hold folder paths with your user name.
4. Open an issue with the output, your Windows version, the iPad's iOS version and what you did.

Report security problems privately: see [SECURITY.md](../SECURITY.md).
