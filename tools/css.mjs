// Turns the pad's CSS into CSS that Safari 9.3 draws the same way. See README.md for the list of changes.
import postcss from 'postcss';
import autoprefixer from 'autoprefixer';
import valueParser from 'postcss-value-parser';
import selectorParser from 'postcss-selector-parser';

const VIEW = { w: 1024, h: 768, box: 130 };      // the screen and tile that fixed sizes are worked out for
const ENHANCED = '(width:clamp(1px,2px,3px))';   // Safari 13.1 and later: keeps the real min(), max() and clamp()

const num = (n) => String(Math.round(n * 1000) / 1000);
const words = (fn) => valueParser.stringify(fn.nodes);
function args(node) {
  const out = [[]];
  for (const n of node.nodes) if (n.type === 'div' && n.value === ',') out.push([]); else out.at(-1).push(n);
  return out.map((a) => valueParser.stringify(a).trim());
}

// ---------------------------------------------------------------- values
function hexColour(v) {
  const h = v.slice(1), long = h.length === 4 ? [...h].map((c) => c + c).join('') : h;
  const [r, g, b, a] = [0, 2, 4, 6].map((i) => parseInt(long.slice(i, i + 2), 16));
  return `rgba(${r},${g},${b},${num(a / 255)})`;
}
function spaceColour(node) {        // rgb(0 0 0 / 50%) -> rgba(0,0,0,.5)
  const text = words(node).trim();
  if (text.includes(',') || /var\(/.test(text)) return null;
  const [main, alpha] = text.split('/').map((s) => s.trim()), parts = main.split(/\s+/);
  if (parts.length !== 3) return null;
  const a = alpha === undefined ? '' : ',' + (alpha.endsWith('%') ? num(parseFloat(alpha) / 100) : alpha);
  return `${node.value.replace(/a$/, '')}${a ? 'a' : ''}(${parts.join(',')}${a})`;
}
function twoStops(node) {           // "red 0 2px" -> "red 0,red 2px"
  const out = args(node).map((stop, i) => {
    const p = valueParser(stop).nodes.filter((n) => n.type !== 'space').map((n) => valueParser.stringify(n));
    const isLength = (s) => /^-?[\d.]+(px|%|em|rem|deg|vw|vh)?$/.test(s) || /^calc\(/.test(s);
    return p.length === 3 && isLength(p[1]) && isLength(p[2]) && !(i === 0 && /^(to|at|circle|ellipse|from)$/.test(p[0])) ? `${p[0]} ${p[1]},${p[0]} ${p[2]}` : stop;
  });
  return `${node.value}(${out.join(',')})`;
}
function value(text) {
  const tree = valueParser(text);
  tree.walk((n) => {
    if (n.type === 'word' && /^#([0-9a-f]{4}|[0-9a-f]{8})$/i.test(n.value)) n.value = hexColour(n.value);
    if (n.type === 'word' && /^-?[\d.]+[dsl]v[wh]$/.test(n.value)) n.value = n.value.replace(/[dsl](v[wh])$/, '$1');
    if (n.type !== 'function') return;
    if (/^(rgb|hsl)a?$/.test(n.value)) { const c = spaceColour(n); if (c) { n.type = 'word'; n.value = c; } }
    if (n.value === 'env') { const side = /safe-area-inset-(top|right|bottom|left)/.exec(words(n)); if (side) { n.value = 'var'; n.nodes = valueParser('--sa-' + side[1]).nodes; } }
  }, true);
  const again = valueParser(tree.toString());
  again.walk((n) => { if (n.type === 'function' && /gradient$/.test(n.value)) { const g = twoStops(n); n.type = 'word'; n.value = g; } }, true);
  return again.toString();
}

const isMath = (n) => n.type === 'function' && /^(min|max|clamp)$/.test(n.value);
const hasMath = (text) => { let hit = false; valueParser(text).walk((n) => { if (isMath(n)) hit = true; }); return hit; };
const hasContainer = (text) => /[\d.]cq(w|h|i|b|min|max)\b/.test(text);
// A length in px at the nominal screen, or NaN when it depends on something else.
function px(text) {
  const t = text.trim().replace(/^calc\((.*)\)$/, '$1');
  if (/^-?[\d.]+(px)?$/.test(t)) return parseFloat(t);
  const m = /^(-?[\d.]+)(vw|vh|vmin|vmax|cqw|cqi|cqh|cqb|cqmin|cqmax|rem|em)$/.exec(t);
  if (m) return m[1] * ({ vw: VIEW.w, vmax: VIEW.w, vh: VIEW.h, vmin: VIEW.h, rem: 1600, em: 1500 }[m[2]] || VIEW.box) / 100;
  const n = valueParser(t).nodes;
  if (n.length === 1 && isMath(n[0])) return solve(n[0].value, args(n[0]).map(px));
  const terms = t.split(/\s+([+-])\s+/);
  if (terms.length > 1) return terms.reduce((sum, x, i) => (i % 2 ? sum : sum + (i && terms[i - 1] === '-' ? -1 : 1) * px(x)), 0);
  return NaN;
}
const solve = (name, v) => (name === 'min' ? Math.min(...v) : name === 'max' ? Math.max(...v) : Math.min(Math.max(v[0], v[1]), v[2]));
function plain(text) {               // the same value without min(), max() and clamp()
  const tree = valueParser(text);
  tree.walk((n) => {
    if (!isMath(n)) return;
    const a = args(n), fixed = solve(n.value, a.map(px));
    n.type = 'word';
    n.value = Number.isNaN(fixed) ? plain(n.value === 'clamp' ? a[1] : a.find((x) => Number.isNaN(px(x)))) : num(fixed) + 'px';
    return false;
  });
  return tree.toString().replace(/(-?[\d.]+)cq(w|h|i|b|min|max)\b/g, (_, n) => num(n * VIEW.box / 100) + 'px');
}
function sized(decl) {               // width:min(420px,100%) -> width:100%;max-width:420px
  const m = /^(width|height)$/.exec(decl.prop), n = valueParser(decl.value).nodes;
  if (!m || n.length !== 1 || !isMath(n[0])) return null;
  const a = args(n[0]), limit = (kind, v) => [`${kind}-${decl.prop}`, plain(v)];
  if (a.every((x) => !Number.isNaN(px(x)))) return null;
  if (n[0].value === 'clamp') return [[decl.prop, plain(a[1])], limit('min', a[0]), limit('max', a[2])];
  const loose = a.find((x) => Number.isNaN(px(x))), rest = a.filter((x) => x !== loose);
  return rest.length === 1 ? [[decl.prop, plain(loose)], limit(n[0].value === 'min' ? 'max' : 'min', rest[0])] : null;
}

// ---------------------------------------------------------------- selectors
const UNKNOWN = /:(has|focus-visible|user-valid|user-invalid|modal|popover-open|dir)\b|::(backdrop|part|marker)/;
const parse = (s) => selectorParser().astSync(s);
function expand(selector) {          // :is() and :where() -> every combination, with the weight :where() should have hidden
  const out = [];
  const go = (text, lost) => {
    let hit = null;
    const tree = parse(text);
    tree.walkPseudos((p) => { if (!hit && /^:(is|where|matches|-webkit-any)$/.test(p.value)) hit = p; });
    if (!hit) return out.push({ text, lost });
    for (const option of hit.nodes) {
      const copy = parse(text);
      let target = null;
      copy.walkPseudos((p) => { if (!target && p.value === hit.value && p.toString() === hit.toString()) target = p; });
      const body = option.toString().trim();
      target.replaceWith(selectorParser.tag({ value: body }));
      go(copy.toString(), lost + (hit.value === ':where' ? weight(body) : 0));
    }
  };
  go(selector, 0);
  return out;
}
const weight = (s) => { let n = 0; parse(s).walk((x) => { if (/^(class|attribute|id)$/.test(x.type) || (x.type === 'pseudo' && !x.value.startsWith('::') && x.value !== ':not')) n++; }); return n; };
const atRoot = (s) => /^(:root|html|\[data-theme)/.test(s);

function last(selector) {            // what the element itself must be: classes, id and tag of the last compound
  const names = new Set();
  let compound = [];
  parse(selector).first.each((n) => { if (n.type === 'combinator') compound = []; else compound.push(n); });
  for (const n of compound) if (/^(class|id)$/.test(n.type)) names.add((n.type === 'id' ? '#' : '.') + n.value); else if (n.type === 'tag') names.add(n.value);
  return names;
}
const within = (a, b) => [...a].every((x) => b.has(x));

// ---------------------------------------------------------------- gap in flexbox
function flexGap(root, combos, warn) {
  const facts = [];
  root.walkRules((rule) => {
    if (rule.parent.type === 'atrule' && /keyframes$/.test(rule.parent.name)) return;
    const get = (p) => { let v; rule.each((d) => { if (d.type === 'decl' && d.prop === p) v = d.value; }); return v; };
    let gap = get('gap');
    const flow = get('flex-flow');
    const own = { gap, dir: get('flex-direction') || (flow && /column|row/.exec(flow)?.input.split(' ')[0]), wrap: get('flex-wrap') || (flow && /wrap/.test(flow) ? 'wrap' : undefined), display: get('display'), width: get('width'), height: get('height') };
    if (Object.values(own).some((v) => v !== undefined)) for (const s of rule.selectors) facts.push({ rule, selector: s, names: last(s), own, order: facts.length });
  });
  const classy = (x) => x.names.size && [...x.names].every((n) => n[0] === '.');
  const related = (a, b) => a !== b && a.names.size && b.names.size && (within(b.names, a.names) || (within(a.names, b.names) && a.selector.endsWith(b.selector)) ||
    (classy(a) && classy(b) && combos.some((c) => within(a.names, c) && within(b.names, c))));
  // Rules without a context hold everywhere; a rule with one only counts for rules in the same context.
  const base = (f) => { const cut = f.selector.search(/[\s>+~][^\s>+~]*$/); return cut < 0 ? '' : f.selector.slice(0, cut).trim(); };
  const seen = (f, key) => {
    if (f.own[key] !== undefined) return f.own[key];
    const c = facts.filter((g) => g.own[key] !== undefined && related(f, g) && (base(g) === '' || base(g) === base(f)) && (g.rule.parent === root || g.rule.parent === f.rule.parent));
    const all = new Set(c.map((g) => g.own[key]));
    if (key === 'dir' && all.size > 1 && f.own.gap) warn(`${f.selector}: flex-direction is not certain (${[...all].join(' or ')})`);
    return c.sort((a, b) => weight(a.selector) - weight(b.selector) || a.order - b.order).at(-1)?.own[key];
  };
  const done = [];
  for (const f of facts) {
    const gap = seen(f, 'gap'), changes = f.own.gap !== undefined || f.own.dir !== undefined || f.own.wrap !== undefined || (f.own.display === 'grid');
    if (!gap || !changes || f.own.display === 'none') continue;
    const [rowGap, colGap = rowGap] = valueParser(gap).nodes.filter((n) => n.type !== 'space').map((n) => valueParser.stringify(n));
    const display = seen(f, 'display') || '', dir = seen(f, 'dir') || 'row', wrap = seen(f, 'wrap') === 'wrap';
    const kind = /grid/.test(display) ? 'grid' : wrap ? 'wrap' : dir;
    done.push({ ...f, kind, rowGap, colGap });
  }
  const PROPS = { row: ['margin-left'], 'row-reverse': ['margin-right'], column: ['margin-top'], 'column-reverse': ['margin-bottom'], wrap: ['margin-right', 'margin-bottom'], grid: [] };
  const after = new Map();
  for (const f of done) {
    const others = done.filter((g) => g !== f && g.kind !== f.kind && (related(f, g) || related(g, f)) && g.order < f.order);
    const reset = [...new Set(others.flatMap((g) => PROPS[g.kind]))].filter((p) => !PROPS[f.kind].includes(p));
    const set = { row: [['margin-left', f.colGap]], 'row-reverse': [['margin-right', f.colGap]], column: [['margin-top', f.rowGap]], 'column-reverse': [['margin-bottom', f.rowGap]],
      wrap: [['margin-right', f.colGap], ['margin-bottom', f.rowGap]], grid: [] }[f.kind];
    const child = f.kind === 'wrap' ? `${f.selector}>*:not(#_)`.replace(':not(#_)', '') : `${f.selector}>:not([hidden])~*`;
    const rules = [];
    const minus = (v) => (v === '0' ? '0' : /^[\d.]+\w*$/.test(v) ? '-' + v : `calc(-1*${v})`);
    const none = parseFloat(f.rowGap) === 0 && parseFloat(f.colGap) === 0;
    if (f.kind === 'wrap' && none) {        // the sheet spaces these children itself
      if (reset.length) rules.push([child, reset.map((p) => [p, '0'])]);
    } else if (f.kind === 'wrap') {
      // A stretched box grows by its negative margin; one with a fixed 100% has to be told.
      const full = [['width', f.colGap], ['height', f.rowGap]].filter(([p]) => seen(f, p) === '100%').map(([p, v]) => [p, `calc(100% + ${v})`]);
      rules.push([f.selector, [['margin-right', minus(f.colGap)], ['margin-bottom', minus(f.rowGap)], ...full]]);
      rules.push([`${f.selector}>:nth-child(n)`, set]);
      if (reset.length) rules.push([`${f.selector}>:not([hidden])~*`, reset.map((p) => [p, '0'])]);
    } else {
      const decls = [...reset.map((p) => [p, '0']), ...set];
      if (decls.length) rules.push([child, decls]);
      if (others.some((g) => g.kind === 'wrap')) { rules.push([`${f.selector}>:nth-child(n)`, [['margin-right', '0'], ['margin-bottom', '0']]]); rules.push([f.selector, [['margin-right', '0'], ['margin-bottom', '0']]]); }
    }
    if (f.kind === 'grid' && f.own.gap) rules.push([f.selector, [['grid-gap', `${f.rowGap} ${f.colGap}`]]]);
    if (!after.has(f.rule)) after.set(f.rule, []);
    after.get(f.rule).push(...rules);
  }
  for (const [rule, rules] of after) {
    let at = rule;
    for (const [selector, decls] of rules) {
      const r = postcss.rule({ selector });
      decls.forEach(([prop, v]) => r.append({ prop, value: v }));
      at.after(r);
      at = r;
    }
  }
  root.walkDecls(/^(gap|row-gap|column-gap)$/, (d) => { d.remove(); });
}

// ---------------------------------------------------------------- the whole sheet
const DROP = new Set(['contain', 'container-type', 'container-name', 'container', 'content-visibility', 'contain-intrinsic-size', 'overscroll-behavior', 'overscroll-behavior-x',
  'overscroll-behavior-y', 'backdrop-filter', '-webkit-backdrop-filter', 'accent-color', 'scrollbar-width', 'scrollbar-color', 'scrollbar-gutter', 'text-wrap', 'isolation', 'field-sizing']);
const PAIRS = { 'margin-inline': ['margin-left', 'margin-right'], 'padding-inline': ['padding-left', 'padding-right'], 'margin-block': ['margin-top', 'margin-bottom'], 'padding-block': ['padding-top', 'padding-bottom'],
  'inset-inline': ['left', 'right'], 'inset-block': ['top', 'bottom'] };
const list = (v) => valueParser(v).nodes.filter((n) => n.type !== 'space').map((n) => valueParser.stringify(n));

export async function convert(css, { combos = [], warn = () => {} } = {}) {
  const root = postcss.parse(css);
  root.walkComments((c) => { c.remove(); });
  root.walkAtRules((a) => {
    if (a.name === 'container') { warn('@container is ignored before Safari 16: ' + a.params); a.remove(); }
    if (a.name === 'layer') warn('@layer is not known before Safari 15.4');
    if (a.name === 'media') a.params = a.params.replace(/\(\s*(width|height)\s*(<=|>=)\s*([\d.]+px)\s*\)/g, (_, p, op, v) => `(${op === '>=' ? 'min' : 'max'}-${p}:${v})`);
  });
  // Selectors first: gap handling needs plain ones.
  const rules = [];
  root.walkRules((r) => { if (!(r.parent.type === 'atrule' && /keyframes$/.test(r.parent.name))) rules.push(r); });
  const split = new Map(rules.map((r) => [r, r.selectors.filter((s) => !UNKNOWN.test(s) || (warn('selector left out: ' + s), false)).flatMap(expand)]));
  const most = Math.max(0, ...[...split.values()].flat().map((s) => s.lost));
  for (const [rule, list] of split) {
    if (!list.length) { rule.remove(); continue; }
    rule.selectors = list.map((s) => s.text);
    rule.pads = new Map(list.map((s) => [s.text, most - s.lost]));
  }
  root.walkDecls((d) => {
    if (DROP.has(d.prop)) return d.remove();
    if (d.prop === 'grid-gap') d.prop = 'gap';
    if (d.prop === 'inset') { const [t, r = t, b = t, l = r] = list(d.value); d.replaceWith(...[['top', t], ['right', r], ['bottom', b], ['left', l]].map(([prop, v]) => postcss.decl({ prop, value: v, important: d.important }))); return; }
    if (PAIRS[d.prop]) { const [a, b = a] = list(d.value); d.replaceWith(...[a, b].map((v, i) => postcss.decl({ prop: PAIRS[d.prop][i], value: v, important: d.important }))); }
  });
  flexGap(root, combos, warn);
  root.walkDecls((d) => {
    d.value = value(d.value);
    if (d.prop === 'overflow-wrap' && d.value === 'anywhere') { d.value = 'break-word'; d.cloneAfter({ prop: 'word-break', value: 'break-word' }); }
    if (d.prop === 'touch-action') d.cloneAfter({ prop: '--ta', value: d.value.trim() });
    if (d.prop === 'aspect-ratio') { warn('aspect-ratio is not known before Safari 15: ' + d.parent.selector); }
    if (/color-mix\(|oklch\(|light-dark\(/.test(d.value)) { warn('colour function left out: ' + d.toString()); d.remove(); }
  });
  // min(), max(), clamp(): a fixed value for everyone, the real one again behind @supports.
  root.walkRules((rule) => {
    if (rule.done) return;
    const keep = [];
    rule.each((d) => {
      if (d.type !== 'decl' || !hasMath(d.value) && !hasContainer(d.value)) return;
      const real = d.value;
      if (hasMath(real) && !hasContainer(real)) keep.push(d.clone());
      const split = sized(d);
      if (split && !split.slice(1).some(([p]) => rule.some((x) => x.prop === p))) {
        split.slice(1).forEach(([prop, v]) => { d.cloneAfter({ prop, value: v }); if (keep.length) keep.at(-1).also = [...(keep.at(-1).also || []), prop]; });
        d.value = split[0][1];
      } else d.value = plain(real);
    });
    if (keep.length && !(rule.parent.type === 'atrule' && rule.parent.name === 'supports' && rule.parent.params === ENHANCED)) {
      const copy = postcss.rule({ selector: rule.selector });
      copy.pads = rule.pads;
      copy.done = true;
      for (const d of keep) {
        const also = d.also || [];
        delete d.also;
        copy.append(d);
        also.forEach((p) => copy.append({ prop: p, value: p.startsWith('min') ? '0' : 'none' }));
      }
      const at = postcss.atRule({ name: 'supports', params: ENHANCED });
      at.append(copy);
      rule.after(at);
    }
  });
  // Give back the weight that :where() took away: every other rule gets as many :root in front.
  root.walkRules((rule) => {
    if (rule.parent.type === 'atrule' && /keyframes$/.test(rule.parent.name)) return;
    rule.selectors = rule.selectors.map((s) => {
      let pad = rule.pads?.get(s);
      if (pad === undefined) { const from = [...(rule.prev()?.pads || [])]; pad = from.length ? Math.min(...from.map((x) => x[1])) : most; }
      if (atRoot(s) && !/[\s>]/.test(s)) return s;
      const named = parse(s);
      named.walkTags((t) => { if (t.value === 'button') t.value = 'x-button'; });
      return (pad ? ':root'.repeat(pad) + ' ' : '') + named.toString();
    });
    delete rule.pads;
  });
  const out = await postcss([autoprefixer({ overrideBrowserslist: ['ios_saf 9.3', 'ios_saf 12', 'ios_saf 15.2-15.3'], remove: false, grid: false })]).process(root, { from: undefined });
  return out.css;
}
