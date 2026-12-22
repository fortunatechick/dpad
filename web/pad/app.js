// Socket, screens, pages and touch handling. Tile contents live in tiles.js and its neighbours, positions in place.js, colours in theme.js.
import { makeTile, sizeTile, trouble, el, box, ic, named, key } from './tiles.js';
import { plan, css } from './place.js';
import { applyTheme, applyStyle, auth } from './theme.js';
import { INTERFACE } from './settings.js';

const $ = (id) => document.getElementById(id);
const root = document.documentElement;
// The editor frames this page and lays its handles over it: real state, but its own draft of the layout, and nothing is sent.
const live = location.pathname === '/editor/live';
const store = live ? { get: () => null, set() {}, del() {} } : {        // private browsing on old iPads refuses to store anything
  get(k) { try { return localStorage.getItem('dpad.' + k); } catch { return null; } },
  set(k, v) { try { localStorage.setItem('dpad.' + k, v); } catch { /* works until the page closes */ } },
  del(k) { try { localStorage.removeItem('dpad.' + k); } catch { /* same */ } },
};

let ws = null, ready = false, backoff = 250, retryTimer = 0, seq = 0, skew = 0;
let web = '';                 // version of the web files this page came with
let state = {}, layout = null, layoutText = '', page = 0, tiles = [], parent = 0;   // parent: where a page outside the page bar was opened from
let every = false;            // the editor also shows closed apps, faded and where the layout has them
const held = new Set();      // state keys a finger is on: incoming values are ignored
const waiting = new Map();   // press/op number -> ack callback
let token = store.get('token');
auth.token = () => token;

// ---------------------------------------------------------------- what tiles may use
const ctx = {
  state: () => state,
  now: () => Date.now() + skew,
  ready: () => ready,
  token: () => token,
  art: live ? '/editor/art/' : '/art/',
  held,
  hit: (node, handlers) => { node.classList.add('hit'); hits.set(node, handlers); return node; },
  send,
  press(tile, phase, n, onAck) { if (onAck) waiting.set(n, onAck); if (phase === 'up') lifted(tile, n); send({ t: 'press', tile, phase, n }); },
  nextN: () => ++seq,
  op(op, args = {}, onAck) { const n = ++seq; if (onAck) waiting.set(n, onAck); send({ t: 'op', op, args, n }); },
  layout: () => layout,
  tint,
  local(patch) { Object.assign(state, patch); refresh(Object.keys(patch)); },
  toast,
  goPage: (id) => { byHand(); show(layout.pages.findIndex((p) => p.id === id)); },
};
const look = () => ({ ...INTERFACE, ...(layout && layout.interface) });

// Touch-to-action time: from lifting the finger to the PC's reply that the action ran, so it
// includes the way back. Tap the PC's name to see it. Repeating tiles act on press and are left out.
const lifts = new Map();
const times = (() => { try { return JSON.parse(store.get('times')) || []; } catch { return []; } })();
function lifted(id, n) {
  if (lifts.size > 50) lifts.clear();
  if (tiles.find((t) => t.id === id)?.mode === 'tap') lifts.set(n, performance.now());
}
function landed(m) {
  const at = lifts.get(m.n);
  lifts.delete(m.n);
  if (at === undefined || !m.ok) return;
  times.push(Math.round(performance.now() - at));
  if (times.length > 200) times.shift();
  store.set('times', JSON.stringify(times));
}
function showTimes() {
  const s = [...times].sort((a, b) => a - b), at = (q) => s[Math.min(s.length - 1, Math.floor(q * s.length))];
  toast(s.length ? `Touch to action: median ${at(0.5)} ms, 95% within ${at(0.95)} ms (${s.length} taps)` : 'Tap some tiles first to measure the speed');
}

function send(msg) { if (!live && ready && ws?.readyState === 1) ws.send(JSON.stringify(msg)); }

let toastTimer = 0;
function toast(text) {
  $('toast').textContent = text;
  $('toast').hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { $('toast').hidden = true; }, 3500);
}

