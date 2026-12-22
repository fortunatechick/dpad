// Everything that is not a page, a tile or a theme.
import { api, ask, button, check, choice, h, line, note, number, problem, range, section, text, toast } from './ui.js';
import { S, edit } from './store.js';
import { cityField } from './pickers.js';
import { gridFields } from './pages.js';
import { restart } from './restart.js';

const percent = (v) => Math.round(v * 100) + '%', times = (v) => v.toFixed(2) + 'x';

export function settingsPanel() {
  const s = S.layout.settings, put = (o, name, k) => (v) => edit(() => { o[k] = v; }, { key: name + k });
  const slide = (label, o, name, k, more) => range(label, o[k], put(o, name, k), { loc: `settings.${name}.${k}`, ...more });
  const tick = (label, o, name, k, hint) => check(label, o[k], put(o, name, k), { loc: `settings.${name}.${k}`, hint });
  const i = s.interface, t = s.trackpad, n = s.night, p = s.pomodoro;
  const minutes = (k, label, max) => number(label, p[k], put(p, 'pomodoro', k), { min: 1, max, step: 1, loc: 'settings.pomodoro.' + k });
  return [h('h2', { textContent: 'Settings' }),
    section('Weather and units', [
      cityField(() => S.layout.settings.weather, (v) => edit(() => { S.layout.settings.weather = v; })),
      choice('Degrees', [['c', 'Celsius'], ['f', 'Fahrenheit']], s.units, (v) => edit(() => { s.units = v; }), { loc: 'settings.units' })], true),
    section('Look and feel of the pad', [
      choice('Page bar', [['top', 'At the top'], ['bottom', 'At the bottom']], i.nav, put(i, 'interface', 'nav'), { loc: 'settings.interface.nav' }),
      tick('Show page icons in the bar', i, 'interface', 'navIcons'),
      slide('Text size', i, 'interface', 'textScale', { min: 0.8, max: 1.5, show: percent }),
      slide('Space between tiles', i, 'interface', 'gap', { min: 0, max: 20, step: 1, show: (v) => v + ' px' }),
      tick('Animations', i, 'interface', 'animations', 'Turn this off on a very old iPad.'),
      tick('Click sound', i, 'interface', 'clickSound'),
      tick('Swipe sideways to change page', i, 'interface', 'swipe'),
      check('Open pages by themselves', s.followApps, (v) => edit(() => { s.followApps = v; }), { loc: 'settings.followApps', hint: 'A page can follow an app on this PC. Choose the apps on the page itself.' })]),
    section('Grid', [note('Used by every page without its own grid. Tiles that no longer fit are moved or made smaller.'), gridFields(S.layout.grid, S.layout.pages.filter((q) => !q.grid), null, 'grid')]),
    section('Night light on the iPad', [
      choice('Warm the screen', [['off', 'Never'], ['sunset', 'From sunset to sunrise'], ['on', 'Always']], n.mode, put(n, 'night', 'mode'), { loc: 'settings.night.mode' }),
      slide('Warmth', n, 'night', 'warmth', { min: 0.1, max: 1, show: percent })]),
    section('Trackpad', [
      slide('Pointer speed', t, 'trackpad', 'speed', { min: 0.25, max: 3, show: times }), slide('Scroll speed', t, 'trackpad', 'scroll', { min: 0.25, max: 3, show: times }),
      slide('Smoothness', t, 'trackpad', 'smooth', { min: 0, max: 1, show: percent })]),
    section('Pomodoro', [line(minutes('work', 'Work, minutes', 180), minutes('rest', 'Break, minutes', 60)), line(minutes('longRest', 'Long break, minutes', 120), minutes('rounds', 'Rounds', 12))]),
    hostSection()];
}

// The port and the name of DPAD itself. Hidden when this version of DPAD cannot change them.
let host = null;
const NAME = /^[a-z0-9]([a-z0-9-]{0,30}[a-z0-9])?$/;
function hostSection() {
  const box = h('div', { className: 'stack' }), all = section('PC settings', [box]);
  all.hidden = true;
  const fill = () => {
    const here = Number(location.port) || 80;
    const port = number('Port', host.port, () => compare(), { min: 1024, max: 65535, step: 1, hint: 'Change it only if another program uses this one.' });
    const name = text('Name on the network', host.name, () => compare(), { maxLength: 32, hint: 'Small letters, numbers and dashes. Give each PC its own name if you have two with DPAD.' });
    const wrong = h('p', { className: 'note warn', hidden: true, aria: { role: 'alert' } }), effect = h('div', { className: 'stack' });
    const now = () => ({ port: Number(port.querySelector('input').value), name: name.querySelector('input').value.trim().toLowerCase() });
    const say = (message) => { wrong.textContent = message; wrong.hidden = !message; };
    const store = button('Save PC settings', async () => {
      const next = now();
      if (!Number.isInteger(next.port) || next.port < 1024 || next.port > 65535) return say('Port: use a whole number from 1024 to 65535.');
      if (!NAME.test(next.name)) return say('Name: use small letters, numbers and dashes, and start and end with a letter or number.');
      const r = await api('/api/config', 'PUT', { ...host, ...next });
      if (!r.ok) return say(problem(r));
      host = { ...host, ...next };
      if (!r.data.restart) { toast('Saved'); return fill(); }
      fill();
      if (await ask('Restart DPAD now?', `${r.data.note || 'The new port or name works after a restart.'} Only DPAD restarts, not this PC.`, 'Restart DPAD')) restart(host.port);
    });
    const compare = () => {
      const next = now(), lines = [];
      say('');
      if (next.port !== host.port) lines.push(`Every iPad has to open the new address, which ends in :${next.port}, and be paired again.`, 'An icon on the Home Screen of an iPad keeps the old address. Remove it and add a new one.',
        'In each browser with the DPAD extension, click its button and type the new port.', 'Windows Firewall lets iPads in on the old port only. After the restart, right-click scripts\\firewall.ps1 in the DPAD folder, choose Run with PowerShell, and answer Yes.');
      if (next.name !== host.name) lines.push(`iPads that use ${host.name}.local have to open ${next.name || '...'}.local and be paired again. iPads that use the address with numbers go on as before.`);
      effect.replaceChildren(...(lines.length ? [h('strong', { textContent: 'What changes' }), h('ul', { className: 'plain' }, ...lines.map((t) => h('li', { textContent: t })))] : []));
      store.disabled = !lines.length;
    };
    box.replaceChildren(...[port, name, note(`The iPad opens http://${host.name}.local:${host.port}`), wrong, effect, line(store),
      host.port !== here ? note(`DPAD still uses port ${here}. Restart it to use ${host.port}.`, 'warn') : null, note('If something seems stuck, a restart often helps. Your layout and iPads stay.'), line(button('Restart DPAD', () => restart(host.port)))].filter(Boolean));
    compare();
    all.hidden = false;
  };
  api('/api/config').then((r) => { if (r.ok && r.data.port) { host = r.data; fill(); } });
  return all;
}
