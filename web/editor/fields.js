// Forms for actions, built from the host's JSON schemas, so a new action needs no editor change. Common arguments get friendlier controls.
import { button, check, field, group, h, iconButton, line, note, number, select, text, cap } from './ui.js';
import { S, edit, spec } from './store.js';
import { clone } from './model.js';
import { pickAction, pickApp, pickProgram, programName, refOf } from './pickers.js';

// ---------------------------------------------------------------- shortcuts
// What a browser calls a key -> our name for it.
export const CODES = {
  Enter: 'enter', NumpadEnter: 'enter', Escape: 'esc', Tab: 'tab', Space: 'space', Backspace: 'backspace', Delete: 'delete',
  Insert: 'insert', Home: 'home', End: 'end', PageUp: 'pageup', PageDown: 'pagedown', ArrowLeft: 'left', ArrowUp: 'up',
  ArrowRight: 'right', ArrowDown: 'down', PrintScreen: 'printscreen', Pause: 'pause', CapsLock: 'capslock',
  NumLock: 'numlock', ScrollLock: 'scrolllock', ContextMenu: 'menu', AudioVolumeUp: 'volumeup',
  AudioVolumeDown: 'volumedown', AudioVolumeMute: 'volumemute', MediaPlayPause: 'playpause',
  MediaTrackNext: 'nexttrack', MediaTrackPrevious: 'prevtrack', Equal: 'plus', Minus: 'minus', Comma: 'comma',
  Period: 'period', Semicolon: 'semicolon', Slash: 'slash', Backquote: 'backtick', BracketLeft: 'lbracket',
  Backslash: 'backslash', BracketRight: 'rbracket', Quote: 'quote', NumpadAdd: 'numadd', NumpadSubtract: 'numsub',
  NumpadMultiply: 'nummul', NumpadDivide: 'numdiv', NumpadDecimal: 'numdecimal',
};
const range = (n, f) => Array.from({ length: n }, (_, i) => f(i));
export const KEYS = [...'abcdefghijklmnopqrstuvwxyz0123456789', ...range(24, (i) => `f${i + 1}`), ...new Set(Object.values(CODES)), ...range(10, (i) => `num${i}`), 'win', 'ctrl', 'shift', 'alt'];
const MODS = ['ctrl', 'shift', 'alt', 'win'], MOD_KEYS = { Control: 'ctrl', Shift: 'shift', Alt: 'alt', Meta: 'win' };
const NICE = { esc: 'Esc', pageup: 'Page up', pagedown: 'Page down', left: 'Left arrow', right: 'Right arrow', up: 'Up arrow', down: 'Down arrow', printscreen: 'Print screen', capslock: 'Caps lock',
  numlock: 'Num lock', scrolllock: 'Scroll lock', menu: 'Menu key', volumeup: 'Volume up', volumedown: 'Volume down', volumemute: 'Mute', playpause: 'Play or pause', nexttrack: 'Next track', prevtrack: 'Previous track',
  plus: '+ =', minus: '-', comma: ',', period: '.', semicolon: ';', slash: '/', backtick: '`', lbracket: '[', rbracket: ']', backslash: '\\', quote: "'", numadd: 'Number pad +', numsub: 'Number pad -', nummul: 'Number pad *', numdiv: 'Number pad /', numdecimal: 'Number pad .' };
export const niceKey = (k) => NICE[k] || (/^num\d$/.test(k) ? 'Number pad ' + k[3] : cap(k));
export const niceKeys = (keys) => (keys || '').split('+').filter(Boolean).map(niceKey).join(' + ');
export function keyName(code) {
  let m;
  if ((m = /^Key([A-Z])$/.exec(code))) return m[1].toLowerCase();
  if ((m = /^Digit(\d)$/.exec(code))) return m[1];
  if ((m = /^Numpad(\d)$/.exec(code))) return 'num' + m[1];
  if ((m = /^F(\d{1,2})$/.exec(code))) return 'f' + m[1];
  return CODES[code] || null;
}

