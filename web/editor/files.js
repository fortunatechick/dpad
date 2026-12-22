// Saving to a file and reading one back. A file from someone else is only data: it is checked by DPAD, everything it could
// open, type or press is listed, and nothing of it is used before the user agrees.
import { api, assetUrl, button, check, dialog, h, line, note, openFile, plural, problem, saveFile, toast } from './ui.js';
import { S, edit, replace, undo, validates } from './store.js';
import { changes, clone, freshPage, normalPage, normalTheme, normalize, themeId } from './model.js';
import { ORDER, review, visible } from './describe.js';
import { upload } from './pickers.js';
import { addPage } from './pages.js';

const MAX = 40_000_000;
const ASSET = /^[0-9a-f]{20}$/;

// ---------------------------------------------------------------- export
const iconsOf = (pages) => pages.flatMap((p) => [p.icon, ...p.tiles.flatMap((t) => [t.icon, t.customIcon])]).filter((i) => i?.startsWith('asset:')).map((i) => i.slice(6));
export const assetsOf = (pages, themes) => [...new Set([...iconsOf(pages), ...themes.map((t) => t.image).filter(Boolean)])];
async function pack(ids) {
  const out = {};
  for (const id of ids) {
    const res = await fetch(assetUrl(id)).catch(() => null);
    if (!res?.ok) { toast('One of your pictures could not be added to the file.', true); continue; }
    const bytes = new Uint8Array(await res.arrayBuffer());
    let text = '';
    for (let i = 0; i < bytes.length; i += 0x8000) text += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
    out[id] = btoa(text);
  }
  return out;
}
const fileName = (s) => s.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '') || 'dpad';
const write = (name, data) => saveFile(`${name}.dpad.json`, JSON.stringify(data, null, 1));
export async function exportLayout(l = S.layout) {
  write(`dpad-layout-${new Date().toLocaleDateString('en-CA')}`, { dpad: 'layout', format: 1, layout: l, pictures: await pack(assetsOf(l.pages, l.customThemes)) });
}
async function exportPage(p) {
  const page = clone({ ...p, grid: p.grid || S.layout.grid });
  page.tiles = page.tiles.filter((t) => t.kind !== 'folder');       // the pages they open are not in the file
  write('dpad-page-' + fileName(p.name), { dpad: 'page', format: 1, page, pictures: await pack(assetsOf([page], [])) });
}
export async function exportTheme(t) {
  write('dpad-theme-' + fileName(t.name), { dpad: 'theme', format: 1, theme: t, pictures: await pack(assetsOf([], [t])) });
}

// ---------------------------------------------------------------- import
class Refuse extends Error {}
const object = (v) => v && typeof v === 'object' && !Array.isArray(v);

// Text of a file -> {kind, layout | page | theme, pictures}. Throws Refuse with a sentence for the user.
export function read(source) {
  let raw;
  try { raw = JSON.parse(source.replace(/^\ufeff/, '')); } catch { throw new Refuse('This is not a DPAD file, or it is damaged.'); }
  if (!object(raw)) throw new Refuse('This is not a DPAD file.');
  if (raw.format > 1) throw new Refuse('This file comes from a newer DPAD. Update DPAD first.');
  const kind = raw.dpad || (Array.isArray(raw.pages) ? 'layout' : Array.isArray(raw.tiles) ? 'page' : raw.colours ? 'theme' : null);
  const body = raw.dpad ? raw[raw.dpad] : raw, pictures = object(raw.pictures) ? raw.pictures : {};
  if (!['layout', 'page', 'theme'].includes(kind) || !object(body)) throw new Refuse('This is not a DPAD file.');
  for (const [id, data] of Object.entries(pictures)) if (!ASSET.test(id) || typeof data !== 'string') throw new Refuse('A picture in this file is damaged.');
  try {
    const checkPage = (p) => { if (!object(p) || !Array.isArray(p.tiles || []) || !(p.tiles || []).every((t) => object(t) && typeof t.kind === 'string')) throw new Error(); };
    if (kind === 'layout') { body.pages.forEach(checkPage); return { kind, layout: normalize(body), pictures }; }
    if (kind === 'page') { checkPage(body); return { kind, page: normalPage(body), pictures }; }
    return { kind, theme: normalTheme(body), pictures };
  } catch { throw new Refuse('This file is damaged or was changed by hand in a way DPAD cannot read.'); }
}

