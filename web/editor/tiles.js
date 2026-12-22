// The side panel for one tile or several, and everything that adds, copies and removes tiles.
import { $, ask, api, button, check, choice, colour, dialog, drawing, face, field, finder, group, h, iconButton, line, logoUrl, note, number, problem, section, select, text, toast } from './ui.js';
import { S, edit, page, spec, tiles, undo } from './store.js';
import { ACTION_ICONS, BOOL_KEYS, BOOL_NAMES, KINDS, SET_KEYS, SET_NAMES, allIds, clone, fits, freeSpot, gridOf, inGrid, newId, normalTile, roomFor } from './model.js';
import { actionFields, newAction, programField } from './fields.js';
import { appList, pickAction, pickApp, pickIcon, programName, refOf } from './pickers.js';
import { risky } from './describe.js';

const grid = () => gridOf(S.layout, page());
const others = (mine) => page().tiles.filter((t) => !mine.includes(t));

// ---------------------------------------------------------------- adding
function put(t, w, he) {
  const spot = roomFor(grid(), page().tiles, w, he);
  if (!spot) { toast('This page is full. Remove or shrink a tile, or add a page.', true); return false; }
  edit(() => { const made = normalTile({ ...t, ...spot, id: newId(allIds(S.layout), 't') }); page().tiles.push(made); S.sel = new Set([made.id]); S.view = 'layout'; }, { rebuild: true });
  document.querySelector(`#over [data-id="${[...S.sel][0]}"]`)?.focus({ preventScroll: true });
  if (spot.w < w || spot.h < he) toast(`Added smaller than usual, because the page has little room.`);
  return true;
}
export function addKind(kind) {
  const [, w, he, label, options] = KINDS[kind], t = { kind, label, options: clone(options) };
  if (kind === 'slider') Object.assign(t, { stateKey: 'audio.volume', icon: 'volume' });
  if (kind === 'folder') t.options.page = (S.layout.pages.find((p) => p !== page()) || page()).id;
  return put(t, w, he);
}
export const addAction = (a) => put({ kind: 'button', label: a.title.slice(0, 40), icon: ACTION_ICONS[a.id] || null, action: newAction(a), stateKey: BOOL_KEYS.includes(a.state) ? a.state : null }, 1, 1);
const addApp = (app) => put({ kind: 'button', label: app.name.slice(0, 40), action: { id: 'app.open', args: refOf(app) } }, 1, 1);

export function addTile() {
  const go = (fn) => () => { d.close(); fn(); };
  const card = (icon, name, about, fn) => h('button', { type: 'button', className: 'card', onclick: go(fn) }, drawing(icon), h('strong', { textContent: name }), h('small', { textContent: about }));
  const link = () => {
    const name = text('Name', '', () => {}, { maxLength: 40, placeholder: 'My website' }), url = text('Link', '', () => {}, { placeholder: 'https://example.com', maxLength: 1000 });
    const add = () => {
      let target = url.querySelector('input').value.trim();
      if (target && !/^[a-z][a-z0-9+.-]*:/i.test(target)) target = 'https://' + target;
      if (!target) return toast('Type or paste a link first.', true);
      const label = name.querySelector('input').value.trim() || target.replace(/^https?:\/\/(www\.)?/, '').split('/')[0];
      if (put({ kind: 'button', label: label.slice(0, 40), icon: 'globe', action: { id: 'app.open', args: { kind: 'url', target, args: [], match: null } } }, 1, 1)) box.close();
    };
    url.onkeydown = (e) => { if (e.key === 'Enter') add(); };
    const box = dialog('Add a website or link', [url, name], { actions: [button('Add', add, 'primary')] });
  };
  const d = dialog('Add a tile', [
    h('h3', { textContent: 'A button that' }),
    h('div', { className: 'cards' },
      card('app', 'Opens an app', 'Pick from the apps on this PC', () => pickApp(addApp)),
      card('globe', 'Opens a website', 'Paste any link', link),
      card('keyboard', 'Presses keys', 'Record a keyboard shortcut', () => addAction(spec('key.shortcut'))),
      card('macro', 'Does something else', 'Volume, tabs, windows, text, macros', () => pickAction(null, addAction))),
    h('h3', { textContent: 'A larger tile' }),
    h('div', { className: 'cards' }, ...Object.entries(KINDS).filter(([k]) => k !== 'button').map(([k, v]) => card(v[5], v[0], v[6], () => addKind(k)))),
  ], { wide: true });
}

