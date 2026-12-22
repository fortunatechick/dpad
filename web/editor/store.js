// The layout being edited, its history, and staying in step with DPAD.
// Edits go out by themselves as soon as they are valid. Nothing invalid is ever sent as a save.
import { api, dialogOpen, expire, toast } from './ui.js';
import { canon, clone, explain, follow, normalize } from './model.js';

const POLL = 1500, STASH = 'dpad.editor.unsaved';
export const S = {
  layout: null, page: 0, sel: new Set(), view: 'layout',   // what is open
  actions: [], catalog: { apps: [], packs: [], players: [] }, status: null,   // from the host
  errors: [], lost: false, busy: false,                    // busy: a drag is going on
  preview: null,                                           // {layout, page}: shown on the framed pad instead of the layout, never saved
  state: {},                                               // live state of this PC, as a pad hears it
  render() {}, status_() {}, ready: false,
};
let base = null, saved = '', etag = null, web = '', saving = false, checked = '', clashed = false, whole = false;   // whole: a different layout was put in, so DPAD keeps the one before it as its own version
const past = [], future = [];
let lastKey = null, checkTimer = 0, saveTimer = 0, seq = 0, syncing = false;

export const page = () => S.layout.pages[S.page];
export const tiles = () => page().tiles.filter((t) => S.sel.has(t.id));
export const spec = (id) => S.actions.find((a) => a.id === id);
export const hasUndo = () => !!past.length, hasRedo = () => !!future.length;
export const dirty = () => !!S.layout && canon(S.layout) !== saved;

// ---------------------------------------------------------------- history
// Every change goes through here. Changes with the same key in a row are one undo step. rebuild redraws the side panel.
export function edit(fn, { key = null, rebuild = false } = {}) {
  const before = JSON.stringify(S.layout);
  fn(S.layout);
  if (JSON.stringify(S.layout) !== before) {
    if (!key || key !== lastKey) past.push(before);
    if (past.length > 100) past.shift();
    future.length = 0;
    lastKey = key;
    expire();
  }
  changed(rebuild);
}
function travel(from, to) {
  if (!from.length) return;
  to.push(JSON.stringify(S.layout));
  S.layout = JSON.parse(from.pop());
  lastKey = null;
  expire();
  changed(true);
}
export const undo = () => travel(past, future), redo = () => travel(future, past);
addEventListener('focusout', () => { lastKey = null; });

function changed(rebuild) {
  S.page = Math.max(0, Math.min(S.page, S.layout.pages.length - 1));
  S.render(rebuild);
  status();
  validate();
}

// ---------------------------------------------------------------- check and save
const listed = (result) => (result.data.errors || [{ loc: '', msg: result.data.err || 'DPAD did not accept this' }]).map((e) => explain(e, S.actions.map((a) => a.title)));

function validate() {
  clearTimeout(checkTimer);
  const text = canon(S.layout);
  if (text === checked) return;
  checkTimer = setTimeout(async () => {
    const mine = ++seq, result = await api('/api/layout/validate', 'POST', text);
    if (mine !== seq || text !== canon(S.layout)) return;
    S.lost = !result.status;
    if (result.status) { S.errors = result.ok ? [] : listed(result); checked = text; }
    status();
  }, 150);
}
export async function validates(layout) {
  const result = await api('/api/layout/validate', 'POST', canon(layout));
  return result.ok ? [] : listed(result);
}

function status() {
  const text = canon(S.layout), unsaved = text !== saved;
  clearTimeout(saveTimer);
  if (unsaved && text === checked && !S.errors.length) saveTimer = setTimeout(save, 150);
  try { if (unsaved) sessionStorage.setItem(STASH, text); else sessionStorage.removeItem(STASH); } catch { /* too large or blocked: only a convenience */ }
  S.status_(S.lost ? 'lost' : S.errors.length ? 'errors' : unsaved ? 'saving' : 'saved');
}