// ---------------------------------------------------------------- connection
let heard = 0, probing = false, refused = 0;     // heard: when the PC last said something. refused: hellos in a row it did not understand
function connect() {
  clearTimeout(retryTimer);
  drop();
  if (!token && !live) return showPairing();
  let sock;
  try { sock = ws = new WebSocket(`${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}${live ? '/editor/ws' : '/ws/pad'}`); } catch { return again(); }
  const giveUp = setTimeout(() => { if (!ready) lost(sock); }, 4000);
  sock.onopen = () => live || sock.send(JSON.stringify({ t: 'hello', v: 1, token }));
  sock.onmessage = (e) => {
    if (sock !== ws) return;
    clearTimeout(giveUp);
    heard = performance.now();
    let m;
    try { m = JSON.parse(e.data); } catch { return; }
    try { receive(m); } catch (err) { console.error('Could not show an update', err); }      // the next message may be fine
  };
  sock.onclose = (e) => {
    clearTimeout(giveUp);
    if (sock !== ws) return;
    if (e.code === 4401 && !live) {
      store.del('token');
      token = null;
      drop();
      return showPairing('This iPad is no longer paired with the PC. Enter a new code to pair it again.');
    }
    refused = e.code === 4400 ? refused + 1 : 0;
    lost(sock);
  };
}

let downAt = performance.now();
function drop() {
  const old = ws;
  setReady(false);
  ws = null;
  if (old) old.close();
}
function again() {
  clearTimeout(retryTimer);
  retryTimer = setTimeout(connect, backoff);
  backoff = Math.min(backoff * 2, 3000);
}
function lost(sock) {
  if (sock !== ws) return;
  drop();
  again();
}

// A PC that falls asleep does not close its sockets. When it has been silent for a while, ask it something small.
function probe() {
  const quiet = performance.now() - heard;
  if (live || !ready || probing || document.visibilityState !== 'visible' || quiet < (waiting.size ? 5000 : 15000)) return;
  probing = true;
  const sock = ws;
  let over = false;
  const done = (ok) => {
    if (over) return;
    over = true;
    probing = false;
    if (ok) heard = performance.now(); else lost(sock);
  };
  setTimeout(() => done(false), 4000);
  fetch('/pad/icons-LICENSE.txt', { cache: 'no-store' }).then(() => done(true), () => done(false));
}

function setReady(on) {
  if (!on && ready) { cancelAll(); downAt = performance.now(); }
  ready = on;
  if (!on) { waiting.clear(); tiles.forEach((t) => attempt(t, 'reset')); }
  document.body.classList.toggle('offline', !on);
  $('status').textContent = on ? (state['host.name'] || 'Connected') : 'Offline';
  drawOffline();
}

// What to say while the PC does not answer. The longer it takes, the more help.
let said = '';
function drawOffline() {
  const wait = performance.now() - downAt, away = !ready && $('pair').hidden;
  const what = !away ? '' : refused > 1 ? 'old' : navigator.onLine === false ? 'wifi' : wait > 6000 ? 'gone' : wait > 700 ? 'soon' : '';
  if (what === said) return;
  said = what;
  $('offline').hidden = !what;
  if (!what) return;
  if (!layout) $('main').hidden = false;       // nothing drawn yet: at least say why
  const line = (name, text) => { const p = box('why', el('b', '', name), document.createTextNode(' ' + text)); return p; };
  const card = {
    soon: () => [el('strong', '', layout ? 'Reconnecting' : 'Connecting'), el('span', '', 'Controls are paused until the PC answers.')],
    wifi: () => [el('strong', '', 'This iPad is offline'), el('span', '', 'Turn on Wi-Fi and join the network the PC is on. This page then reconnects by itself.')],
    gone: () => [el('strong', '', 'The PC does not answer'),
      line('Asleep?', 'Wake the PC.'), line('DPAD closed?', 'Open DPAD from the Start menu on the PC.'),
      line('Wrong network?', `The iPad and the PC must be on the same Wi-Fi. This page looks for ${location.hostname}.`),
      el('span', '', 'This page keeps trying and reconnects by itself.'),
      key(ctx, 'reload', 'Try now', () => { backoff = 250; connect(); }, 'on')],
    old: () => [el('strong', '', 'Update needed'), el('span', '', 'DPAD on the PC is a different version from this page.'),
      key(ctx, 'reload', 'Reload', () => location.reload(), 'on')],
  }[what]();
  const last = card[card.length - 1];
  if (last.classList.contains('hit')) hits.get(last).local = true;
  $('offline').replaceChildren(box('card', ...card));
}

