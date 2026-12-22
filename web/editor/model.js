// What a layout is made of, and pure functions on it. No page access here, so it can be tested on its own.
// These lists mirror dpad/contract.py; tests/test_editor.py keeps them in step.
export const THEMES = ['graphite', 'ember', 'paper', 'vintage', 'crt', 'cyberpunk', 'vaporwave', 'handheld', 'blueprint', 'comic', 'aurora', 'midnight', 'fog', 'pine', 'candle', 'darkroom', 'linen'];
export const SET_KEYS = ['audio.volume', 'mic.level', 'display.brightness'];
export const BOOL_KEYS = ['audio.muted', 'mic.muted', 'media.playing', 'system.darkMode', 'system.keepAwake'];
export const FONTS = ['system', 'rounded', 'serif', 'mono', 'condensed', 'typewriter', 'handwritten'];
export const PATTERNS = ['none', 'dots', 'grid', 'scanlines', 'gradient', 'image'];
export const SET_NAMES = { 'audio.volume': 'Volume of this PC', 'mic.level': 'Microphone level', 'display.brightness': 'Screen brightness of this PC' };
export const BOOL_NAMES = { 'audio.muted': 'Sound is muted', 'mic.muted': 'Microphone is muted', 'media.playing': 'Something is playing', 'system.darkMode': 'Dark mode is on', 'system.keepAwake': 'Keep awake is on' };
// kind: [name, width, height, label, options, icon, what it is]
export const KINDS = {
  button: ['Button', 1, 1, 'Shortcut', {}, 'keyboard', 'Opens an app, presses keys, runs steps'],
  slider: ['Slider', 1, 3, 'Volume', { app: null }, 'sliders', 'Volume, microphone, brightness or one app'],
  folder: ['Folder', 1, 1, 'Folder', { page: '' }, 'folder', 'Opens another page'],
  music: ['Music', 8, 6, 'Music', { player: 'auto', favourites: [] }, 'music', 'Your music app, with playlists and favourites'],
  nowplaying: ['Now playing', 4, 2, 'Now playing', {}, 'play', 'Whatever plays, with cover and controls'],
  mixer: ['Mixer', 3, 3, 'Mixer', {}, 'volume', 'A volume slider for every app'],
  tabs: ['Browser tabs', 4, 4, 'Tabs', {}, 'tab', 'See, switch and close browser tabs'],
  trackpad: ['Trackpad', 4, 3, 'Trackpad', {}, 'trackpad', 'Moves the pointer of this PC'],
  keyboard: ['Keyboard', 8, 3, 'Keyboard', { layout: 'qwerty' }, 'keyboard', 'Types on this PC'],
  numpad: ['Number pad', 3, 4, '', {}, 'numpad', 'Number keys and a calculator layout'],
  clock: ['Clock', 2, 1, '', { hour24: true, seconds: false }, 'clock', 'Time and date'],
  weather: ['Weather', 2, 2, '', { unit: 'auto' }, 'weather', 'Weather in your city'],
  timer: ['Timer or stopwatch', 2, 2, 'Timer', { mode: 'timer', presets: [60, 300, 600, 1500] }, 'timer', 'Counts down or up'],
  pomodoro: ['Pomodoro', 2, 2, 'Pomodoro', {}, 'tomato', 'Work and break rounds'],
  stats: ['PC stats', 4, 1, '', { show: ['cpu', 'ram', 'disk', 'battery', 'net'] }, 'cpu', 'Processor, memory, disk, battery, network'],
  devices: ['Devices', 8, 6, 'Devices', {}, 'bluetooth', 'Sound output, Bluetooth and Wi-Fi'],
  settings: ['Settings', 8, 6, 'Settings', {}, 'settings', 'Theme, night light and icons on the iPad'],
};
// A fitting icon for a new button. App tiles have none, because they show the logo of the app.
export const ACTION_ICONS = {
  'audio.volumeUp': 'volume-up', 'audio.volumeDown': 'volume-down', 'audio.mute.toggle': 'volume-off', 'audio.output.next': 'speaker', 'audio.output.set': 'headphones',
  'audio.app.volumeUp': 'volume-up', 'audio.app.volumeDown': 'volume-down', 'audio.app.mute.toggle': 'volume-off', 'mic.toggle': 'mic-off', 'media.playPause': 'play-pause', 'media.next': 'next',
  'media.previous': 'previous', 'media.stop': 'x', 'media.skip': 'forward-10', 'media.shuffle.toggle': 'shuffle', 'media.repeat.cycle': 'repeat', 'youtube.fullscreen': 'fullscreen', 'youtube.captions': 'captions',
  'youtube.faster': 'faster', 'youtube.slower': 'slower', 'browser.nextTab': 'arrow-right', 'browser.previousTab': 'arrow-left', 'browser.newTab': 'tab-new', 'browser.closeTab': 'tab-close', 'browser.reopenTab': 'tab-reopen',
  'browser.reload': 'reload', 'browser.back': 'arrow-left', 'browser.forward': 'arrow-right', 'browser.zoomIn': 'zoom-in', 'browser.zoomOut': 'zoom-out', 'browser.zoomReset': 'zoom-reset', 'browser.find': 'search',
  'browser.jumpTab': 'tab', 'app.close': 'x', 'window.close': 'x', 'window.fullscreen': 'fullscreen', 'window.nextMonitor': 'arrow-right', 'window.previousMonitor': 'arrow-left', 'window.snapLeft': 'snap-left',
  'window.snapRight': 'snap-right', 'window.maximize': 'maximize', 'window.minimize': 'minimize', 'window.showDesktop': 'desktop', 'window.taskView': 'task-view', 'window.appSwitcher': 'app-switcher',
  'desktop.next': 'arrow-right', 'desktop.previous': 'arrow-left', 'desktop.new': 'desktop-new', 'desktop.close': 'desktop-close', 'screenshot.full': 'screenshot', 'screenshot.area': 'screenshot-area',
  'clipboard.history': 'clipboard', 'emoji.panel': 'emoji', 'system.darkMode.toggle': 'moon', 'system.keepAwake.toggle': 'coffee', 'system.lock': 'lock', 'system.displayOff': 'display-off', 'system.sleep': 'sleep',
  'system.hibernate': 'sleep', 'system.signOut': 'x', 'system.restart': 'restart', 'system.shutdown': 'power', 'key.shortcut': 'keyboard', 'key.hold': 'keyboard', 'text.type': 'text', 'macro.run': 'macro',
};
const STYLE = { bg: null, text: null, accent: null, showLabel: true, size: 'm' };
const COLOURS = { bg: '#0e1013', tile: '#1c2027', tile2: '#2a303a', line: '#3a424f', text: '#f2f4f7', dim: '#b4bcc8', accent: '#6cc4ff', onAccent: '#06121c', warn: '#ffb454', bad: '#ff7b7b' };
const INTERFACE = { nav: 'top', navIcons: false, textScale: 1, gap: 8, animations: true, clickSound: false, swipe: true };