// Listens until a whole combination is pressed. Returns a function that stops listening.
export function record(done) {
  let held = [];
  const mods = (e) => [e.ctrlKey && 'ctrl', e.shiftKey && 'shift', e.altKey && 'alt', e.metaKey && 'win'].filter(Boolean);
  const down = (e) => {
    e.preventDefault();
    e.stopImmediatePropagation();
    if (MOD_KEYS[e.key]) { held = mods(e); return; }
    const k = keyName(e.code);
    if (k) finish([...mods(e), k].join('+'));
  };
  const up = (e) => {
    e.preventDefault();
    e.stopImmediatePropagation();
    if (e.code === 'PrintScreen') finish([...mods(e), 'printscreen'].join('+'));   // Windows sends no keydown
    else if (MOD_KEYS[e.key] && held.length) finish(held.join('+'));               // a modifier on its own
  };
  const stop = () => { removeEventListener('keydown', down, true); removeEventListener('keyup', up, true); };
  const finish = (keys) => { stop(); done(keys); };
  addEventListener('keydown', down, true);
  addEventListener('keyup', up, true);
  return stop;
}

function shortcutField(label, get, set, loc) {
  const say = h('output', { className: 'keys' });
  const boxes = MODS.map((m) => { const c = h('input', { type: 'checkbox' }); c.onchange = build; return [m, c]; });
  const key = select([['', 'Choose a key'], ...KEYS.filter((k) => !MODS.includes(k)).map((k) => [k, niceKey(k)])], '', build);
  function build() { put([...boxes.filter(([, c]) => c.checked).map(([m]) => m), key.value].filter(Boolean).join('+')); }
  function show(keys) {
    const parts = (keys || '').split('+').filter(Boolean), last = parts.at(-1);
    for (const [m, c] of boxes) c.checked = parts.includes(m);
    key.value = parts.length && !MODS.includes(last) ? last : '';
    say.textContent = niceKeys(keys) || 'No keys yet';
  }
  const put = (keys) => { set(keys); show(keys); };
  let stop = null;
  const rec = button('Record', () => {
    if (stop) return end();
    rec.textContent = 'Press the keys now';
    rec.classList.add('recording');
    stop = record((keys) => { end(); put(keys); });
  }, 'primary');
  const end = () => { stop?.(); stop = null; rec.textContent = 'Record'; rec.classList.remove('recording'); };
  rec.onblur = end;
  show(get());
  return group(label, [line(say, rec), h('div', { className: 'line mods' }, ...boxes.map(([m, c]) => h('label', {}, c, h('span', { textContent: niceKey(m) }))), Object.assign(key, { ariaLabel: 'Key' }))],
    { loc, hint: 'Windows and the browser keep some keys for themselves, such as Ctrl+W, Ctrl+T, Alt+Tab or Win+D, so Record may miss them. Tick and choose those by hand.' });
}