function receive(m) {
  if (m.t === 'welcome') {
    if (!live && web && m.web && m.web !== web) return location.reload();      // DPAD was updated: load the new page
    web = m.web || web;
    state = m.state || {};
    skew = (state['host.time'] || Date.now()) - Date.now();
    held.clear();
    backoff = 250;
    refused = 0;
    focused = state['app.focused'];
    setReady(true);
    if (!live) setLayout(m.layout); else if (layout) refresh(null);
  } else if (m.t === 'state') {
    const patch = m.patch || {}, keys = Object.keys(patch).filter((k) => !held.has(k));
    keys.forEach((k) => { state[k] = patch[k]; });
    refresh(keys);
    if (keys.includes('host.name')) $('status').textContent = state['host.name'];
    if (keys.includes('app.focused')) inFront(state['app.focused']);
  } else if (m.t === 'layout') {
    if (live) window.live.changed(); else setLayout(m.layout);
  } else if (m.t === 'ack') {
    const cb = waiting.get(m.n);
    waiting.delete(m.n);
    landed(m);
    if (cb) cb(m);
    if (!m.ok && m.err) toast(m.err);
  }
}

const wake = () => { if (document.visibilityState === 'visible' && $('pair').hidden) { backoff = 250; downAt = performance.now(); connect(); } };
document.addEventListener('visibilitychange', () => (document.visibilityState === 'visible' ? wake() : (cancelAll(), tiles.forEach((t) => attempt(t, 'reset')))));
addEventListener('pageshow', (e) => { if (e.persisted) wake(); });
addEventListener('online', wake);
addEventListener('offline', () => { if (!live) lost(ws); });

// ---------------------------------------------------------------- pages
function setLayout(next) {
  if (!next || !next.pages || !next.pages.length) return;
  // Pages outside the page bar go last, so swiping never lands on them.
  next.pages = [...next.pages.filter((p) => p.nav), ...next.pages.filter((p) => !p.nav)];
  next.pages.forEach((p) => { p.tiles = p.tiles || []; });
  const text = JSON.stringify([next.pages, every]), themes = JSON.stringify([next.theme, next.customThemes]);
  $('main').hidden = false;
  $('pair').hidden = true;
  const current = layout?.pages[page]?.id;
  layout = next;
  if (themes !== setLayout.themes) {
    setLayout.themes = themes;
    applyTheme(layout, root);
    store.set('look', JSON.stringify({ theme: layout.theme, customThemes: (layout.customThemes || []).filter((t) => t.id === layout.theme) }));
    tiles.forEach((t) => t.def.style && applyStyle(t.def.style, t.el));      // readable text depends on the theme
  }
  settle();
  tint();
  if (text === layoutText) { tiles.forEach((t) => attempt(t, 'setup')); drawNav(); place(); return refresh(null); }
  cancelAll();
  layoutText = text;
  tiles = [];
  $('strip').replaceChildren(...layout.pages.map((p, i) => {
    const grid = el('div', 'grid');
    for (const def of p.tiles) {
      const t = build(def);
      t.page = i;
      t.id = def.id;
      t.mode = def.mode;
      t.def = def;
      grid.append(t.el);
      tiles.push(t);
    }
    if (!p.tiles.length) grid.append(box('blank', el('span', 'sub', 'This page is empty. Add tiles in the editor on the PC.')));
    return box('page', grid);
  }));
  drawNav();
  const keep = layout.pages.findIndex((p) => p.id === current);
  show(keep >= 0 ? keep : 0, false);
  place();
  refresh(null);
}

function build(def) {
  try { return makeTile(def, ctx); } catch (e) { console.error('Tile', def.id, e); return trouble(def); }
}
// One failing tile must not take the page with it: it is replaced by a short message.
function attempt(t, what, ...args) {
  const run = typeof what === 'function' ? what : t[what] && (() => t[what](...args));
  if (!run) return;
  try { run(); } catch (e) {
    console.error('Tile', t.id, e);
    const { el: node, keys } = trouble(t.def);
    node.style.cssText = t.el.style.cssText;
    node.hidden = t.el.hidden;
    t.el.replaceWith(node);
    Object.assign(t, { el: node, keys, update: null, tick: null, reset: null, setup: null, fit: null });
  }
}

