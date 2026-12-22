// Small building blocks: elements, labelled fields, dialogs, messages, and calls to the host.
import { ICONS, icon } from '/pad/icons.js';

export const $ = (id) => document.getElementById(id);

// Properties, plus `data` and `aria` objects. Text always goes in as text, never as HTML.
export function h(tag, props = {}, ...kids) {
  const n = document.createElement(tag), { data, aria, style, ...rest } = props;
  Object.assign(n, rest);
  if (style) for (const [k, v] of Object.entries(style)) n.style.setProperty(k, v);
  for (const [k, v] of Object.entries(data || {})) n.dataset[k] = v;
  for (const [k, v] of Object.entries(aria || {})) n.setAttribute(k === 'role' ? k : 'aria-' + k, v);
  n.append(...kids.flat().filter((k) => k !== null && k !== undefined && k !== false));
  return n;
}
export const button = (text, onclick, className = '', props = {}) => h('button', { type: 'button', textContent: text, onclick, className, ...props });
export const note = (text, className = '') => h('p', { className: 'note ' + className, textContent: text });
export const line = (...kids) => h('div', { className: 'line' }, ...kids);
export const cap = (s) => (s ? s[0].toUpperCase() + s.slice(1) : s);
export const plural = (n, one, many = one + 's') => `${n} ${n === 1 ? one : many}`;

// ---------------------------------------------------------------- icons
export const assetUrl = (id) => '/api/assets/' + id;
// Only drawings from our own table are ever parsed as markup.
export function drawing(name) {
  const s = h('span', { className: 'ic', aria: { hidden: 'true' } });
  s.innerHTML = icon(Object.hasOwn(ICONS, name) ? name : 'app');
  return s;
}
export function face(name, logo = null) {
  if (name?.startsWith('emoji:')) return h('span', { className: 'ic emoji', textContent: name.slice(6), aria: { hidden: 'true' } });
  if (name?.startsWith('asset:')) return picture(assetUrl(name.slice(6)), 'image');
  if (!name && logo) return picture(logo, 'app');
  return drawing(name || 'app');
}
export function picture(src, fallback = 'app') {
  const box = h('span', { className: 'ic', aria: { hidden: 'true' } });
  const img = h('img', { src, alt: '', loading: 'lazy', draggable: false });
  img.onerror = () => box.replaceWith(drawing(fallback));
  box.append(img);
  return box;
}
export const logoUrl = (kind, target) => '/api/logo?' + new URLSearchParams({ kind, target });
export function iconButton(name, label, onclick, className = '') {
  return h('button', { type: 'button', className: 'icon ' + className, title: label, onclick, aria: { label } }, drawing(name));
}

