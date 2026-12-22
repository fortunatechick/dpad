// Pages: the strip above the pad, the page panel, and ready-made pages.
import { $, api, button, check, choice, drawing, face, finder, group, h, iconButton, line, note, number, plural, problem, section, text, toast } from './ui.js';
import { S, edit, page, undo } from './store.js';
import { allIds, clone, freshPage, newId, normalPage, refit } from './model.js';
import { pickIcon, pickProgram, programName } from './pickers.js';
import { open } from './canvas.js';
import { addTile, hasClip, pasteTiles } from './tiles.js';

export function strip() {
  const names = S.layout.pages.map((p, i) => {
    const b = h('button', { type: 'button', className: 'pagetab', draggable: true, onclick: () => open(i), aria: { current: i === S.page && !S.preview ? 'page' : 'false' } },
      p.icon ? face(p.icon) : null, h('span', { textContent: p.name || '(no name)' }), p.nav ? null : h('small', { textContent: 'hidden' }));
    b.ondragstart = (e) => { e.dataTransfer.setData('application/x-dpad-page', String(i)); e.dataTransfer.effectAllowed = 'move'; };
    b.ondragover = (e) => { if (e.dataTransfer.types.includes('application/x-dpad-page')) { e.preventDefault(); b.classList.add('drop'); } };
    b.ondragleave = () => b.classList.remove('drop');
    b.ondrop = (e) => { e.preventDefault(); move(+e.dataTransfer.getData('application/x-dpad-page'), i); };
    return b;
  });
  $('pages').replaceChildren(...names, button('+ Page', () => { S.view = 'packs'; S.sel.clear(); S.render(true); }, 'quiet', { title: 'Add an empty or ready-made page' }));
}
function move(from, to) {
  if (from === to || !S.layout.pages[from]) return;
  const next = [...S.layout.pages];
  next.splice(to, 0, ...next.splice(from, 1));
  if (!next[0].nav) return toast('The first page must be in the bar.', true);
  edit(() => { S.layout.pages = next; S.page = to; S.sel.clear(); }, { rebuild: true });
}
function add(p, message) {
  if (S.layout.pages.length >= 30) return toast('30 pages is the most.', true);
  S.preview = null;
  edit(() => { S.layout.pages.push(p); S.page = S.layout.pages.length - 1; S.sel.clear(); S.view = 'layout'; }, { rebuild: true });
  toast(message, false, undo);
}
export const addPage = (p, message = `"${p.name}" added`) => add(freshPage(S.layout, p), message);
const blank = () => add(normalPage({ id: newId(allIds(S.layout), 'p'), name: 'New page' }), 'Empty page added');
function remove() {
  const p = page();
  // Folder tiles that open this page go with it; undo brings both back.
  edit((l) => {
    l.pages.splice(S.page, 1);
    for (const q of l.pages) q.tiles = q.tiles.filter((t) => !(t.kind === 'folder' && t.options.page === p.id));
    l.pages[0].nav = true;
    S.sel.clear();
    S.page = Math.max(0, S.page - 1);
  }, { rebuild: true });
  toast(`Deleted "${p.name}"`, false, undo);
}

// Another grid: tiles that no longer fit are moved or made smaller. False when there is no room for all of them.
export function regrid(list, g, apply) {
  if (!(Number.isInteger(g.cols) && Number.isInteger(g.rows) && g.cols >= 2 && g.cols <= 16 && g.rows >= 2 && g.rows <= 12)) return false;
  const next = list.map((p) => refit(p.tiles, g));
  if (next.includes(null)) { toast('The tiles do not fit in so few cells. Remove some first.', true); return false; }
  edit(() => { list.forEach((p, i) => { p.tiles = next[i]; }); apply(); }, { key: 'grid' });
  return true;
}
export function gridFields(g, list, apply, loc) {
  const one = (k, label, min, max) => {
    const box = number(label, g[k], (v) => { const ok = regrid(list, { ...g, [k]: v }, () => { g[k] = v; apply?.(); }); box.querySelector('input').setAttribute('aria-invalid', String(!ok)); }, { min, max, step: 1, loc: `${loc}.${k}` });
    return box;
  };
  return line(one('cols', 'Columns (2 to 16)', 2, 16), one('rows', 'Rows (2 to 12)', 2, 12));
}

