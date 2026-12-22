// Every tile kind except tabs. makeTile(def, ctx) -> { el, keys, update?(state), tick?(), reset?() }
import { icon } from './icons.js';
import { picture, applyStyle } from './theme.js';
import { mountTabs } from './tabs.js';
import { mountMusic } from './music.js';
import { mountSettings } from './settings.js';
import { mountDevices } from './devices.js';
import { mountKeyboard } from './keyboard.js';

export function el(tag, cls, text) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text !== undefined) n.textContent = text;
  return n;
}
export function box(cls, ...kids) { const n = el('div', cls); n.append(...kids); return n; }
// An icon by name: one of ICONS, "asset:<id>" for the user's own picture, or "emoji:<one emoji>".
export function ic(name) { const s = el('span', 'ic'); setIcon(s, name); return s; }
export function setIcon(node, name) {
  name = String(name || 'app');
  if (node.dataset.icon === name) return;
  node.dataset.icon = name;
  node.classList.toggle('emoji', name.startsWith('emoji:'));
  if (name.startsWith('emoji:')) { node.textContent = name.slice(6); return; }
  node.innerHTML = icon(name);
  if (name.startsWith('asset:')) {
    node.innerHTML = icon('image');
    picture('/asset/' + name.slice(6)).then((url) => { if (url && node.dataset.icon === name) node.replaceChildren(image(url)); });
  }
}
function image(url) { const img = el('img', 'logo'); img.alt = ''; img.src = url; return img; }

export function key(ctx, iconName, label, up, cls = '') {
  const b = el('button', 'k ' + cls);
  if (iconName) b.append(ic(iconName));
  if (label) b.append(el('span', 'cut', label));
  b.type = 'button';
  return ctx.hit(b, { up });
}
export const named = (b, name) => { b.setAttribute('aria-label', name); return b; };

const clamp = (v) => Math.min(1, Math.max(0, v));
const pct = (v) => Math.round(v * 100) + '%';
export function clock(s) {
  s = Math.max(0, Math.floor(s));
  const h = Math.floor(s / 3600), m = Math.floor(s / 60) % 60, two = (x) => String(x).padStart(2, '0');
  return (h ? h + ':' + two(m) : m) + ':' + two(s % 60);
}

// At most 30 sends a second, and the last value always goes out.
export function throttle(fn) {
  let last = 0, timer = 0, value;
  const flush = () => { timer = 0; last = performance.now(); fn(value); };
  return (v) => {
    value = v;
    if (timer) return;
    const wait = 34 - (performance.now() - last);
    if (wait <= 0) flush(); else timer = setTimeout(flush, wait);
  };
}

// A draggable bar. onChange(value, final) while a finger is on it.
export function bar(ctx, onStart, onChange, onEnd, cls = '') {
  const node = el('div', 'track noswipe ' + cls), fill = el('i');
  node.append(fill);
  node.setAttribute('role', 'slider');
  node.setAttribute('aria-valuemin', 0);
  node.setAttribute('aria-valuemax', 100);
  let dragging = false, value = 0, last = 0, rect, vert = false;
  const paint = (v) => { last = v; node.setAttribute('aria-valuenow', Math.round(v * 100)); fill.style.transform = vert ? `scaleY(${v})` : `scaleX(${v})`; };
  const read = (e) => {
    value = clamp(vert ? (rect.bottom - e.clientY) / rect.height : (e.clientX - rect.left) / rect.width);
    paint(value);
    onChange(value);
  };
  ctx.hit(node, { drag: {
    start(e) { dragging = true; rect = node.getBoundingClientRect(); onStart(); read(e); },
    move: read,
    end() { dragging = false; onEnd(value); },
  } });
  return { node, set(v) { if (!dragging) paint(clamp(v)); }, setVertical(v) { if (v !== vert) { vert = v; node.classList.toggle('vert', v); paint(last); } } };
}

const PILLS = { 'audio.muted': ['Muted', 'Sound on'], 'mic.muted': ['Muted', 'Live'], 'media.playing': ['Playing', 'Paused'] };