// Points every picture to its new id, or drops it: `to` maps an old id to a new one.
function remap(pages, themes, to) {
  const icon = (i) => (i?.startsWith('asset:') ? (to[i.slice(6)] ? 'asset:' + to[i.slice(6)] : null) : i);
  for (const p of pages) { p.icon = icon(p.icon); for (const t of p.tiles) { t.icon = icon(t.icon); t.customIcon = icon(t.customIcon); } }
  for (const t of themes) if (t.image) { t.image = to[t.image] || null; if (!t.image) t.pattern = 'none'; }
}
const parts = (f) => (f.kind === 'layout' ? [f.layout.pages, f.layout.customThemes] : f.kind === 'page' ? [[f.page], []] : [[], [f.theme]]);

// The layout as it would be after this import, for DPAD to check. Pictures are left out until the user agrees.
function trial(f) {
  const copy = clone(f);
  remap(...parts(copy), {});
  if (copy.kind === 'layout') return copy.layout;
  const next = clone(S.layout);
  if (copy.kind === 'page') next.pages.push(freshPage(next, copy.page));
  else next.customThemes.push({ ...copy.theme, id: themeId(next, String(copy.theme.name)) });
  return next;
}

export async function importFile(file) {
  if (file.size > MAX) return toast('This file is too large.', true);
  try { await importText(await file.text(), file.name); } catch (e) {
    if (!(e instanceof Refuse)) console.warn(e);
    dialog('Nothing was imported', [note(e instanceof Refuse ? e.message : 'This file could not be read.')], { close: 'Close' });
  }
}
export async function importText(source, name = 'this file') {
  const f = read(source), errors = await validates(trial(f));
  if (errors.length) throw new Refuse(`DPAD cannot use this file. ${errors[0].msg}${errors[0].loc ? ` (${visible(errors[0].loc)})` : ''}`);
  const [pages, themes] = parts(f), found = review(pages), pictures = assetsOf(pages, themes).filter((id) => f.pictures[id]);
  const lists = ORDER.filter(([g]) => found.get(g).size).map(([g, title]) => h('details', { className: 'section', open: true }, h('summary', { textContent: `${title} (${found.get(g).size})` }),
    h('ul', { className: 'review' }, ...[...found.get(g)].map(([what, where]) => h('li', {}, h('span', { textContent: what }), h('small', { textContent: where.slice(0, 3).join(', ') + (where.length > 3 ? ` and ${where.length - 3} more` : '') }))))));
  const what = f.kind === 'layout' ? `A whole layout: ${plural(pages.length, 'page')}, ${plural(pages.reduce((n, p) => n + p.tiles.length, 0), 'tile')}${themes.length ? `, ${plural(themes.length, 'theme')}` : ''}. It replaces your layout.`
    : f.kind === 'page' ? `One page, "${visible(f.page.name)}", with ${plural(f.page.tiles.length, 'tile')}. It is added to your pages.` : `One theme, "${visible(f.theme.name)}". It only changes colours and shapes.`;
  const acts = lists.length > 0, agree = check('I know where this file comes from, and this list looks right', false, (v) => { go.disabled = !v; });
  const go = button(f.kind === 'layout' ? 'Replace my layout' : f.kind === 'page' ? 'Add this page' : 'Add this theme', async () => {
    go.disabled = true;
    const to = {};
    for (const id of pictures) {
      const bytes = Uint8Array.from(atobSafe(f.pictures[id]), (c) => c.charCodeAt(0));
      const made = await upload(new Blob([bytes]));
      if (made) to[id] = made;
    }
    d.close();
    accept(f, to);
  }, 'primary');
  go.disabled = acts;
  const d = dialog(`Import ${visible(name)}`, [h('p', { textContent: what }), pictures.length ? note(`It brings ${plural(pictures.length, 'picture')}.`) : null,
    f.kind === 'layout' ? line(button('Save a backup of my layout first', () => exportLayout())) : null,
    acts ? note('Nothing runs now. These things happen only when someone taps the tiles on a paired iPad:') : f.kind === 'theme' ? null : note('Its tiles open, type and press nothing.', 'good'), ...lists, acts ? agree : null], { wide: true, actions: [go] });
}
const atobSafe = (s) => { try { return atob(s); } catch { return ''; } };
function accept(f, to) {
  remap(...parts(f), to);
  S.preview = null;
  if (f.kind === 'layout') { S.view = 'layout'; replace({ ...f.layout }); toast('Layout imported', false, undo); }
  else if (f.kind === 'page') addPage(f.page);
  else {
    const id = themeId(S.layout, f.theme.name);
    edit((l) => { l.customThemes.push({ ...f.theme, id }); l.theme = id; S.view = 'theme'; }, { rebuild: true });
    toast(`Theme "${f.theme.name}" added`, false, undo);
  }
}