export const clone = (x) => structuredClone(x);
// The same text for the same content, whatever the order of its keys.
export const canon = (x) => JSON.stringify(x, (k, v) => (v && typeof v === 'object' && !Array.isArray(v) ? Object.fromEntries(Object.keys(v).sort().map((n) => [n, v[n]])) : v));
export const same = (a, b) => canon(a) === canon(b);

// Fills in every default, so the rest of the editor never has to ask whether a field is there.
export function normalPage(p) {
  return { nav: true, icon: null, grid: null, autoOpen: [], ...p, tiles: (p.tiles || []).map(normalTile) };
}
export function normalTile(t) {
  const out = { w: 1, h: 1, label: '', icon: null, customIcon: null, onlyOpen: false, confirm: false, repeat: null, action: null, stateKey: null, ...t,
    style: { ...STYLE, ...t.style }, options: { ...clone(KINDS[t.kind]?.[4] || {}), ...t.options } };
  if (out.action) out.action = { ...out.action, args: out.action.args || {} };
  return out;
}
export const normalTheme = (t) => ({ dark: true, radius: 14, border: 1, shadow: 0, font: 'system', pattern: 'none', image: null, ...t, colours: { ...COLOURS, ...t.colours } });
export function normalize(src) {
  const l = clone(src), s = l.settings || {};
  return { theme: 'graphite', ...l, version: l.version ?? 1, customThemes: (l.customThemes || []).map(normalTheme), grid: { cols: 8, rows: 6, ...l.grid },
    settings: { weather: null, units: 'c', followApps: true, ...s,
      pomodoro: { work: 25, rest: 5, longRest: 15, rounds: 4, ...s.pomodoro }, trackpad: { speed: 1, scroll: 1, smooth: 0.5, ...s.trackpad },
      night: { mode: 'sunset', warmth: 0.5, ...s.night }, interface: { ...INTERFACE, ...s.interface } },
    pages: l.pages.map(normalPage) };
}

