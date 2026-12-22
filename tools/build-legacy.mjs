// web/pad (modern) -> web/legacy/app.js (ES5) and app.css, for iPads on iOS 9.3 to iPadOS 15.3.
//   npm run build     writes the files          npm run check     fails when the committed files are stale
import { createHash } from 'node:crypto';
import { existsSync, readFileSync, readdirSync, writeFileSync } from 'node:fs';
import { dirname, join, relative } from 'node:path';
import { fileURLToPath } from 'node:url';
import { transformAsync } from '@babel/core';
import { build } from 'esbuild';
import { minify } from 'terser';
import { convert } from './css.mjs';
import { scanCss, scanJs, scanSource } from './scan.mjs';

const TOOLS = dirname(fileURLToPath(import.meta.url)), ROOT = dirname(TOOLS), PAD = join(ROOT, 'web', 'pad'), OUT = join(ROOT, 'web', 'legacy');
const check = process.argv.includes('--check');
const read = (p) => readFileSync(p, 'utf8').replace(/\r\n/g, '\n');          // git may have changed the line ends
const inside = (dir, re) => readdirSync(dir, { recursive: true }).map(String).filter((f) => re.test(f)).map((f) => join(dir, f));

// ---------------------------------------------------------------- what the output depends on (tests/test_legacy.py does the same sum)
const inputs = [...inside(PAD, /\.(js|css)$/), join(PAD, 'index.html'), ...inside(join(TOOLS, 'legacy'), /\.(js|css)$/), ...['build-legacy.mjs', 'css.mjs', 'scan.mjs', 'package-lock.json'].map((f) => join(TOOLS, f))]
  .map((p) => [relative(ROOT, p).replace(/\\/g, '/'), read(p)]).sort((a, b) => (a[0] < b[0] ? -1 : 1));
const hash = createHash('sha256');
for (const [name, text] of inputs) hash.update(name + '\0' + text + '\0');
const id = hash.digest('hex');
const header = `/* DPAD for older iPads. Built from web/pad by tools/build-legacy.mjs: do not edit. Licences: LICENSES.txt\n   inputs ${id} */\n`;

const warnings = new Set(), warn = (t) => warnings.add(t);
const page = read(join(PAD, 'index.html'));
const sheets = /data-css="([^"]+)"/.exec(page)[1].split(' ').map((p) => join(ROOT, 'web', p.slice(1)));

// ---------------------------------------------------------------- JavaScript
const bundle = await build({ entryPoints: [join(PAD, 'app.js')], bundle: true, write: false, format: 'iife', target: 'esnext', charset: 'utf8', legalComments: 'none', logLevel: 'error', absWorkingDir: ROOT });
const es5 = await transformAsync(bundle.outputFiles[0].text, {
  configFile: false, babelrc: false, sourceType: 'script', compact: false, comments: false,
  presets: [['@babel/preset-env', { targets: { ios: '9.3' }, forceAllTransforms: true, modules: false }]],
});
const joined = `${read(join(TOOLS, 'legacy', 'shims.js'))}\n${read(join(TOOLS, 'legacy', 'pointer.js'))}\n${es5.code}`;
const small = await minify(joined, { ecma: 5, safari10: true, compress: { passes: 2, unsafe: false }, mangle: true, format: { ascii_only: true, max_line_len: 400, comments: false } });
const js = header + small.code + '\n';

// ---------------------------------------------------------------- CSS
const cssClasses = new Set();
const source = sheets.map(read).join('\n');
for (const m of source.matchAll(/\.([a-z][\w-]*)/gi)) cssClasses.add(m[1]);
const combos = [];              // class lists the page really uses, such as 'row ctl'
for (const [name, text] of inputs) if (/^web\/pad\/.*\.(js|html)$/.test(name)) {
  for (const m of text.matchAll(/(['"`])((?:[a-z][\w-]*)(?: [a-z][\w-]*)+)\1/g)) { const w = m[2].split(' '); if (w.every((x) => cssClasses.has(x))) combos.push(new Set(w.map((x) => '.' + x))); }
}
const head = read(join(TOOLS, 'legacy', 'head.css')).replace(/\/\*[^]*?\*\/\n?/g, ''), extra = read(join(TOOLS, 'legacy', 'extra.css')).replace(/\/\*[^]*?\*\/\n?/g, '');
const css = header + head + (await convert(source, { combos, warn })).replace(/\n\s*\n/g, '\n') + '\n' + extra;

// ---------------------------------------------------------------- licences
const text = (pkg) => { const dir = join(TOOLS, 'node_modules', pkg), f = readdirSync(dir).find((x) => /^licen[cs]e/i.test(x)); return read(join(dir, f)).trim(); };
const licences = `Code in app.js that does not come from DPAD itself.\nThe polyfills and the pointer-event shim are original DPAD code.\n\n` +
  `==== Babel helper functions (@babel/helpers), including regenerator (Facebook, Inc., MIT) ====\n\n${text('@babel/helpers')}\n\n` +
  `==== Icons ====\n\n${read(join(PAD, 'icons-LICENSE.txt')).trim()}\n`;

// ---------------------------------------------------------------- checks and writing
const shims = read(join(TOOLS, 'legacy', 'shims.js')) + read(join(TOOLS, 'legacy', 'pointer.js'));
const shimmed = new Set([...shims.matchAll(/(?:def|getter)\([\w.]+, '(\w+)'/g)].map((m) => m[1]));
// Tested for before use, here or in Babel's helpers, or replaced as a whole when missing.
for (const n of ['iterator', 'asyncIterator', 'fetch', 'Intl', 'DateTimeFormat', 'NumberFormat', 'format', 'resolvedOptions', 'ResizeObserver', 'IntersectionObserver', 'PointerEvent', 'AudioContext', 'setPointerCapture',
  'releasePointerCapture', 'hasPointerCapture', 'pointerId', 'pointerType',
  'return', 'getOwnPropertyDescriptors', 'EventTarget']) shimmed.add(n);
const problems = [...scanSource(inputs.filter(([n]) => n.startsWith('web/pad/')).map(([n, t]) => [n, t])), ...scanJs(small.code, shimmed), ...scanCss(css)];

let stale = false;
for (const [name, want] of [['app.js', js], ['app.css', css], ['LICENSES.txt', licences]]) {
  const file = join(OUT, name), same = existsSync(file) && read(file) === want;
  if (same) continue;
  if (check) { stale = true; console.error(`stale: web/legacy/${name}`); } else { writeFileSync(file, want); console.log(`wrote web/legacy/${name}, ${Math.round(want.length / 1024)} KB`); }
}
for (const t of warnings) console.log('note: ' + t);
for (const p of problems) console.error('PROBLEM: ' + p);
if (stale) console.error('Run "npm run build" in tools and commit web/legacy.');
process.exitCode = stale || problems.length ? 1 : 0;
