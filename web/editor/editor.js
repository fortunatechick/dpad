// The editor page: sections, side panel, error messages and keys. The parts are in their own files.
import { $, ask, button, check, dialog, dialogOpen, h, note, select } from './ui.js';
import { S, begin, edit, hasRedo, hasUndo, listen, load, loadCatalog, loadStatus, page, redo, replace, save, stash, undo } from './store.js';
import { KINDS } from './model.js';
import { SCREENS, draw, fit, openLive, place, setView, tileOf, view } from './canvas.js';
import { addTile, copyTiles, duplicateTiles, nudge, pasteTiles, removeTiles, tilePanel } from './tiles.js';
import { packsPanel, pagePanel, strip } from './pages.js';
import { themePanel } from './themes.js';
import { settingsPanel } from './settings.js';
import { filesPanel, importFile } from './files.js';
import { extensionBox, healthPanel, pairBox } from './health.js';
import { leaveSetup, setupPanel, startSetup } from './setup.js';

const VIEWS = { layout: 'Pages and tiles', theme: 'Theme', settings: 'Settings', files: 'Import and export', health: 'Health' };
const PANELS = { layout: () => (S.sel.size ? tilePanel() : pagePanel()), packs: packsPanel, theme: themePanel, settings: settingsPanel, files: filesPanel, health: healthPanel, setup: setupPanel };

function go(name) {
  if (S.view === 'setup' && name !== 'setup') leaveSetup();
  S.view = name;
  S.preview = null;
  S.sel.clear();
  S.render(true);
}

// ---------------------------------------------------------------- drawing
// rebuild redraws the side panel. Typing leaves it alone, so the caret stays put.
let drawn = '';
S.render = (rebuild) => {
  for (const id of S.sel) if (!page().tiles.some((t) => t.id === id)) S.sel.delete(id);
  if (S.view === 'packs' && !S.preview) S.sel.clear();
  $('undo').disabled = !hasUndo();
  $('redo').disabled = !hasRedo();
  document.body.classList.toggle('setup', S.view === 'setup');
  for (const b of $('views').children) b.setAttribute('aria-current', b.dataset.view === S.view || (S.view === 'packs' && b.dataset.view === 'layout') ? 'page' : 'false');
  const onTab = $('pages').contains(document.activeElement);
  strip();
  if (rebuild) panel();
  if (onTab) (S.view === 'packs' ? $('panel').querySelector('button') : $('pages').querySelector('[aria-current=page]'))?.focus({ preventScroll: true });
  $('notice').hidden = !S.preview;
  $('notice').textContent = S.view === 'setup' ? 'Preview. This is how your pad will look.' : 'Preview. Nothing has been added yet.';
  draw();
};
function panel() {
  const p = $('panel'), key = [S.view, S.view === 'layout' ? page().id + [...S.sel] : ''].join(), stay = key === drawn;
  // The same panel again: keep which sections are open, the scroll position and the focused control.
  const open = new Map([...p.querySelectorAll('details')].map((d) => [d.dataset.key, d.open])), top = p.scrollTop;
  const all = () => [...p.querySelectorAll('input,select,textarea,button')], label = (n) => (n?.getAttribute('aria-label') || n?.labels?.[0]?.textContent || n?.textContent || '') + '|' + n?.tagName;
  const focus = stay && p.contains(document.activeElement) ? [label(document.activeElement), all().filter((n) => label(n) === label(document.activeElement)).indexOf(document.activeElement)] : null;
  p.replaceChildren(...PANELS[S.view]().flat().filter(Boolean));
  if (stay) for (const d of p.querySelectorAll('details')) if (open.has(d.dataset.key)) d.open = open.get(d.dataset.key);
  p.scrollTop = stay ? top : 0;
  if (focus) all().filter((n) => label(n) === focus[0])[Math.max(0, focus[1])]?.focus({ preventScroll: true });
  drawn = key;
  mark();
}