// The real logo of an app. The line icon stays until the logo has loaded.
export function showLogo(ctx, src, spot) {
  picture(src).then((url) => { if (url) { spot.replaceChildren(image(url)); delete spot.dataset.icon; } });
}

function button(def, ctx) {
  const node = el('button', 'tile btn');
  const name = el('span', 'name', def.label || ''), pill = el('span', 'pill');
  const mark = ic(def.icon || 'app'), body = box('body', mark, name);
  if (def.logo) showLogo(ctx, def.logoUrl || '/logo/' + def.logo, mark);
  if (def.stateKey) body.append(pill);
  node.append(body);
  named(node, def.label || 'Button');
  let armTimer = 0, failTimer = 0, n = 0;
  const disarm = () => { clearTimeout(armTimer); node.classList.remove('armed'); name.textContent = def.label || ''; };
  const onAck = (m) => {
    disarm();
    if (m.confirm) {
      node.classList.add('armed');
      name.textContent = 'Tap again';
      armTimer = setTimeout(disarm, 3000);
    } else if (!m.ok) {
      node.classList.add('failed');
      clearTimeout(failTimer);
      failTimer = setTimeout(() => node.classList.remove('failed'), 2000);
    }
  };
  ctx.hit(node, {
    hold: def.mode !== 'tap',
    keep: def.mode === 'hold',
    down: () => { n = ctx.nextN(); ctx.press(def.id, 'down', n, onAck); },
    up: () => ctx.press(def.id, 'up', n),
    cancel: () => ctx.press(def.id, 'cancel', n),
  });
  return {
    el: node,
    keys: def.stateKey ? [def.stateKey] : [],
    reset: disarm,
    update(s) {
      if (!def.stateKey) return;
      const v = s[def.stateKey];
      pill.hidden = v === undefined;
      node.classList.toggle('on', !!v);
      node.setAttribute('aria-pressed', !!v);
      pill.textContent = (PILLS[def.stateKey] || ['On', 'Off'])[v ? 0 : 1];
    },
  };
}

function folder(def, ctx) {
  const node = el('button', 'tile btn folder');
  node.append(box('body', ic(def.icon || 'folder'), el('span', 'name', def.label || '')));
  named(node, `Open ${def.label || 'page'}`);
  ctx.hit(node, { local: true, up: () => ctx.goPage(def.options.page) });
  return { el: node, keys: [] };
}

function slider(def, ctx) {
  const app = def.options.app, k = def.stateKey, val = el('span', 'val');
  const send = throttle((value) => (app ? session && ctx.op('mixer.volume', { session: session.id, value }) : ctx.state()[k] !== undefined && ctx.send({ t: 'set', key: k, value })));
  let session = null, sliding = false;
  const b = bar(ctx, () => { sliding = true; if (k) ctx.held.add(k); },
    (v) => { send(v); if (app) val.textContent = session ? pct(v) : 'Closed'; else if (ctx.state()[k] !== undefined) ctx.local({ [k]: v }); },
    () => { sliding = false; ctx.held.delete(k); if (app && !session) b.set(0); });
  named(b.node, def.label || 'Slider');
  const head = box('head', ic(def.icon || (app ? 'volume' : 'sliders')), el('span', 'grow cut name', def.label || ''), val);
  const node = box('tile sl', box('body', head, b.node));
  return {
    el: node,
    keys: [app ? 'audio.sessions' : k],
    fit(w, h) { b.setVertical(h > w * 1.1); },
    reset() { sliding = false; ctx.held.delete(k); },
    update(s) {
      let v = s[k];
      if (app) {
        session = (s['audio.sessions'] || []).find((x) => (x.exe || '').toLowerCase() === app.toLowerCase()) || null;
        v = session ? session.volume : undefined;
      }
      if (typeof v !== 'number') v = undefined;
      node.classList.toggle('away', v === undefined);
      if (app && sliding) return;
      val.textContent = v === undefined ? (app ? 'Closed' : 'Not available') : session && session.muted ? 'Muted' : pct(v);
      b.set(v || 0);
    },
  };
}

