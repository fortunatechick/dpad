// DPAD Tabs: tells DPAD on this PC which tabs are open and runs the pad's tab commands.
// Only the port and the browser choice are stored. Nothing is logged, private tabs are never read,
// and addresses never leave the browser. The same file serves Chromium browsers and Firefox.
const api = globalThis.browser ?? globalThis.chrome;
const DEFAULT_PORT = 7420;
const PING_MS = 20000, SILENT_MS = 50000, BATCH_MS = 150, KEEP_CLOSED = 25;
const MAX_ICON = 8192, MAX_TITLE = 300, MAX_TABS = 1000;
const ICON_BUDGET = 1500000;    // characters of icons in one list, so a message stays under DPAD's limit
const CLOSE_DENIED = 4403;
const FIREFOX = api.runtime.getURL('').startsWith('moz-extension:');

let settings = null;    // {port, browser}
let ws = null, pingTimer = 0, batchTimer = 0, retryTimer = 0, delay = 1000, heard = 0;
let state = 'off';      // off | connected | waiting | denied
let browserName = '';
let sent = new Map(), sentOrder = '';
let queue = Promise.resolve();    // flushes run one at a time
const known = new Map();          // tab id -> what "reopen" needs; memory only
const closed = [];                // most recently closed last; memory only

class Refused extends Error {}    // its message is safe to show on the pad