// ---------------------------------------------------------------- copy, paste, remove
let clip = [];
export function removeTiles() {
  const gone = tiles();
  if (!gone.length) return;
  edit(() => { page().tiles = others(gone); S.sel.clear(); }, { rebuild: true });
  toast(gone.length === 1 ? `Removed "${gone[0].label || KINDS[gone[0].kind][0]}"` : `Removed ${gone.length} tiles`, false, undo);
}
export function copyTiles(cut = false) {
  const now = tiles();
  if (!now.length) return;
  clip = clone(now);
  if (cut) removeTiles(); else toast(now.length === 1 ? 'Copied. Open any page and paste.' : `Copied ${now.length} tiles. Open any page and paste.`);
}
export const hasClip = () => clip.length > 0;
export function pasteTiles(from = clip, to = page()) {
  if (!from.length) return toast('Nothing to paste yet. Select a tile and copy it first.');
  const g = gridOf(S.layout, to), list = [...to.tiles], used = allIds(S.layout), made = [];
  // Together where they were, else each on its own.
  const together = from.every((t) => fits(t, g, list));
  for (const t of from) {
    const spot = together ? t : roomFor(g, list, t.w, t.h);
    if (!spot) break;
    const copy = { ...clone(t), x: spot.x, y: spot.y, w: spot.w, h: spot.h, id: newId(used, 't') };
    list.push(copy);
    made.push(copy);
  }
  if (made.length) edit(() => { to.tiles.push(...made); if (to === page()) S.sel = new Set(made.map((t) => t.id)); }, { rebuild: true });
  if (made.length < from.length) toast(made.length ? `Only ${made.length} of ${from.length} tiles had room.` : 'There is no room on that page.', true);
  return made.length;
}
export const duplicateTiles = () => pasteTiles(clone(tiles()));
function moveTo(id) {
  const now = tiles(), to = S.layout.pages.find((p) => p.id === id), g = gridOf(S.layout, to), list = [...to.tiles], next = [];
  for (const t of now) { const spot = fits(t, g, list) ? t : roomFor(g, list, t.w, t.h); if (!spot) return toast(`There is not enough room on "${to.name}".`, true); next.push({ ...t, x: spot.x, y: spot.y, w: spot.w, h: spot.h }); list.push(next.at(-1)); }
  edit(() => { page().tiles = others(now); to.tiles.push(...next); S.page = S.layout.pages.indexOf(to); }, { rebuild: true });
}
// Arrow keys: move, or with resize change the size.
export function nudge(dx, dy, resize) {
  const now = tiles(), rest = others(now);
  const next = now.map((t) => (resize ? { x: t.x, y: t.y, w: t.w + dx, h: t.h + dy } : { x: t.x + dx, y: t.y + dy, w: t.w, h: t.h }));
  if (now.length && next.every((r, i) => fits(r, grid(), rest) && (now.length === 1 || !resize || inGrid(r, grid()) && !next.some((q, j) => j !== i && r.x < q.x + q.w && q.x < r.x + r.w && r.y < q.y + q.h && q.y < r.y + r.h)))) {
    edit(() => now.forEach((t, i) => Object.assign(t, next[i])), { key: 'nudge', rebuild: true });
  }
}

// ---------------------------------------------------------------- testing
let testing = false;
async function test(action, delay = 0) {
  if (testing) return;
  const body = clone({ action }), names = risky(action);
  if (names.length && !(await ask('Run it now?', `This really runs "${names.join(', ')}" on this PC, right now.`, 'Run it', true))) return;
  testing = true;
  for (let s = delay; s > 0; s--) { toast(`Running in ${s}. Click the window that should receive it.`); await new Promise((r) => setTimeout(r, 1000)); }
  const r = await api('/api/test', 'POST', body);
  testing = false;
  toast(r.data.ok ? 'It ran.' : problem(r), !r.data.ok);
}