// ---------------------------------------------------------------- now playing
const art = new Map();   // hash -> Promise of blob URL
export function artwork(ctx, hash) {
  if (!art.has(hash)) {
    art.set(hash, fetch(ctx.art + encodeURIComponent(hash), { headers: { Authorization: 'Bearer ' + ctx.token() } })
      .then((r) => (r.ok ? r.blob() : Promise.reject(r.status)))
      .then((b) => URL.createObjectURL(b))
      .catch(() => { art.delete(hash); return null; }));
    if (art.size > 8) {
      const [old, url] = art.entries().next().value;
      art.delete(old);
      url.then((u) => u && URL.revokeObjectURL(u));
    }
  }
  return art.get(hash);
}

function nowplaying(def, ctx) {
  const cover = el('div', 'art'), title = el('div', 'title'), artist = el('div', 'sub cut');
  const src = key(ctx, 'layers', ' ', () => openPicker(), 'src');
  const srcName = src.lastChild;
  const elapsed = el('span'), total = el('span');
  let now = null, seeking = null, shown;
  const seek = bar(ctx, () => { seeking = 0; }, (v) => { seeking = v; paintTime(); },
    (v) => {
      seeking = null;
      if (!now?.canSeek || !now.duration) return paintTime();
      const position = v * now.duration;
      now = { ...now, position, ts: ctx.now() };
      ctx.op('media.seek', { position });
      paintTime();
    }, 'seek');
  named(seek.node, 'Position in the track');
  const cmd = (iconName, label, c, cls) => named(key(ctx, iconName, '', () => ctx.op('media.control', { cmd: c }), cls), label);
  const shuffle = cmd('shuffle', 'Shuffle', 'shuffle', 'extra'), prev = cmd('previous', 'Previous', 'previous');
  const back = cmd('back-10', 'Back 10 seconds', 'back10', 'extra'), play = cmd('play', 'Play or pause', 'playPause');
  const fwd = cmd('forward-10', 'Forward 10 seconds', 'forward10', 'extra'), next = cmd('next', 'Next', 'next');
  const repeat = cmd('repeat', 'Repeat', 'repeat', 'extra'), one = el('span', '', '1');
  repeat.append(one);
  const meta = box('meta', title, artist, src);
  const node = box('tile np', box('body', box('top', cover, meta), seek.node, box('times', elapsed, total),
    box('row ctl', shuffle, prev, back, play, fwd, next, repeat)));

  let picker = null;
  const closePicker = () => { picker?.remove(); picker = null; };
  function openPicker() {
    const sessions = ctx.state()['media.sessions'] || [];
    closePicker();
    picker = el('div', 'pick scroll');
    for (const s of sessions) {
      picker.append(key(ctx, s.playing ? 'play' : 'pause', `${s.app}: ${s.title}`,
        () => { ctx.op('media.select', { session: s.id }); closePicker(); }, s.selected ? 'on' : ''));
    }
    picker.append(key(ctx, 'x', 'Close', closePicker));
    node.append(picker);
  }

  function paintTime() {
    const d = now?.duration || 0;
    let p = now ? now.position + (now.playing ? (ctx.now() - now.ts) / 1000 * now.rate : 0) : 0;
    if (seeking !== null) p = seeking * d;
    p = Math.min(Math.max(p, 0), d || p);
    seek.set(d ? p / d : 0);
    elapsed.textContent = clock(p);
    total.textContent = d ? clock(d) : '--:--';
  }

  return {
    el: node,
    keys: ['media.now', 'media.sessions'],
    tick: paintTime,
    reset: closePicker,
    update(s) {
      now = s['media.now'] || null;
      const sessions = s['media.sessions'] || [];
      title.textContent = now ? now.title || 'Untitled' : 'Nothing playing';
      artist.textContent = now ? now.artist : 'Start music or a video on the PC';
      src.hidden = sessions.length < 2 && !now;
      srcName.textContent = (now?.app || 'Choose app') + (sessions.length > 1 ? ` (${sessions.length})` : '');
      setIcon(play.firstChild, now?.playing ? 'pause' : 'play');
      prev.classList.toggle('off', !now?.canPrevious);
      next.classList.toggle('off', !now?.canNext);
      seek.node.style.opacity = now?.canSeek ? 1 : 0.5;
      shuffle.classList.toggle('on', !!now?.shuffle);
      shuffle.classList.toggle('off', now?.shuffle == null);
      repeat.classList.toggle('on', !!now && now.repeat !== null && now.repeat !== 'off');
      repeat.classList.toggle('off', now?.repeat == null);
      one.hidden = now?.repeat !== 'one';
      const hash = now?.art || null;
      if (hash !== shown) shown = showArt(ctx, cover, hash);
      paintTime();
    },
  };
}

