// Says in plain words what a layout, page or tile does, so nobody accepts a file without knowing what it opens, types or presses.
import { spec } from './store.js';
import { niceKeys } from './fields.js';

// Characters that could hide or reorder text are shown by their number instead.
export const visible = (s) => String(s).replace(/\r?\n/g, ' ⏎ ').replace(/[\u0000-\u001f\u007f-\u009f\u200b-\u200f\u2028-\u202f\u2060-\u206f\ufeff\u00ad]/g, (c) => `[U+${c.charCodeAt(0).toString(16).padStart(4, '0')}]`);

function opens(r) {
  const what = visible(r.target);
  if (r.kind === 'url') return `the link ${what}`;
  if (r.kind === 'path') return what + (r.args?.length ? ` with the arguments ${r.args.map((a) => `"${visible(a)}"`).join(' ')}` : '');
  return `the app ${what}`;
}
// -> [[group, sentence]]
export function doing(action) {
  if (!action) return [];
  const a = action.args || {};
  switch (action.id) {
    case 'app.open': return [['Opens', opens(a)]];
    case 'app.close': return [['Other', `Closes the windows of ${visible(a.match)}`]];
    case 'key.shortcut': return [...(a.focus ? [['Opens', opens(a.focus)]] : []), ['Presses', visible(niceKeys(a.keys))]];
    case 'key.hold': return [['Presses', visible(niceKeys(a.keys)) + ', held while touched']];
    case 'text.type': return [['Types', visible(a.text)]];
    case 'macro.run': return (a.steps || []).flatMap((s) => doing(s.action));
    default: return [['Other', (spec(action.id)?.title || visible(action.id)) + (a.match ? ` (${visible(a.match)})` : '')]];
  }
}
export const ORDER = [['Opens', 'It opens'], ['Types', 'It types'], ['Presses', 'It presses'], ['Other', 'It also does']];
// Everything the pages can do: Map(group -> [{what, where}]), each different thing once.
const CONTROLS = {
  keyboard: 'Lets paired iPads type on this PC (keyboard tile)',
  trackpad: 'Lets paired iPads move and click the mouse (trackpad tile)',
  numpad: 'Lets paired iPads type numbers (number pad tile)',
  devices: 'Lets paired iPads change the sound output, Bluetooth and Wi-Fi (devices tile)',
  tabs: 'Lets paired iPads see, open and close browser tabs (tabs tile)',
};
export function review(pages) {
  const out = new Map(ORDER.map(([g]) => [g, new Map()]));
  for (const p of pages) if (p.autoOpen?.length) out.get('Other').set(`Shows the page "${visible(p.name)}" by itself when one of these is in front: ${p.autoOpen.map(visible).join(', ')}`, [visible(p.name)]);
  for (const p of pages) for (const t of p.tiles) {
    const where = `${visible(p.name)}: ${visible(t.label || t.kind)}`;
    const found = [...doing(t.action), ...(t.kind === 'music' ? (t.options?.favourites || []).map((f) => ['Opens', `the link ${visible(f.url)}`]) : [])];
    if (Object.hasOwn(CONTROLS, t.kind)) found.push(['Other', CONTROLS[t.kind]]);
    if (t.kind === 'folder') continue;
    for (const [g, what] of found) { const all = out.get(g); if (!all.has(what)) all.set(what, []); all.get(what).push(where); }
  }
  return out;
}
export const risky = (action) => (action.id === 'macro.run' ? (action.args.steps || []).map((s) => s.action) : [action]).filter((a) => spec(a.id)?.always_confirm).map((a) => spec(a.id).title);
