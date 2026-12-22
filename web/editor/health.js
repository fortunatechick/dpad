// Is everything working? Checks from the host, paired iPads, browsers, and pairing a new iPad.
import { api, ask, button, copyText, dialog, drawing, h, iconButton, line, note, plural, problem, text, toast } from './ui.js';
import { S, loadStatus } from './store.js';

const BROWSERS = { chrome: 'Chrome', brave: 'Brave', edge: 'Edge', firefox: 'Firefox', opera: 'Opera', vivaldi: 'Vivaldi', chromium: 'Another Chromium browser' };
export const browserName = (b) => BROWSERS[b] || b;

// Runs fn now and every few seconds while `node` is on the page.
export function whileShown(node, fn, every = 2500) {
  const run = async () => { if (!document.hidden) await fn(); setTimeout(() => { if (node.isConnected) run(); }, every); };
  run();
}
const keyed = new WeakMap();
// Redraws only when something changed, so focus and scrolling stay.
function update(box, data, build) {
  const text = JSON.stringify(data);
  if (keyed.get(box) === text) return;
  keyed.set(box, text);
  box.replaceChildren(...build().filter(Boolean));
}

export function healthPanel() {
  const checks = h('div', { className: 'stack' }, note('Checking')), pads = h('div', { className: 'stack' }), tabs = h('div', { className: 'stack' }), about = h('div', { className: 'stack' });
  const panel = h('div', { className: 'stack' }, h('h2', { textContent: 'Health' }), checks, h('h3', { textContent: 'Paired iPads' }), pads, h('h3', { textContent: 'Browsers with the DPAD extension' }), tabs, h('h3', { textContent: 'About' }), about);
  whileShown(panel, async () => {
    const [ok, list] = await Promise.all([loadStatus(), api('/api/pads')]), s = S.status;
    if (!ok || !s) return update(checks, 'none', () => [note('DPAD does not answer, or this version has no health check.', 'warn')]);
    update(checks, s.checks, () => [summary(s.checks), ...s.checks.map(checkRow)]);
    update(pads, list.data, () => padRows(list));
    update(tabs, [s.browsers, s.waitingBrowsers], () => browserRows(s));
    update(about, [s.version, s.windows, s.python, s.urls], () => [line(h('span', { className: 'grow', textContent: `DPAD ${s.version}` })), note(`Windows ${s.windows.replace(/^windows /i, '')}, Python ${s.python}, port ${s.port}`),
      ...s.urls.map((u) => line(h('code', { className: 'grow', textContent: u }), iconButton('copy', `Copy ${u}`, () => copyText(u))))]);
  });
  return [panel];
}
const summary = (list) => {
  const bad = list.filter((c) => c.ok === false).length;
  return h('p', { className: 'sum ' + (bad ? 'warn' : 'good') }, drawing(bad ? 'more' : 'check'), h('span', { textContent: bad ? `${plural(bad, 'thing')} to look at` : 'Everything looks fine' }));
};
const checkRow = (c) => h('div', { className: 'check-row ' + (c.ok === true ? 'good' : c.ok === false ? 'bad' : 'warn') }, drawing(c.ok === true ? 'check' : c.ok === false ? 'x' : 'more'),
  h('div', { className: 'grow' }, h('span', { textContent: c.title }), h('span', { className: 'sr', textContent: c.ok === true ? ', fine' : c.ok === false ? ', needs a fix' : ', not known' }), c.ok !== true && c.fix ? note(c.fix) : null));

