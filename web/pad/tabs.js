// The tabs tile: one group per browser. Data: state['tabs.list'] and ['tabs.browsers'].
import { el, box, ic, key, named } from './tiles.js';

const NAMES = { chrome: 'Chrome', brave: 'Brave', edge: 'Edge', firefox: 'Firefox', opera: 'Opera', vivaldi: 'Vivaldi', chromium: 'Other browser' };
const nameOf = (b) => NAMES[b] || b;
const GROUP = 290;       // the least width of a group in px

export function mountTabs(def, ctx) {
  const groups = el('div', 'groups'), count = el('span'), switcher = el('div', 'row switch');
  const empty = box('body center none', ic('tab'), el('strong', '', 'No browser connected yet'),
    el('div', 'sub', 'DPAD needs its small extension to see your tabs.'),
    el('div', 'sub', 'On the PC, open the editor from the DPAD icon near the clock. It shows how to add the extension to Chrome, Edge, Brave, Firefox and others.'),
    el('div', 'sub', 'Already added it? Open that browser, and its tabs show up here.'));
  const node = box('tile tb', box('body', box('head', ic(def.icon || 'tab'), el('span', 'grow cut', def.label || 'Tabs'), count), switcher, empty, groups));
  const rows = new Map();
  const byBrowser = new Map();     // browser -> its group: a header and its own scrolling list
  let connected = [], fits = 1, recent = [], drawn = '';      // recent: the browsers looked at last, newest first

  function group(browser) {
    const g = { count: el('span', 'sub'), list: el('div', 'scroll'), none: el('div', 'sub', 'No tabs open'), tab: null };
    const make = named(key(ctx, 'tab-new', 'New', () => ctx.op('tab.new', { browser })), `New ${nameOf(browser)} tab`);
    const reopen = named(key(ctx, 'tab-reopen', 'Reopen', () => ctx.op('tab.reopen', { browser })), `Reopen closed ${nameOf(browser)} tab`);
    g.el = box('group', box('ghead', box('grow', el('strong', 'cut', nameOf(browser)), g.count), make, reopen), g.none, g.list);
    g.el.setAttribute('role', 'group');
    g.el.setAttribute('aria-label', `${nameOf(browser)} tabs`);
    return g;
  }

  // As many groups side by side as there is room for; buttons on top choose which when there are more browsers.
  function arrange() {
    recent = recent.filter((b) => connected.includes(b)).concat(connected.filter((b) => !recent.includes(b)));
    const shown = connected.filter((b) => recent.indexOf(b) < fits), text = [connected, shown].join('|');
    if (text === drawn) return;
    drawn = text;
    groups.replaceChildren(...shown.map((b) => byBrowser.get(b).el));
    switcher.hidden = shown.length === connected.length;
    switcher.replaceChildren(...connected.map((b) => {
      const k = key(ctx, '', nameOf(b), () => { recent = [b, ...recent.filter((x) => x !== b)]; arrange(); }, shown.includes(b) ? 'on' : '');
      k.setAttribute('aria-pressed', String(shown.includes(b)));
      return k;
    }));
  }

  function row(id) {
    const r = { tab: null };
    const fav = el('span', 'fav'), title = el('span', 'cut'), sub = el('span', 'sub cut');
    const open = ctx.hit(box('tab', fav, box('grow', title, sub)), { up: () => ctx.op('tab.activate', { tab: id }) });
    open.setAttribute('role', 'button');
    title.style.display = sub.style.display = 'block';
    const mute = key(ctx, 'volume', '', () => ctx.op('tab.mute', { tab: id, muted: !r.tab.muted }));
    const pin = key(ctx, 'pin', '', () => ctx.op('tab.pin', { tab: id, pinned: !r.tab.pinned }), 'pin');
    const close = named(key(ctx, 'x', '', () => ctx.op('tab.close', { tab: id })), 'Close tab');
    r.el = box('item', open, mute, pin, close);
    const globe = () => fav.replaceChildren(ic('globe'));
    let icon, shown;
    globe();
    // The whole list arrives on every change, so a row only touches the page when its own tab differs.
    r.set = (t) => {
      r.tab = t;
      const now = [t.title, t.active, t.pinned, t.muted, t.audible].join('\n');
      if (t.icon !== icon) {
        icon = t.icon;
        if (icon && /^(data:|https:)/.test(icon)) {
          const img = el('img');
          img.alt = '';
          img.loading = 'lazy';
          img.decoding = 'async';
          img.referrerPolicy = 'no-referrer';
          img.onerror = globe;
          img.src = icon;
          fav.replaceChildren(img);
        } else globe();
      }
      if (now === shown) return;
      shown = now;
      title.textContent = t.title || 'Untitled';
      sub.textContent = [t.active && 'Active', t.pinned && 'Pinned', t.muted ? 'Muted' : t.audible && 'Playing'].filter(Boolean).join(' · ');
      r.el.classList.toggle('cur', t.active);
      mute.classList.toggle('on', t.muted);
      mute.setAttribute('aria-label', t.muted ? 'Unmute tab' : 'Mute tab');
      pin.classList.toggle('on', t.pinned);
      pin.setAttribute('aria-label', t.pinned ? 'Unpin tab' : 'Pin tab');
    };
    return r;
  }

  return {
    el: node,
    keys: ['tabs.list', 'tabs.browsers'],
    fit(w) { fits = Math.max(1, Math.floor(w / GROUP)); node.classList.toggle('thin', w / Math.min(fits, connected.length || 1) < 380); arrange(); },
    update(s) {
      const tabs = s['tabs.list'] || [];
      connected = s['tabs.browsers'] || [];
      for (const b of connected) if (!byBrowser.has(b)) byBrowser.set(b, group(b));
      arrange();
      const seen = new Set(tabs.map((t) => t.id));
      // Closed rows go first, so the rows below them do not all have to move.
      for (const [id, r] of rows) if (!seen.has(id)) { r.el.remove(); rows.delete(id); }
      for (const [browser, g] of byBrowser) {
        const own = tabs.filter((t) => t.browser === browser);
        own.forEach((t, i) => {
          if (!rows.has(t.id)) rows.set(t.id, row(t.id));
          const r = rows.get(t.id);
          r.set(t);
          if (g.list.children[i] !== r.el) g.list.insertBefore(r.el, g.list.children[i] || null);
        });
        g.count.textContent = own.length === 1 ? '1 tab' : `${own.length} tabs`;
        g.none.hidden = own.length > 0;
      }
      count.textContent = tabs.length ? `${tabs.length} open` : '';
      empty.hidden = connected.length > 0;
      groups.hidden = !connected.length;
    },
  };
}