// ---------------------------------------------------------------- ids
export const allIds = (l) => new Set(l.pages.flatMap((p) => [p.id, ...p.tiles.map((t) => t.id)]));
export function newId(used, prefix) {
  let n = 1;
  while (used.has(prefix + n)) n++;
  used.add(prefix + n);
  return prefix + n;
}
export function themeId(l, name) {
  const base = 'my-' + (name.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 30) || 'theme');
  const used = new Set(l.customThemes.map((t) => t.id));
  let id = base;
  for (let n = 2; used.has(id); n++) id = `${base}-${n}`;
  return id;
}
// A page with ids that are not used yet. Folders that open a page which is not here are dropped.
export function freshPage(l, page) {
  const used = allIds(l), pages = new Set(l.pages.map((p) => p.id)), old = page.id, id = newId(used, 'p');
  const p = normalPage(clone(page));
  const tiles = p.tiles.filter((t) => t.kind !== 'folder' || t.options.page === old || pages.has(t.options.page))
    .map((t) => ({ ...t, id: newId(used, 't'), options: t.kind === 'folder' && t.options.page === old ? { ...t.options, page: id } : t.options }));
  return { ...p, id, tiles };
}

// ---------------------------------------------------------------- tiles on a grid
export const gridOf = (l, p) => p.grid || l.grid;
export const overlap = (a, b) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;
export const inGrid = (r, g) => r.x >= 0 && r.y >= 0 && r.w >= 1 && r.h >= 1 && r.x + r.w <= g.cols && r.y + r.h <= g.rows;
export const fits = (r, g, others) => inGrid(r, g) && !others.some((t) => overlap(r, t));
export function freeSpot(g, tiles, w, h) {
  for (let y = 0; y + h <= g.rows; y++) for (let x = 0; x + w <= g.cols; x++) if (fits({ x, y, w, h }, g, tiles)) return { x, y, w, h };
  return null;
}
// The wished size, or the largest smaller one that still has room.
export function roomFor(g, tiles, w, h) {
  const sizes = [];
  for (let a = Math.min(w, g.cols); a; a--) for (let b = Math.min(h, g.rows); b; b--) sizes.push([a, b]);
  sizes.sort((p, q) => q[0] * q[1] - p[0] * p[1] || Math.abs(p[0] / p[1] - w / h) - Math.abs(q[0] / q[1] - w / h));
  for (const [a, b] of sizes) { const s = freeSpot(g, tiles, a, b); if (s) return s; }
  return null;
}
// Fits tiles into another grid: those that still fit stay, the others move or shrink. null when there is no room.
export function refit(tiles, g) {
  const done = [], rest = [];
  for (const t of tiles) (inGrid(t, g) ? done : rest).push({ ...t });
  for (const t of rest) {
    const spot = roomFor(g, done, t.w, t.h);
    if (!spot) return null;
    done.push(Object.assign(t, spot));
  }
  return tiles.map((t) => done.find((d) => d.id === t.id));
}

// ---------------------------------------------------------------- merging changes made elsewhere
const bare = (p) => ({ ...p, tiles: p.tiles.map((t) => ({ ...t, customIcon: null })) });
const PLAIN = (v) => v && typeof v === 'object' && !Array.isArray(v);
// Takes what changed from `base` to `theirs` into `mine`, page by page, but never over something changed in `mine`.
// Settings objects keep their identity, because open fields write to them. -> { pages: replaced, clash: both changed the same thing }
export function follow(mine, base, theirs) {
  const out = { pages: false, clash: false };
  const take = (to, from, was, k) => {
    if (same(from[k], was[k]) || same(to[k], from[k])) return;
    if (!same(to[k], was[k])) { out.clash = true; return; }
    if (PLAIN(to[k]) && PLAIN(from[k])) Object.assign(to[k], clone(from[k])); else to[k] = clone(from[k]);
  };
  for (const k of ['theme', 'customThemes', 'grid']) take(mine, theirs, base, k);
  for (const k of Object.keys(theirs.settings)) take(mine.settings, theirs.settings, base.settings, k);
  const map = (l) => new Map(l.pages.map((p) => [p.id, p])), was = map(base), now = map(theirs);
  const order = (l) => l.pages.map((p) => p.id);
  if (!same(base.pages.map(bare), theirs.pages.map(bare))) {
    if (same(mine.pages.map(bare), base.pages.map(bare))) { mine.pages = clone(theirs.pages); out.pages = true; return out; }
    const reorder = same(order(mine), order(base));
    mine.pages = mine.pages.flatMap((p) => {
      const b = was.get(p.id), t = now.get(p.id);
      if (!b || (t && same(bare(t), bare(b)))) return [p];
      if (same(bare(p), bare(b))) { out.pages = true; return t ? [clone(t)] : []; }
      out.clash = true;
      return [p];
    });
    for (const p of theirs.pages) if (!was.has(p.id) && !mine.pages.some((m) => m.id === p.id)) { mine.pages.push(clone(p)); out.pages = true; }
    if (reorder) { const at = order(theirs); mine.pages.sort((a, b) => (at.indexOf(a.id) + 1 || 99) - (at.indexOf(b.id) + 1 || 99)); }
    if (!mine.pages.length) mine.pages = clone(theirs.pages);
  }
  const icons = (l) => new Map(l.pages.flatMap((p) => p.tiles.map((t) => [t.id, t.customIcon]))), before = icons(base), after = icons(theirs);
  for (const p of mine.pages) for (const t of p.tiles) if (after.has(t.id) && t.customIcon === before.get(t.id)) t.customIcon = after.get(t.id);
  return out;
}