// Puts the artwork of hash in cover, or a note when there is none. Returns hash, to compare with next time.
export function showArt(ctx, cover, hash) {
  cover.dataset.hash = hash || '';
  cover.replaceChildren(ic('music'));
  if (hash) artwork(ctx, hash).then((url) => {
    if (!url || cover.dataset.hash !== hash) return;
    const img = el('img');
    img.alt = '';
    img.src = url;
    cover.replaceChildren(img);
  });
  return hash;
}

// ---------------------------------------------------------------- mixer
function mixer(def, ctx) {
  const outs = el('div', 'outs'), list = el('div'), empty = el('div', 'sub', 'No app is playing sound');
  list.style.display = 'contents';
  const node = box('tile mx', box('body', box('head', ic(def.icon || 'sliders'), el('span', 'grow cut', def.label || 'Mixer')),
    box('scroll', list, empty, el('div', 'sub', 'Output device'), outs)));
  const rows = new Map();

  function row(id) {
    const name = el('span', 'grow cut'), value = el('span', 'pct');
    const r = { muted: false, dragging: false };
    const send = throttle((v) => ctx.op('mixer.volume', { session: id, value: v }));
    r.bar = bar(ctx, () => { r.dragging = true; }, (v) => { send(v); value.textContent = pct(v); }, () => { r.dragging = false; });
    r.mute = key(ctx, 'volume', 'Mute', () => ctx.op('mixer.mute', { session: id, muted: !r.muted }));
    r.el = box('item', box('row', name, value), box('row', r.bar.node, r.mute));
    r.set = (s) => {
      r.muted = s.muted;
      name.textContent = s.name;
      named(r.bar.node, s.name + ' volume');
      if (!r.dragging) { value.textContent = pct(s.volume); r.bar.set(s.volume); }
      r.mute.classList.toggle('on', s.muted);
      setIcon(r.mute.firstChild, s.muted ? 'volume-off' : 'volume');
      r.mute.lastChild.textContent = s.muted ? 'Muted' : 'Mute';
    };
    return r;
  }

  return {
    el: node,
    keys: ['audio.sessions', 'audio.devices'],
    update(s) {
      const sessions = s['audio.sessions'] || [];
      const seen = new Set();
      sessions.forEach((x, i) => {
        seen.add(x.id);
        if (!rows.has(x.id)) rows.set(x.id, row(x.id));
        const r = rows.get(x.id);
        r.set(x);
        if (list.children[i] !== r.el) list.insertBefore(r.el, list.children[i] || null);
      });
      for (const [id, r] of rows) if (!seen.has(id)) { r.el.remove(); rows.delete(id); }
      empty.hidden = sessions.length > 0;
      outs.replaceChildren(...(s['audio.devices'] || []).map((d) =>
        key(ctx, d.active ? 'check' : 'speaker', d.name, () => ctx.op('audio.output', { device: d.id }), d.active ? 'on' : '')));
    },
  };
}

