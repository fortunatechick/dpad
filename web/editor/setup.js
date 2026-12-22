// First-time setup at #setup. Every step has a good answer already and can be skipped. The framed pad shows the result as it
// grows; the user's own layout is only replaced at the end of the questions.
import { api, button, check, choice, drawing, finder, h, line, logoUrl, note, picture, plural, problem, toast } from './ui.js';
import { S, dirty, loadStatus, replace, save, undo } from './store.js';
import { clone, normalize, unitsOfPlace, unitsOfZone } from './model.js';
import { SCREENS, setView } from './canvas.js';
import { appList, cityField, known } from './pickers.js';
import { themeCards, themeName } from './themes.js';
import { exportLayout } from './files.js';
import { extensionBox, pairBox } from './health.js';

let step = 0, picks = null, targets = new Map(), touched = false, paired = false, degrees = false, busy = false, failed = '';
const STEPS = [['Welcome', welcome], ['Screen', screen], ['Apps', apps], ['Music', music], ['Pages', packs], ['Theme', () => theme()], ['City', () => city()], ['iPad', () => pair()], ['Browser', () => extension()], ['Done', done]];
const BUILD = 6, SEEN = 7;        // after this step the layout is saved

const own = () => S.status ? !S.status.firstRun : true;
const installedApps = () => S.catalog.apps.filter((a) => a.installed);

export async function startSetup() {
  step = 0;
  touched = paired = degrees = false;
  failed = '';
  const found = installedApps(), first = found.filter((a) => a.popular);
  picks = { apps: (first.length ? first : found).slice(0, 14).map((a) => a.id), packs: [], player: 'auto', theme: own() ? S.layout.theme : 'graphite', weather: S.layout.settings.weather ? clone(S.layout.settings.weather) : null,
    units: own() ? S.layout.settings.units : unitsOfZone(Intl.DateTimeFormat().resolvedOptions().timeZone), keyboard: true, screen: 'standard' };
  suggest();
  setView({ screen: picks.screen, upright: false });
  preview();
  // Logos: the catalog knows the app, the Start menu knows where it is.
  if (!targets.size) { for (const a of (await appList()) || []) { const k = known(a); if (k && !targets.has(k.id)) targets.set(k.id, a.target); } if (S.view === 'setup' && STEPS[step][1] === apps) S.render(true); }
}
// The pages for the chosen apps, until the user picks for himself.
function suggest() {
  if (touched) return;
  const have = new Set(S.catalog.packs.map((p) => p.id));
  picks.packs = [...new Set(picks.apps.map((id) => S.catalog.apps.find((a) => a.id === id)?.pack).filter((p) => p && have.has(p)))].slice(0, 5);
}

// Asks the host for the layout these answers give. Themes of the user's own are kept, and so is what setup does not ask about.
async function build() {
  const mine = S.layout.customThemes.some((t) => t.id === picks.theme);
  const r = await api('/api/setup', 'POST', { ...picks, theme: mine ? 'graphite' : picks.theme });
  if (!r.ok) { failed = problem(r); return null; }
  failed = '';
  const next = normalize(r.data), s = S.layout.settings;
  next.customThemes = clone(S.layout.customThemes);
  if (mine) next.theme = picks.theme;
  if (own()) for (const k of ['pomodoro', 'trackpad', 'night', 'interface']) next.settings[k] = clone(s[k]);
  return next;
}
let timer = 0, turn = 0;
function preview(redraw = false) {
  clearTimeout(timer);
  timer = setTimeout(async () => {
    const mine = ++turn, next = await build();
    if (mine !== turn || S.view !== 'setup' || step >= SEEN) return;
    if (next) S.preview = { layout: next, page: (STEPS[step][1] === packs && next.pages.find((p) => p.id === picks.packs.at(-1))?.id) || next.pages[0].id };
    S.render(redraw || !!failed);
  }, 200);
}
const answer = (k, redraw = false) => (v) => { picks[k] = v; if (k === 'apps') suggest(); preview(redraw); };