// Where people read temperatures in Fahrenheit, by time zone and by the name of the country.
const F_ZONES = /^(US\/|America\/(New_York|Detroit|Kentucky\/|Louisville|Indiana\/|Indianapolis|Fort_Wayne|Chicago|Menominee|North_Dakota\/|Denver|Boise|Phoenix|Los_Angeles|Anchorage|Juneau|Sitka|Metlakatla|Yakutat|Nome|Adak|Puerto_Rico|St_Thomas|Virgin|Nassau|Belize|Cayman)|Pacific\/(Honolulu|Guam|Saipan|Pago_Pago|Palau|Majuro|Kwajalein|Pohnpei|Ponape|Chuuk|Truk|Kosrae)|Africa\/Monrovia$)/;
const F_LANDS = /^(United States.*|U\.?S\.? Virgin Islands|Puerto Rico|Guam|Northern Mariana Islands|American Samoa|(The )?Bahamas|Belize|Cayman Islands|Palau|(Federated States of )?Micronesia|Marshall Islands|Liberia)$/i;
export const unitsOfZone = (zone) => (F_ZONES.test(zone || '') ? 'f' : 'c');
export const unitsOfPlace = (area) => (F_LANDS.test(String(area || '').split(',').pop().trim()) ? 'f' : 'c');      // "region, country"

// What putting `to` in place of `from` would change, in plain words.
export function changes(from, to) {
  const out = [], was = new Map(from.pages.map((p) => [p.id, p])), now = new Map(to.pages.map((p) => [p.id, p])), some = (n) => `${n} ${n === 1 ? 'tile' : 'tiles'}`;
  for (const p of to.pages) if (!was.has(p.id)) out.push(`The page "${p.name}" comes back, with ${some(p.tiles.length)}`);
  for (const p of from.pages) if (!now.has(p.id)) out.push(`The page "${p.name}" goes away, with ${some(p.tiles.length)}`);
  for (const p of to.pages) {
    const old = was.get(p.id);
    if (!old || same(old, p)) continue;
    const a = new Map(old.tiles.map((t) => [t.id, t])), b = new Map(p.tiles.map((t) => [t.id, t])), parts = [];
    const more = p.tiles.filter((t) => !a.has(t.id)).length, less = old.tiles.filter((t) => !b.has(t.id)).length, other = p.tiles.filter((t) => a.has(t.id) && !same(a.get(t.id), t)).length;
    if (old.name !== p.name) parts.push(`is called "${p.name}" again`);
    if (more) parts.push(`${some(more)} back`);
    if (less) parts.push(`${some(less)} gone`);
    if (other) parts.push(`${some(other)} different`);
    out.push(`The page "${old.name}": ${parts.join(', ') || 'other page settings'}`);
  }
  const order = (l, other) => l.pages.map((p) => p.id).filter((id) => other.has(id));
  if (!same(order(from, now), order(to, was))) out.push('The pages are in another order');
  if (!same([from.theme, from.customThemes], [to.theme, to.customThemes])) out.push(from.theme === to.theme ? 'Your own themes are different' : 'Another theme');
  if (!same(from.grid, to.grid)) out.push('Another grid');
  if (!same(from.settings, to.settings)) out.push('Some settings are different');
  return out;
}

