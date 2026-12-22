# Security

DPAD lets another device control your PC, so please read this.

## What you are trusting

- **Your home network.** Traffic is plain HTTP, without encryption. Anyone who can watch the network can read it: pairing codes, the iPad's access key, typed keys, tab and song titles. With the key, they could control your PC. Use DPAD only on a network you trust. Never on public, shared, guest, school or hotel Wi-Fi.
- **Every paired device.** It can do whatever your tiles do. With a trackpad or keyboard tile it can do almost anything you can. Removing the keyboard tile stops typing, not the rest.
- **This PC's users and programs.** The editor answers only on this PC, but has no password. Other software, or another signed-in user, on the same PC could use it.

## What DPAD does to limit harm

- An iPad sends tile numbers, limited values and known commands. It cannot send a program, path, link or text. The one exception is single keys, while your layout has a keyboard tile.
- Tiles never run a shell or a script file.
- Pairing uses a 6-digit code that works once and expires. Access keys are stored as hashes.
- The editor and its API accept only this PC, and requests from other websites are refused.
- DPAD refuses to run as administrator. The firewall rule is for Private networks only (and your own hotspot, if you ask).
- Codes, keys, snippets, titles and names are not logged.
- Uploaded pictures are decoded and saved again. SVG is refused.
- Imported files are listed for you to review before use.

Do not forward DPAD's port on your router or put it on the internet. It is not built for that.

To remove a device: editor, **Health**, **Forget**; or **Forget all pads** in the menu near the clock. Design notes are in [docs/DESIGN.md](docs/DESIGN.md).

## Reporting a problem

Please report privately: on the project's GitHub page open **Security**, then **Report a vulnerability**. Do not open a public issue. Say what you did, what happened and which version. Leave out personal details.

This is a volunteer project, so no reply time is promised.

## Supported versions

Only the latest release (1.0.x) gets fixes.