const still = window.matchMedia ? matchMedia('(prefers-reduced-motion: reduce)') : { matches: false };
function settle() {
  const set = look();
  root.classList.toggle('still', !set.animations || still.matches);
  root.classList.toggle('navdown', set.nav === 'bottom');
  root.style.fontSize = 16 * set.textScale + 'px';
}

let navText = '';
function drawNav() {
  const pages = layout.pages.filter((p) => p.nav), icons = look().navIcons, text = JSON.stringify([icons, pages.map((p) => [p.id, p.name, p.icon])]);
  if (text !== navText) {
    navText = text;
    $('nav').replaceChildren(...pages.map((p, i) => {
      const b = el('button');
      b.type = 'button';
      if (icons && p.icon) b.append(ic(p.icon));
      b.append(el('span', 'cut', p.name));
      return ctx.hit(named(b, p.name), { local: true, up: () => { byHand(); show(i); } });
    }));
    $('nav').classList.add('sideways');
    $('nav').classList.toggle('icons', icons);
    mark();
  }
}
function mark() {
  [...$('nav').children].forEach((b, j) => {
    const cur = j === (layout.pages[page]?.nav ? page : parent);
    b.classList.toggle('cur', cur);
    if (cur) b.setAttribute('aria-current', 'page'); else b.removeAttribute('aria-current');
  });
}

function show(i, glide = true) {
  if (!layout || i < 0 || i >= layout.pages.length) return;
  if (!layout.pages[i].nav && layout.pages[page]?.nav) parent = page;
  if (!layout.pages[i].nav || !layout.pages[page]?.nav) glide = glide && i === page;     // no long slide past every page
  page = i;
  $('strip').classList.toggle('glide', glide);
  $('strip').style.transform = `translateX(${-100 * i}%)`;
  [...$('strip').children].forEach((p, j) => p.setAttribute('aria-hidden', String(j !== i)));
  mark();
  reveal();
  tick();
}

// More pages than fit: the bar scrolls, and the current page stays in sight.
function reveal() {
  const nav = $('nav'), b = nav.querySelector('.cur');
  if (!b || nav.scrollWidth <= nav.clientWidth) return;
  const left = b.offsetLeft - nav.offsetLeft;
  if (left < nav.scrollLeft + 40) nav.scrollLeft = left - 40;
  else if (left + b.offsetWidth > nav.scrollLeft + nav.clientWidth - 40) nav.scrollLeft = left + b.offsetWidth - nav.clientWidth + 40;
}

// Puts every tile in its place for the screen as it is now.
const EDGE = 8;
let flowing = false;
function place() {
  if (!layout || $('main').hidden) return;
  const nav = $('nav'), view = $('view'), { gap, textScale } = look();
  nav.classList.remove('tight');
  if (nav.classList.contains('icons') && nav.scrollWidth > nav.clientWidth + 1) nav.classList.add('tight');      // only the current page keeps its name
  const w = view.clientWidth - 2 * EDGE, h = view.clientHeight - 2 * EDGE;
  if (w <= 0 || h <= 0) return;
  const open = new Set(state['apps.open'] || []);
  layout.pages.forEach((p, i) => {
    const at = plan(p, layout.grid, { w, h }, gap, open, every), wrap = $('strip').children[i];
    if (i === page) flowing = at.flow;
    wrap.classList.toggle('vscroll', at.height !== null);
    wrap.firstChild.style.height = at.height === null ? '100%' : at.height + 'px';
    for (const t of tiles) {
      if (t.page !== i) continue;
      const r = at.at.get(t.id);
      t.el.hidden = !r;
      t.el.classList.toggle('closed', !!t.def.onlyOpen && !open.has(t.id));
      if (!r) continue;
      Object.assign(t.el.style, css(r, at.cols, at.rows, gap));
      const size = [Math.round(r.w * at.cw - gap - 4), Math.round(r.h * at.ch - gap - 4), textScale].join();
      if (t.size !== size) { t.size = size; attempt(t, () => sizeTile(t, r.w * at.cw - gap - 4, r.h * at.ch - gap - 4, textScale)); }
    }
  });
  reveal();
}
let placing = 0;
function replace() {
  if (placing) return;
  placing = requestAnimationFrame(() => { placing = 0; place(); if (live) window.live.moved(); });
}
addEventListener('resize', replace);
addEventListener('orientationchange', () => { replace(); setTimeout(replace, 300); });      // old Safari reports the new size late