export function pagePanel() {
  const p = page(), i = S.page, loc = `pages.${i}`, last = S.layout.pages.length - 1;
  const left = iconButton('arrow-left', 'Move this page left', () => move(i, i - 1)), right = iconButton('arrow-right', 'Move this page right', () => move(i, i + 1));
  left.disabled = !i;
  right.disabled = i === last;
  const del = button('Delete page', remove, 'danger');
  del.disabled = !last;
  const icon = h('button', { type: 'button', className: 'row', onclick: () => pickIcon(p.icon, (name) => edit(() => { p.icon = name; }, { rebuild: true }), 'No icon') }, p.icon ? face(p.icon) : null, h('span', { textContent: p.icon ? 'Change' : 'No icon' }));
  const own = check('This page has its own grid', !!p.grid, (on) => {
    if (on) edit(() => { p.grid = clone(S.layout.grid); }, { rebuild: true });
    else if (regrid([p], S.layout.grid, () => { p.grid = null; })) S.render(true); else own.querySelector('input').checked = true;
  }, { loc: loc + '.grid' });
  return [
    line(h('h2', { className: 'grow', textContent: 'Page' }), left, right),
    text('Name', p.name, (v) => edit(() => { p.name = v; }, { key: p.id + '.name' }), { maxLength: 30, loc: loc + '.name' }),
    group('Icon', [icon], { loc: loc + '.icon', hint: 'Shown in the bar if you turn on icons under Settings.' }),
    line(p.tiles.length ? null : button('+ Add a tile', addTile, 'primary'), hasClip() ? button('Paste', () => pasteTiles()) : null),
    p.tiles.length ? note('Click a tile to change it. Drag it to move it, or drag its corner to resize it. With the keyboard: Enter, arrow keys, and Shift with arrow keys.') : note('This page is empty. Add your first tile.'),
    i ? check('Show it in the bar', p.nav, (v) => edit(() => { p.nav = v; }), { loc: loc + '.nav', hint: 'A hidden page is opened by a folder tile.' }) : null,
    section('Open by itself', [
      note('The iPad shows this page while one of these apps is in front on this PC.'),
      ...p.autoOpen.map((exe, n) => line(h('span', { className: 'grow cut', textContent: `${programName(exe)} (${exe})` }), iconButton('x', `Remove ${exe}`, () => edit(() => { p.autoOpen.splice(n, 1); }, { rebuild: true })))),
      p.autoOpen.length < 20 ? button('Add an app', () => pickProgram((exe) => { if (!p.autoOpen.some((x) => x.toLowerCase() === exe.toLowerCase())) edit(() => { p.autoOpen.push(exe); }, { rebuild: true }); })) : null,
      S.layout.settings.followApps ? null : note('This is turned off for all pages under Settings.', 'warn')], p.autoOpen.length > 0),
    section('Grid', [own, p.grid ? gridFields(p.grid, [p], null, loc + '.grid') : note(`Uses the usual ${S.layout.grid.cols} by ${S.layout.grid.rows} grid from Settings.`)]),
    line(button('Duplicate page', () => addPage({ ...p, name: (p.name + ' copy').slice(0, 30) })), del),
  ];
}

// ---------------------------------------------------------------- ready-made pages
let shown = null;      // {id, page} being previewed
export function packsPanel() {
  const rows = (q) => S.catalog.packs.filter((k) => (k.name + ' ' + (k.about || '')).toLowerCase().includes(q)).sort((a, b) => here(b) - here(a) || a.name.localeCompare(b.name))
    .map((k) => h('button', { type: 'button', className: 'row two', onclick: () => preview(k), aria: { pressed: String(shown?.id === k.id && !!S.preview) } }, h('span', { textContent: k.name + (here(k) ? ', installed' : '') }), h('small', { textContent: k.about || '' })));
  const { search, list } = finder('Search ready-made pages', rows);
  const ready = S.preview && shown;
  return [line(h('h2', { className: 'grow', textContent: 'Add a page' }), iconButton('x', 'Close', () => { S.view = 'layout'; S.preview = null; S.render(true); })),
    button('Start with an empty page', blank),
    ready ? h('div', { className: 'group stack' }, note(`On the left is "${shown.page.name}" with ${plural(shown.page.tiles.length, 'tile')}. Nothing has been added yet.`), button('Add this page', () => addPage(shown.page), 'primary')) : null,
    h('h3', { textContent: 'Ready-made pages' }), ...(S.catalog.packs.length ? [search, list] : [note('No ready-made pages were found.')])];
}
const here = (k) => !!S.catalog.apps.find((a) => a.id === k.app || a.pack === k.id)?.installed;
async function preview(k) {
  const r = await api('/api/packs/' + encodeURIComponent(k.id));
  if (!r.ok) return toast(problem(r), true);
  if (S.view !== 'packs') return;
  shown = { id: k.id, page: normalPage(r.data) };
  const next = clone(S.layout), p = freshPage(next, shown.page);
  next.pages.push({ ...p, nav: true });
  S.preview = { layout: next, page: p.id };
  S.render(true);
}
