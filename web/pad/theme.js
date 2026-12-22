// Themes: the built-in ones live in themes.css, the user's own arrive in the layout and become CSS variables here.
export const THEMES = {
  graphite: ['Graphite', 'Calm and dark'], ember: ['Ember', 'Warm and dark'], paper: ['Paper', 'Clean and light'],
  vintage: ['Vintage', 'Walnut radio, cream paper'], crt: ['CRT', 'Green phosphor and scanlines'],
  cyberpunk: ['Cyberpunk', 'Neon signs, 2 a.m.'], vaporwave: ['Vaporwave', 'Sunset at the mall'],
  handheld: ['Handheld', 'Pocket console, four greens'], blueprint: ['Blueprint', 'White ink on blue'],
  comic: ['Comic', 'Pow! Dots and bold ink'], aurora: ['Aurora', 'Northern lights, soft edges'],
  midnight: ['Midnight', 'Minimal, pure black'], fog: ['Fog', 'Minimal, soft grey'],
  pine: ['Pine', 'Minimal, quiet green'], candle: ['Candle', 'Dark room, dim amber'],
  darkroom: ['Darkroom', 'Dark room, red only'], linen: ['Linen', 'Minimal, light'],
};
export const FONTS = {        // only fonts the device already has
  system: '-apple-system,system-ui,"Segoe UI",sans-serif',
  rounded: 'ui-rounded,"SF Pro Rounded","Arial Rounded MT Bold",-apple-system,"Segoe UI",sans-serif',
  serif: '"Iowan Old Style",Georgia,"Times New Roman",serif',
  mono: 'Menlo,Consolas,"Courier New",monospace',
  condensed: '"Avenir Next Condensed","DIN Condensed","Arial Narrow",sans-serif',
  typewriter: '"American Typewriter","Courier New",serif',
  handwritten: 'Noteworthy,"Bradley Hand","Segoe Print",cursive',
};

// ---------------------------------------------------------------- pictures that need the token
// The token goes in a header, never in an address, so pictures are fetched and shown as blob: URLs.
export const auth = { token: () => null };        // app.js sets this
const blobs = new Map();                            // address -> Promise of a blob URL, or null when there is none
const inEditor = location.pathname.startsWith('/editor');       // no token there: the editor has its own addresses for the same pictures
export function picture(src) {
  if (inEditor && /^\/(logo|asset)\//.test(src)) src = '/editor' + src;
  if (!blobs.has(src)) {
    const token = auth.token();
    blobs.set(src, fetch(src, token ? { headers: { Authorization: 'Bearer ' + token } } : {})
      .then((r) => (r.ok ? r.blob() : Promise.reject(r.status)))
      .then((b) => URL.createObjectURL(b))
      .catch(() => { blobs.delete(src); return null; }));
  }
  return blobs.get(src);
}

// ---------------------------------------------------------------- colours
const parts = (hex) => (hex.length === 4 ? [1, 2, 3].map((i) => parseInt(hex[i] + hex[i], 16)) : [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16)));
export function mix(a, b, t) {
  const y = parts(b);
  return '#' + parts(a).map((v, i) => ('0' + Math.round(v + (y[i] - v) * t).toString(16)).slice(-2)).join('');
}
const light = (hex) => parts(hex).map((v) => (v /= 255) <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4))
  .reduce((sum, v, i) => sum + v * [0.2126, 0.7152, 0.0722][i], 0);
export function contrast(a, b) {
  const x = light(a), y = light(b);
  return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05);
}
const inkOn = (back) => (contrast('#ffffff', back) > contrast('#101214', back) ? '#ffffff' : '#101214');
const isHex = (v) => /^#([0-9a-f]{3}|[0-9a-f]{6})$/i.test(v);

// ---------------------------------------------------------------- themes
const CUSTOM = ['bg', 'tile', 'tile2', 'line', 'text', 'dim', 'accent', 'on-accent', 'warn', 'bad', 'bar', 'r', 'rk', 'bw', 'shadow', 'font', 'bgimg', 'bgsize', 'over'];

