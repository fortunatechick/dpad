"""The service worker itself, run in node with a fake browser and hand-driven timers."""
import shutil
import subprocess

import pytest

from dpad import contract as C

HARNESS = r"""
const vm = require('vm'), fs = require('fs'), assert = require('assert/strict');
const code = fs.readFileSync(process.argv[2], 'utf8');
let now = 0, timerId = 0;
const timers = new Map();
const later = (every) => (fn, ms) => { timers.set(++timerId, { fn, at: now + ms, ms, every }); return timerId; };
async function settle() { for (let i = 0; i < 20; i++) await new Promise((r) => setImmediate(r)); }
async function advance(ms) {
  const end = now + ms;
  for (;;) {
    const due = [...timers].filter(([, t]) => t.at <= end).sort((a, b) => a[1].at - b[1].at)[0];
    if (!due) break;
    const [id, t] = due;
    now = t.at;
    if (t.every) t.at += t.ms; else timers.delete(id);
    t.fn();
    await settle();
  }
  now = end;
}

const sockets = [];
class Socket {
  constructor(url) { this.url = url; this.readyState = 0; this.out = []; sockets.push(this); }
  send(text) { this.out.push(JSON.parse(text)); }
  close() { this.readyState = 3; }
  async open() { this.readyState = 1; this.onopen(); await settle(); }
  async receive(m) { this.onmessage({ data: JSON.stringify(m) }); await settle(); }
  async drop() { this.readyState = 3; this.onclose(); await settle(); }
  take() { return this.out.splice(0); }
}

const event = () => { const all = []; return { addListener: (f) => all.push(f), fire: (...a) => all.forEach((f) => f(...a)) }; };
const mk = (id, extra) => ({ id, windowId: 1, index: id, title: 'T' + id, url: 'https://site/' + id, active: false,
  pinned: false, audible: false, mutedInfo: { muted: false }, incognito: false, ...extra });
let tabs = [mk(1, { favIconUrl: 'http://x/i.png' }), mk(2, { favIconUrl: 'data:image/png;base64,AA' }), mk(3, { incognito: true })];
const calls = [];
let minimized = false;
const events = Object.fromEntries(['onCreated', 'onUpdated', 'onRemoved', 'onReplaced', 'onActivated', 'onMoved',
  'onAttached', 'onDetached'].map((n) => [n, event()]));
const alarm = event();
let kind;
const stored = {};
const message = event(), stored_changed = event();
const chrome = {
  tabs: {
    ...events,
    query: async () => tabs.map((t) => ({ ...t })),
    get: async (id) => { const t = tabs.find((t) => t.id === id); if (!t) throw new Error('No tab https://secret'); return t; },
    update: async (id, p) => { calls.push(['update', id, p]); },
    remove: async (id) => { calls.push(['remove', id]); tabs = tabs.filter((t) => t.id !== id); events.onRemoved.fire(id, {}); },
    create: async (p) => { calls.push(['create', p]); },
  },
  windows: {
    WINDOW_ID_NONE: -1,
    onFocusChanged: event(),
    get: async (id) => ({ id, state: minimized ? 'minimized' : 'normal' }),
    getLastFocused: async () => ({ id: 1, focused: true, type: 'normal' }),
    getAll: async () => [],
    update: async (id, p) => { calls.push(['window', id, p]); },
    create: async (p) => { calls.push(['newWindow', p]); },
  },
  alarms: { onAlarm: alarm, create: (name, p) => calls.push(['alarm', p.periodInMinutes]) },
  runtime: { onStartup: event(), onInstalled: event(), onMessage: message,
    getURL: () => kind === 'firefox' ? 'moz-extension://1234abcd-0000/' : 'chrome-extension://abc/' },
  storage: { local: { get: async () => ({ ...stored }) }, onChanged: stored_changed },
};

const UA = { edge: 'Chrome/150.0 Safari/537.36 Edg/150.0', opera: 'Chrome/150.0 Safari/537.36 OPR/120.0' };
const BRAND = { chrome: 'Google Chrome', edge: 'Microsoft Edge', opera: 'Opera', chromium: 'Chromium', vivaldi: 'Google Chrome' };

async function main(kind_) {
  kind = kind_;
  if (kind === 'vivaldi') tabs.forEach((t) => { t.vivExtData = '{}'; });
  const navigator = { userAgent: UA[kind] || 'Chrome/150.0', userAgentData: { brands: [{ brand: BRAND[kind] || 'Chromium' }] } };
  if (kind === 'brave') navigator.brave = {};
  const context = { chrome, navigator, WebSocket: Socket, Date: { now: () => now },
    setTimeout: later(false), setInterval: later(true), clearTimeout: (i) => timers.delete(i), clearInterval: (i) => timers.delete(i) };
  vm.runInNewContext(code, context);
  const status = () => { let s; message.fire({ t: 'status' }, {}, (x) => { s = x; }); return s.state; };
  await settle();
  let ws = sockets.at(-1);
  assert.equal(ws.url, 'ws://127.0.0.1:7420/ws/tabs');
  await ws.open();
  const [hello, ...early] = ws.take();
  assert.equal(hello.browser, kind);
  assert.equal(early.length, 0);                  // no tabs before DPAD says so
  await ws.receive({ t: 'wait' });
  assert.equal(status(), 'waiting');
  events.onUpdated.fire(1, {}, tabs[0]); await advance(150);
  await ws.receive({ t: 'cmd', n: 1, op: 'close', tab: 1 });
  assert.equal(ws.take().length, 0);
  await ws.receive({ t: 'ready' });
  assert.equal(status(), 'connected');
  const [snap, focus] = ws.take();
  assert.equal(snap.t, 'snapshot');
  assert.deepEqual(snap.tabs.map((t) => [t.id, t.icon]), [[1, null], [2, 'data:image/png;base64,AA']]);
  assert.ok(!('url' in snap.tabs[0]));
  assert.equal(focus.t, 'focus');

  // changes are combined: nothing before 150 ms, then one message with only what differs
  tabs[0].title = 'new'; events.onUpdated.fire(1, {}, tabs[0]);
  tabs[0].audible = true; events.onUpdated.fire(1, {}, tabs[0]);
  await advance(149); assert.equal(ws.take().length, 0);
  await advance(1);
  const [change, ...rest] = ws.take();
  assert.equal(rest.length, 0);
  assert.deepEqual([change.t, change.upsert.map((t) => t.id), change.remove, change.order], ['changes', [1], [], null]);
  events.onUpdated.fire(3, {}, tabs[2]); await advance(150);
  assert.equal(ws.take().length, 0);

  const cmd = async (op, extra) => {
    calls.length = 0;
    await ws.receive({ t: 'cmd', n: 7, op, ...extra });
    const ack = ws.take().find((m) => m.t === 'ack');
    assert.equal(ack.n, 7);
    return ack.err;
  };
  const made = () => JSON.parse(JSON.stringify(calls));
  assert.equal(await cmd('activate', { tab: 1 }), null);
  assert.deepEqual(made(), [['update', 1, { active: true }], ['window', 1, { focused: true }]]);
  minimized = true;
  await cmd('activate', { tab: 1 });
  assert.deepEqual(made().at(-1), ['window', 1, { state: 'normal' }]);
  minimized = false;
  await cmd('mute', { tab: 1, muted: true }); assert.deepEqual(made(), [['update', 1, { muted: true }]]);
  await cmd('pin', { tab: 1, pinned: true }); assert.deepEqual(made(), [['update', 1, { pinned: true }]]);
  await cmd('new'); assert.deepEqual(made()[0], ['create', { windowId: 1, active: true }]);
  assert.equal(await cmd('reopen'), 'No closed tab to reopen');
  assert.equal(await cmd('close', { tab: 3 }), 'That tab is gone');        // incognito
  assert.equal(await cmd('close', { tab: 99 }), 'That tab is gone');       // no browser text, no address
  assert.equal(await cmd('close', { tab: 2 }), null);
  await advance(150);
  assert.deepEqual(ws.take().at(-1).remove, [2]);
  assert.equal(await cmd('reopen'), null);
  assert.deepEqual(made()[0], ['create', { windowId: 1, url: 'https://site/2', index: 2, pinned: false, active: true }]);

  // pings every 20 s; a host that stops answering is replaced
  await advance(20000); assert.deepEqual(ws.take(), [{ t: 'ping' }]);
  await ws.receive({ t: 'pong' });
  const count = sockets.length;
  await advance(62000);
  assert.ok(sockets.length > count && ws.readyState === 3);

  // host restarts: reconnects and sends a fresh snapshot
  ws = sockets.at(-1); await ws.open(); await ws.receive({ t: 'ready' }); ws.take();
  await ws.drop(); await advance(1000);
  assert.notEqual(sockets.at(-1), ws);
  ws = sockets.at(-1); await ws.open(); await ws.receive({ t: 'ready' });
  assert.equal(ws.take()[1].t, 'snapshot');

  // a local file keeps its name to itself; icons stop before the message gets too big
  tabs = [mk(1, { url: 'file:///C:/secret/name.pdf', title: 'name.pdf' }), mk(2, { title: 'x'.repeat(299) + '\ud83d\ude00' }),
    ...Array.from({ length: 1200 }, (_, i) => mk(i + 3, { favIconUrl: 'data:' + 'A'.repeat(8000) }))];
  events.onCreated.fire(tabs[0]); await advance(150);
  const big = ws.take().find((m) => m.t === 'changes');
  assert.equal(big.upsert[0].title, 'Local file');
  assert.equal(big.upsert[1].title.length, 300);
  assert.ok(big.upsert[1].title.isWellFormed());
  assert.equal(big.order.length, 1000);
  assert.ok(JSON.stringify(big).length < 2000000);

  // a new port is used at once
  stored.port = 7500; stored_changed.fire({}, 'local'); await settle();
  assert.equal(sockets.at(-1).url, 'ws://127.0.0.1:7500/ws/tabs');
  ws = sockets.at(-1); await ws.open();
  ws.readyState = 3; ws.onclose({ code: 4403 }); await settle();
  assert.equal(status(), 'denied');
  const quiet = sockets.length;
  await advance(59000);
  assert.equal(sockets.length, quiet);

  // the alarm reconnects without waiting out the backoff
  await ws.drop(); const before = sockets.length; alarm.fire({ name: 'dpad' });
  assert.equal(sockets.length, before + 1);
}
main(process.argv[3]).catch((e) => { console.error(e); process.exit(1); });
"""


@pytest.mark.skipif(not shutil.which("node"), reason="node is not installed")
@pytest.mark.parametrize("browser", ["chrome", "brave", "edge", "opera", "vivaldi", "chromium", "firefox"])
def test_service_worker(browser):
    script = str(C.ROOT / "extension" / "background.js")
    run = subprocess.run(["node", "-", script, browser], input=HARNESS, capture_output=True, text=True, timeout=30)
    assert run.returncode == 0, run.stderr