// ---------------------------------------------------------------- what to open
const KINDS_OF_REF = [['app', 'An installed app'], ['path', 'A file, folder or program'], ['url', 'A website or link']];
export function appRefFields(ref, loc, onPick = () => {}) {
  const put = (k, v, rebuild = false) => edit(() => { ref[k] = v; }, { key: rebuild ? null : loc + '.' + k, rebuild });
  const kind = field('Open', select(KINDS_OF_REF, ref.kind, (v) => edit(() => { Object.assign(ref, { kind: v, target: '', args: [], match: null }); }, { rebuild: true })), { loc: loc + '.kind' });
  const out = [kind];
  if (ref.kind === 'app') {
    out.push(group('App', [line(h('span', { className: 'grow cut', textContent: ref.target ? ref.match ? programName(ref.match) : ref.target : 'None yet' }),
      button(ref.target ? 'Change' : 'Choose an app', () => pickApp((app) => edit(() => { Object.assign(ref, refOf(app)); onPick(app); }, { rebuild: true })), ref.target ? '' : 'primary'))], { loc: loc + '.target' }));
  } else {
    out.push(text(ref.kind === 'url' ? 'Link' : 'Full path', ref.target, (v) => put('target', v.trim().replace(/^"(.*)"$/, '$1')), { loc: loc + '.target', maxLength: 1000, spellcheck: false,
      placeholder: ref.kind === 'url' ? 'https://example.com' : 'C:\\Users\\Public\\Documents',
      hint: ref.kind === 'url' ? 'Links of apps work too, such as spotify: or ms-settings:' : 'In File Explorer, right-click the file or folder and choose Copy as path, then paste it here.' }));
  }
  if (ref.kind === 'path' && /\.exe$/i.test(ref.target)) {
    out.push(text('Extra arguments, one per line', (ref.args || []).join('\n'), (v) => put('args', v.split('\n').filter(Boolean)), { area: true, loc: loc + '.args' }));
  }
  if (ref.kind !== 'url') out.push(programField('Go to its window if it is already open', () => ref.match, (v) => put('match', v), loc + '.match', true));
  return out;
}
export function programField(label, get, set, loc, clearable = false) {
  const now = h('span', { className: 'grow cut' }), clear = iconButton('x', 'Clear', () => { set(null); show(); });
  const show = () => { const v = get(); now.textContent = v ? `${programName(v)} (${v})` : clearable ? 'Not set' : 'None yet'; clear.hidden = !clearable || !v; };
  show();
  return group(label, [line(now, button('Choose', () => pickProgram((exe) => { set(exe); show(); })), clear)], { loc });
}

// ---------------------------------------------------------------- schema forms
const deref = (s, defs) => (s.$ref ? { ...defs[s.$ref.split('/').pop()], ...(s.description && { description: s.description }) } : s);
const nullable = (s) => s.anyOf?.length === 2 && s.anyOf.some((x) => x.type === 'null');
const inner = (s, defs) => deref({ ...s.anyOf.find((x) => x.type !== 'null') }, defs);
const LABELS = { keys: 'Keys', focus: 'Switch to an app first', text: 'Text to type', step: 'Change per press', seconds: 'Seconds (less than 0 goes back)', browser: 'Browser', index: 'Tab number (9 is the last)', device: 'Device', delayMs: 'Wait before this step (thousandths of a second)', match: 'App' };
const VALUES = { auto: 'The one in use', chrome: 'Chrome', brave: 'Brave', edge: 'Edge', firefox: 'Firefox', opera: 'Opera', vivaldi: 'Vivaldi', chromium: 'Another Chromium browser' };
const words = (k) => LABELS[k] || cap(k.replace(/([a-z])([A-Z])/g, '$1 $2').toLowerCase());

// The starting value of an object schema: defaults, and an empty value for what must still be filled in.
export function defaults(schema, defs = schema.$defs || {}) {
  const out = {};
  for (const [k, raw] of Object.entries(schema.properties || {})) {
    const s = deref(raw, defs);
    if ('default' in s) out[k] = clone(s.default);
    else if (s.type === 'array') out[k] = [];
    else if (nullable(s)) out[k] = null;
    else if (s.type === 'string') out[k] = s.enum ? s.enum[0] : '';
  }
  return out;
}
export const newAction = (a) => ({ id: a.id, args: defaults(a.args) });

function objectFields(schema, obj, defs, loc, onPick) {
  if (schema.title === 'AppRef') return appRefFields(obj, loc, onPick);
  return Object.entries(schema.properties || {}).map(([k, raw]) => oneField(k, deref(raw, defs), obj, defs, `${loc}.${k}`));
}