function padRows(r) {
  if (!r.ok) return [note(problem(r))];
  const list = r.data;
  return [...list.map((p) => line(h('span', { className: 'dot' + (p.connected ? ' on' : '') }), h('span', { className: 'grow' }, h('span', { textContent: p.name || 'iPad' }), h('small', { textContent: p.connected ? 'Connected' : p.seen ? 'Last here ' + new Date(p.seen < 1e12 ? p.seen * 1000 : p.seen).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' }) : 'Not connected' })),
    button('Rename', () => rename(p), '', { aria: { label: `Rename ${p.name || 'iPad'}` } }), button('Forget', async () => {
      if (!(await ask('Forget this iPad?', `"${p.name || 'iPad'}" is disconnected at once and has to be paired again to control this PC.`, 'Forget', true))) return;
      const gone = await api('/api/pads/' + encodeURIComponent(p.id), 'DELETE');
      toast(gone.ok ? 'Forgotten' : problem(gone), !gone.ok);
    }))), list.length ? null : note('No iPad is paired yet.'), button('Pair an iPad', () => { location.hash = '#pair'; }, 'primary')];
}
function rename(p) {
  const wrong = h('p', { className: 'note warn', hidden: true, aria: { role: 'alert' } });
  const name = text('Name', p.name || 'iPad', () => { wrong.hidden = true; }, { maxLength: 40 }), input = name.querySelector('input');
  const go = async () => {
    const value = input.value.trim(), r = value ? await api('/api/pads/' + encodeURIComponent(p.id), 'POST', { name: value }) : null;
    if (r?.ok) { d.close(); return toast('Renamed'); }
    wrong.textContent = r ? problem(r) : 'Type a name.';
    wrong.hidden = false;
  };
  const d = dialog('Rename this iPad', [name, wrong], { actions: [button('Rename', go, 'primary')] });
  input.onkeydown = (e) => { if (e.key === 'Enter') { e.preventDefault(); go(); } };
  input.select();
}
export function browserRows(s) {
  return [...s.waitingBrowsers.map((b) => h('div', { className: 'group stack' }, h('strong', { textContent: `${b.name} wants to connect` }), note('Allow it only if you have just added the DPAD extension there. Its button in the browser shows the same code. It can then see and control the tabs of that browser.'),
    line(button('Allow', () => answer(b.id, true), 'primary'), button('Refuse', () => answer(b.id, false))))),
  ...s.browsers.map((b) => line(drawing('check'), h('span', { textContent: `${browserName(b)} is connected` }))),
  s.browsers.length || s.waitingBrowsers.length ? null : note('None. The extension is only needed for the Browser tabs tile.'),
  button('How to add the extension', () => { location.hash = '#extension'; })];
}
async function answer(id, allow) {
  const r = await api('/api/browsers/' + encodeURIComponent(id), 'POST', { allow });
  toast(r.ok ? (allow ? 'Allowed' : 'Refused') : problem(r), !r.ok);
}

// ---------------------------------------------------------------- pairing
// done() is called once, when an iPad that was not there before is connected.
export function pairBox(done) {
  const code = h('div', { className: 'stack' }, note('Getting a code')), tick = h('p', { className: 'sum', aria: { role: 'status' }, textContent: 'Waiting for the iPad' });
  const box = h('div', { className: 'stack' }, h('ol', { className: 'steps' }, ...['Connect the iPad to the same Wi-Fi as this PC.', 'Point its camera at this square, or type the address in Safari.', 'Tap Share, then Add to Home Screen.',
    'Open DPAD from its new icon.', 'Type the code there.'].map((t) => h('li', { textContent: t }))), note('Not using an icon? Type the code in the browser instead.'), code, tick,
    note('Use DPAD only on a home network you trust, not on public Wi-Fi.'));
  let before = null, ends = 0, ready = false, asked = false;
  const fresh = async () => {
    asked = true;
    const r = await api('/api/pairing', 'POST', {});
    if (!r.ok) { ends = Date.now() + 10000; return code.replaceChildren(note(problem(r), 'warn'), button('Try again', fresh)); }
    const x = r.data.expires;
    ends = x > 1e12 ? x : x > 1e9 ? x * 1000 : Date.now() + (x || 300) * 1000;
    const qr = typeof r.data.qr === 'string' && r.data.qr.startsWith('data:image/png;base64,') ? h('img', { className: 'qr', src: r.data.qr, alt: 'QR code with the address of DPAD' }) : null;
    code.replaceChildren(h('div', { className: 'pairing' }, qr, h('div', { className: 'stack' }, h('span', { className: 'cap', textContent: 'Code' }), h('output', { className: 'code', textContent: r.data.code.replace(/(\d{3})(?=\d)/, '$1 ') }),
      h('span', { className: 'cap', textContent: 'Address' }), ...r.data.urls.map((u) => line(h('code', { className: 'grow', textContent: u }), iconButton('copy', `Copy ${u}`, () => copyText(u)))))));
  };
  whileShown(box, async () => {
    if (!asked) await fresh();
    const r = await api('/api/pads');
    if (r.ok) {
      const on = r.data.filter((p) => p.connected).map((p) => p.id);
      before ??= new Set(r.data.map((p) => p.id));
      const came = r.data.find((p) => p.connected && !before.has(p.id));
      if (came && !ready) { ready = true; done?.(); }
      tick.classList.toggle('good', ready);
      tick.replaceChildren(...(ready ? [drawing('check'), h('span', { textContent: 'The iPad is paired and connected.' })] : [h('span', { textContent: on.length ? `${plural(on.length, 'iPad')} already connected. Waiting for a new one.` : 'Waiting for the iPad' })]));
    }
    if (!ready && ends && Date.now() > ends) await fresh();
  }, 1500);
  return box;
}

// ---------------------------------------------------------------- the browser extension
const PLACES = { chrome: 'chrome://extensions', brave: 'brave://extensions', edge: 'edge://extensions', opera: 'opera://extensions', vivaldi: 'vivaldi://extensions', firefox: 'about:addons', chromium: 'chrome://extensions' };
export function extensionBox() {
  const out = h('div', { className: 'stack' }), { extensionPath, firefoxPath } = S.status || {};
  const copy = (value) => line(h('code', { className: 'grow', textContent: value }), iconButton('copy', `Copy ${value}`, () => copyText(value)));
  const place = (path, other) => (path ? copy(path) : note(other, 'warn'));
  const show = (b) => {
    const step = (text, ...more) => h('li', {}, h('span', { textContent: text }), ...more);
    const steps = b === 'firefox' ? [step('Open this address in Firefox:', copy('about:debugging#/runtime/this-firefox')), step('Choose Load Temporary Add-on, go to this folder and pick manifest.json:', place(firefoxPath, 'The add-on for Firefox could not be made ready. Restart DPAD under Settings, PC settings, then look here again.')), step('Come back here and choose Allow. Firefox forgets the add-on when it closes, unless you install a signed copy.')]
      : [step(`Open this address in ${browserName(b)}:`, copy(PLACES[b])), step('Turn on Developer mode.'), step('Choose Load unpacked and pick this folder:', place(extensionPath, 'It is the folder "extension" inside the folder of DPAD.')), step('That is all. The Browser tabs tile now shows your tabs.')];
    out.replaceChildren(h('ol', { className: 'steps' }, ...steps));
    for (const x of bar.children) x.setAttribute('aria-pressed', String(x.dataset.b === b));
  };
  const bar = h('div', { className: 'tabs' }, ...['chrome', 'edge', 'brave', 'firefox', 'opera', 'vivaldi', 'chromium'].map((b) => button(b === 'chromium' ? 'Other' : browserName(b), () => show(b), '', { data: { b } })));
  const now = h('div', { className: 'stack' });
  show('chrome');
  const box = h('div', { className: 'stack' }, note('Only needed for the Browser tabs tile. Everything else works without it.'), bar, out, now);
  whileShown(box, async () => { if (await loadStatus()) update(now, [S.status.browsers, S.status.waitingBrowsers], () => browserRows({ ...S.status }).slice(0, -1).filter((n) => n && !/^None/.test(n.textContent))); });
  return box;
}
