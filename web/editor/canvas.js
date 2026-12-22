// The framed pad. Its own page (window.live) draws everything from the real state of this PC; the handles are laid over it.
import { $, h, logoUrl, toast } from './ui.js';
import { S, edit, page, sync } from './store.js';
import { clone, fits, gridOf, inGrid } from './model.js';

// Sizes in CSS pixels, as the browser on each iPad sees them.
export const SCREENS = { standard: ['iPad (9.7 to 11 inch)', 1080, 810], small: ['iPad mini', 1024, 768], large: ['iPad Pro (12.9 inch)', 1366, 1024] };
export const view = { screen: 'standard', upright: false, closed: false };
try { Object.assign(view, JSON.parse(localStorage.getItem('dpad.editor.view'))); } catch { /* first visit */ }
if (!SCREENS[view.screen]) view.screen = 'standard';
const keep = () => localStorage.setItem('dpad.editor.view', JSON.stringify(view));

let live = null, scale = 1;
export const showing = () => S.preview || { layout: S.layout, page: page().id };

function logoOf(t) {
  const a = t.action?.id === 'app.open' && t.action.args;
  return !t.icon && !t.customIcon && a && a.target && a.kind !== 'url' ? { logo: 'x', logoUrl: logoUrl(a.kind, a.target) } : { logo: null };
}
// What the host would send a pad for this draft (public_layout in dpad/contract.py).
export function draft(l) {
  const { settings: s, ...rest } = clone(l);
  return { ...rest, trackpad: s.trackpad, night: ['theme', 'setup'].includes(S.view) ? { ...s.night, mode: 'off' } : s.night,       // colours are chosen by their real look
    interface: s.interface, units: s.units, followApps: s.followApps,
    pages: rest.pages.map((p) => ({ ...p, tiles: p.tiles.map(({ customIcon, repeat, ...t }) => ({ ...t, ...logoOf({ ...t, customIcon }), icon: customIcon || t.icon, custom: customIcon !== null, mode: 'tap',
      action: t.action && { id: t.action.id } })) })) };
}

export function draw() {
  if (!live) return;
  const now = showing(), sent = draft(now.layout);
  if (S.preview) for (const p of sent.pages) if (p.id === now.page) p.nav = true;      // so that the bar names the page on show
  try { live.draw(sent, now.page, view.closed); } catch (e) { console.warn('The framed pad could not draw this', e); }
  place();
}

const over = (node, target) => {
  const r = target.getBoundingClientRect();
  for (const [k, v] of Object.entries({ left: r.x, top: r.y, width: r.width, height: r.height })) node.style[k] = v + 'px';
  return node;
};
export const tileName = (t) => t.label || t.kind;

// Where a cell area is on the framed page. Measured from the grid itself.
function area(r) {
  const g = gridOf(S.layout, page()), box = live.grid().getBoundingClientRect(), gap = S.layout.settings.interface.gap;
  const w = (box.width + gap) / g.cols, he = (box.height + gap) / g.rows;
  return { x: box.x + r.x * w, y: box.y + r.y * he, w: r.w * w - gap, h: r.h * he - gap, cw: w, ch: he };
}
// Open apps can be packed together on the pad, away from their own cells. Then there is no grid to drag on.
function packed(t) {
  const r = live.tile(t.id).getBoundingClientRect(), a = area(t);
  return Math.abs(r.x - a.x) > a.cw / 2 || Math.abs(r.y - a.y) > a.ch / 2 || Math.abs(r.width - a.w) > a.cw / 2 || Math.abs(r.height - a.h) > a.ch / 2;
}