// ---------------------------------------------------------------- which browser this is
function detect(tabs) {
  if (FIREFOX) return 'firefox';
  if (navigator.brave) return 'brave';
  if (tabs.some((t) => 'vivExtData' in t)) return 'vivaldi';    // Vivaldi otherwise presents itself as Chrome
  const ua = navigator.userAgent || '';
  const brands = (navigator.userAgentData?.brands || []).map((b) => b.brand).join(';');
  if (/\bEdg\//.test(ua) || brands.includes('Microsoft Edge')) return 'edge';
  if (/\bOPR\//.test(ua) || brands.includes('Opera')) return 'opera';
  if (/Vivaldi/.test(ua + brands)) return 'vivaldi';
  return brands.includes('Google Chrome') ? 'chrome' : 'chromium';
}

// ---------------------------------------------------------------- the tab list
function describe(t, budget) {
  // A local file's title and icon can be its path or contents.
  const url = t.url || t.pendingUrl || '';
  const local = /^(file|data|blob):/i.test(url);
  let icon = !local && t.favIconUrl && t.favIconUrl.length <= MAX_ICON && /^(data:|https:)/.test(t.favIconUrl) ? t.favIconUrl : null;
  if (icon && icon.length > budget.left) icon = null;
  else if (icon) budget.left -= icon.length;
  return {
    id: t.id, window: t.windowId,
    title: local ? (/^file:/i.test(url) ? 'Local file' : 'Untitled page') : (t.title || '').slice(0, MAX_TITLE).toWellFormed(),    // half an emoji is not valid JSON for DPAD
    icon, active: !!t.active, audible: !!t.audible, muted: !!t.mutedInfo?.muted, pinned: !!t.pinned,
  };
}

function remember(t) {
  if (!t.incognito) known.set(t.id, { url: t.url || t.pendingUrl, pinned: !!t.pinned, windowId: t.windowId, index: t.index });
}

async function queryTabs() {
  return (await api.tabs.query({})).filter((t) => !t.incognito && t.id >= 0);
}

async function readTabs() {
  const tabs = await queryTabs();
  tabs.forEach(remember);
  const budget = { left: ICON_BUDGET };
  return tabs.sort((a, b) => a.windowId - b.windowId || a.index - b.index).slice(0, MAX_TABS).map((t) => describe(t, budget));
}

const send = (msg) => { if (ws?.readyState === 1) ws.send(JSON.stringify(msg)); };

// Send the whole list (full) or only what differs from what DPAD already has.
function flush(full = false) {
  queue = queue.then(async () => {
    const tabs = await readTabs();
    if (state !== 'connected') return;
    const next = new Map(tabs.map((t) => [t.id, JSON.stringify(t)]));
    const order = tabs.map((t) => t.id);
    if (full) {
      send({ t: 'snapshot', tabs });
    } else {
      const upsert = tabs.filter((t) => sent.get(t.id) !== next.get(t.id));
      const remove = [...sent.keys()].filter((id) => !next.has(id));
      const moved = order.join() !== sentOrder;
      if (upsert.length || remove.length || moved) send({ t: 'changes', upsert, remove, order: moved ? order : null });
    }
    sent = next;
    sentOrder = order.join();
  }).catch(() => {});
  return queue;
}

function changed() {
  if (!batchTimer) batchTimer = setTimeout(() => { batchTimer = 0; flush(); }, BATCH_MS);
  if (!ws && !retryTimer) connect();
}

// ---------------------------------------------------------------- connection
function connect() {
  if (ws || !settings) return;
  clearTimeout(retryTimer);
  retryTimer = 0;
  const sock = ws = new WebSocket(`ws://127.0.0.1:${settings.port}/ws/tabs`);
  sock.onopen = async () => {
    const tabs = await queryTabs().catch(() => []);
    if (sock !== ws) return;
    heard = Date.now();
    browserName = settings.browser || detect(tabs);
    send({ t: 'hello', browser: browserName });
    pingTimer = setInterval(() => {
      if (Date.now() - heard > SILENT_MS) return lost(sock);
      send({ t: 'ping' });
    }, PING_MS);
  };
  sock.onmessage = async (e) => {
    if (sock !== ws) return;
    heard = Date.now();
    const m = JSON.parse(e.data);
    if (m.t === 'wait') {
      state = 'waiting';
    } else if (m.t === 'ready') {     // nothing about tabs is sent before this
      state = 'connected';
      delay = 1000;
      await flush(true);
      const win = await api.windows.getLastFocused().catch(() => null);
      if (win?.focused) send({ t: 'focus' });
    } else if (m.t === 'cmd' && state === 'connected') {
      let err = null;
      try {
        await run(m);
      } catch (x) {   // browser error messages can hold addresses, so only our own go back
        err = x instanceof Refused ? x.message : 'The browser could not do that';
      }
      send({ t: 'ack', n: m.n, ok: !err, err });
    }
  };
  sock.onclose = (e) => lost(sock, e?.code);
}

function drop(sock) {
  ws = null;
  state = 'off';
  clearInterval(pingTimer);
  sock.close();
}

function lost(sock, code) {
  if (sock !== ws) return;
  drop(sock);
  if (code === CLOSE_DENIED) state = 'denied';
  retryTimer = setTimeout(connect, state === 'denied' ? 60000 : delay);
  delay = Math.min(delay * 2, 8000);    // short, so the list returns soon after DPAD restarts
}

function apply(stored) {
  const port = Number(stored.port);
  settings = {
    port: Number.isInteger(port) && port >= 1024 && port <= 65535 ? port : DEFAULT_PORT,
    browser: ['chrome', 'brave', 'edge', 'opera', 'vivaldi', 'chromium'].includes(stored.browser) && !FIREFOX ? stored.browser : '',
  };
  if (ws) drop(ws);
  delay = 1000;
  connect();
}

const load = () => api.storage.local.get(['port', 'browser']).then(apply, () => apply({}));

// ---------------------------------------------------------------- commands
async function forward(windowId) {
  await api.windows.update(windowId, { focused: true });
  if ((await api.windows.get(windowId)).state === 'minimized') await api.windows.update(windowId, { state: 'normal' });
}

async function newTab() {
  let win = await api.windows.getLastFocused().catch(() => null);
  if (win?.type !== 'normal' || win.incognito) {
    const all = await api.windows.getAll().catch(() => []);
    win = all.find((w) => w.type === 'normal' && !w.incognito);
  }
  if (!win) return api.windows.create({ focused: true });
  await api.tabs.create({ windowId: win.id, active: true });
  await forward(win.id);
}

async function reopen() {
  const tab = closed.pop();
  if (!tab) throw new Refused('No closed tab to reopen');
  try {
    const win = await api.windows.get(tab.windowId).catch(() => null);
    if (!win) return await api.windows.create({ url: tab.url });
    await api.tabs.create({ windowId: win.id, url: tab.url, index: tab.index, pinned: tab.pinned, active: true });
    await forward(win.id);
  } catch (x) {
    closed.push(tab);
    throw x;
  }
}

async function run(m) {
  if (m.op === 'new') return newTab();
  if (m.op === 'reopen') return reopen();
  const tab = await api.tabs.get(m.tab).catch(() => null);
  if (!tab || tab.incognito) throw new Refused('That tab is gone');
  if (m.op === 'activate') {
    await api.tabs.update(tab.id, { active: true });
    await forward(tab.windowId);
  } else if (m.op === 'close') {
    remember(tab);
    try {
      await api.tabs.remove(tab.id);
    } catch (x) {   // Edge will not close the new tab page you are looking at, but will once it is blank
      if (!/^[a-z]+:\/\/newtab\b/.test(tab.url || '')) throw x;
      await api.tabs.update(tab.id, { url: 'about:blank' });
      await api.tabs.remove(tab.id);
    }
  } else if (m.op === 'mute') {
    await api.tabs.update(tab.id, { muted: m.muted });
  } else if (m.op === 'pin') {
    await api.tabs.update(tab.id, { pinned: m.pinned });
  } else {
    throw new Refused('Unknown command');
  }
}

// ---------------------------------------------------------------- events (registered at once, so they wake the worker)
// Firefox may not open its own pages for an add-on, so it only offers web pages again.
const reopenable = (url) => !!url && (FIREFOX ? /^https?:/.test(url) : !/^(about:blank|[a-z]+:\/\/newtab\/?)/.test(url));

api.tabs.onCreated.addListener((tab) => { remember(tab); changed(); });
api.tabs.onUpdated.addListener((id, change, tab) => { remember(tab); changed(); });
api.tabs.onRemoved.addListener((id) => {
  const tab = known.get(id);
  known.delete(id);
  if (tab && reopenable(tab.url)) {
    closed.push(tab);
    if (closed.length > KEEP_CLOSED) closed.shift();
  }
  changed();
});
api.tabs.onReplaced.addListener((added, removed) => { known.delete(removed); changed(); });
for (const event of ['onActivated', 'onMoved', 'onAttached', 'onDetached']) api.tabs[event].addListener(changed);
api.windows.onFocusChanged.addListener((id) => {
  if (id !== api.windows.WINDOW_ID_NONE && state === 'connected') send({ t: 'focus' });
  changed();
});

// The popup asks how things stand.
api.runtime.onMessage.addListener((m, sender, reply) => {
  if (m?.t !== 'status') return;
  if (!ws && state !== 'denied') connect();
  reply({ state, browser: browserName, code: FIREFOX ? api.runtime.getURL('').slice(16, 24) : '' });
});
api.storage.onChanged.addListener((changes, area) => { if (area === 'local') load(); });

// The alarm brings the worker back if the browser stopped it, and retries after DPAD was off.
api.alarms.onAlarm.addListener(() => connect());
api.alarms.create('dpad', { periodInMinutes: 0.5 });
api.runtime.onStartup.addListener(() => connect());
api.runtime.onInstalled.addListener(() => connect());

readTabs();
load();
