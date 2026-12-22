// The on-screen keyboard. Keys act on touch, like real ones. The host sends them to the window in front and never logs them.
//
// Which key a drawn letter sends. The host presses Windows virtual keys, and those belong to the PC's own keyboard layout, not to
// a place on the keyboard: "z" types z on a German PC and on an American one. So a letter always sends the key of its own name, and
// QWERTZ and AZERTY only draw it somewhere else. Digits work the same way. Signs do not: the key called "semicolon" types ö-row
// signs in Germany and $ in France. The tables below name, for each layout, the key that types the drawn sign when the PC uses
// that layout. So choose the layout the PC uses; letters stay right either way, only signs would differ.
import { el, box, ic, named } from './tiles.js';

const letters = (s) => s.split('').map((c) => ({ k: c, a: c, b: c.toUpperCase() }));
const sign = (k, a, b) => ({ k, a, b });
const digits = (plain, shifted) => '1234567890'.split('').map((d, i) => ({ k: d, a: plain[i], b: shifted[i], f: 'f' + (i + 1) }));
const again = true;
const LAYOUTS = {
  qwerty: {
    rows: ['qwertyuiop', 'asdfghjkl', 'zxcvbnm'], digits: digits('1234567890', '!@#$%^&*()'),
    top: [sign('minus', '-', '_'), sign('plus', '=', '+')],
    first: [sign('lbracket', '[', '{'), sign('rbracket', ']', '}'), sign('backslash', '\\', '|')],
    second: [sign('semicolon', ';', ':'), sign('quote', "'", '"')],
    third: [sign('comma', ',', '<'), sign('period', '.', '>'), sign('slash', '/', '?')],
    last: [sign('backtick', '`', '~')],
  },
  qwertz: {
    rows: ['qwertzuiop', 'asdfghjkl', 'yxcvbnm'], digits: digits('1234567890', '!"§$%&/()='),
    top: [sign('lbracket', 'ß', '?'), sign('rbracket', '´', '`')],
    first: [sign('semicolon', 'ü', 'Ü'), sign('plus', '+', '*'), sign('slash', '#', "'")],
    second: [sign('backtick', 'ö', 'Ö'), sign('quote', 'ä', 'Ä')],
    third: [sign('comma', ',', ';'), sign('period', '.', ':'), sign('minus', '-', '_')],
    last: [sign('backslash', '^', '°')], iso: [sign('oem102', '<', '>')], altgr: true,
  },
  azerty: {
    rows: ['azertyuiop', 'qsdfghjklm', 'wxcvbn'], digits: digits('&é"\'(-è_çà', '1234567890'),
    top: [sign('lbracket', ')', '°'), sign('plus', '=', '+')],
    first: [sign('rbracket', '^', '¨'), sign('semicolon', '$', '£')],
    second: [sign('backtick', 'ù', '%'), sign('backslash', '*', 'µ')],
    third: [sign('comma', ',', '?'), sign('period', ';', '.'), sign('slash', ':', '/'), sign('oem8', '!', '§')],
    last: [sign('quote', '²', '')], iso: [sign('oem102', '<', '>')], altgr: true,
  },
};
const BACKSPACE = { k: 'backspace', icon: 'backspace', w: 1.6, again }, ENTER = { k: 'enter', a: 'Enter', w: 1.9 }, SPACE = { k: 'space', a: 'Space', w: 5, again };
const arrow = (k) => ({ k, icon: 'arrow-' + k, again });
const mod = (m, a, w) => ({ mod: m, a, w });