function welcome() {
  return [h('p', { className: 'lead', textContent: 'Turn your iPad into a control pad for this PC. A few questions, about two minutes. Every one can be skipped, and everything can be changed later.' }),
    own() ? h('div', { className: 'group stack warnbox' }, h('strong', { textContent: 'You already have a layout' }), note('Setup replaces your pages. Your own themes stay. Save a backup first if you may want the old pages back.'), line(button('Save a backup', () => exportLayout()))) : null];
}
function screen() {
  return [note('This picks how many tiles fit. Not sure? Keep the first one.'),
    h('div', { className: 'cards one' }, ...Object.entries(SCREENS).map(([id, [name]]) => h('button', { type: 'button', className: 'card', aria: { pressed: String(picks.screen === id) }, onclick: () => { picks.screen = id; setView({ screen: id }); S.render(true); preview(); } },
      h('strong', { textContent: name }), h('small', { textContent: { standard: 'Most iPads, and most other tablets', small: 'Fewer, larger tiles', large: 'More tiles' }[id] }))))];
}
function apps() {
  const found = [...installedApps()].sort((a, b) => !!b.popular - !!a.popular || a.name.localeCompare(b.name)), count = h('span', { className: 'grow note' });
  const say = () => { count.textContent = `${plural(picks.apps.length, 'app')} chosen`; };
  const rows = (q) => found.filter((a) => a.name.toLowerCase().includes(q)).map((a) => {
    const c = h('input', { type: 'checkbox', checked: picks.apps.includes(a.id) });
    c.onchange = () => { picks.apps = c.checked ? [...picks.apps, a.id] : picks.apps.filter((x) => x !== a.id); say(); suggest(); preview(); };
    return h('label', { className: 'row' }, c, targets.has(a.id) ? picture(logoUrl('app', targets.get(a.id))) : drawing('app'), h('span', { textContent: a.name }));
  });
  if (!found.length) return [note('No known apps were found on this PC. Your pad starts with useful basics, and you can add any app later.')];
  const { search, list, draw } = finder('Search your apps', rows);
  say();
  return [note('These get a button on the first page. They were found on this PC.'), search, list, line(count, button('None', () => { picks.apps = []; say(); draw(); suggest(); preview(); })), note('An app is missing? Any app, file or website can be added later.')];
}
function music() {
  const known_ = new Set(installedApps().map((a) => a.player).filter(Boolean)), list = [['auto', 'Whatever is playing'], ...S.catalog.players.map((p) => [p.id, p.name + (known_.has(p.id) ? ', installed' : '')]).sort((a, b) => /installed/.test(b[1]) - /installed/.test(a[1]))];
  return [note('The music page follows any app that plays. Choose one only if it should always be that one.'), choice('Music app', list, picks.player, answer('player'))];
}
function packs() {
  const all = [...S.catalog.packs].sort((a, b) => picks.packs.includes(b.id) - picks.packs.includes(a.id) || a.name.localeCompare(b.name));
  const { search, list } = finder('Search ready-made pages', (q) => all.filter((p) => (p.name + ' ' + (p.about || '')).toLowerCase().includes(q)).map((p) => {
    const c = h('input', { type: 'checkbox', checked: picks.packs.includes(p.id) });
    c.onchange = () => {
      if (c.checked && picks.packs.length >= 20) { c.checked = false; return toast('20 ready-made pages is the most.', true); }
      touched = true; picks.packs = c.checked ? [...picks.packs, p.id] : picks.packs.filter((x) => x !== p.id); preview();
    };
    return h('label', { className: 'row two' }, c, h('span', {}, h('span', { textContent: p.name }), h('small', { textContent: p.about || '' })));
  }));
  return [note('Ready-made pages of shortcuts for the apps you use.'), ...(all.length ? [search, list] : [note('No ready-made pages were found.')]),
    check('Let the iPad type on this PC', picks.keyboard, answer('keyboard'), { hint: 'Adds a keyboard next to the trackpad.' })];
}
const theme = () => [note('Tap a few. The pad on the left changes at once.'), themeCards(S.layout, picks.theme, (id) => { picks.theme = id; S.render(true); preview(); })];
const city = () => [note('For the weather, and to warm the screen at sunset.'), cityField(() => picks.weather, (v, area) => { picks.weather = v; const u = area && !degrees && !own() ? unitsOfPlace(area) : picks.units, other = u !== picks.units; picks.units = u; if (other) S.render(true); preview(); }), choice('Degrees', [['c', 'Celsius'], ['f', 'Fahrenheit']], picks.units, (v) => { degrees = true; answer('units')(v); })];
const pair = () => [pairBox(() => { paired = true; })];
const extension = () => [extensionBox()];
function done() {
  return [h('p', { className: 'sum good' }, drawing('check'), h('span', { textContent: 'Your pad is ready.' })),
    note(paired ? 'The iPad is connected. Tap a tile and watch this PC.' : 'Whenever you are ready, open Health here and choose Pair an iPad.'),
    note(`Click any tile to change it, or drag it somewhere else. Changes reach the iPad by themselves. The theme is ${themeName(S.layout, S.layout.theme)}.`)];
}