// ---------------------------------------------------------------- information tiles
function clockTile(def) {
  const time = el('div', 'big'), date = el('div', 'sub');
  const { hour24 = true, seconds = false } = def.options;
  const two = (v) => ('0' + v).slice(-2);
  return {
    el: box('tile', box('body center', time, date)),
    keys: [],
    fit(w) {       // long times, such as 11:56:28 pm, get smaller digits
      const most = w / ((hour24 ? 5 : 8) + (seconds ? 3 : 0)) / 0.62, now = parseFloat(this.el.style.getPropertyValue('--s-big'));
      if (now > most) this.el.style.setProperty('--s-big', Math.floor(most) + 'px');
    },
    tick() {
      const d = new Date(), h = d.getHours();
      time.textContent = `${hour24 ? two(h) : h % 12 || 12}:${two(d.getMinutes())}${seconds ? ':' + two(d.getSeconds()) : ''}${hour24 ? '' : h < 12 ? ' am' : ' pm'}`;
      date.textContent = d.toLocaleDateString([], { weekday: 'short', day: 'numeric', month: 'short' });
    },
    update() { this.tick(); },
  };
}

function sky(code, day) {
  if (code <= 1) return [day ? 'sun' : 'moon', code ? 'Mostly clear' : 'Clear'];
  if (code <= 3) return ['weather', code === 2 ? 'Partly cloudy' : 'Cloudy'];
  const word = code < 50 ? 'Fog' : code < 60 ? 'Drizzle' : code < 70 ? 'Rain' : code < 80 ? 'Snow' : code < 85 ? 'Showers' : code < 95 ? 'Snow showers' : 'Thunderstorm';
  return ['weather', word];
}

function weather(def, ctx) {
  const pic = ic('weather'), temp = el('span', 'big'), line = el('div', 'sub cut'), place = el('div', 'sub cut');
  return {
    el: box('tile wx', box('body center', box('row', pic, temp), line, place)),
    keys: ['weather.now', 'night.now'],
    setup() { this.update(ctx.state()); },          // the unit may have changed
    update(s) {
      const now = s['weather.now'], w = now && typeof now.temp === 'number' ? now : null, city = s['night.now'] && s['night.now'].place;
      const unit = def.options.unit === 'c' || def.options.unit === 'f' ? def.options.unit : ctx.layout()?.units;
      const deg = (c) => Math.round(unit === 'f' ? c * 1.8 + 32 : c) + '°';
      const [name, word] = w ? sky(w.code, w.day) : ['weather', ''];
      setIcon(pic, name);
      temp.textContent = w ? deg(w.temp) + (unit === 'f' ? 'F' : 'C') : '--°';
      line.textContent = w ? `${word}, high ${deg(w.high)}, low ${deg(w.low)}` : city ? `Getting the weather for ${city}` : 'No city chosen yet';
      place.textContent = w ? `${w.place}, feels ${deg(w.feels)} · Open-Meteo` : city ? 'Needs the internet' : 'Choose one in the editor on the PC';
    },
  };
}

function rate(b) {
  return b >= 1e6 ? (b / 1e6).toFixed(1) + ' MB/s' : Math.round(b / 1e3) + ' KB/s';
}

const STATS = { cpu: 'CPU', ram: 'Memory', disk: 'Disk', battery: 'Battery', net: 'Network' };
function stats(def) {
  const meters = {}, show = (def.options.show || Object.keys(STATS)).filter((k) => STATS[k]);
  for (const k of show) {
    const value = el('b'), fill = el('i'), m = meters[k] = { m: box(k === 'net' || k === 'battery' ? 'meter wide' : 'meter', el('span', 'sub', STATS[k]), value) };
    if (k !== 'net') m.m.append(box('track', fill));
    m.set = (text, v) => { value.textContent = text; fill.style.transform = `scaleX(${v || 0})`; };
  }
  return {
    el: box('tile st', box('body', ...show.map((k) => meters[k].m))),
    keys: show.map((k) => 'stats.' + k),
    fit(w, h) { this.el.classList.toggle('inline', h < 130); },       // name and value side by side, so two rows keep some air
    update(s) {
      for (const k of show) {
        const v = s['stats.' + k], m = meters[k];
        if (k === 'net') m.set(v ? `↓ ${rate(v.down)}  ↑ ${rate(v.up)}` : '--');
        else if (k === 'battery') { m.m.hidden = !v && show.length > 1; m.set(v ? Math.round(v.percent) + '%' + (v.plugged ? ' plugged' : '') : 'No battery', v ? v.percent / 100 : 0); }
        else m.set(typeof v === 'number' ? pct(v) : '--', typeof v === 'number' ? v : 0);
      }
    },
  };
}