// ---------------------------------------------------------------- what is wrong, and where
const STATUS = { lost: 'DPAD is not answering. Your changes are kept here.', errors: 'Not saved yet. Something is missing.', saving: 'Saving', saved: 'Saved' };
S.status_ = (kind) => {
  $('status').textContent = STATUS[kind];
  $('status').className = kind;
  $('errors').replaceChildren(...(kind === 'lost' ? [] : S.errors.slice(0, 20)).map((e) => h('li', {}, button(where(e.loc) + e.msg, () => reveal(e.loc)))));
  mark();
  place();
};
function where(loc) {
  const t = tileOf(loc), m = /^pages\.(\d+)/.exec(loc), p = m && S.layout.pages[m[1]];
  if (p) return `${p.name || 'Page'}${t ? ', ' + (t.label || KINDS[t.kind]?.[0] || 'tile') : ''}: `;
  if (loc.startsWith('customThemes')) return 'Theme: ';
  return loc.startsWith('settings') ? 'Settings: ' : '';
}
function reveal(loc) {
  const t = tileOf(loc), m = /^pages\.(\d+)/.exec(loc);
  S.preview = null;
  if (m) S.page = +m[1];
  S.sel = new Set(t ? [t.id] : []);
  S.view = m ? 'layout' : loc.startsWith('customThemes') ? 'theme' : 'settings';
  const c = /^customThemes\.(\d+)/.exec(loc);
  if (c && S.layout.customThemes[c[1]] && S.layout.theme !== S.layout.customThemes[c[1]].id) edit((l) => { l.theme = l.customThemes[c[1]].id; });
  S.render(true);
  const box = nearest(loc);
  for (let d = box?.closest('details'); d; d = d.parentElement.closest('details')) d.open = true;
  box?.scrollIntoView({ block: 'center' });
  box?.querySelector('input,select,textarea,button')?.focus();
}
// The field an error belongs to: the one with the longest matching path.
function nearest(loc) {
  let best = null;
  for (const n of $('panel').querySelectorAll('[data-loc]')) if ((loc === n.dataset.loc || loc.startsWith(n.dataset.loc + '.')) && (!best || n.dataset.loc.length >= best.dataset.loc.length)) best = n;
  return best;
}
function mark() {
  for (const n of $('panel').querySelectorAll('.wrong')) n.remove();
  for (const n of $('panel').querySelectorAll('.has-error')) { n.classList.remove('has-error'); n.querySelector('input,select,textarea')?.removeAttribute('aria-invalid'); }
  for (const e of S.errors) {
    const box = nearest(e.loc);
    if (!box || box.querySelector(':scope > .wrong')) continue;
    box.classList.add('has-error');
    box.querySelector('input,select,textarea')?.setAttribute('aria-invalid', 'true');
    box.append(h('p', { className: 'wrong', textContent: e.msg }));
  }
}

