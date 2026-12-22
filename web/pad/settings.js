// The Settings tile: theme, display, night light, tile icons, trackpad feel. The PC saves every choice in the layout.
import { el, box, ic, key, bar, named, showLogo, KINDS } from './tiles.js';
import { ICONS } from './icons.js';
import { THEMES, applyTheme } from './theme.js';

const NIGHT = { mode: 'sunset', warmth: 0.5 };
const DEFAULTS = { speed: 1, scroll: 1, smooth: 0.5 };
export const INTERFACE = { nav: 'top', navIcons: false, textScale: 1, gap: 8, animations: true, clickSound: false, swipe: true };
const EMOJI = '🏠 ⭐ ❤️ 🔥 🎵 🎧 🎬 🎮 📷 📁 📝 📅 ✉️ 💬 📞 🌐 🛒 📚 💼 💻 🖨️ ⚙️ 🔒 💡 ☕ 🌙 ☀️ 🚀 🎨 🐱 🐶 🌱'.split(' ');
const memory = { section: 'themes', page: null, tile: null };    // survives the redraw after an icon changes
const percent = (v) => Math.round(v * 100) + '%';

export function mountSettings(def, ctx) {
  const area = el('div', 'area'), menu = el('div', 'menu');
  const node = box('tile se', box('body', menu, area));
  const SECTIONS = {
    themes: ['palette', 'Theme', themes], display: ['layers', 'Display', display], night: ['moon', 'Night light', night],
    icons: ['star', 'Icons', icons], trackpad: ['trackpad', 'Trackpad', trackpad],
  };
  const buttons = Object.keys(SECTIONS).map((id) => {
    const b = key(ctx, SECTIONS[id][0], SECTIONS[id][1], () => { memory.section = id; memory.tile = null; draw(); });
    b.dataset.id = id;
    return b;
  });
  menu.append(...buttons);
  let inner = null, owned = '';       // inner: the try-out trackpad. owned: the user's themes that are drawn

  function draw() {
    if (inner) inner.reset();
    inner = null;
    for (const b of buttons) b.classList.toggle('on', b.dataset.id === memory.section);
    area.replaceChildren(...SECTIONS[memory.section][2]());
  }

  // A line with a bar. value and set speak the setting's own numbers; toBar and from translate to 0..1.
  function line(label, note, value, toBar, from, text, set, done) {
    const shown = el('b', '', text(value));
    const b = bar(ctx, () => {}, (v) => { const now = from(v); shown.textContent = text(now); set(now); }, done);
    named(b.node, label);
    b.set(toBar(value));
    return box('line', box('row', el('strong', 'grow', label), shown), b.node, note ? el('div', 'sub', note) : '');
  }
  // A line with a few buttons, one of them on.
  function choice(label, note, options, value, set) {
    const all = options.map(([id, name]) => {
      const b = key(ctx, '', name, () => { set(id); mark(id); });
      b.dataset.id = String(id);
      return b;
    });
    const mark = (id) => all.forEach((b) => { const on = b.dataset.id === String(id); b.classList.toggle('on', on); b.setAttribute('aria-pressed', String(on)); });
    mark(value);
    return box('pair', box('grow', el('strong', '', label), note ? el('div', 'sub', note) : ''), box('row', ...all));
  }

  function themes() {
    const layout = ctx.layout(), own = (layout && layout.customThemes) || [], cards = el('div', 'cards scroll');
    owned = JSON.stringify(own);
    const card = (id, name, mood) => {
      const look = box('look', box('chip', el('i'), el('i'), el('i')), el('b', '', name));
      applyTheme({ theme: id, customThemes: own }, look);
      const b = box('card', look, el('span', 'sub cut', mood));
      b.classList.toggle('on', layout?.theme === id);
      b.dataset.id = id;
      b.setAttribute('role', 'button');
      named(b, `${name} theme`);
      return ctx.hit(b, { up: () => ctx.op('settings.theme', { theme: id }) });
    };
    cards.append(...own.map((t) => card(t.id, t.name, 'Your own')), ...Object.keys(THEMES).map((id) => card(id, ...THEMES[id])));
    return [el('div', 'sub', 'Tap one to change the whole pad. You can make your own in the editor on the PC.'), cards];
  }

  function display() {
    const now = { ...INTERFACE, ...ctx.layout()?.interface };
    const save = () => ctx.op('settings.interface', now);
    const put = (k) => (v) => { now[k] = v; save(); }, onOff = [[true, 'On'], [false, 'Off']];
    return [box('lines scroll',
      choice('Page bar', '', [['top', 'Top'], ['bottom', 'Bottom']], now.nav, put('nav')),
      choice('Icons in the page bar', 'Pages get their icons in the editor.', onOff, now.navIcons, put('navIcons')),
      line('Text size', '', now.textScale, (v) => (v - 0.8) / 0.7, (v) => Math.round((0.8 + v * 0.7) * 20) / 20, percent, (v) => { now.textScale = v; }, save),
      line('Space between tiles', '', now.gap, (v) => v / 20, (v) => Math.round(v * 20), (v) => v + ' px', (v) => { now.gap = v; }, save),
      choice('Swipe to change page', 'The page bar always works.', onOff, now.swipe, put('swipe')),
      choice('Animations', '', onOff, now.animations, put('animations')),
      choice('Click sound', 'Silent when the iPad is muted.', onOff, now.clickSound, put('clickSound')))];
  }

  const clock = (ms) => new Date(ms).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
  const about = el('div', 'now');
  function when() {
    const n = ctx.state()['night.now'];
    about.textContent = !n || !n.sunset || !n.sunrise ? '' : `${n.level ? 'Night now' : 'Next night'}: ${clock(n.sunset)} to ${clock(n.sunrise)}` +
      (n.place ? `, for ${n.place}.` : '. These are usual times. Set your city in the editor on the PC to follow the real sunset.');
  }

  function night() {
    const now = { ...NIGHT, ...ctx.layout()?.night };
    const save = () => ctx.op('settings.night', now);
    when();
    return [box('lines scroll',
      choice('Night light', 'Warms this screen in the evening, like Night light on Windows.', [['off', 'Off'], ['sunset', 'Sunset to sunrise'], ['on', 'Always']], now.mode, (v) => { now.mode = v; save(); }),
      about,
      line('Warmth', 'Slide to preview it for a moment, even by day.', now.warmth, (v) => v, (v) => Math.max(0.1, Math.round(v * 20) / 20), percent, (v) => { now.warmth = v; ctx.tint(v); }, save))];
  }

  const pages = () => (ctx.layout()?.pages || []).map((p) => ({ ...p, tiles: p.tiles.filter((t) => ['button', 'folder', 'slider'].includes(t.kind)) })).filter((p) => p.tiles.length);
  const face = (t) => { const s = ic(t.icon || { folder: 'folder', slider: 'sliders' }[t.kind] || 'app'); if (t.logo) showLogo(ctx, t.logoUrl || '/logo/' + t.logo, s); return s; };

  function icons() {
    const all = pages(), page = all.find((p) => p.id === memory.page) || all[0];
    const tile = page?.tiles.find((t) => t.id === memory.tile);
    if (!page) return [el('div', 'sub', 'There are no buttons yet. Add some in the editor on the PC.')];
    if (tile) return picker(tile);
    const chips = box('chips', ...all.map((p) => key(ctx, '', p.name, () => { memory.page = p.id; draw(); }, p === page ? 'on' : '')));
    const grid = el('div', 'faces scroll');
    for (const t of page.tiles) {
      const b = box('face', face(t), el('span', 'name', t.label || 'No name'));
      b.classList.toggle('custom', !!t.custom);
      b.setAttribute('role', 'button');
      grid.append(ctx.hit(b, { up: () => { memory.page = page.id; memory.tile = t.id; draw(); } }));
    }
    return [chips, el('div', 'sub', 'Tap a button to change its icon. A dashed edge means you changed it.'), grid];
  }

  function picker(tile) {
    const pick = (icon) => ctx.op('settings.icon', { tile: tile.id, icon });     // stays here, to try several
    const back = key(ctx, 'arrow-left', 'Back', () => { memory.tile = null; draw(); });
    const reset = key(ctx, 'undo', 'Original icon', () => pick(null));
    reset.classList.toggle('off', !tile.custom);
    const grid = el('div', 'faces small scroll');
    // The user's own pictures: those the layout already uses somewhere.
    const mine = [...new Set([].concat(...(ctx.layout()?.pages || []).map((p) => [p.icon, ...p.tiles.map((t) => t.icon)])).filter((i) => i && i.startsWith('asset:')))];
    for (const name of [...mine, ...Object.keys(ICONS), ...EMOJI.map((e) => 'emoji:' + e)]) {
      grid.append(named(key(ctx, name, '', () => pick(name), tile.icon === name ? 'on' : ''), name.startsWith('asset:') ? 'Your picture' : name.replace('emoji:', '')));
    }
    return [box('row', back, box('row grow', face(tile), el('strong', 'cut', tile.label || 'No name')), reset), grid];
  }

  function trackpad() {
    const now = { ...DEFAULTS, ...ctx.layout()?.trackpad };
    const save = () => ctx.op('settings.trackpad', now);
    // Speeds run from 0.25x to 3x; equal finger travel is an equal change in feel.
    const toBar = (v) => Math.log(v / 0.25) / Math.log(12), toSpeed = (v) => Math.round(0.25 * Math.pow(12, v) * 100) / 100;
    const times = (v) => v.toFixed(2) + '×', same = (v) => v, step = (v) => Math.round(v * 20) / 20;
    // Without a trackpad in the layout the PC ignores pointer moves, so there is nothing to try.
    const usable = (ctx.layout()?.pages || []).some((p) => p.tiles.some((t) => t.kind === 'trackpad'));
    inner = usable ? KINDS.trackpad({ label: 'Try it here', options: {} }, ctx) : null;
    const reset = key(ctx, 'undo', 'Reset to normal', () => { Object.assign(now, DEFAULTS); save(); draw(); });
    return [box('split', box('lines',
      line('Pointer speed', '', now.speed, toBar, toSpeed, times, (v) => { now.speed = v; }, save),
      line('Scroll speed', 'Two-finger scrolling.', now.scroll, toBar, toSpeed, times, (v) => { now.scroll = v; }, save),
      line('Smoothness', 'Higher glides more; lower reacts sooner.', now.smooth, same, step, percent, (v) => { now.smooth = v; }, save), reset), ...(inner ? [inner.el] : []))];
  }

  return {
    el: node,
    keys: ['night.now'],
    fit(w, h) { node.classList.toggle('low', h < 420); },
    update() { if (!area.firstChild) draw(); when(); },
    // Called when only the theme or other settings changed. Bars and buttons already show what the finger left there.
    setup() {
      const layout = ctx.layout();
      if (memory.section === 'themes' && owned !== JSON.stringify(layout.customThemes || [])) return draw();
      for (const c of area.querySelectorAll('.card')) c.classList.toggle('on', c.dataset.id === layout.theme);
    },
    reset() { if (inner) inner.reset(); },
  };
}