// ---------------------------------------------------------------- timers
function timer(def, ctx) {
  return def.options.mode === 'stopwatch' ? stopwatch(def, ctx) : countdown(def, ctx);
}

function timeTile(def, ctx, iconName) {
  const status = el('span'), big = el('div', 'big'), controls = el('div', 'row');
  const body = box('body center', box('head', ic(def.icon || iconName), el('span', 'cut', def.label || ''), status), big, controls);
  return { node: box('tile tm', body), body, status, big, controls };
}

function countdown(def, ctx) {
  const t = timeTile(def, ctx, 'timer');
  const op = (name, args) => () => ctx.op('timer.' + name, args);
  const presets = box('row presets', ...(def.options.presets || []).map((s) =>
    key(ctx, '', s % 60 ? clock(s) : s / 60 + ' min', op('start', { seconds: s }))));
  const toggle = key(ctx, 'play', 'Start', () => {
    const st = ctx.state()['timer.state'];
    if (!st) return;
    if (st.status === 'running') ctx.op('timer.pause');
    else if (st.status === 'paused') ctx.op('timer.resume');
    else ctx.op('timer.start', { seconds: Math.round(st.duration) || (def.options.presets || [])[0] || 60 });
  });
  t.controls.append(toggle, key(ctx, 'plus', '1 min', op('add', { seconds: 60 })), key(ctx, 'reload', 'Reset', op('reset')));
  t.body.append(presets);
  let st;
  const tick = () => {
    if (!st) return;
    const left = st.status === 'running' && st.endsAt ? (st.endsAt - ctx.now()) / 1000 : st.remaining;
    t.big.textContent = clock(Math.ceil(Math.max(0, left)));
  };
  return {
    el: t.node,
    keys: ['timer.state'],
    tick,
    update(s) {
      st = s['timer.state'];
      if (!st) return;
      t.status.textContent = { idle: 'Ready', running: 'Running', paused: 'Paused', done: 'Time is up' }[st.status];
      t.node.classList.toggle('done', st.status === 'done');
      setIcon(toggle.firstChild, st.status === 'running' ? 'pause' : 'play');
      toggle.lastChild.textContent = st.status === 'running' ? 'Pause' : st.status === 'paused' ? 'Resume' : 'Start';
      tick();
    },
  };
}

function stopwatch(def, ctx) {
  const t = timeTile(def, ctx, 'stopwatch');
  let st;
  const toggle = key(ctx, 'play', 'Start', () => ctx.op(st?.status === 'running' ? 'stopwatch.pause' : 'stopwatch.start'));
  t.controls.append(toggle, key(ctx, 'reload', 'Reset', () => ctx.op('stopwatch.reset')));
  const tick = () => {
    if (st) t.big.textContent = clock(st.status === 'running' && st.startedAt ? (ctx.now() - st.startedAt) / 1000 : st.elapsed);
  };
  return {
    el: t.node,
    keys: ['stopwatch.state'],
    tick,
    update(s) {
      st = s['stopwatch.state'];
      if (!st) return;
      t.status.textContent = { idle: 'Ready', running: 'Running', paused: 'Paused' }[st.status];
      setIcon(toggle.firstChild, st.status === 'running' ? 'pause' : 'play');
      toggle.lastChild.textContent = st.status === 'running' ? 'Pause' : 'Start';
      tick();
    },
  };
}