function backdrop(theme) {
  const c = theme.colours, soft = mix(c.bg, c.text, 0.12);
  return {
    dots: [`radial-gradient(${soft} 2px, transparent 2.5px)`, '20px 20px'],
    grid: [`linear-gradient(${soft} 1px, transparent 1px), linear-gradient(90deg, ${soft} 1px, transparent 1px)`, '32px 32px'],
    scanlines: ['none', 'auto', 'repeating-linear-gradient(rgba(0,0,0,0) 0, rgba(0,0,0,0) 2px, rgba(0,0,0,.13) 2px, rgba(0,0,0,.13) 4px)'],
    gradient: [`linear-gradient(160deg, ${mix(c.bg, c.accent, 0.32)}, ${c.bg} 55%, ${mix(c.bg, c.accent, 0.16)})`, 'cover'],
  }[theme.pattern] || ['none', 'auto'];
}

// Shows layout.theme on root: the whole page, or one preview card. An unknown theme falls back to Graphite.
export function applyTheme(layout, root) {
  const own = ((layout && layout.customThemes) || []).find((t) => t.id === layout.theme);
  const name = own ? 'custom' : (layout && THEMES[layout.theme]) ? layout.theme : 'graphite';
  for (const v of CUSTOM) root.style.removeProperty('--' + v);
  root.style.colorScheme = '';
  root.setAttribute('data-theme', name);
  root.classList.toggle('photo', !!own && own.pattern === 'image');
  if (!own) return;
  const c = own.colours, r = own.radius === undefined ? 14 : own.radius, s = own.shadow || 0, [image, size, over] = backdrop(own);
  const set = {
    bg: c.bg, tile: c.tile, tile2: c.tile2, line: c.line, text: c.text, dim: c.dim, accent: c.accent, 'on-accent': c.onAccent,
    warn: c.warn || '#ffb454', bad: c.bad || '#ff7b7b', bar: contrast(c.dim, c.bg) >= 4.5 ? c.dim : contrast(c.text, c.bg) >= 4.5 ? c.text : inkOn(c.bg),
    r: r + 'px', rk: Math.min(r, 10) + 'px', bw: (own.border === undefined ? 1 : own.border) + 'px',
    shadow: s ? `0 ${Math.round(2 + 4 * s)}px ${Math.round(4 + 16 * s)}px rgba(0,0,0,${Math.round(s * 60) / 100})` : 'none',
    font: FONTS[own.font] || FONTS.system, bgimg: image, bgsize: size, over: over || 'none',
  };
  for (const k of Object.keys(set)) root.style.setProperty('--' + k, set[k]);
  root.style.colorScheme = own.dark === false ? 'light' : 'dark';
  if (own.pattern === 'image' && /^[0-9a-f]{20}$/.test(own.image || '')) {
    picture('/asset/' + own.image).then((url) => {
      if (!url || root.getAttribute('data-theme') !== 'custom' || !root.classList.contains('photo')) return;
      root.style.setProperty('--bgimg', `url("${url}")`);
      root.style.setProperty('--bgsize', 'cover');
    });
  }
}

// A tile's own colours. Anything left out follows the theme, but text always stays readable on the tile.
export function applyStyle(style, node) {
  for (const v of ['tile', 'tile2', 'line', 'text', 'dim', 'accent', 'on-accent']) node.style.removeProperty('--' + v);
  node.style.color = '';
  node.classList.remove('own');
  if (!style || !(style.bg || style.text || style.accent)) return;
  const css = getComputedStyle(document.documentElement);
  const theme = (v, other) => { const c = css.getPropertyValue('--' + v).trim(); return isHex(c) ? c : other; };
  const back = style.bg || theme('tile', '#1c2027');
  let text = style.text || theme('text', '#f2f4f7');
  if (!style.text && contrast(text, back) < 4.5) text = inkOn(back);
  const put = (k, v) => node.style.setProperty('--' + k, v);
  if (style.bg) { put('tile', back); put('tile2', mix(back, text, 0.14)); put('line', mix(back, text, 0.3)); node.classList.add('own'); }
  if (style.bg || style.text) {
    put('text', text);
    const soft = mix(text, back, 0.2);
    put('dim', contrast(soft, back) >= 4.5 ? soft : text);
    node.style.color = text;
  }
  if (style.accent) { put('accent', style.accent); put('on-accent', inkOn(style.accent)); }
}