// ---------------------------------------------------------------- what the host says, in plain words
const SAY = [
  [/should have at least 1 (character|item)/, () => 'This cannot be empty'], [/should have at least (\d+)/, (m) => `Use at least ${m[1]}`],
  [/should have at most (\d+) (character|item)/, (m) => (m[2] === 'item' ? `At most ${m[1]} are allowed` : `Too long. Use at most ${m[1]} characters`)],
  [/greater than or equal to ([-\d.]+)/, (m) => `Use ${m[1]} or more`], [/less than or equal to ([-\d.]+)/, (m) => `Use ${m[1]} or less`],
  [/greater than ([-\d.]+)/, (m) => `Use more than ${m[1]}`], [/valid integer/, () => 'Use a whole number'], [/valid number/, () => 'Type a number'],
  [/Field required/, () => 'This cannot be empty'], [/valid (string|boolean)/, () => 'Fill this in'], [/match pattern/, () => 'This has characters that cannot be used here'],
  [/Extra inputs/, () => 'This DPAD does not know this setting'], [/Empty key/, () => 'Choose a key'], [/Input should be '/, () => 'Choose one from the list'],
];
const plain = (msg) => { for (const [re, say] of SAY) { const m = re.exec(msg); if (m) return say(m); } return msg; };
// An action or option error names its own field inside the message. This finds it: {loc, msg}, with loc as deep as possible.
export function explain(e, titles) {
  let loc = e.loc || '', msg = (e.msg || '').replace(/^Value error, /, '');
  for (let deep = 0; deep < 4; deep++) {
    const title = /\baction$/.test(loc) && titles.find((t) => msg.startsWith(t + ': '));
    if (!title) break;
    msg = msg.slice(title.length + 2);
    const m = /^([A-Za-z]\w*(?:\.\w+)*): ([^]*)$/.exec(msg);
    if (!m) break;
    loc += '.args.' + m[1];
    msg = m[2].replace(/^Value error, /, '');
  }
  const own = /validation errors? for \w*(?:Options|Args|Ref)\n(\S+)\n\s+([^\n]+?)(?: \[type=[^]*)?$/.exec(msg.split('\n  For further')[0]);
  if (own) { loc += (/action/.test(loc) ? '.args.' : '.options.') + own[1]; msg = own[2].replace(/^Value error, /, ''); }
  return { loc, msg: plain(msg.split('\n')[0]) };
}

// ---------------------------------------------------------------- colours
const rgb = (hex) => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16));
const hexOf = (c) => '#' + c.map((v) => Math.round(Math.min(255, Math.max(0, v))).toString(16).padStart(2, '0')).join('');
export const isColour = (c) => /^#[0-9a-f]{6}$/i.test(c || '');
export function light(hex) {
  const [r, g, b] = rgb(hex).map((v) => { v /= 255; return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}
export function contrast(a, b) {
  const [x, y] = [light(a), light(b)].sort((p, q) => q - p);
  return (x + 0.05) / (y + 0.05);
}
// The nearest shade of `c` that is readable on every one of `on`: towards white or black, whichever needs less.
export function readable(c, on, need) {
  const from = rgb(c), ok = (hex) => on.every((o) => contrast(hex, o) >= need);
  for (let step = 0; step <= 50; step++) {
    for (const to of [255, 0]) { const hex = hexOf(from.map((v) => v + (to - v) * step / 50)); if (ok(hex)) return hex; }
  }
  return on.reduce((s, o) => s + light(o), 0) / on.length > 0.18 ? '#000000' : '#ffffff';
}
// [what is hard to read, colour to change, its backgrounds, needed contrast]
export const PAIRS = [
  ['Text on tiles', 'text', ['tile', 'tile2', 'bg'], 4.5], ['Quiet text on tiles', 'dim', ['tile', 'bg'], 4.5], ['Text on the accent colour', 'onAccent', ['accent'], 4.5],
  ['The accent colour on tiles', 'accent', ['tile'], 3], ['Warnings on tiles', 'warn', ['tile'], 3], ['Errors on tiles', 'bad', ['tile'], 3],
];
export const weak = (colours) => PAIRS.filter(([, c, on]) => isColour(colours[c]) && on.every((o) => isColour(colours[o])))
  .map(([what, c, on, need]) => ({ what, key: c, on, need, now: Math.min(...on.map((o) => contrast(colours[c], colours[o]))) })).filter((p) => p.now < p.need);
export function fixContrast(colours) {
  const out = { ...colours };
  for (let pass = 0; pass < 2; pass++) for (const p of weak(out)) out[p.key] = readable(out[p.key], p.on.map((o) => out[o]), p.need);
  return out;
}