// ---------------------------------------------------------------- night light
// A warm tint over everything, from sunset to sunrise. warmth: shown for a moment while the slider moves.
let tintTimer = 0;
function tint(warmth) {
  clearTimeout(tintTimer);
  const set = { mode: 'sunset', warmth: 0.5, ...layout?.night };
  const level = set.mode === 'on' ? 1 : set.mode === 'off' ? 0 : state['night.now']?.level || 0;
  const t = warmth ?? level * set.warmth;
  if (warmth === undefined) store.set('tint', t); else tintTimer = setTimeout(() => tint(), 2500);
  paint(t);
}
const blends = !!(window.CSS && CSS.supports && CSS.supports('mix-blend-mode', 'multiply'));
function paint(t) {
  $('night').hidden = !(t > 0);
  $('night').style.background = blends ? `rgb(255,${Math.round(255 - 105 * t)},${Math.round(255 - 205 * t)})` : `rgba(255,120,20,${Math.round(t * 22) / 100})`;
}

function refresh(keys) {
  if (layout && (!keys || keys.includes('apps.open'))) { place(); if (live) window.live.moved(); }
  if (layout && (!keys || keys.includes('night.now'))) tint();
  for (const t of tiles) if (t.update && (!keys || t.keys.some((k) => keys.includes(k)))) attempt(t, 'update', state);
}

function tick() { for (const t of tiles) if (t.tick && t.page === page) attempt(t, 'tick'); }
setInterval(() => { tick(); follow(); probe(); drawOffline(); }, 250);

// ---------------------------------------------------------------- pages that follow the app in front
// A page with autoOpen shows while one of its apps is in front, and the pad goes back afterwards. Gently: only once the app has
// stayed in front for a moment, never under a finger, and never within 20 seconds of the user choosing a page.
const HANDS_OFF = 20000, SETTLE = 600, FORGET = 8000;
let focused, focusAt = 0, handAt = -HANDS_OFF, autoPage = null, before = null;
function byHand() { handAt = performance.now(); autoPage = before = null; focusAt = 0; }
function inFront(app) { if (app !== focused) { focused = app; focusAt = performance.now(); } }
function follow() {
  if (live || !focusAt || !layout || !ready) return;
  const now = performance.now(), age = now - focusAt;
  if (layout.followApps === false || now - handAt < HANDS_OFF || age > FORGET) { focusAt = 0; return; }
  if (age < SETTLE || fingers.size || active.size || held.size) return;       // busy: look again soon
  focusAt = 0;
  if (!focused) return;       // the desktop: stay here
  const name = String(focused).toLowerCase();
  const here = layout.pages[page].id, next = layout.pages.find((p) => (p.autoOpen || []).some((a) => a.toLowerCase() === name));
  if (next) {
    if (next.id === here) return;
    if (autoPage !== here) before = here;
    autoPage = next.id;
    show(layout.pages.indexOf(next));
  } else if (autoPage && autoPage === here && before) {
    show(layout.pages.findIndex((p) => p.id === before));
    autoPage = before = null;
  }
}

// ---------------------------------------------------------------- click sound
// Safari only allows sound after a touch, so the first touch unlocks it.
let audio = null;
function unlock() {
  if (audio || !look().clickSound) return;
  const Audio = window.AudioContext || window.webkitAudioContext;
  if (!Audio) return;
  try { audio = new Audio(); if (audio.resume) audio.resume(); } catch { audio = null; }
}
function click() {
  if (!audio || !look().clickSound) return;
  try {
    if (audio.state !== 'running' && audio.resume) audio.resume();
    const at = audio.currentTime, tone = audio.createOscillator(), level = audio.createGain();
    tone.type = 'triangle';
    tone.frequency.setValueAtTime(1500, at);
    tone.frequency.exponentialRampToValueAtTime(500, at + 0.025);
    level.gain.setValueAtTime(0.16, at);
    level.gain.exponentialRampToValueAtTime(0.0001, at + 0.035);
    tone.connect(level);
    level.connect(audio.destination);
    tone.start(at);
    tone.stop(at + 0.04);
  } catch { /* a missing click is no problem */ }
}
for (const type of ['touchend', 'pointerup']) document.addEventListener(type, unlock);

