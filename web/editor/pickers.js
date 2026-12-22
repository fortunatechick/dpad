// Dialogs that let people choose instead of type: an icon, an app, a running program, an action, a city.
import { ICONS } from '/pad/icons.js';
import { api, ask, assetUrl, button, dialog, drawing, face, finder, h, line, logoUrl, note, openFile, picture, problem, text, toast } from './ui.js';
import { S, watchers } from './store.js';

// ---------------------------------------------------------------- icons
const EMOJI = '⭐❤️🔥✅❌⚡🎵🎬🎮🎧📷📹🎤📚📝📌📎📅⏰☕🍕🏠🏢🚗✈️🌍🌙☀️🌧️❄️🌈🌲🐱🐶🦊😀😂😎🤔😴👍👎👋🙏💡🔒🔑🔔💬📞📧💻🖥️🖨️⌨️🖱️💾📁🗑️🔍🛒💰📈🎨🔧🚀🧪🎁';
const emojis = () => [...new Intl.Segmenter('en', { granularity: 'grapheme' }).segment(EMOJI)].map((s) => s.segment);
// The same rule as valid_icon in dpad/contract.py.
export function validEmoji(s) {
  const all = [...s];
  return all.length >= 1 && all.length <= 12 && all.every((c) => c.codePointAt(0) > 0xA8 || /[0-9#*]/.test(c)) && all.some((c) => c.codePointAt(0) > 0xA8);
}
const NAMES = Object.keys(ICONS);

// done(name): a built-in name, "emoji:...", "asset:...", or null for the default.
export function pickIcon(current, done, defaultText = 'Use the default icon') {
  const choose = (name) => { d.close(); done(name); };
  const icons = finder('Search icons', (q) => NAMES.filter((n) => n.replaceAll('-', ' ').includes(q.replaceAll('-', ' '))).map((n) => tileButton(drawing(n), n.replaceAll('-', ' '), current === n, () => choose(n))), 'icons');
  const own = h('input', { maxLength: 16, placeholder: 'Any emoji', aria: { label: 'Any emoji' } });
  const use = () => (validEmoji(own.value.trim()) ? choose('emoji:' + own.value.trim()) : toast('Put one emoji in the box. Press the Windows key and the period key to pick one.', true));
  own.onkeydown = (e) => { if (e.key === 'Enter') use(); };
  const parts = {
    'Built in': [icons.search, icons.list],
    Emoji: [line(own, button('Use it', use)), h('div', { className: 'icons' }, ...emojis().map((e) => tileButton(face('emoji:' + e), e, current === 'emoji:' + e, () => choose('emoji:' + e))))],
    'Your pictures': [pictures(current?.startsWith('asset:') ? current.slice(6) : null, (id) => choose('asset:' + id))],
  };
  const first = current?.startsWith('emoji:') ? 'Emoji' : current?.startsWith('asset:') ? 'Your pictures' : 'Built in';
  const d = dialog('Choose an icon', [tabs(parts, first)], { wide: true, actions: [button(defaultText, () => choose(null))] });
}
const tileButton = (art, label, on, onclick) => h('button', { type: 'button', className: 'cell', title: label, onclick, aria: { label, pressed: String(!!on) } }, art);

export function tabs(parts, first) {
  const body = h('div', { className: 'stack' });
  const bar = h('div', { className: 'tabs' }, ...Object.keys(parts).map((name) => button(name, () => open(name))));
  const open = (name) => {
    for (const b of bar.children) b.setAttribute('aria-pressed', String(b.textContent === name));
    body.replaceChildren(...parts[name]);
  };
  open(first);
  return h('div', { className: 'stack' }, bar, body);
}

// ---------------------------------------------------------------- uploaded pictures
export async function upload(file) {
  if (/svg/i.test(file.type) || /\.svg$/i.test(file.name || '')) { toast('SVG pictures are not supported. Use a PNG or JPEG.', true); return null; }
  const r = await api('/api/assets', 'POST', file, { 'Content-Type': 'application/octet-stream' });
  if (!r.ok || !r.data.id) { toast(problem(r), true); return null; }
  return r.data.id;
}
export function pictures(current, done) {
  const list = h('div', { className: 'icons big' });
  const add = button('Upload a picture', async () => {
    const file = await openFile('image/png,image/jpeg,image/webp,image/gif,image/bmp');
    const id = file && await upload(file);
    if (id) done(id);
  }, 'primary');
  const load = async () => {
    const r = await api('/api/assets');
    if (!r.ok) return list.replaceChildren(note(problem(r)));
    list.replaceChildren(...(r.data.length ? r.data.map(({ id }) => h('div', { className: 'pic' }, tileButton(picture(assetUrl(id), 'image'), 'Uploaded picture', id === current, () => done(id)),
      button('Delete', async () => {
        if (!(await ask('Delete this picture?', 'It is removed from DPAD. This cannot be undone.', 'Delete', true))) return;
        let gone = await api('/api/assets/' + id, 'DELETE');
        if (gone.data?.earlier) {
          if (!(await ask('An earlier version uses this picture', 'If you restore that version later, the picture will be missing.', 'Delete anyway', true))) return;
          gone = await api('/api/assets/' + id + '?anyway=1', 'DELETE');
        }
        if (gone.ok) load(); else toast(gone.status === 409 ? 'A tile or theme still uses this picture.' : problem(gone), true);
      }, 'small'))) : [note('No pictures yet. PNG, JPEG, WebP, GIF or BMP.')]));
  };
  load();
  return h('div', { className: 'stack' }, line(add), list);
}

// ---------------------------------------------------------------- apps
let installed = null;
export async function appList() {
  if (!installed) {
    const r = await api('/api/apps');
    if (!r.ok) return null;
    installed = r.data.sort((a, b) => a.name.localeCompare(b.name));
  }
  return installed;
}
// What the catalog knows about an installed app: its process name above all.
export function known(app) {
  const name = app.name.toLowerCase(), target = app.target.toLowerCase();
  return S.catalog.apps.find((c) => c.names?.some((n) => n.toLowerCase() === name) || c.targets?.some((t) => (t.endsWith('*') ? target.startsWith(t.slice(0, -1).toLowerCase()) : target === t.toLowerCase())));
}
export const refOf = (app) => ({ kind: 'app', target: app.target, args: [], match: known(app)?.match?.[0] || null });

export async function pickApp(done, title = 'Choose an app') {
  const wait = note('Looking for installed apps');
  const box = h('div', { className: 'stack' }, wait), d = dialog(title, [box], { wide: true });
  const apps = await appList();
  if (!d.open) return;
  if (!apps) return wait.replaceWith(note('Could not list the apps of this PC. Close this and try again.'));
  const { search, list } = finder('Search installed apps', (q) => apps.filter((a) => a.name.toLowerCase().includes(q))
    .map((a) => h('button', { type: 'button', className: 'row', onclick: () => { d.close(); done(a); } }, picture(logoUrl('app', a.target)), h('span', { textContent: a.name }))));
  box.replaceChildren(search, list);
  search.focus();
}

// Programs by process name, such as Spotify.exe: running with sound, recognised, or simply switched to.
export function pickProgram(done, title = 'Choose an app') {
  const finish = (exe) => { d.close(); done(exe); };
  const seen = new Map();
  for (const s of S.state['audio.sessions'] || []) if (s.exe) seen.set(s.exe.toLowerCase(), [s.exe, s.name, 'Playing sound now']);
  for (const c of S.catalog.apps) if (c.installed && c.match?.[0] && !seen.has(c.match[0].toLowerCase())) seen.set(c.match[0].toLowerCase(), [c.match[0], c.name, 'Installed']);
  const rows = [...seen.values()];
  const { search, list } = finder('Search apps', (q) => rows.filter((r) => (r[0] + r[1]).toLowerCase().includes(q))
    .map(([exe, name, why]) => h('button', { type: 'button', className: 'row', onclick: () => finish(exe) }, drawing('app'), h('span', { textContent: name }), h('small', { textContent: `${why}, ${exe}` }))));
  const here = S.state['app.focused'];
  const watch = (state) => { const now = state['app.focused']; if (now && now !== here) finish(now); };
  const spot = button('Pick by switching to it', () => { spot.textContent = 'Now click the window of the app'; spot.disabled = true; watchers.add(watch); });
  const typed = h('input', { placeholder: 'Or type its name, such as Spotify.exe', maxLength: 100, aria: { label: 'Program name' } });
  const use = () => { const v = typed.value.trim(); if (v) finish(/\.[a-z]+$/i.test(v) ? v : v + '.exe'); };
  typed.onkeydown = (e) => { if (e.key === 'Enter') use(); };
  const d = dialog(title, [line(spot, note('For an app that is open but not listed.')), search, list, line(typed, button('Use it', use))], { wide: true, onclose: () => watchers.delete(watch) });
}
export const programName = (exe) => S.catalog.apps.find((c) => c.match?.some((m) => m.toLowerCase() === exe?.toLowerCase()))?.name || (exe || '').replace(/\.exe$/i, '');

// ---------------------------------------------------------------- actions
const GROUPS = { app: 'Apps, folders and links', audio: 'Sound and microphone', media: 'Music and video', youtube: 'YouTube', browser: 'Browser', window: 'Windows and desktops', system: 'This PC', input: 'Keys, text and macros' };
export const groupName = (g) => GROUPS[g] || g[0].toUpperCase() + g.slice(1);
export function pickAction(current, done, exclude = []) {
  const order = ['app', 'input', 'audio', 'media', 'browser', 'window', 'system'];
  const all = S.actions.filter((a) => !exclude.includes(a.id)).map((a, i) => ({ a, rank: (order.indexOf(a.group) + 1 || 50) * 1000 + i })).sort((x, y) => x.rank - y.rank).map((x) => x.a);
  const { search, list } = finder('Search, such as volume, copy or lock', (q) => {
    let last = '';
    return all.filter((a) => (a.title + ' ' + groupName(a.group)).toLowerCase().includes(q)).flatMap((a) => {
      const head = a.group !== last && h('h3', { textContent: groupName(a.group) });
      last = a.group;
      const b = h('button', { type: 'button', className: 'row', onclick: () => { d.close(); done(a); }, aria: { pressed: String(a.id === current) } }, h('span', { textContent: a.title }));
      return head ? [head, b] : [b];
    });
  });
  const d = dialog('What should it do?', [search, list], { wide: true });
  search.focus();
}

// ---------------------------------------------------------------- city
// get() -> Place or null; set(place or null).
const site = (name, href) => h('a', { href, textContent: name, target: '_blank', rel: 'noopener noreferrer' });
export function cityField(get, set) {
  const now = note(''), found = h('div', { className: 'list short' });
  const find = async () => {
    const q = input.value.trim();
    if (q.length < 2) return found.replaceChildren(note('Type at least two letters.'));
    found.replaceChildren(note('Searching'));
    const r = await api('/api/places?q=' + encodeURIComponent(q));
    const list = Array.isArray(r.data) ? r.data : null;
    found.replaceChildren(...(!list ? [note(problem(r))] : !list.length ? [note(`No city called "${q}" was found. Try a larger city nearby.`)] : list.map((c) =>
      h('button', { type: 'button', className: 'row', onclick: () => { set({ name: c.name.slice(0, 60), lat: c.lat, lon: c.lon }, c.area); found.replaceChildren(); input.value = ''; show(); } }, h('span', { textContent: c.name }), h('small', { textContent: c.area || '' })))));
  };
  const box = text('City', '', () => {}, { placeholder: 'Type a city and press Enter', maxLength: 60 }), input = box.querySelector('input');
  input.onkeydown = (e) => { if (e.key === 'Enter') { e.preventDefault(); find(); } };
  const clear = button('Remove city', () => { set(null); show(); });
  const show = () => { const p = get(); now.textContent = p ? `Using ${p.name} for the weather and the sunset.` : 'No city yet. Weather stays empty and the night light uses usual times.'; clear.hidden = !p; };
  show();
  return h('div', { className: 'stack' }, box, line(button('Search', find), clear), found, now,
    h('p', { className: 'note' }, 'Weather by ', site('Open-Meteo.com', 'https://open-meteo.com/'), ', places from ', site('GeoNames', 'https://www.geonames.org/')));
}