function oneField(k, s, obj, defs, loc) {
  const label = words(k), set = (v, rebuild = false) => edit(() => { obj[k] = v; }, { key: rebuild ? null : loc, rebuild });
  if (s.title === 'ActionRef') return h('div', {}, ...actionFields(obj[k], loc, { exclude: ['macro.run', 'key.hold'] }));
  if (k === 'steps') return stepsField(s, obj[k], defs, loc);
  if (k === 'match' && !nullable(s)) return programField(label, () => obj[k], (v) => set(v || ''), loc);
  if (s.format === 'shortcut') return shortcutField(label, () => obj[k], (v) => set(v), loc);
  if (nullable(s)) {
    const t = inner(s, defs);
    if (t.type === 'object') {
      return h('div', { className: 'stack' }, check(label, obj[k], (on) => set(on ? defaults(t, defs) : null, true)),
        obj[k] ? h('div', { className: 'group stack' }, ...objectFields(t, obj[k], defs, loc)) : null);
    }
    return text(label, obj[k], (v) => set(v || null), { loc, maxLength: t.maxLength || 1000 });
  }
  if (s.enum) return field(label, select(s.enum.map((v) => [v, VALUES[v] || cap(v)]), obj[k], (v) => set(v)), { loc });
  if (s.type === 'boolean') return check(label, obj[k], (v) => set(v), { loc });
  if (k === 'step') return number(label + ' (%)', obj[k] === null || obj[k] === undefined ? '' : Math.round(obj[k] * 1000) / 10, (v) => set(v === null ? null : v / 100), { loc, min: 1, max: 25, step: 1 });
  if (s.type === 'number' || s.type === 'integer') return number(label, obj[k], (v) => set(v), { loc, step: s.type === 'integer' ? 1 : 'any', min: s.minimum ?? '', max: s.maximum ?? '' });
  if (k === 'device') {       // device IDs are unreadable, so names are offered
    const now = obj[k] ?? '', list = (S.state['audio.devices'] || s.options || []).map((o) => [o.id, o.name]);
    if (!list.some(([v]) => v === now)) list.unshift([now, now ? 'A device that is not connected' : 'Choose a device']);
    return field(label, select(list, now, (v) => set(v)), { loc });
  }
  if (s.type === 'array') return text(label + ', one per line', (obj[k] || []).join('\n'), (v) => set(v.split('\n').filter(Boolean)), { loc, area: true });
  return text(label, obj[k], (v) => set(v), { loc, area: s.format === 'multiline', maxLength: s.maxLength || 5000 });
}

function stepsField(s, list, defs, loc) {
  const item = deref(s.items, defs), redo = (fn) => edit(fn, { rebuild: true });
  const add = button('Add a step', () => pickAction(null, (a) => redo(() => { list.push({ ...defaults(item, defs), action: newAction(a) }); }), ['macro.run', 'key.hold']), 'primary');
  add.disabled = list.length >= (s.maxItems || 20);
  return group('Steps, run from top to bottom', [...list.map((step, i) => {
    const up = iconButton('arrow-up', `Move step ${i + 1} up`, () => redo(() => { list.splice(i - 1, 0, ...list.splice(i, 1)); }));
    const down = iconButton('arrow-down', `Move step ${i + 1} down`, () => redo(() => { list.splice(i + 1, 0, ...list.splice(i, 1)); }));
    up.disabled = !i;
    down.disabled = i === list.length - 1;
    return h('div', { className: 'group stack' }, line(h('strong', { className: 'grow', textContent: `Step ${i + 1}` }), up, down, iconButton('x', `Remove step ${i + 1}`, () => redo(() => { list.splice(i, 1); }))),
      ...actionFields(step.action, `${loc}.${i}.action`, { exclude: ['macro.run', 'key.hold'] }),
      number(LABELS.delayMs, step.delayMs, (v) => edit(() => { step.delayMs = v; }, { key: `${loc}.${i}.delayMs` }), { loc: `${loc}.${i}.delayMs`, min: 0, max: 10000, step: 50 }));
  }), list.length ? null : note('No steps yet.'), add], { loc });
}

// The action itself and a control for each of its arguments. onPick(old, next) runs inside the edit; onApp(app) too.
export function actionFields(ref, loc, { exclude = [], onPick, onApp } = {}) {
  const now = spec(ref.id);
  const change = () => pickAction(ref.id, (next) => edit(() => { onPick?.(now, next); Object.assign(ref, newAction(next)); }, { rebuild: true }), exclude);
  return [group('Action', [line(h('strong', { className: 'grow', textContent: now?.title || ref.id }), button('Change', change))], { loc }),
    ...(now ? objectFields(now.args, ref.args, now.args.$defs || {}, loc + '.args', onApp) : [])];
}