export function place() {
  if (!live || S.busy) return;
  const box = $('over'), focused = box.contains(document.activeElement) ? document.activeElement.dataset.id : null, spot = focused ? [...box.children].indexOf(document.activeElement) : 0;
  if (S.preview) return box.replaceChildren();
  const bad = new Set(S.errors.map((e) => tileOf(e.loc)?.id));
  const slots = page().tiles.filter((t) => { const n = live.tile(t.id); return n && !n.hidden; }).map((t) => {
    const on = S.sel.has(t.id);
    const slot = over(h('div', { className: 'slot' + (on ? ' sel' : '') + (bad.has(t.id) ? ' err' : ''), tabIndex: 0, data: { id: t.id },
      aria: { role: 'button', pressed: String(on), label: `${tileName(t)}, column ${t.x + 1}, row ${t.y + 1}` } }, h('div', { className: 'grip' })), live.tile(t.id));
    slot.onpointerdown = (e) => drag(e, slot, t);
    // Enter selects, Enter again goes to the form; Escape there comes back.
    slot.onkeydown = (e) => {
      if (e.key !== 'Enter' && e.key !== ' ') return;
      e.preventDefault();
      if (on && S.view === 'layout' && S.sel.size === 1 && e.key === 'Enter' && !e.ctrlKey && !e.shiftKey) $('panel').querySelector('input,textarea,select')?.focus(); else choose(t.id, e.ctrlKey || e.shiftKey);
    };
    return slot;
  });
  const nav = live.nav().map(([id, b]) => over(h('div', { className: 'navtab', onclick: () => open(S.layout.pages.findIndex((p) => p.id === id)) }), b));
  box.replaceChildren(...slots, ...nav);
  if (focused) (box.querySelector(`[data-id="${focused}"]`) || slots[Math.min(spot, slots.length - 1)] || $('panel').querySelector('input'))?.focus({ preventScroll: true });      // after a delete: its neighbour
}
export const tileOf = (loc) => { const m = /^pages\.(\d+)\.tiles\.(\d+)/.exec(loc); return m ? S.layout.pages[m[1]]?.tiles[m[2]] : null; };

export function open(i) { S.page = i; S.sel.clear(); S.preview = null; if (S.view === 'packs') S.view = 'layout'; S.render(true); }
export function choose(id, add = false) {
  if (!add) S.sel = new Set([id]); else if (!S.sel.delete(id)) S.sel.add(id);
  S.view = 'layout';
  S.render(true);
}

function drag(e, slot, t) {
  if (e.button) return;
  e.preventDefault();
  slot.focus({ preventScroll: true });
  const add = e.ctrlKey || e.shiftKey || e.metaKey, resize = e.target.classList.contains('grip');
  if (add) return choose(t.id, true);
  const fresh = !S.sel.has(t.id) || S.view !== 'layout';
  if (fresh) { S.sel = new Set([t.id]); S.view = 'layout'; S.render(true); slot = $('over').querySelector(`[data-id="${t.id}"]`); }
  const all = resize ? [t] : page().tiles.filter((x) => S.sel.has(x.id)), rest = page().tiles.filter((x) => !all.includes(x));
  const g = gridOf(S.layout, page()), cell = area(t), from = { x: e.clientX, y: e.clientY };
  const parts = all.map((x) => ({ t: x, slot: $('over').querySelector(`[data-id="${x.id}"]`), node: live.tile(x.id) })).filter((p) => p.slot);
  let next = null, ok = false, moved = false;
  S.busy = true;
  const shape = (dx, dy, x) => (resize ? { x: x.x, y: x.y, w: Math.max(1, Math.min(x.w + dx, g.cols - x.x)), h: Math.max(1, Math.min(x.h + dy, g.rows - x.y)) } : { x: x.x + dx, y: x.y + dy, w: x.w, h: x.h });
  const move = (m) => {
    if (!moved && Math.hypot(m.clientX - from.x, m.clientY - from.y) < 5) return;
    if (!moved && live.flowing?.()) {
      toast(view.upright ? 'Upright, the iPad arranges tiles by itself. Turn off Upright to move them.' : 'On this small screen the iPad arranges tiles by itself.');
      return end({ type: 'cancel' });
    }
    if (!moved && all.some((x) => live.tile(x.id) && packed(x))) {
      view.closed = true;
      toast('Closed apps are shown too now, so you can arrange these. Drag again.');
      return end({ type: 'cancel' });
    }
    moved = true;
    const dx = Math.round((m.clientX - from.x) / scale / cell.cw), dy = Math.round((m.clientY - from.y) / scale / cell.ch);
    next = all.map((x) => shape(dx, dy, x));
    ok = next.every((r) => fits(r, g, rest));
    for (const p of parts) {
      const r = shape(dx, dy, p.t), a = area(r);
      Object.assign(p.slot.style, { left: a.x + 'px', top: a.y + 'px', width: a.w + 'px', height: a.h + 'px' });
      p.slot.classList.toggle('no', !ok);
      if (!resize) p.node.style.transform = `translate(${dx * cell.cw}px,${dy * cell.ch}px)`;
    }
  };
  const end = (u) => {
    S.busy = false;
    removeEventListener('pointermove', move);
    removeEventListener('pointerup', end);
    removeEventListener('pointercancel', end);
    for (const p of parts) p.node.style.transform = '';
    if (u.type === 'pointerup' && moved && ok) edit(() => all.forEach((x, i) => Object.assign(x, next[i])), { rebuild: true });
    else {
      if (u.type === 'pointerup' && moved) toast(next.every((r) => inGrid(r, g)) ? 'Another tile is in the way there.' : 'That is outside the page.');
      if (!fresh && !moved && S.sel.size > 1) S.sel = new Set([t.id]);
      S.render(true);
    }
  };
  addEventListener('pointermove', move);
  addEventListener('pointerup', end);
  addEventListener('pointercancel', end);
}