function full(l) {
  return [
    [{ k: 'esc', a: 'Esc' }, ...l.digits, { ...l.top[0], f: 'f11' }, { ...l.top[1], f: 'f12' }, BACKSPACE],
    [{ k: 'tab', a: 'Tab', w: 1.4 }, ...letters(l.rows[0]), ...l.first],
    [{ fn: true, a: 'Fn', w: 1.7 }, ...letters(l.rows[1]), ...l.second, ENTER],
    [mod('shift', 'Shift', l.iso ? 1.6 : 2.1), ...(l.iso || []), ...letters(l.rows[2]), ...l.third, arrow('up'), { k: 'delete', a: 'Del', w: 1.5, again }],
    [mod('ctrl', 'Ctrl', 1.4), mod('win', 'Win', 1.3), mod('alt', 'Alt', 1.3), SPACE, ...(l.altgr ? [mod('altgr', 'AltGr', 1.4)] : []), ...l.last,
      arrow('left'), arrow('down'), arrow('right')],
  ];
}
// For phones and narrow tiles: ten keys in a row, and the signs behind a button.
function small(l, signs) {
  const row = signs ? [...l.top, ...l.first, ...l.second, ...l.last, ...l.third.slice(2), ...(l.iso || [])] : l.digits;
  return [
    [{ k: 'esc', a: 'Esc' }, { k: 'tab', a: 'Tab' }, { fn: true, a: 'Fn' }, { k: 'delete', a: 'Del', again }, arrow('left'), arrow('up'), arrow('down'), arrow('right')],
    row, letters(l.rows[0]), letters(l.rows[1]),
    [{ ...mod('shift', 'Shift', 1.6), icon: 'arrow-up' }, ...letters(l.rows[2]), BACKSPACE],
    [{ signs: true, a: signs ? '123' : '#+=', w: 1.3 }, mod('ctrl', 'Ctrl', 1.2), mod('win', 'Win', 1.2), mod('alt', 'Alt', 1.2), { ...SPACE, a: '', w: 2.4 }, l.third[0], l.third[1], { ...ENTER, w: 1.6 }],
  ];
}
const HOLD = 420, EVERY = 60;       // ms before a held key repeats, and between repeats

export function mountKeyboard(def, ctx) {
  const layout = LAYOUTS[def.options.layout] || LAYOUTS.qwerty;
  const mods = new Map();           // name -> 'once' (next key only) or 'lock' (until tapped again)
  const timers = new Set(), body = box('body'), node = box('tile kb noswipe', body);
  let faces = [], fn = false, signs = false, narrow = null;

  function paint() {
    const shift = mods.has('shift');
    for (const { b, d, text } of faces) {
      if (text) text.textContent = fn && d.f ? d.f.toUpperCase() : shift && d.b ? d.b : d.a;
      const state = d.fn ? (fn ? 'lock' : '') : mods.get(d.mod) || '';
      b.classList.toggle('on', !!state);
      b.classList.toggle('lock', state === 'lock');
      if (d.mod || d.fn) b.setAttribute('aria-pressed', String(!!state));
    }
  }
  // Windows reads Ctrl+Alt as AltGr.
  function held() {
    const out = [...mods.keys()].filter((m) => m !== 'altgr');
    if (mods.has('altgr')) for (const m of ['ctrl', 'alt']) if (!out.includes(m)) out.push(m);
    return out;
  }
  const send = (key) => ctx.op('keyboard.key', { key, mods: held() });
  function press(d) {
    if (d.signs) { signs = !signs; return; }
    if (d.fn) { fn = !fn; return paint(); }
    if (d.mod) {
      const now = mods.get(d.mod);
      if (d.mod === 'win' && now) { mods.delete('win'); send('win'); }     // twice: the Start menu
      else if (!now) mods.set(d.mod, 'once');
      else if (now === 'once') mods.set(d.mod, 'lock');
      else mods.delete(d.mod);
      return paint();
    }
    send(fn && d.f ? d.f : d.k);
  }
  function used() {
    let changed = false;
    for (const [m, how] of [...mods]) if (how === 'once') { mods.delete(m); changed = true; }
    if (changed) paint();
  }

  function make(d) {
    const b = el('button', 'k'), text = d.icon ? null : el('span', '', d.a);
    b.type = 'button';
    b.append(text || ic(d.icon));
    b.style.flexGrow = d.w || 1;
    named(b, d.signs ? 'Signs or digits' : d.k === 'space' ? 'Space' : d.a || d.k);
    faces.push({ b, d, text });
    let timer = 0;
    const stop = () => { clearTimeout(timer); timers.delete(stop); };
    const repeat = () => { if (ctx.ready()) { press(d); timer = setTimeout(repeat, EVERY); } };
    const lift = () => { stop(); if (d.signs) draw(); else if (!d.mod && !d.fn) used(); };
    return ctx.hit(b, {
      down() { press(d); if (d.again) { timers.add(stop); timer = setTimeout(repeat, HOLD); } },
      up: lift, cancel: lift,
    });
  }
  function draw() {
    for (const stop of [...timers]) stop();
    faces = [];
    body.replaceChildren(...(narrow ? small(layout, signs) : full(layout)).map((r) => box('keys', ...r.map(make))));
    paint();
  }
  return {
    el: node,
    keys: [],
    fit(w) { const n = w < 560; if (n !== narrow) { narrow = n; draw(); } },
    reset() { for (const stop of [...timers]) stop(); if (mods.size || fn) { mods.clear(); fn = false; paint(); } },
  };
}