export function leaveSetup() {
  turn++;
  clearTimeout(timer);
  S.preview = null;
  S.view = 'layout';
  if (location.hash === '#setup') history.replaceState(null, '', location.pathname);
  S.render(true);
}
async function quit() {
  // Someone who skips setup on day one should not be asked again: keep the starting layout as theirs.
  if (S.status?.firstRun && !dirty() && await save(true)) await loadStatus();
  leaveSetup();
}
async function next() {
  if (busy) return;
  if (step === BUILD) {
    busy = true;
    const made = await build();
    busy = false;
    if (!made) return S.render(true);
    const before = own();
    turn++;
    S.preview = null;
    replace(made);
    toast('Your new pad is saved', false, before ? undo : null);
    for (let i = 0; i < 30 && dirty(); i++) await new Promise((r) => setTimeout(r, 100));
    if (!before && !dirty()) await save(true);       // also when the first layout happens to be the same
    loadStatus();
  }
  if (step === STEPS.length - 1) return leaveSetup();
  step++;
  S.render(true);
  if (step < SEEN) preview();
  document.querySelector('#panel h2')?.focus();
}
function back() { step--; S.render(true); if (step < SEEN) preview(); }

export function setupPanel() {
  const [name, body] = STEPS[step], title = { Welcome: 'Welcome to DPAD', Screen: 'Which iPad do you have?', Apps: 'Which apps do you use?', Music: 'Where do you play music?', Pages: 'Which pages would help?', Theme: 'Pick a look', City: 'Where are you?', iPad: 'Pair your iPad', Browser: 'Browser tabs, if you like', Done: 'All set' }[name];
  const last = step === STEPS.length - 1, forward = button(step === 0 ? 'Start' : last ? 'Open the editor' : step === BUILD ? 'Save my pad' : 'Next', next, 'primary');
  return [h('div', { className: 'progress', aria: { role: 'progressbar', valuemin: '1', valuemax: String(STEPS.length), valuenow: String(step + 1), label: `Step ${step + 1} of ${STEPS.length}` } }, ...STEPS.map((_, i) => h('i', { className: i <= step ? 'on' : '' }))),
    h('h2', { textContent: title, tabIndex: -1 }), failed ? note(`The preview could not be made: ${failed}`, 'warn') : null, ...body(),
    h('div', { className: 'line end foot' }, step && step !== SEEN && !last ? button('Back', back) : null, last || step === SEEN || step > SEEN ? null : button(step === 0 && own() ? 'Keep my layout' : 'Leave setup', quit, 'quiet'), forward)];
}