// ---------------------------------------------------------------- the panel
const when = (b) => { const at = b.saved ?? b.time ?? b.ts ?? b.at; return at ? new Date(at < 1e12 ? at * 1000 : at).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' }) : String(b.name || b.id); };
export function filesPanel() {
  const backups = h('div', { className: 'stack' });
  api('/api/backups').then((r) => {
    if (!r.ok || !Array.isArray(r.data)) return;
    backups.replaceChildren(h('h3', { textContent: 'Earlier versions' }), note('DPAD keeps the last versions by itself. Restoring can be undone.'),
      ...(r.data.length ? r.data.map((b) => line(h('span', { className: 'grow' }, h('span', { textContent: when(b) }), h('small', { textContent: `${plural(b.pages, 'page')}, ${plural(b.tiles, 'tile')}` })), button('Restore', () => restore(b), '', { aria: { label: `Restore the version of ${when(b)}` } }))) : [note('No earlier versions yet.')]));
  });
  const pick = h('select', { aria: { label: 'Page to export' } }, ...S.layout.pages.map((p, i) => h('option', { value: String(i), textContent: p.name, selected: i === S.page })));
  return [h('h2', { textContent: 'Import and export' }),
    h('h3', { textContent: 'Save to a file' }), note('As a backup, for another PC, or to share. Pictures are included. Look through it before you share it: typed text, links and file paths are part of it.'),
    button('Export everything', () => exportLayout(), 'primary'), line(pick, button('Export this page', () => exportPage(S.layout.pages[+pick.value]))),
    h('h3', { textContent: 'Read a file' }), note('A layout, a page or a theme. You see what is in it before anything changes.'),
    button('Import a file', async () => { const f = await openFile('.json,.dpad,application/json'); if (f) importFile(f); }), backups,
    h('h3', { textContent: 'Start over' }), note('Setup builds a new layout from a few questions.'), button('Run setup again', () => { location.hash = '#setup'; })];
}
async function restore(b) {
  const r = await api('/api/backups/' + encodeURIComponent(b.id ?? b.name));
  if (!r.ok) return toast(problem(r), true);
  const next = normalize(r.data.layout || r.data);
  if ((await validates(next)).length) return toast('That version can no longer be used.', true);
  const list = changes(S.layout, next);
  if (!list.length) return toast('That version is the same as what you have now.');
  const go = button('Restore', () => { d.close(); replace(next); toast('Restored', false, undo); }, 'primary');
  const d = dialog(`Restore the version of ${when(b)}?`, [note('This is what changes. Undo brings the layout of now back.'), h('ul', { className: 'review' }, ...list.map((t) => h('li', { textContent: visible(t) })))], { actions: [go] });
}