// ---------------------------------------------------------------- touch
// Elements registered with ctx.hit act on release; moving off cancels. handlers:
//   { down, up, cancel, hold (start on press), keep (sliding off does not let go), drag: {start, move, end}, local (works offline) }
const hits = new WeakMap();
const active = new Map();    // pointerId -> press
const fingers = new Set();   // every finger on the screen, also on the trackpad
let swipe = null, touchedAt = -1e9;

const lastNav = () => layout.pages.filter((p) => p.nav).length - 1;
const inside = (r, e) => e.clientX >= r.left - 6 && e.clientX <= r.right + 6 && e.clientY >= r.top - 6 && e.clientY <= r.bottom + 6;

function start(p) {
  clearTimeout(p.timer);
  p.timer = 0;
  p.started = true;
  if (p.h.keep) swipe = null;      // held keys, such as push-to-talk: a drifting finger must not turn the page
  if (p.h.down) p.h.down();
}

function end(id, ok) {
  const p = active.get(id);
  if (!p) return;
  active.delete(id);
  p.node.classList.remove('down');
  if (p.h.drag) return p.h.drag.end();
  if (ok) { if (!p.started) start(p); if (p.h.up) p.h.up(); } else { clearTimeout(p.timer); if (p.started && p.h.cancel) p.h.cancel(); }
}

function cancelAll() {
  for (const id of [...active.keys()]) end(id, false);
  if (swipe?.on) show(page);
  swipe = null;
  fingers.clear();
}

document.addEventListener('pointerdown', (e) => {
  fingers.add(e.pointerId);
  touchedAt = performance.now();
  const node = e.target.closest?.('.hit');
  if (!swipe && active.size === 0 && layout && look().swipe && $('view').contains(e.target) && !e.target.closest('.noswipe')) {
    swipe = { id: e.pointerId, x: e.clientX, y: e.clientY, at: e.timeStamp, on: false };
  }
  const h = node && hits.get(node);
  if (!h || (!h.local && !ready) || [...active.values()].some((p) => p.node === node)) return;
  const p = { node, h, x: e.clientX, y: e.clientY, rect: node.getBoundingClientRect(), started: false, timer: 0 };
  active.set(e.pointerId, p);
  if (h.drag) return h.drag.start(e);
  click();
  node.classList.add('down');
  // Keys that act on press wait a moment, so a page swipe starting on them sends nothing.
  if (h.hold) p.timer = setTimeout(() => start(p), 70); else start(p);
});

document.addEventListener('pointermove', (e) => {
  if (swipe && swipe.id === e.pointerId) {
    const dx = e.clientX - swipe.x, dy = e.clientY - swipe.y;
    if (!swipe.on && Math.abs(dx) > 16 && Math.abs(dx) > 1.5 * Math.abs(dy) && [...active.keys()].every((id) => id === swipe.id)) {
      end(e.pointerId, false);
      swipe.on = true;
      $('strip').classList.remove('glide');
    }
    if (swipe.on) {
      const edge = !layout.pages[page].nav || (page === 0 && dx > 0) || (page === lastNav() && dx < 0);
      $('strip').style.transform = `translateX(calc(${-100 * page}% + ${edge ? dx / 3 : dx}px))`;
    }
  }
  const p = active.get(e.pointerId);
  if (!p) return;
  if (p.h.drag) p.h.drag.move(e);
  else if (p.h.keep && p.started) return;
  else if (!inside(p.rect, e) || (p.timer && Math.hypot(e.clientX - p.x, e.clientY - p.y) > 8)) end(e.pointerId, false);
});