function pomodoro(def, ctx) {
  const t = timeTile(def, ctx, 'tomato');
  let st;
  const toggle = key(ctx, 'play', 'Start', () => ctx.op(st?.status === 'running' ? 'pomodoro.pause' : 'pomodoro.start'));
  t.controls.append(toggle, named(key(ctx, 'next', '', () => ctx.op('pomodoro.skip')), 'Skip'),
    named(key(ctx, 'reload', '', () => ctx.op('pomodoro.reset')), 'Reset'));
  const tick = () => {
    if (!st) return;
    const left = st.status === 'running' && st.endsAt ? (st.endsAt - ctx.now()) / 1000 : st.remaining;
    t.big.textContent = clock(Math.ceil(Math.max(0, left)));
  };
  return {
    el: t.node,
    keys: ['pomodoro.state'],
    tick,
    update(s) {
      st = s['pomodoro.state'];
      if (!st) return;
      const phase = { work: 'Work', break: 'Break', longBreak: 'Long break' }[st.phase];
      t.status.textContent = `${phase} ${st.round}/${st.rounds}${st.status === 'paused' ? ', paused' : ''}`;
      setIcon(toggle.firstChild, st.status === 'running' ? 'pause' : 'play');
      toggle.lastChild.textContent = st.status === 'running' ? 'Pause' : 'Start';
      tick();
    },
  };
}

// ---------------------------------------------------------------- trackpad and numpad
function trackpad(def, ctx) {
  const hint = el('div', 'sub', 'Tap: click. Two fingers: scroll, tap for right click. Press and hold: drag.');
  const node = box('tile tp noswipe', box('body', ic('trackpad'), el('div', '', def.label || ''), hint));
  const fingers = new Map();
  let most = 0, travel = 0, began = 0, holdTimer = 0, dragging = false, frame = 0, mx = 0, my = 0, sx = 0, sy = 0;
  const cap = (v) => Math.max(-4000, Math.min(4000, Math.round(v * 100) / 100));
  const ptr = (k, extra) => ctx.send({ t: 'ptr', k, ...extra });
  const flush = () => {
    cancelAnimationFrame(frame);
    frame = 0;
    if (mx || my) ptr('move', { dx: cap(mx), dy: cap(my) });
    if (sx || sy) ptr('scroll', { dx: cap(sx), dy: cap(sy) });
    mx = my = sx = sy = 0;
  };
  const stopDrag = () => {
    clearTimeout(holdTimer);
    if (!dragging) return;
    flush();
    dragging = false;
    node.classList.remove('drag');
    ptr('up');
  };
  node.addEventListener('pointerdown', (e) => {
    if (!ctx.ready()) return;
    try { node.setPointerCapture(e.pointerId); } catch { /* touch captures by itself */ }
    if (!fingers.size) {
      most = 0; travel = 0; began = e.timeStamp;
      holdTimer = setTimeout(() => {
        if (most === 1 && travel < 8 && fingers.size === 1) { dragging = true; node.classList.add('drag'); ptr('down'); }
      }, 400);
    }
    fingers.set(e.pointerId, { x: e.clientX, y: e.clientY });
    most = Math.max(most, fingers.size);
    if (fingers.size > 1) clearTimeout(holdTimer);
  });
  node.addEventListener('pointermove', (e) => {
    const f = fingers.get(e.pointerId);
    if (!f) return;
    const dx = e.clientX - f.x, dy = e.clientY - f.y;
    f.x = e.clientX; f.y = e.clientY;
    travel += Math.hypot(dx, dy);
    if (most === 1) { mx += dx; my += dy; } else if (fingers.size > 1) { sx += dx / fingers.size; sy += dy / fingers.size; }
    if (!frame) frame = requestAnimationFrame(flush);
  });
  const lift = (e, ok) => {
    if (!fingers.delete(e.pointerId) || fingers.size) return;
    const wasDrag = dragging;
    stopDrag();
    flush();
    if (ok && !wasDrag && travel < 10 * most && e.timeStamp - began < 350 && most < 3) ptr('click', { b: most === 2 ? 'right' : 'left' });
  };
  node.addEventListener('pointerup', (e) => lift(e, true));
  node.addEventListener('pointercancel', (e) => lift(e, false));
  return { el: node, keys: [], reset() { fingers.clear(); stopDrag(); mx = my = sx = sy = 0; } };
}