export async function save(force = false) {
  clearTimeout(saveTimer);
  const text = canon(S.layout);
  if (saving || S.busy || (text === saved && force !== true) || (text !== checked && force !== true) || S.errors.length) return false;
  saving = true;
  const swap = whole;
  whole = false;
  const result = await api('/api/layout', 'PUT', text, { ...(etag ? { 'If-Match': etag } : {}), ...(swap ? { 'X-Dpad-Whole': '1' } : {}) });
  if (!result.ok) whole = whole || swap;
  saving = false;
  S.lost = !result.status;
  if (result.ok) { saved = text; base = JSON.parse(text); etag = result.head.get('etag'); }
  else if (result.status === 409) { await sync(); return false; }      // changed elsewhere meanwhile: take that in, then it is sent again
  else if (result.status) S.errors = listed(result);
  status();
  return result.ok;
}

// ---------------------------------------------------------------- changes made elsewhere: the iPad, or another tab
export async function sync() {
  if (!S.ready || syncing || saving || S.busy || document.hidden) return;
  syncing = true;
  const { ok, data, head } = await api('/api/layout');
  syncing = false;
  if (saving || S.busy) return;
  const was = S.lost;
  S.lost = !ok;
  if (!ok) return status();
  const version = head.get('x-dpad-web');
  web ||= version;
  if (version && version !== web && !dirty() && !dialogOpen() && S.view !== 'setup') return location.reload();   // DPAD was updated
  const theirs = normalize(data), text = canon(theirs);
  etag = head.get('etag');
  if (text === saved) { if (was || dirty()) { validate(); status(); } return; }
  const clean = !dirty();
  for (const steps of [past, future]) steps.forEach((s, i) => { const l = JSON.parse(s); follow(l, base, theirs); steps[i] = JSON.stringify(l); });
  const took = follow(S.layout, base, theirs);
  base = clone(theirs);
  saved = text;
  if (clean) { checked = canon(S.layout); S.errors = []; }
  if (took.clash && !clashed) { clashed = true; toast('The layout was also changed somewhere else. Where both changed, this page wins.', true); }
  changed(took.pages || !document.getElementById('panel').contains(document.activeElement));
}

// Loads everything the editor cannot do without. Throws when DPAD does not answer.
export async function load() {
  const [a, l] = await Promise.all([api('/api/actions'), api('/api/layout')]);
  if (!a.ok || !l.ok) throw new Error('no answer');
  S.actions = a.data;
  S.layout = normalize(l.data);
  saved = checked = canon(S.layout);
  base = clone(S.layout);
  etag = l.head.get('etag');
  web = l.head.get('x-dpad-web') || '';
  S.notice = l.head.get('x-dpad-notice');
}
export function begin() {
  S.ready = true;
  setInterval(sync, POLL);
  document.addEventListener('visibilitychange', sync);
  addEventListener('beforeunload', (e) => { if (dirty()) e.preventDefault(); });
}
// Work that never reached DPAD before this page was closed or reloaded.
export function stash() {
  try { const text = sessionStorage.getItem(STASH); return text && text !== saved ? normalize(JSON.parse(text)) : null; } catch { return null; }
}
export const replace = (next) => edit(() => { whole = true; S.layout = next; S.page = 0; S.sel.clear(); }, { rebuild: true });

export async function loadCatalog() {
  const { ok, data } = await api('/api/catalog');
  if (ok) S.catalog = { apps: data.apps || [], packs: data.packs || [], players: data.players || [] };
  return ok;
}
export async function loadStatus() {
  const { ok, data } = await api('/api/status');
  if (ok) S.status = data;
  return ok;
}

// Live state, for the lists of running apps and connected devices. Listening only.
export function listen(onState = () => {}) {
  const ws = new WebSocket(`${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/editor/ws`);
  ws.onmessage = (e) => {
    const m = JSON.parse(e.data);
    if (m.t === 'welcome') S.state = m.state; else if (m.t === 'state') Object.assign(S.state, m.patch); else return;
    for (const fn of watchers) fn(S.state);
    onState(S.state);
  };
  ws.onclose = () => setTimeout(() => listen(onState), 3000);
}
export const watchers = new Set();