// ---------------------------------------------------------------- keys
addEventListener('keydown', (e) => {
  if (!S.ready || dialogOpen()) return;
  const k = e.key.toLowerCase(), ctrl = e.ctrlKey || e.metaKey, typing = e.target.matches('input:not([type=checkbox],[type=range]),textarea,select'), act = (fn) => { e.preventDefault(); fn(); };
  if (ctrl && k === 'z') return act(e.shiftKey ? redo : undo);
  if (ctrl && k === 'y') return act(redo);
  if (ctrl && k === 's') return act(save);
  if (k === 'escape' && S.sel.size === 1 && $('panel').contains(e.target)) return act(() => $('over').querySelector(`[data-id="${[...S.sel][0]}"]`)?.focus());
  if (typing || S.view !== 'layout' || getSelection()?.toString()) return;
  if (ctrl && k === 'v') return act(() => pasteTiles());
  if (ctrl && k === 'a') return act(() => { S.sel = new Set(page().tiles.map((t) => t.id)); S.render(true); });
  if (!S.sel.size) return;
  if (ctrl && k === 'c') act(() => copyTiles());
  else if (ctrl && k === 'x') act(() => copyTiles(true));
  else if (ctrl && k === 'd') act(duplicateTiles);
  else if (k === 'delete') act(removeTiles);
  else if (k === 'escape') act(() => { S.sel.clear(); S.render(true); });
  else if (k.startsWith('arrow') && !e.target.matches('input,summary')) act(() => nudge({ arrowleft: -1, arrowright: 1 }[k] || 0, { arrowup: -1, arrowdown: 1 }[k] || 0, e.shiftKey));
});
addEventListener('hashchange', route);
function route() {
  const name = location.hash.slice(1), home = () => { if (location.hash === '#' + name) history.replaceState(null, '', location.pathname); };
  document.querySelectorAll('dialog[open]').forEach((d) => d.close());
  if (name === 'setup') { S.view = 'setup'; S.sel.clear(); startSetup(); S.render(true); }
  else if (name === 'pair') dialog('Pair an iPad', [pairBox()], { close: 'Close', wide: true, onclose: home });
  else if (name === 'extension') dialog('Add the extension to a browser', [extensionBox()], { close: 'Close', wide: true, onclose: home });
  else if (VIEWS[name]) go(name);
}

// ---------------------------------------------------------------- start
function wire() {
  $('views').append(...Object.entries(VIEWS).map(([id, name]) => button(name, () => { if (location.hash) history.replaceState(null, '', location.pathname); go(id); }, '', { data: { view: id } })));
  $('undo').onclick = undo;
  $('redo').onclick = redo;
  $('over').onpointerdown = (e) => { if (e.target === $('over') && S.sel.size) { S.sel.clear(); S.render(true); } };
  $('tools').append(button('+ Add a tile', () => { if (S.view !== 'layout') go('layout'); addTile(); }),
    h('label', {}, h('span', { textContent: 'Show as ' }), select(Object.entries(SCREENS).map(([id, [name]]) => [id, name]), view.screen, (v) => setView({ screen: v }))),
    check('Upright', view.upright, (v) => setView({ upright: v })), check('Show closed apps', view.closed, (v) => { setView({ closed: v }); }));
  $('tools').querySelectorAll('.check')[1].title = 'Some tiles are shown only while their app is open. Tick this to see and arrange all of them.';
  new ResizeObserver(fit).observe($('fit'));
  // A DPAD file can be dropped anywhere.
  addEventListener('dragover', (e) => { if (e.dataTransfer?.types.includes('Files')) e.preventDefault(); });
  addEventListener('drop', (e) => { const f = e.dataTransfer?.files[0]; if (f) { e.preventDefault(); if (S.ready && !dialogOpen()) importFile(f); } });
}
async function start() {
  await load();
  wire();
  await openLive();
  await Promise.all([loadCatalog(), loadStatus()]);
  const kept = stash();
  begin();
  S.render(true);
  S.status_('saved');
  listen();
  if (S.notice) dialog('About your layout', [note(S.notice)], { close: 'OK' });
  if (location.hash) route(); else if (S.status?.firstRun) location.hash = '#setup';
  if (kept && await ask('Bring back your changes?', 'This page was closed before your last changes reached DPAD.', 'Bring them back')) replace(kept);
}
// Usually an update that is waiting for a restart. Look again until DPAD answers, then start afresh.
start().catch((e) => {
  console.warn(e);
  const old = e.message === 'old host';
  $('status').textContent = old ? 'Waiting for a restart' : 'Not connected';
  $('stop').textContent = old ? 'DPAD was updated and needs a restart. Click its icon near the clock on the taskbar and choose Restart. This page then opens by itself.'
    : 'DPAD is not answering. Start it, and this page opens by itself.';
  $('stop').hidden = false;
  setInterval(async () => {
    try { if ((await fetch('/editor/live')).ok) location.reload(); } catch { /* still restarting */ }
  }, 1500);
});