function release(e, ok) {
  fingers.delete(e.pointerId);
  touchedAt = performance.now();
  if (swipe && swipe.id === e.pointerId) {
    if (swipe.on) {
      const dx = e.clientX - swipe.x;
      const far = Math.abs(dx) > 90 || Math.abs(dx) / Math.max(1, e.timeStamp - swipe.at) > 0.5;
      const next = !ok || !far ? page : layout.pages[page].nav ? page - Math.sign(dx) : dx > 0 ? parent : page;
      byHand();
      show(next >= 0 && (next <= lastNav() || next === page) ? next : page);
    }
    swipe = null;
  }
  const p = active.get(e.pointerId);
  if (p) end(e.pointerId, ok && (!!p.h.drag || inside(p.rect, e)));
}
document.addEventListener('pointerup', (e) => release(e, true));
document.addEventListener('pointercancel', (e) => release(e, false));

// VoiceOver and keyboards press a button without touching it: a click with no finger before it.
document.addEventListener('click', (e) => {
  const node = e.target.closest?.('.hit'), h = node && hits.get(node);
  if (!h || h.drag || performance.now() - touchedAt < 700 || (!h.local && !ready)) return;
  if (h.down) h.down();
  if (h.up) h.up();
});

// Stop Safari zoom, bounce, callouts and menus.
for (const type of ['gesturestart', 'gesturechange', 'dblclick', 'contextmenu', 'selectstart']) {
  document.addEventListener(type, (e) => e.preventDefault(), { passive: false });
}
document.addEventListener('touchmove', (e) => {
  const list = e.target.closest?.('.scroll,.vscroll,.sideways'), fixed = e.target.closest?.('.noswipe');
  if (!list || (fixed && fixed !== list && list.contains(fixed))) e.preventDefault();       // a slider in a list moves only itself
}, { passive: false });

// ---------------------------------------------------------------- pairing
ctx.hit($('status'), { up: showTimes });
let code = '', pairing = false;
const boxes = Array.from({ length: 6 }, () => el('span'));
$('code').append(...boxes);
for (const row of [['1', '2', '3'], ['4', '5', '6'], ['7', '8', '9'], ['', '0', 'Delete']]) {
  $('keys').append(box('keys', ...row.map((k) => {
    const b = el('button', 'k', k);
    if (!k) b.style.visibility = 'hidden';
    return ctx.hit(b, { local: true, up: () => type(k) });
  })));
}

function showPairing(why = '') {
  clearTimeout(retryTimer);
  cancelAll();
  $('main').hidden = true;
  $('pair').hidden = false;
  $('pairErr').textContent = why;
  code = '';
  draw();
  drawOffline();
}

function draw() { boxes.forEach((b, i) => { b.textContent = code[i] || ''; }); }

async function type(k) {
  if (pairing) return;
  if (k === 'Delete') code = code.slice(0, -1);
  else if (code.length < 6) code += k;
  draw();
  if (code.length < 6) return;
  pairing = true;
  $('pairErr').textContent = '';
  try {
    const r = await fetch('/api/pair', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ code }) });
    const body = await r.json();
    if (r.ok && body.token) {
      token = body.token;
      store.set('token', token);
      $('pair').hidden = true;
      $('main').hidden = false;
      downAt = performance.now();
      connect();
    } else $('pairErr').textContent = (body.err || 'Pairing failed') + (body.triesLeft !== undefined ? ` (${body.triesLeft} tries left)` : '');
  } catch {
    $('pairErr').textContent = 'Cannot reach the PC. Check that it is awake and on the same Wi-Fi, then try again.';
  }
  pairing = false;
  code = '';
  draw();
}

addEventListener('keydown', (e) => {
  if ($('pair').hidden) return;
  if (/^[0-9]$/.test(e.key)) type(e.key); else if (e.key === 'Backspace') type('Delete');
});

if (live) {
  window.live = {
    draw(next, id, all) { every = !!all; setLayout(next); show(Math.max(0, layout.pages.findIndex((p) => p.id === id)), false); },
    tile: (id) => tiles.find((t) => t.id === id)?.el,
    grid: () => $('strip').children[page].firstChild,
    nav: () => layout.pages.filter((p) => p.nav).map((p, i) => [p.id, $('nav').children[i]]),
    flowing: () => flowing,      // this page is rearranged for a tall or small screen, so its tiles are not where the layout has them
    moved() {},         // the editor sets these two
    changed() {},
  };
}
let saved = null;
try { saved = JSON.parse(store.get('look')); } catch { /* the default */ }
applyTheme(saved || { theme: 'graphite' }, root);
paint(Number(store.get('tint')) || 0);     // no bright flash at night before the PC answers
connect();