// ---------------------------------------------------------------- fields
// Every control has a label, and `loc`: where its value lives in the layout, so an error from the host lands beside it.
let ids = 0;
export function field(label, control, { loc, hint } = {}) {
  const input = control.matches('input,textarea,select') ? control : control.querySelector('input,textarea,select');
  const box = h('div', { className: 'field' });
  if (loc) box.dataset.loc = loc;
  if (input) input.id ||= 'f' + ++ids;
  const n = hint ? note(hint) : null;
  if (n && input) { n.id = 'n' + ++ids; input.setAttribute('aria-describedby', n.id); }
  box.append(h('label', { textContent: label, htmlFor: input?.id || '' }), control, ...(n ? [n] : []));
  return box;
}
export function group(label, kids, { loc, hint } = {}) {
  const box = h('div', { className: 'field', aria: { role: 'group', label } }, h('span', { className: 'cap', textContent: label }), ...kids, hint ? note(hint) : null);
  if (loc) box.dataset.loc = loc;
  return box;
}
export function select(options, value, onchange) {
  const s = h('select');
  for (const [v, text] of options) s.append(h('option', { value: v, textContent: text }));
  s.value = value;
  s.onchange = () => onchange(s.value);
  return s;
}
export const choice = (label, options, value, set, more) => field(label, select(options, value, set), more);
export function check(label, value, set, { loc, hint, disabled = false } = {}) {
  const c = h('input', { type: 'checkbox', checked: !!value, disabled });
  c.onchange = () => set(c.checked);
  const box = h('div', { className: 'field check' }, h('label', {}, c, h('span', { textContent: label })), hint ? note(hint) : null);
  if (loc) box.dataset.loc = loc;
  return box;
}
export function text(label, value, set, { loc, hint, area, ...props } = {}) {
  const i = h(area ? 'textarea' : 'input', { value: value ?? '', autocomplete: 'off', ...props });
  i.oninput = () => set(i.value);
  return field(label, i, { loc, hint });
}
// An empty box is null, which the host refuses with a message at this field.
export const number = (label, value, set, props = {}) => text(label, value, (v) => set(v === '' ? null : Number(v)), { type: 'number', step: 'any', ...props });
export function range(label, value, set, { min, max, step = 0.05, show = (v) => v, ...more }) {
  const say = h('output', { textContent: show(value) }), i = h('input', { type: 'range', min, max, step });
  i.value = value;
  i.setAttribute('aria-valuetext', show(value));
  i.oninput = () => { const v = Math.round(i.value * 100) / 100; say.textContent = show(v); i.setAttribute('aria-valuetext', show(v)); set(v); };
  const box = field(label, i, more);
  box.classList.add('range');
  box.firstChild.after(say);
  return box;
}
// A colour, by eye or as #rrggbb. With `clear`, it can also follow the theme.
export function colour(label, value, set, { clear = false, fallback = '#808080', loc } = {}) {
  const pick = h('input', { type: 'color', value: value || fallback, aria: { label: label + ', pick' } });
  const hex = h('input', { value: value || '', placeholder: clear ? 'Theme' : '#rrggbb', maxLength: 7, className: 'hex', spellcheck: false });
  const reset = clear ? iconButton('x', `${label}: follow the theme`, () => { hex.value = ''; pick.value = fallback; reset.disabled = true; set(null); }) : null;
  if (reset) reset.disabled = !value;
  pick.oninput = () => { hex.value = pick.value; if (reset) reset.disabled = false; set(pick.value); };
  hex.oninput = () => {
    const v = hex.value.trim().replace(/^#?([0-9a-f]{6})$/i, '#$1').toLowerCase();
    if (/^#[0-9a-f]{6}$/.test(v)) pick.value = v;
    if (reset) reset.disabled = !v;
    set(v || (clear ? null : ''));
  };
  const box = field(label, h('div', { className: 'line colour' }, hex, pick, reset), { loc });
  return box;
}
export function section(title, kids, open = false) {
  const d = h('details', { className: 'section', open }, h('summary', { textContent: title }), h('div', { className: 'stack' }, ...kids));
  d.dataset.key = title;
  return d;
}

// ---------------------------------------------------------------- messages and dialogs
let toastTimer = 0;
export function toast(message, bad = false, undo = null) {
  const t = $('toast');
  t.replaceChildren(h('span', { textContent: message }), ...(undo ? [button('Undo', () => { t.hidden = true; undo(); })] : []));
  t.hidden = false;
  t.classList.toggle('bad', bad);
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { t.hidden = true; }, bad || undo ? 8000 : 3500);
}
// An Undo offer is only true until the next change.
export const expire = () => { if ($('toast').querySelector('button')) $('toast').hidden = true; };
export const dialogOpen = () => !!document.querySelector('dialog[open]');
// Each dialog is its own element, so one may open above another. Returns it; close() removes it.
export function dialog(title, kids, { wide = false, close = 'Cancel', actions = [], onclose } = {}) {
  const head = h('h2', { textContent: title, id: 'd' + ++ids });
  const d = h('dialog', { className: wide ? 'wide' : '', aria: { labelledby: head.id } });
  d.append(head, h('div', { className: 'body stack' }, ...kids), h('div', { className: 'line end' }, close ? button(close, () => d.close()) : null, ...actions));
  // The browser reports a closed dialog only with its next frame, which a tab in the background does not get.
  let open = true;
  const shut = () => { if (open) { open = false; d.remove(); onclose?.(); } }, close_ = d.close;
  d.onclose = shut;
  d.close = () => { close_.call(d); shut(); };
  document.body.append(d);
  d.showModal();
  return d;
}
export function ask(title, message, yes, bad = false) {
  return new Promise((resolve) => {
    let answer = false;
    const d = dialog(title, [].concat(message).map((m) => (typeof m === 'string' ? h('p', { textContent: m }) : m)), {
      actions: [button(yes, () => { answer = true; d.close(); }, bad ? 'danger' : 'primary')], onclose: () => resolve(answer) });
  });
}
// A search box over a long list. rows(query) returns nodes. Down goes from the box into the list.
export function finder(placeholder, rows, className = 'list') {
  const search = h('input', { type: 'search', placeholder, aria: { label: placeholder } }), list = h('div', { className });
  const draw = () => {
    const found = rows(search.value.trim().toLowerCase());
    list.replaceChildren(...(found.length ? found : [note('Nothing found.')]));
  };
  search.oninput = draw;
  search.onkeydown = (e) => { if (e.key === 'ArrowDown') { e.preventDefault(); list.querySelector('button')?.focus(); } };
  list.onkeydown = (e) => {
    const step = { ArrowDown: 1, ArrowUp: -1 }[e.key];
    if (!step || className !== 'list') return;
    const all = [...list.querySelectorAll('button')], next = all[all.indexOf(document.activeElement) + step];
    e.preventDefault();
    (next || (step < 0 ? search : null))?.focus();
  };
  draw();
  return { search, list, draw };
}
export async function copyText(value) {
  try { await navigator.clipboard.writeText(value); toast('Copied'); } catch { toast('Could not copy. Select the text and press Ctrl+C.', true); }
}
export function saveFile(name, data, type = 'application/json') {
  const a = h('a', { href: URL.createObjectURL(new Blob([data], { type })), download: name });
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 2000);
}
export function openFile(accept) {
  return new Promise((resolve) => {
    const i = h('input', { type: 'file', accept });
    i.onchange = () => resolve(i.files[0] || null);
    i.oncancel = () => resolve(null);
    i.click();
  });
}

// ---------------------------------------------------------------- host
// Never throws: status 0 means that nothing answered.
export async function api(path, method = 'GET', body, headers = {}) {
  let res;
  const json = body !== undefined && !(body instanceof Blob);
  try {
    res = await fetch(path, { method, cache: 'no-store', headers: { ...(json ? { 'Content-Type': 'application/json' } : {}), ...headers },
      body: json && typeof body !== 'string' ? JSON.stringify(body) : body });
  } catch { return { status: 0, ok: false, data: { err: 'DPAD is not answering. Is it still running?' }, head: new Headers() }; }
  const data = await res.json().catch(() => ({ err: res.status === 404 ? 'This version of DPAD cannot do that yet.' : `DPAD answered with error ${res.status}.` }));
  return { status: res.status, ok: res.ok, data, head: res.headers };
}
export const problem = (r) => r.data?.err || r.data?.errors?.[0]?.msg || 'That did not work.';
