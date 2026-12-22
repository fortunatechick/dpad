// Looks for things old Safari does not have, in the built files. Facts come from MDN's browser-compat-data, not from memory.
import { createRequire } from 'node:module';
import { parse } from 'acorn';
import { full } from 'acorn-walk';
import postcss from 'postcss';

const bcd = createRequire(import.meta.url)('@mdn/browser-compat-data');
const OLDEST = 9.3;

function since(node, prefixed = false) {      // first Safari on iOS that has it; Infinity when none does
  const s = [].concat(node?.__compat?.support?.safari_ios || []);
  if (!s.length) return undefined;
  const v = s.filter((x) => !x.flags && !x.alternative_name && (prefixed || !x.prefix) && x.version_added && !x.version_removed)
    .map((x) => parseFloat(String(x.version_added).replace(/[^\d.]/g, '')) || 1);
  return v.length ? Math.min(...v) : Infinity;
}

// Any name that no old interface has. A name shared with an old one (append on FormData) cannot be told apart here;
// those are in shims.js, and the test with the modern functions removed covers them.
function names() {
  const members = new Map(), globals = new Map();
  const note = (map, name, v) => { if (v !== undefined) map.set(name, Math.min(map.get(name) ?? Infinity, v)); };
  for (const [name, api] of Object.entries(bcd.api)) {
    if (name === '__compat') continue;
    note(globals, name, since(api));
    for (const [m, sub] of Object.entries(api)) if (m !== '__compat') { const n = m.replace(/_(static|event)$/, ''); note(members, n, since(sub)); if (name === 'Window') note(globals, n, since(sub)); }
  }
  for (const [name, b] of Object.entries(bcd.javascript.builtins)) {
    note(globals, name, since(b));
    for (const [m, sub] of Object.entries(b)) if (m !== '__compat') note(members, m, since(sub));
  }
  return { members, globals };
}

const PROPERTIES = new Set(['isConnected', 'inert', 'getOwnPropertyDescriptors', 'finally', 'visualViewport', 'userAgentData', 'serviceWorker', 'locks', 'wakeLock', 'clipboard', 'mediaDevices', 'fonts', 'computedStyleMap', 'adoptedStyleSheets']);

export function scanJs(code, shimmed) {
  const problems = [], { members, globals } = names(), found = new Set();
  let tree;
  try { tree = parse(code, { ecmaVersion: 5, sourceType: 'script', allowReserved: true }); } catch (e) { return ['not ES5: ' + e.message]; }
  const local = new Set(), own = new Set();
  full(tree, (n) => {                   // names the page defines itself are not Safari's
    if (n.type === 'Property') own.add(n.key.name ?? String(n.key.value));
    if (n.type === 'AssignmentExpression' && n.left.type === 'MemberExpression' && !n.left.computed) own.add(n.left.property.name);
    if (/Function/.test(n.type)) { if (n.id) local.add(n.id.name); n.params.forEach((p) => local.add(p.name)); }
    if (n.type === 'VariableDeclarator') local.add(n.id.name);
    if (n.type === 'CatchClause' && n.param) local.add(n.param.name);
  });
  full(tree, (n) => {
    // Reads of data ("now.artist") share names with newer interfaces, so only calls and a few known properties count.
    const m = n.type === 'CallExpression' ? n.callee : n;
    if (m.type === 'MemberExpression' && !m.computed && (m !== n || PROPERTIES.has(m.property.name))) {
      const v = members.get(m.property.name);
      if (v > OLDEST && !own.has(m.property.name)) found.add(`.${m.property.name} (${v === Infinity ? 'never' : 'iOS ' + v})`);
    }
    if (n.type === 'Identifier' && !local.has(n.name) && globals.get(n.name) > OLDEST) found.add(`${n.name} (iOS ${globals.get(n.name)})`);
  });
  for (const f of found) if (!shimmed.has(f.split(' ')[0].replace(/^\./, ''))) problems.push('missing in iOS 9.3: ' + f);
  for (const m of code.matchAll(/\(\?<[=!]/g)) problems.push('regex lookbehind at ' + m.index);
  return problems;
}

// Newer values and properties that are harmless when old Safari drops them.
const FINE = new Set(['color-scheme', 'text-underline-offset', 'text-decoration-thickness', 'text-decoration-line', 'text-decoration-color', 'text-decoration-style', 'image-rendering', 'touch-action', 'user-select',
  'object-fit', 'object-position', 'aspect-ratio', 'font-feature-settings', '-webkit-tap-highlight-color', 'overflow-anchor', 'outline', 'grid-gap']);
export function scanCss(css) {
  const problems = new Set(), root = postcss.parse(css), P = bcd.css.properties;
  const guarded = (d) => { for (let p = d.parent; p; p = p.parent) if (p.type === 'atrule' && p.name === 'supports') return true; return false; };
  root.walkDecls((d) => {
    if (d.prop.startsWith('--') || d.prop.startsWith('-')) return;
    if (guarded(d)) return;
    const v = since(P[d.prop]), before = d.parent.nodes.some((x) => x.prop === '-webkit-' + d.prop);
    if (v === undefined && d.prop !== 'grid-gap') problems.add('unknown property: ' + d.prop);
    else if (v > OLDEST && !FINE.has(d.prop) && !before && !/^grid/.test(d.prop)) problems.add(`property ${d.prop} (iOS ${v})`);
    if (/^grid/.test(d.prop) || /grid/.test(d.value) && d.prop === 'display') problems.add(`grid without @supports: ${d.parent.selector}`);
    if (d.prop === 'gap') problems.add('gap: ' + d.parent.selector);
    if (/#([0-9a-f]{4}|[0-9a-f]{8})\b(?![0-9a-f])/i.test(d.value) || /\b(min|max|clamp|env|color-mix)\(|[\d.]([dsl]v[wh]|cq\w+)\b/.test(d.value)) problems.add(`value ${d.value} in ${d.parent.selector}`);
  });
  root.walkRules((r) => { if (/:(is|where|has|focus-visible)\b/.test(r.selector)) problems.add('selector ' + r.selector); if (/(^|[\s,>+~])button\b/.test(r.selector)) problems.add('button selector ' + r.selector); });
  root.walkAtRules((a) => { if (!/^(media|supports|keyframes|-webkit-keyframes|font-face)$/.test(a.name)) problems.add('@' + a.name); if (a.name === 'media' && /[<>]/.test(a.params)) problems.add('@media ' + a.params); });
  return [...problems];
}

export function scanSource(files) {          // habits the shims cannot help with
  const problems = [];
  const bad = [[/\bimport\(/, 'dynamic import()'], [/\bnew Proxy\b/, 'Proxy'], [/\.onpointer\w+\s*=/, 'onpointer… property: use addEventListener'], [/\.style\.(gap|inset|rowGap|columnGap)\b/, 'gap or inset set from JavaScript'],
    [/(closest|matches|querySelector(All)?)\(\s*['"`][^'"`]*\bbutton\b/, 'a selector for button elements: they are x-button in the legacy page'], [/\.animate\(/, 'element.animate(): needs iOS 13.4'],
    [/tagName\s*===?\s*['"]BUTTON/, 'tagName BUTTON'], [/\bsignal\s*:.*addEventListener|addEventListener\([^)]*\bsignal\b/, 'addEventListener signal']];
  for (const [name, text] of files) if (name.endsWith('.js')) for (const [re, what] of bad) text.split('\n').forEach((l, i) => { if (re.test(l)) problems.push(`${name}:${i + 1}: ${what}`); });
  return problems;
}