// ---------------------------------------------------------------- one tile
const at = (t) => `pages.${S.page}.tiles.${page().tiles.indexOf(t)}`;
const set = (t, k, key = true) => (v) => edit(() => { t[k] = v; }, { key: key ? t.id + '.' + k : null });
const option = (t, k, rebuild = false) => (v) => edit(() => { t.options[k] = v; }, { key: t.id + '.' + k, rebuild });

function buttonFields(t, loc) {
  const a = t.action, s = spec(a.id), forced = risky(a).length > 0;
  const plain = (old) => !t.label || t.label === 'Shortcut' || t.label === old?.title;
  const out = [...actionFields(a, loc + '.action', {
    onPick(old, next) {
      if (plain(old)) t.label = next.title.slice(0, 40);
      Object.assign(t, { stateKey: BOOL_KEYS.includes(next.state) ? next.state : null, repeat: null, onlyOpen: false, confirm: false });
      if (!t.icon || t.icon === 'globe' || t.icon === ACTION_ICONS[old?.id]) t.icon = ACTION_ICONS[next.id] || null;
    },
    onApp(app) { if (plain(spec('app.open'))) t.label = app.name.slice(0, 40); },
  })];
  const typing = s?.group === 'input' || s?.group === 'browser' || s?.group === 'window';
  out.push(line(button('Try it now', () => test(a)), typing ? button('Try it in 3 seconds', () => test(a, 3)) : null),
    note('This runs it on this PC. Keys go to the window in front.'));
  const more = [check(forced ? 'Asks for a second tap (always, for this one)' : 'Ask for a second tap first', t.confirm || forced, set(t, 'confirm', false), { loc: loc + '.confirm', disabled: forced || s?.hold })];
  if (s?.repeatable) more.push(choice('While your finger stays on it', [['', s.repeat ? 'Usual: keeps repeating' : 'Usual: runs once'], ['yes', 'Keeps repeating'], ['no', 'Runs once']], t.repeat === null ? '' : t.repeat ? 'yes' : 'no',
    (v) => edit(() => { t.repeat = v === '' ? null : v === 'yes'; }), { loc: loc + '.repeat' }));
  if (a.id === 'app.open' && a.args.kind !== 'url') more.push(check('Show it only while the app is open', t.onlyOpen, set(t, 'onlyOpen', false), { loc: loc + '.onlyOpen' }));
  more.push(choice('Light up while', [['', 'Never'], ...BOOL_KEYS.map((k) => [k, BOOL_NAMES[k]])], t.stateKey || '', (v) => edit(() => { t.stateKey = v || null; }), { loc: loc + '.stateKey' }));
  return [...out, section('How it behaves', more)];
}

