// Where tiles go. Pure arithmetic: a page and a screen size in, positions out, in grid units that may be fractions.
//   wide screens     the user's own grid, stretched over the screen
//   small or tall    fewer columns in reading order; the page scrolls when it is longer than the screen
const NEEDS = {        // the least width and height in px that a kind can be used at, once the page is rearranged
  nowplaying: [240, 170], mixer: [240, 260], tabs: [280, 360], clock: [130, 0], weather: [150, 90], timer: [220, 170],
  pomodoro: [200, 130], stats: [240, 100], trackpad: [260, 220], numpad: [200, 270], music: [300, 460],
  settings: [300, 460], devices: [300, 460], keyboard: [300, 270], slider: [130, 0],
};
const ROW = 88, TALL = 124, CELL = 100;

const byReading = (a, b) => a.y - b.y || a.x - b.x;

function native(page, grid, w, h, gap) {
  const cw = (w - gap * (grid.cols - 1)) / grid.cols, ch = (h - gap * (grid.rows - 1)) / grid.rows;
  if (w > h && w >= 900 && h >= 560) return true;                 // an iPad on its side: exactly what the editor shows
  if (page.tiles.length === 1) return false;                      // one tile fills any screen
  return cw >= (w > h ? 64 : CELL) && ch >= 60;
}

// view: {w, h} in px. open: ids of app tiles whose app has a window. every: show closed apps too, in their own places.
export function plan(page, base, view, gap, open, every) {
  const grid = page.grid || base || { cols: 8, rows: 6 };
  const tiles = page.tiles.filter((t) => every || !t.onlyOpen || open.has(t.id));
  const w = Math.max(view.w, 200), h = Math.max(view.h, 120);
  return native(page, grid, w, h, gap) ? asDrawn(page, tiles, grid, w, h, gap, every) : flow(tiles, grid, w, h, gap);
}

function asDrawn(page, tiles, { cols, rows }, w, h, gap, every) {
  const at = new Map(tiles.map((t) => [t.id, { x: t.x, y: t.y, w: t.w, h: t.h }]));
  const packed = new Set(), apps = page.tiles.filter((t) => t.onlyOpen);
  // App tiles come and go. The rows they are in are always filled by the tiles on show: apps first, split evenly.
  if (apps.length && !every) {
    const top = Math.min(...apps.map((t) => t.y)), end = Math.max(...apps.map((t) => t.y + t.h));
    const list = tiles.filter((t) => t.y < end && t.y + t.h > top);
    if (!list.some((t) => t.y < top || t.y + t.h > end)) {        // a taller tile in the way: only hide
      list.sort((a, b) => !!b.onlyOpen - !!a.onlyOpen || byReading(a, b));
      const lines = Math.min(end - top, list.length);
      for (let r = 0, i = 0; r < lines; r++) {
        const n = Math.ceil((list.length - i) / (lines - r));
        for (let j = 0; j < n; j++, i++) {
          at.set(list[i].id, { x: j * cols / n, y: top + r * (end - top) / lines, w: cols / n, h: (end - top) / lines });
          packed.add(list[i].id);
        }
      }
    }
  }
  return { flow: false, cols, rows, height: null, at, packed, cw: (w + gap) / cols, ch: (h + gap) / rows };
}

function flow(tiles, grid, w, h, gap) {
  if (tiles.length === 1) {
    const t = tiles[0], tall = Math.max(h, (NEEDS[t.kind] || [0, 0])[1]), small = !NEEDS[t.kind];
    if (!small) return { flow: true, cols: 1, rows: 1, height: tall > h ? tall : null, at: new Map([[t.id, { x: 0, y: 0, w: 1, h: 1 }]]), packed: new Set(), cw: w + gap, ch: tall + gap };
  }
  const even = Math.floor((w + gap) / (CELL + gap) / 2) * 2;
  const cols = Math.min(grid.cols, Math.max(4, even)), cell = (w + gap) / cols;       // cell and row include one gap
  let row = Math.min(TALL, Math.max(ROW, cell - gap)) + gap;
  const sx = Math.max(1, grid.cols / 8), sy = Math.max(1, grid.rows / 6);             // fine grids have small cells
  const order = tiles.slice().sort(byReading);
  let used, at;
  const free = (x, y, tw, th) => {
    for (let j = y; j < y + th; j++) for (let i = x; i < x + tw; i++) if (i >= cols || (used[j] && used[j][i])) return false;
    return true;
  };
  const take = (x, y, tw, th, id) => { for (let j = y; j < y + th; j++) { used[j] = used[j] || []; for (let i = x; i < x + tw; i++) used[j][i] = id; } };
  const lay = (sx) => {
    used = [];
    at = new Map();
    for (const t of order) {
      const need = NEEDS[t.kind] || [0, 0];
      const tw = t.w >= grid.cols ? cols : Math.min(cols, Math.max(1, Math.round(t.w / sx), Math.ceil((need[0] + gap) / cell)));
      const th = Math.max(1, Math.round(t.h / sy), Math.ceil((need[1] + gap) / row));
      let x = 0, y = 0;
      while (!free(x, y, tw, th)) if (++x > cols - tw) { x = 0; y++; }
      take(x, y, tw, th, t.id);
      at.set(t.id, { x, y, w: tw, h: th });
    }
    return used.length * row - gap <= h;
  };
  // Tiles keep their size. If that makes the page scroll and their share of the width would not, such as two halves, take the share.
  if (!lay(sx) && !lay(grid.cols / cols)) lay(sx);
  const rows = Math.max(1, used.length);
  // No holes: a tall tile grows to the right, then the low tiles of each row share what is left.
  for (const t of order) {
    const r = at.get(t.id);
    if (r.h > 1) while (free(r.x + r.w, r.y, 1, r.h)) { take(r.x + r.w, r.y, 1, r.h, t.id); r.w++; }
  }
  for (let y = 0; y < rows; y++) {
    for (let x = 0; x < cols;) {
      let end = x, sum = 0;
      const run = [];
      while (end < cols) {
        const id = used[y][end], r = id && at.get(id);
        if (r && r.h > 1) break;
        if (r) { run.push(r); sum += r.w; end += r.w; } else end++;
      }
      if (run.length) {
        const room = Math.min(end - x, y === rows - 1 ? sum * 2 : cols);
        let left = x;
        for (const r of run) { r.x = left; r.w = r.w * room / sum; left += r.w; }
      }
      x = Math.max(end, x + 1);
    }
  }
  const total = rows * row - gap;
  if (total <= h) row = Math.min((h + gap) / rows, row * 1.5);
  else if ((h + gap) / rows - gap >= ROW && total <= h * 1.25) row = (h + gap) / rows;
  const height = rows * row - gap;
  return { flow: true, cols, rows, height: Math.abs(height - h) < 1 ? null : height, at, packed: new Set(), cw: cell, ch: row };
}

// A rectangle in grid units as CSS. Percentages, so it holds while the screen turns; the px only account for the gaps.
export function css({ x, y, w, h }, cols, rows, gap) {
  const r = (v) => Math.round(v * 10000) / 10000;
  const from = (v, n) => `calc(${r(v / n * 100)}% + ${r(v / n * gap)}px)`;
  const size = (v, n) => `calc(${r(v / n * 100)}% + ${r((v / n - 1) * gap)}px)`;
  return { left: from(x, cols), top: from(y, rows), width: size(w, cols), height: size(h, rows) };
}
