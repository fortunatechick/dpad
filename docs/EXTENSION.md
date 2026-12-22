# Tab list: the browser extension

The extension lets the pad show your open tabs and switch, close, mute and pin them. It talks only to DPAD on this PC. It reads tab titles and icons (and addresses, which stay in the browser, to reopen a closed tab). It never reads page contents or private windows.

Install it in every browser, and in every browser profile, whose tabs you want on the pad.

## Chrome, Brave, Edge, Opera, Vivaldi and other Chromium browsers

1. Open the extensions page:

   | Browser | Address |
   | --- | --- |
   | Chrome | `chrome://extensions` |
   | Brave | `brave://extensions` |
   | Edge | `edge://extensions` |
   | Opera | `opera://extensions` |
   | Vivaldi | `vivaldi://extensions` |
   | Others (Arc and so on) | usually `chrome://extensions` |

2. Turn on **Developer mode**.
3. Choose **Load unpacked** and pick the `extension` folder of DPAD.

Keep that folder where it is: the browser runs the extension from it. After updating DPAD, press the reload arrow on the extension's card. The browser needs version 120 or later of Chromium.

## Firefox

Firefox 140 or later. DPAD prepares the add-on each time it starts, in `data\firefox-addon` inside the DPAD folder. The editor shows the full path to copy.

Firefox only keeps add-ons that Mozilla has signed. Pick one:

| Way | Stays after Firefox restarts? | What you need |
| --- | --- | --- |
| Temporary add-on | **No**, load it again each time | Nothing |
| Sign your own copy | Yes | A free Mozilla add-ons account |
| Unsigned, in Developer Edition, Nightly or ESR | Yes | One of those versions of Firefox |

**Temporary:** open `about:debugging`, choose **This Firefox**, then **Load Temporary Add-on**, and pick `data\firefox-addon\addon\manifest.json`.

**Signed:** in `extension\firefox\manifest.json` change the `id` (`tabs@dpad.local`) to one of your own, such as `dpad-tabs@yourname`, because Mozilla accepts each id from one account only. Restart DPAD so it builds again, upload `data\firefox-addon\dpad-tabs-firefox.zip` at [addons.mozilla.org](https://addons.mozilla.org/developers/) choosing **On your own** (not listed in the store), download the signed `.xpi`, and drag it into Firefox. See Mozilla's [signing overview](https://extensionworkshop.com/documentation/publish/signing-and-distribution-overview/).

**Unsigned:** in Developer Edition, Nightly or ESR only, set `xpinstall.signatures.required` to `false` in `about:config`, then in `about:addons` use the gear menu, **Install Add-on From File**, and pick the zip.

### Allowing it

Firefox gives every installation a random address, so DPAD cannot know the add-on in advance. The first time it connects it only waits: DPAD reads none of its tabs and sends it nothing. Open the DPAD editor on this PC and allow **Firefox add-on** followed by eight characters. The add-on's toolbar button shows the same characters. Only allow one you have just installed yourself.

DPAD remembers your answer in `data\browsers.json`. A reinstalled or re-loaded temporary add-on may get a new address and ask again. To forget all allowed add-ons, delete that file and restart DPAD. A refused add-on is asked about again after DPAD restarts.

## The button next to the address bar

It shows **Connected to DPAD** or **DPAD is not running**, and holds two settings:

- **DPAD port:** leave empty unless you changed the port in DPAD (7420).
- **This browser is:** leave on Automatic. Change it if the pad shows the wrong browser name (Chromium only).

## If something is wrong

| Problem | What to do |
| --- | --- |
| "DPAD is not running" | Start DPAD, check the port. It reconnects within half a minute. |
| Tabs are missing | Install the extension in that browser or profile too. Private windows are left out on purpose. |
| The browser only flashes in the taskbar | Windows sometimes refuses to bring a window to the front. Click it once. |
| "Reopen" finds nothing | It only knows tabs closed since the extension started. |
