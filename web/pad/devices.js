// The Devices tile: where sound plays, paired Bluetooth devices, and Wi-Fi.
import { el, box, ic, key, bar, throttle, named } from './tiles.js';

const pct = (v) => Math.round(v * 100) + '%';

export function mountDevices(def, ctx) {
  const busy = new Set();           // ids with a request on its way
  const drawn = new Map();          // column -> what it shows, so a list is only rebuilt when it changed
  let armed = '', armTimer = 0, scanning = false;

  const level = el('span', 'val');
  const send = throttle((value) => ctx.send({ t: 'set', key: 'audio.volume', value }));
  const vol = bar(ctx, () => ctx.held.add('audio.volume'), (v) => { send(v); ctx.local({ 'audio.volume': v }); }, () => ctx.held.delete('audio.volume'));
  const sound = el('div', 'scroll'), blue = el('div', 'scroll'), wifi = el('div', 'scroll');
  const again = named(key(ctx, 'reload', '', scan), 'Look again');
  const column = (icon, title, ...rest) => box('col', box('head', ic(icon), el('strong', 'grow cut', title), ...rest));
  const first = column('speaker', 'Play sound on', level), second = column('bluetooth', 'Bluetooth'), third = column('wifi', 'Wi-Fi', again);
  first.append(vol.node, sound);
  second.append(blue);
  third.append(wifi);
  named(vol.node, 'Volume');
  const body = box('body', first, second, third), node = box('tile dv', body);

  function work(id, op, args) {
    if (busy.has(id)) return;
    busy.add(id);
    redraw();
    ctx.op(op, args, () => { busy.delete(id); redraw(); });
  }
  function scan() {
    if (scanning) return;
    scanning = true;
    redraw();
    ctx.op('wifi.scan', {}, () => { scanning = false; redraw(); });
  }
  const connect = (d) => work(d.id, 'bluetooth.connect', { device: d.id });
  const disconnect = (d) => work(d.id, 'bluetooth.disconnect', { device: d.id });

  function row(icon, name, note, up, cls = '') {
    const inside = [ic(icon), box('grow two', el('span', 'cut', name), el('span', 'sub cut', note))];
    if (!up) return box('dev ' + cls, ...inside);
    const b = el('button', 'dev tap ' + cls);
    b.append(...inside);
    return ctx.hit(b, { up });
  }

  // Joining another network can take the PC out of the iPad's reach, so it needs a second tap.
  function join(n) {
    clearTimeout(armTimer);
    if (armed !== n.id) {
      armed = n.id;
      armTimer = setTimeout(() => { armed = ''; redraw(); }, 5000);
      return redraw();
    }
    armed = '';
    work(n.id, 'wifi.connect', { network: n.id });
  }

  function put(list, data, make) {
    const text = JSON.stringify(data);
    if (drawn.get(list) === text) return;
    drawn.set(list, text);
    const top = list.scrollTop;
    list.replaceChildren(...make());
    list.scrollTop = top;
  }

  function redraw() { draw(ctx.state()); }
  function draw(s) {
    const outs = s['audio.devices'] || [], bt = s['bluetooth.now'] || { on: null, devices: [] }, net = s['wifi.now'];
    const waiting = [...busy];
    level.textContent = s['audio.volume'] === undefined ? '' : pct(s['audio.volume']);
    vol.set(s['audio.volume'] || 0);

    const asleep = bt.on ? bt.devices.filter((d) => d.kind === 'audio' && !d.output) : [];
    put(sound, [outs, asleep, waiting], () => [
      ...outs.map((d) => row(d.active ? 'check' : 'speaker', d.name, d.active ? 'Playing here' : 'Tap to play here',
        () => { if (!d.active) ctx.op('audio.output', { device: d.id }); }, d.active ? 'on' : '')),
      ...asleep.map((d) => row('headphones', d.name, busy.has(d.id) ? 'Connecting' : 'Tap to connect and play here', () => connect(d), busy.has(d.id) ? 'busy' : ''))]);

    put(blue, [bt, waiting], () => {
      if (bt.on === null) return [el('div', 'sub', 'Bluetooth is not available')];
      if (!bt.on) return [el('div', 'sub', 'Bluetooth is off on the PC')];
      if (!bt.devices.length) return [el('div', 'sub', 'No paired devices. Pair one in Windows Settings first.')];
      return bt.devices.map((d) => {
        const sounds = d.kind === 'audio', wait = busy.has(d.id), live = d.connected && (d.output || !sounds);
        const r = row({ audio: 'headphones', phone: 'phone' }[d.kind] || 'bluetooth', d.name, wait ? 'Working' : d.connected ? 'Connected' : 'Not connected', null, d.connected ? 'live' : '');
        if (sounds) r.append(key(ctx, '', live ? 'Disconnect' : 'Connect', () => (live ? disconnect : connect)(d), wait ? 'off' : ''));
        return r;
      });
    });

    again.classList.toggle('off', scanning);
    put(wifi, [net, waiting, armed, scanning], () => {
      if (!net) return [el('div', 'sub', 'Looking')];
      if (!net.on) return [el('div', 'sub', 'This PC has no Wi-Fi, or it is turned off')];
      if (net.blocked) return [el('div', 'sub', 'Windows hides Wi-Fi names while Location is off (Settings, Privacy & security, Location)')];
      const out = [];
      if (!net.networks.some((n) => n.current)) out.push(row('wifi', net.name || 'Not connected', net.name ? `Connected, signal ${pct(net.signal)}` : 'Pick a network below', null, net.name ? 'on' : ''));
      for (const n of net.networks) {
        if (n.current) out.push(row('check', n.name, `Connected, signal ${pct(n.signal)}`, null, 'on'));
        else out.push(row('wifi', n.name, busy.has(n.id) ? 'Joining' : armed === n.id ? 'Tap again. The iPad may lose the PC.' : `Saved, signal ${pct(n.signal)}`, () => join(n), busy.has(n.id) ? 'busy' : armed === n.id ? 'armed' : ''));
      }
      out.push(el('div', 'sub', scanning ? 'Looking for networks' : 'Networks the PC has joined before and can reach now'));
      return out;
    });
  }

  return {
    el: node,
    keys: ['audio.volume', 'audio.devices', 'bluetooth.now', 'wifi.now'],
    fit(w) { body.classList.toggle('scroll', w < 640); },     // one long list on narrow screens
    update: draw,
    reset() { busy.clear(); scanning = false; armed = ''; clearTimeout(armTimer); ctx.held.delete('audio.volume'); },
  };
}
