// Choosing a theme, and building one. The framed pad shows every change at once.
import { THEMES as LOOKS } from '/pad/theme.js';
import { ask, button, check, choice, colour, h, line, note, openFile, range, section, text, toast } from './ui.js';
import { S, edit, undo } from './store.js';
import { FONTS, PATTERNS, THEMES, clone, fixContrast, normalTheme, themeId, weak } from './model.js';
import { look } from './canvas.js';
import { pictures } from './pickers.js';
import { exportTheme, importFile } from './files.js';

const FONT_NAMES = { system: 'Plain', rounded: 'Rounded', serif: 'Book', mono: 'Typed, even width', condensed: 'Narrow', typewriter: 'Typewriter', handwritten: 'Handwritten' };
const PATTERN_NAMES = { none: 'Plain colour', dots: 'Dots', grid: 'Grid lines', scanlines: 'Scan lines', gradient: 'Gradient', image: 'Your picture' };
const COLOUR_NAMES = { bg: 'Page background', tile: 'Tiles', tile2: 'Keys and raised parts', line: 'Edges', text: 'Text', dim: 'Quiet text', accent: 'Accent', onAccent: 'Text on the accent', warn: 'Warnings', bad: 'Errors' };
export const themeName = (l, id) => LOOKS[id]?.[0] || l.customThemes.find((t) => t.id === id)?.name || id;

// A small picture of a theme, in its own colours. No layout is needed, so setup uses it too.
export function themeCard(l, id, on, pick) {
  const own = l.customThemes.find((t) => t.id === id), c = own?.colours || look(id)?.colours, radius = Math.min(10, (own?.radius ?? look(id)?.radius ?? 8) / 2);
  const face = h('span', { className: 'look', style: c ? { background: c.bg, color: c.text } : {} }, ...(c ? [c.tile, c.tile2, c.accent] : []).map((v) => h('i', { style: { background: v, 'border-color': c.line, 'border-radius': radius + 'px' } })));
  return h('button', { type: 'button', className: 'theme', onclick: () => pick(id), aria: { pressed: String(on) } }, face, h('strong', { textContent: own?.name || LOOKS[id]?.[0] || id }), h('small', { textContent: own ? 'Yours' : LOOKS[id]?.[1] || '' }));
}
export const themeCards = (l, now, pick) => h('div', { className: 'themes' }, ...[...l.customThemes.map((t) => t.id), ...THEMES].map((id) => themeCard(l, id, id === now, pick)));

function make(from) {
  const l = S.layout, own = l.customThemes.find((t) => t.id === from), base = look(from);
  if (l.customThemes.length >= 30) return toast('30 themes of your own is the most.', true);
  const name = `My ${themeName(l, from)}`.slice(0, 30), id = themeId(l, name);
  const next = own ? { ...clone(own), id, name: `${own.name.slice(0, 25)} copy` } : normalTheme({ id, name, dark: base?.dark ?? true, radius: base?.radius ?? 14, colours: base?.colours });
  edit(() => { l.customThemes.push(next); l.theme = id; }, { rebuild: true });
  toast('This copy is yours to change. The original stays as it is.');
}
async function drop(t) {
  if (!(await ask('Delete this theme?', `"${t.name}" is removed and the pad goes back to Graphite.`, 'Delete', true))) return;
  edit((l) => { l.customThemes = l.customThemes.filter((x) => x.id !== t.id); if (l.theme === t.id) l.theme = 'graphite'; }, { rebuild: true });
  toast(`Deleted "${t.name}"`, false, undo);
}

export function themePanel() {
  const l = S.layout, i = l.customThemes.findIndex((t) => t.id === l.theme), own = l.customThemes[i];
  return [h('h2', { textContent: 'Theme' }), ...(own ? builder(own, `customThemes.${i}`) : [note('Pick a look. The pad changes at once.')]),
    own ? h('h3', { textContent: 'All themes' }) : null,
    themeCards(l, l.theme, (id) => edit(() => { l.theme = id; }, { rebuild: true })),
    line(own ? null : button(`Change the colours of ${themeName(l, l.theme)}`, () => make(l.theme), 'primary'), button('Import a theme', async () => { const f = await openFile('.json,.dpad,application/json'); if (f) importFile(f); }))];
}

function builder(t, loc) {
  const set = (k, rebuild = false) => (v) => edit(() => { t[k] = v; }, { key: t.id + k, rebuild });
  const warn = h('div', { className: 'stack' });
  const judge = () => {
    const found = weak(t.colours);
    warn.replaceChildren(...(found.length ? [h('div', { className: 'group stack warnbox', aria: { role: 'status' } },
      h('strong', { textContent: 'Some parts are hard to read' }), ...found.map((p) => note(`${p.what}: contrast ${p.now.toFixed(1)}, at least ${p.need} is needed.`)),
      button('Fix it for me', () => edit(() => { t.colours = fixContrast(t.colours); }, { rebuild: true }), 'primary'))] : [note('Everything is easy to read.', 'good')]));
  };
  judge();
  const paint = (k) => colour(COLOUR_NAMES[k], t.colours[k], (v) => { edit(() => { t.colours[k] = v; }, { key: t.id + k }); judge(); }, { loc: `${loc}.colours.${k}` });
  const picture = t.pattern === 'image' ? pictures(t.image, (id) => edit(() => { t.image = id; }, { rebuild: true })) : null;
  return [
    text('Name', t.name, set('name'), { maxLength: 30, loc: loc + '.name' }), warn,
    section('Colours', ['bg', 'tile', 'text', 'accent', 'onAccent', 'tile2', 'line', 'dim', 'warn', 'bad'].map(paint), true),
    section('Shape and letters', [
      range('Round corners', t.radius, set('radius'), { min: 0, max: 40, step: 1, show: (v) => v + ' px', loc: loc + '.radius' }),
      range('Edge thickness', t.border, set('border'), { min: 0, max: 6, step: 1, show: (v) => v + ' px', loc: loc + '.border' }),
      range('Shadow', t.shadow, set('shadow'), { min: 0, max: 1, show: (v) => Math.round(v * 100) + '%', loc: loc + '.shadow' }),
      choice('Letters', FONTS.map((f) => [f, FONT_NAMES[f]]), t.font, set('font'), { loc: loc + '.font' }),
      check('This is a dark theme', t.dark, set('dark'), { loc: loc + '.dark' })]),
    section('Background', [
      choice('Pattern', PATTERNS.map((p) => [p, PATTERN_NAMES[p]]), t.pattern, (v) => edit(() => { t.pattern = v; if (v !== 'image') t.image = null; }, { rebuild: true }), { loc }),
      picture], t.pattern !== 'none'),
    h('div', { className: 'line wrap' }, button('Duplicate', () => make(t.id)), button('Export', () => exportTheme(t)), button('Delete', () => drop(t), 'danger')),
  ];
}