const seconds = (s) => (s % 60 ? `${s} s` : `${s / 60}`);
const KIND_FIELDS = {
  slider(t, loc) {
    const now = t.options.app !== null ? 'app' : t.stateKey;
    return [choice('It changes', [...SET_KEYS.map((k) => [k, SET_NAMES[k]]), ['app', 'The volume of one app']], now, (v) => edit(() => {
      const names = [...Object.values(SET_NAMES), 'Volume', 'Microphone', 'Brightness', ''];
      const auto = names.includes(t.label), icons = { 'audio.volume': 'volume', 'mic.level': 'mic', 'display.brightness': 'sun', app: null };
      if (Object.values(icons).includes(t.icon)) t.icon = icons[v];
      if (auto) t.label = { 'audio.volume': 'Volume', 'mic.level': 'Microphone', 'display.brightness': 'Brightness', app: '' }[v];
      t.options.app = v === 'app' ? '' : null;
      t.stateKey = v === 'app' ? null : v;
    }, { rebuild: true }), { loc: loc + '.stateKey' }),
    now === 'app' ? programField('App', () => t.options.app, (v) => edit(() => { t.options.app = v || ''; if (!t.label) t.label = programName(v).slice(0, 40); }, { rebuild: true }), loc + '.options.app') : null,
    now === 'app' ? note('The slider works while the app is open and has made a sound.') : null];
  },
  folder: (t, loc) => [choice('Opens this page', S.layout.pages.map((p) => [p.id, p.name]), t.options.page, option(t, 'page'), { loc: loc + '.options.page' }),
    note('Hide that page from the bar if it should only open from here.')],
  music: (t, loc) => [
    choice('Music app', players(t.options.player), t.options.player, option(t, 'player'), { loc: loc + '.options.player', hint: 'Automatic follows the music app that is open.' }), favourites(t, loc + '.options.favourites')],
  weather: (t, loc) => [choice('Degrees', [['auto', 'As in Settings'], ['c', 'Celsius'], ['f', 'Fahrenheit']], t.options.unit, option(t, 'unit'), { loc: loc + '.options.unit' }),
    S.layout.settings.weather ? null : note('No city is set yet. Set it under Settings.', 'warn')],
  keyboard: (t, loc) => [choice('Keys are drawn as', [['qwerty', 'QWERTY'], ['qwertz', 'QWERTZ'], ['azerty', 'AZERTY']], t.options.layout, option(t, 'layout'), { loc: loc + '.options.layout', hint: 'What they type is decided by the keyboard language of Windows. Choose the same here.' })],
  clock: (t, loc) => [check('24-hour time', t.options.hour24, option(t, 'hour24'), { loc: loc + '.options.hour24' }), check('Show seconds', t.options.seconds, option(t, 'seconds'), { loc: loc + '.options.seconds' })],
  stats: (t, loc) => {
    const names = { cpu: 'Processor', ram: 'Memory', disk: 'Disk', battery: 'Battery', net: 'Network' };
    return [group('Show', Object.keys(names).map((k) => check(names[k], t.options.show.includes(k), (on) => edit(() => { t.options.show = Object.keys(names).filter((n) => (n === k ? on : t.options.show.includes(n))); }))), { loc: loc + '.options.show' })];
  },
  timer(t, loc) {
    const list = t.options.presets, put_ = (i, v) => edit(() => { list[i] = v; }, { key: `${t.id}.p${i}` });
    return [choice('It is a', [['timer', 'Countdown timer'], ['stopwatch', 'Stopwatch']], t.options.mode, option(t, 'mode', true), { loc: loc + '.options.mode' }),
      ...(t.options.mode === 'timer' ? [group('Ready-made times, in minutes', [...list.map((s, i) => {
        const box = number(`Time ${i + 1}`, s === null ? '' : Math.round(s / 0.6) / 100, (v) => put_(i, v === null ? null : Math.round(v * 60)), { loc: `${loc}.options.presets.${i}`, min: 0.1, max: 1440 });
        box.append(iconButton('x', `Remove time ${i + 1}`, () => edit(() => { list.splice(i, 1); }, { rebuild: true })));
        box.classList.add('inline');
        return box;
      }), list.length < 6 ? button('Add a time', () => edit(() => { list.push(300); }, { rebuild: true })) : null], { loc: loc + '.options.presets' })] : [])];
  },
};
export function players(now) {
  const all = [['auto', 'Automatic'], ...S.catalog.players.map((p) => [p.id, p.name])];
  for (const p of S.state['music.players'] || []) if (!all.some(([id]) => id === p.id)) all.push([p.id, p.name]);
  if (!all.some(([id]) => id === now)) all.push([now, now]);
  return all;
}
function favourites(t, loc) {
  const list = t.options.favourites, redo = (fn) => edit(fn, { rebuild: true });
  return group('Favourites: playlists, albums or radio', [...list.map((f, i) => {
    const up = iconButton('arrow-up', `Move ${f.name || 'favourite'} up`, () => redo(() => { list.splice(i - 1, 0, ...list.splice(i, 1)); }));
    up.disabled = !i;
    return h('div', { className: 'group stack' }, line(h('strong', { className: 'grow', textContent: `Favourite ${i + 1}` }), up, iconButton('x', `Remove ${f.name || 'favourite'}`, () => redo(() => { list.splice(i, 1); }))),
      text('Name', f.name, (v) => edit(() => { f.name = v; }, { key: `${t.id}.f${i}.n` }), { loc: `${loc}.${i}.name`, maxLength: 60 }),
      text('Link', f.url, (v) => edit(() => { f.url = v.trim(); }, { key: `${t.id}.f${i}.u` }), { loc: `${loc}.${i}.url`, maxLength: 1000, placeholder: 'https://open.spotify.com/playlist/...' }));
  }), list.length < 60 ? button('Add a favourite', () => redo(() => { list.push({ name: `Favourite ${list.length + 1}`, url: '' }); })) : null],
  { loc, hint: 'In your music app or its website, use Share and Copy link, then paste it here.' });
}