function numpad(def, ctx) {
  const rows = [['7', '8', '9', '/'], ['4', '5', '6', '*'], ['1', '2', '3', '-'], ['0', '.', 'backspace', '+'], ['enter']];
  const make = (k) => {
    const word = { '/': '÷', '*': '×', '-': '−', enter: 'Enter' }[k] || k;
    const b = key(ctx, k === 'backspace' ? 'backspace' : '', k === 'backspace' ? '' : word, () => ctx.op('numpad.key', { key: k }), k === 'enter' ? 'enter' : '');
    return named(b, k);
  };
  return { el: box('tile nu', box('body', ...rows.map((r) => box('keys', ...r.map(make))))), keys: [] };
}

function tabs(def, ctx) { return mountTabs(def, ctx); }
function music(def, ctx) { return mountMusic(def, ctx); }
function settings(def, ctx) { return mountSettings(def, ctx); }
function devices(def, ctx) { return mountDevices(def, ctx); }
function keyboard(def, ctx) { return mountKeyboard(def, ctx); }

export const KINDS = { button, folder, slider, nowplaying, mixer, tabs, clock: clockTile, weather, stats, timer, pomodoro, trackpad, numpad, music, settings, devices, keyboard };

export function makeTile(def, ctx) {
  const make = KINDS[def.kind];
  if (!make) return trouble(def, 'This DPAD page does not know this tile yet. Reload it, or update DPAD on the PC.');
  const t = make({ ...def, options: def.options || {} }, ctx), style = def.style || {};
  t.el.dataset.id = def.id;
  t.el.classList.toggle('nolabel', style.showLabel === false);
  applyStyle(style, t.el);
  return t;
}

// What shows instead of a tile that failed. The rest of the page keeps working.
export function trouble(def, text = 'This tile stopped working. Reload the page to try again.') {
  const node = box('tile sick', box('body center', el('strong', 'cut', def.label || 'Tile'), el('div', 'sub', text)));
  node.dataset.id = def.id;
  return { el: node, keys: [] };
}

// Sizes that follow the tile, not the screen: w and h are its px on the screen, scale the user's text size.
const between = (lo, v, hi) => Math.max(lo, Math.min(v, hi));
export function sizeTile(t, w, h, scale) {
  const least = Math.min(w, h), size = { s: 0.8, l: 1.3 }[(t.def.style || {}).size] || 1, put = (k, v) => t.el.style.setProperty('--s-' + k, Math.round(v * 10) / 10 + 'px');
  const name = between(13, 0.12 * least, 16) * scale * (size > 1 ? 1.2 : size < 1 ? 0.9 : 1), lines = h < 96 ? 1 : 2;
  const label = (t.def.style || {}).showLabel === false ? 0 : name * 1.25 * (w > 150 ? 1 : lines) + 6;
  const room = Math.max(20, h - 18 - label - (t.def.stateKey ? 24 : 0));       // the label always fits under the icon
  put('name', name);
  put('ic', Math.min(between(28, 0.36 * least, 52) * size, room));
  put('logo', Math.min(between(36, 0.46 * least, 64) * size, room, w - 16));
  put('big', Math.max(20, Math.min(between(24, Math.min(0.38 * h, 0.17 * w), 76) * scale, 0.5 * h, 0.2 * w)));
  put('wx', between(28, 0.4 * h, 64));
  const tight = Math.min(scale, Math.max(1, h / 105));       // large text stops growing where a low tile would cut it off
  put('sub', 13 * tight);
  put('mid', 18 * tight);
  put('art', between(40, Math.min(0.38 * w, h - 124), 420));
  put('title', between(15, 0.08 * h, 24) * scale);
  put('key', between(15, 0.03 * h, 22) * Math.min(scale, 1.2));
  const c = t.el.classList;
  c.toggle('one', lines === 1);
  c.toggle('narrow', w < 420);
  c.toggle('slim', w < 640);
  c.toggle('short', h < 200);
  c.toggle('flat', h < 170);
  c.toggle('tiny', h < 104);
  if (t.fit) t.fit(w, h);
}