export function openLive() {
  return new Promise((resolve, reject) => {
    const frame = $('live');
    frame.onload = () => {
      live = frame.contentWindow.live;
      if (!live) return reject(new Error('old host'));
      frame.hidden = false;
      live.moved = place;
      live.changed = sync;
      fit();
      resolve();
    };
    frame.src = '/editor/live';
  });
}

export function fit() {
  const [, w, he] = SCREENS[view.screen], [W, H] = view.upright ? [he, w] : [w, he], box = $('fit'), s = $('screen');
  scale = Math.min((box.clientWidth - 8) / W, (box.clientHeight - 8) / H, 1.5);
  if (!(scale > 0)) return;
  Object.assign(s.style, { width: W + 'px', height: H + 'px', transform: `translate(${Math.max(4, (box.clientWidth - W * scale) / 2)}px, 4px) scale(${scale})` });
  requestAnimationFrame(place);
}
export function setView(patch) { Object.assign(view, patch); keep(); fit(); draw(); setTimeout(place, 120); }

// The colours a built-in theme really has, read from the pad's own styles.
const VARS = { bg: '--bg', tile: '--tile', tile2: '--tile2', line: '--line', text: '--text', dim: '--dim', accent: '--accent', onAccent: '--on-accent', warn: '--warn', bad: '--bad' };
const looks = new Map();
export function look(name) {
  if (looks.has(name)) return looks.get(name);
  const doc = $('live').contentDocument;
  if (!live || !doc?.body) return null;
  const probe = doc.createElement('div');
  probe.dataset.theme = name;
  probe.hidden = true;
  doc.body.append(probe);
  const css = doc.defaultView.getComputedStyle(probe), pen = document.createElement('canvas').getContext('2d');
  const hex = (v) => { pen.fillStyle = '#808080'; pen.fillStyle = v.trim(); return /^#[0-9a-f]{6}$/.test(pen.fillStyle) ? pen.fillStyle : '#808080'; };
  const out = { colours: Object.fromEntries(Object.entries(VARS).map(([k, v]) => [k, hex(css.getPropertyValue(v))])), dark: !css.colorScheme.includes('light'),
    radius: Math.min(40, parseInt(css.getPropertyValue('--r')) || 0) };
  probe.remove();
  looks.set(name, out);
  return out;
}