function iconField(t, loc) {
  const now = t.customIcon || t.icon, a = t.action?.id === 'app.open' && t.action.args;
  const logo = a && a.kind !== 'url' && a.target ? logoUrl(a.kind, a.target) : null;
  const b = h('button', { type: 'button', className: 'row', onclick: () => pickIcon(now, (name) => edit(() => { t.icon = name; t.customIcon = null; }, { rebuild: true }), logo ? 'Use the logo of the app' : 'Use the default icon') },
    face(now, logo), h('span', { textContent: now ? now.startsWith('emoji:') ? 'Emoji' : now.startsWith('asset:') ? 'Your picture' : now.replaceAll('-', ' ') : logo ? 'Logo of the app' : 'Default' }));
  return group('Icon', [b, t.customIcon ? note('This icon was chosen on the iPad.') : null], { loc: loc + '.icon' });
}

function styleFields(t, loc) {
  const s = t.style, put_ = (k) => (v) => edit(() => { s[k] = v; }, { key: `${t.id}.style.${k}` });
  return section('Look', [
    check('Show the name', s.showLabel, put_('showLabel'), { loc: loc + '.style.showLabel' }),
    choice('Size of icon and name', [['s', 'Small'], ['m', 'Normal'], ['l', 'Large']], s.size, put_('size'), { loc: loc + '.style.size' }),
    colour('Background', s.bg, put_('bg'), { clear: true, loc: loc + '.style.bg' }),
    colour('Text and icon', s.text, put_('text'), { clear: true, loc: loc + '.style.text' }),
    colour('Accent', s.accent, put_('accent'), { clear: true, loc: loc + '.style.accent' }),
    note('Empty colours follow the theme.')]);
}
function placeFields(t) {
  const one = (k, label, off) => {
    const box = number(label, t[k] + off, (v) => {
      const next = { x: t.x, y: t.y, w: t.w, h: t.h, [k]: v - off }, ok = Number.isInteger(v) && fits(next, grid(), others([t]));
      box.querySelector('input').setAttribute('aria-invalid', String(!ok));
      if (ok) edit(() => Object.assign(t, next), { key: `${t.id}.${k}` });
    }, { min: 1, step: 1 });
    return box;
  };
  return section('Position and size', [line(one('x', 'Column', 1), one('y', 'Row', 1)), line(one('w', 'Width', 0), one('h', 'Height', 0)), note('A value that would cover another tile or leave the page is not used.')]);
}
const moveField = () => (S.layout.pages.length > 1 ? choice('Move to another page', [['', 'Choose a page'], ...S.layout.pages.filter((p) => p !== page()).map((p) => [p.id, p.name])], '', (v) => { if (v) moveTo(v); }) : null);

export function tilePanel() {
  const now = tiles();
  const tools = h('div', { className: 'line wrap' }, button('Copy', () => copyTiles()), button('Duplicate', duplicateTiles), button('Delete', removeTiles, 'danger'));
  if (now.length > 1) {
    return [h('h2', { textContent: `${now.length} tiles` }), tools, moveField(),
      colour('Background for all', now[0].style.bg, (v) => edit(() => { for (const t of now) t.style.bg = v; }, { key: 'all.bg' }), { clear: true }),
      choice('Size of icon and name', [['s', 'Small'], ['m', 'Normal'], ['l', 'Large']], now[0].style.size, (v) => edit(() => { for (const t of now) t.style.size = v; })),
      note('Drag one of them to move them all. Hold Ctrl and click a tile to add it or leave it out.')];
  }
  const t = now[0], loc = at(t);
  return [line(h('h2', { className: 'grow', textContent: KINDS[t.kind]?.[0] || t.kind }), iconButton('x', 'Close this tile', () => { S.sel.clear(); S.render(true); })),
    text('Name', t.label, set(t, 'label'), { maxLength: 40, loc: loc + '.label' }),
    ['button', 'slider', 'folder'].includes(t.kind) ? iconField(t, loc) : null,
    ...(t.kind === 'button' ? buttonFields(t, loc) : KIND_FIELDS[t.kind]?.(t, loc) || []),
    styleFields(t, loc), placeFields(t), moveField(), tools];
}
