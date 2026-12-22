// Test only: makes Chromium look like Safari 9.3 before the page loads. Served by old_safari.py, never by DPAD.
(function () {
  var w = window, gone = [];
  function cut(o, names) { names.split(' ').forEach(function (n) { if (o && n in o) { try { delete o[n]; } catch (e) { /* fixed */ } if (n in o) { try { Object.defineProperty(o, n, { value: undefined, configurable: true }); } catch (e) { gone.push(n); } } } }); }
  cut(w, 'PointerEvent fetch ResizeObserver IntersectionObserver URLSearchParams AbortController AbortSignal structuredClone queueMicrotask globalThis requestIdleCallback cancelIdleCallback Intl AudioContext Proxy Reflect Headers Request Response');
  cut(Element.prototype, 'append prepend before after replaceWith replaceChildren toggleAttribute getAttributeNames animate setPointerCapture releasePointerCapture hasPointerCapture scrollTo scrollBy checkVisibility getAnimations');
  cut(Document.prototype, 'append prepend replaceChildren');
  cut(DocumentFragment.prototype, 'append prepend replaceChildren');
  cut(CharacterData.prototype, 'before after replaceWith');
  cut(NodeList.prototype, 'forEach entries keys values');
  cut(DOMTokenList.prototype, 'forEach');
  cut(Node.prototype, 'isConnected');
  cut(Array.prototype, 'at flat flatMap values findLast findLastIndex toSorted toReversed with');
  cut(String.prototype, 'at padStart padEnd trimStart trimEnd replaceAll matchAll');
  cut(Object, 'entries values fromEntries getOwnPropertyDescriptors hasOwn groupBy');
  cut(Promise.prototype, 'finally');
  cut(Promise, 'allSettled any withResolvers');
  cut(crypto, 'randomUUID'); if (w.Crypto) cut(Crypto.prototype, 'randomUUID');
  if (w.CSS) cut(w.CSS, 'escape');
  cut(MediaQueryList.prototype, 'addEventListener removeEventListener');
  cut(KeyboardEvent.prototype, 'key');
  [NodeList, HTMLCollection, DOMTokenList].forEach(function (C) { delete C.prototype[Symbol.iterator]; });
  // Chromium still sends its own pointer events: hide them, so only the shim's reach the page.
  'pointerdown pointermove pointerup pointercancel pointerover pointerout pointerenter pointerleave gotpointercapture lostpointercapture'.split(' ').forEach(function (t) {
    w.addEventListener(t, function (e) { if (e.isTrusted) e.stopImmediatePropagation(); }, true);
  });
  // Options objects count as "capture" before iOS 10.
  var add = EventTarget.prototype.addEventListener, passive = /touch|gesture|wheel/;
  EventTarget.prototype.addEventListener = function (t, fn, o) { return add.call(this, t, fn, passive.test(t) ? { capture: !!o, passive: false } : !!o); };
  var remove = EventTarget.prototype.removeEventListener;
  EventTarget.prototype.removeEventListener = function (t, fn, o) { return remove.call(this, t, fn, !!o); };
  if (/ancient=1/.test(location.search)) w.WeakMap = undefined;
  // A test tab may be hidden, where frames and transitions stand still.
  w.requestAnimationFrame = function (fn) { return setTimeout(function () { fn(performance.now()); }, 16); };
  w.cancelAnimationFrame = function (id) { clearTimeout(id); };
  document.addEventListener('DOMContentLoaded', function () { var s = document.createElement('style'); s.textContent = '*{-webkit-transition:none!important;transition:none!important}'; document.head.appendChild(s); });
  w.notCut = gone;
  w.errors = [];
  add.call(w, 'error', function (e) { w.errors.push(e.message); });
  add.call(w, 'unhandledrejection', function (e) { w.errors.push('promise: ' + e.reason); });
})();

// Fingers. One list per page, as in Safari: each event carries all touches still down.
(function () {
  var down = [];
  function fire(type, target, changed) {
    var e = new TouchEvent(type, { bubbles: true, cancelable: true, touches: down.slice(), targetTouches: down.filter(function (t) { return t.target === target; }), changedTouches: changed });
    target.dispatchEvent(e);
    return e.defaultPrevented;
  }
  function touch(id, target, x, y) { return new Touch({ identifier: id, target: target, clientX: x, clientY: y, pageX: x, pageY: y, screenX: x, screenY: y }); }
  var F = window.finger = {
    down: function (id, x, y) { var t = touch(id, document.elementFromPoint(x, y), x, y); down.push(t); return fire('touchstart', t.target, [t]); },
    move: function (list) {        // [[id, x, y]…] in one event per target
      var by = [];
      list.forEach(function (m) { var i = down.findIndex(function (t) { return t.identifier === m[0]; }), t = touch(m[0], down[i].target, m[1], m[2]); down[i] = t; by.push(t); });
      var seen = [], result = false;
      by.forEach(function (t) { if (seen.indexOf(t.target) < 0) { seen.push(t.target); result = fire('touchmove', t.target, by.filter(function (o) { return o.target === t.target; })); } });
      return result;
    },
    up: function (id, type) { var i = down.findIndex(function (t) { return t.identifier === id; }), t = down.splice(i, 1)[0]; return fire(type || 'touchend', t.target, [t]); },
    lose: function () { down = []; },
    middle: function (el) { var r = el.getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; },
    tap: function (el) { var c = F.middle(el); F.down(1, c[0], c[1]); return F.up(1); },
    drag: function (id, from, to, steps) { F.down(id, from[0], from[1]); for (var i = 1; i <= steps; i++) F.move([[id, from[0] + (to[0] - from[0]) * i / steps, from[1] + (to[1] - from[1]) * i / steps]]); },
  };
})();

// Drives the page with those fingers and asks the stand-in host what arrived. Returns [name, passed, detail] rows.
window.oldSafariTest = async function () {
  var out = [], $ = function (s) { return document.querySelector(s); }, all = function (s) { return Array.from(document.querySelectorAll(s)); };
  var wait = function (ms) { return new Promise(function (r) { setTimeout(r, ms); }); };
  var log = async function () { return (await fetch('/fake/log')).json(); };
  var ok = function (name, pass, detail) { out.push([name, !!pass, detail === undefined ? '' : JSON.stringify(detail).slice(0, 200)]); };
  var shown = function (el) { var r = el.getBoundingClientRect(); return r.width > 20 && r.height > 10 && r.left >= 0 && r.right <= innerWidth + 1 && r.top >= 0 && r.bottom <= innerHeight + 1; };
  var visible = function (s) { return all(s).filter(shown); };
  var since = async function (n) { return (await log()).slice(n); };
  var fresh = async function () { return (await log()).length; };
  if (!localStorage.getItem('dpad.token')) {
    for (var c of '123456') finger.tap(all('#keys .k').find(function (k) { return k.textContent === c; }));
    await wait(1500);
  }
  ok('paired and connected', !$('#main').hidden && !$('body').classList.contains('offline'));
  var nav = function () { return Array.from($('#nav').children); }, cur = function () { return nav().findIndex(function (b) { return b.classList.contains('cur'); }); };
  var clicks = 0, count = function () { clicks++; };
  document.addEventListener('click', count, true);
  finger.tap(nav()[1]); await wait(400);
  ok('a tap on the bar changes the page', cur() === 1, cur());
  ok('a tap sends exactly one click', clicks === 1, clicks);
  document.removeEventListener('click', count, true);
  finger.tap(nav()[0]); await wait(400);

  var n = await fresh(), tile = visible('.tile.btn:not(.folder)')[0], got;
  if (tile) {
    finger.tap(tile); await wait(300);
    got = await since(n);
    ok('a tile tap sends down, then up', got.filter(function (m) { return m.t === 'press'; }).map(function (m) { return m.phase; }).join() === 'down,up', got.map(function (m) { return m.t + ':' + m.phase; }));
    n = await fresh();
    var a = finger.middle(tile);
    finger.down(1, a[0], a[1]); finger.up(1, 'touchcancel'); await wait(200);
    got = await since(n);
    ok('touchcancel cancels the press', got.length && got[got.length - 1].phase === 'cancel', got.map(function (m) { return m.phase; }));
  } else ok('a tile to tap', false);

  // A swipe over the page, starting on a tile, turns it and presses nothing.
  var start = tile ? finger.middle(tile) : [700, 400];
  n = await fresh();
  finger.drag(1, [Math.max(start[0], 500), start[1]], [Math.max(start[0], 500) - 300, start[1] + 5], 12); finger.up(1); await wait(500);
  ok('a swipe turns the page', cur() === 1, cur());
  ok('a swipe runs nothing', !(await since(n)).some(function (m) { return m.phase === 'up'; }));

  // A slider, on any page that has one.
  for (var i = 0; i < nav().length; i++) { finger.tap(nav()[i]); await wait(350); if (visible('.sl .track').length) break; }
  var track = visible('.sl .track')[0];
  if (track) {
    var r = track.getBoundingClientRect(), tall = r.height > r.width, from = finger.middle(track), to = tall ? [from[0], r.top + r.height * 0.1] : [r.left + r.width * 0.9, from[1]];
    n = await fresh();
    finger.drag(1, from, to, 15); finger.up(1); await wait(300);
    got = (await since(n)).filter(function (m) { return m.t === 'set'; });
    ok('a slider follows the finger', got.length && Math.abs(got[got.length - 1].value - 0.9) < 0.05, got.map(function (m) { return m.value; }));
    ok('and does not turn the page', cur() === i, cur());
  } else ok('a slider to move', false);

  // Trackpad: one finger moves, two scroll, a two-finger tap is a right click.
  for (i = 0; i < nav().length; i++) { finger.tap(nav()[i]); await wait(350); if (visible('.tp').length) break; }
  var pad = visible('.tp')[0];
  if (pad) {
    var m = finger.middle(pad), step;
    n = await fresh();
    finger.down(1, m[0], m[1]); for (step = 1; step <= 6; step++) { finger.move([[1, m[0] + step * 5, m[1]]]); await wait(20); } finger.up(1); await wait(150);
    got = (await since(n)).filter(function (x) { return x.t === 'ptr'; });
    ok('one finger moves the pointer', got.some(function (x) { return x.k === 'move' && x.dx > 0; }), got.map(function (x) { return x.k; }));
    n = await fresh();
    finger.down(1, m[0] - 30, m[1]); finger.down(2, m[0] + 30, m[1]);
    for (step = 1; step <= 6; step++) { finger.move([[1, m[0] - 30, m[1] + step * 8], [2, m[0] + 30, m[1] + step * 8]]); await wait(20); }
    finger.up(1); finger.up(2); await wait(150);
    got = (await since(n)).filter(function (x) { return x.t === 'ptr'; });
    var sum = got.filter(function (x) { return x.k === 'scroll'; }).reduce(function (s, x) { return s + x.dy; }, 0);
    ok('two fingers scroll, and do not move or click', Math.abs(sum - 48) < 10 && !got.some(function (x) { return x.k !== 'scroll'; }), [sum].concat(got.map(function (x) { return x.k; })));
    n = await fresh();
    finger.down(1, m[0] - 30, m[1]); finger.down(2, m[0] + 30, m[1]); finger.up(1); finger.up(2); await wait(150);
    got = await since(n);
    ok('a two-finger tap is a right click', got.some(function (x) { return x.k === 'click' && x.b === 'right'; }), got);
    finger.down(1, m[0], m[1]); await wait(500);
    finger.lose(); finger.tap(nav()[cur()]); await wait(150);
    got = await since(n);
    ok('a lost touchend lets a drag go', got.some(function (x) { return x.k === 'down'; }) && got[got.length - 1].k === 'up', got.map(function (x) { return x.k; }));
  } else ok('a trackpad to use', false);

  // A list: a vertical pull belongs to Safari, so the row under the finger is not pressed; at its end the page must not bounce.
  for (i = 0; i < nav().length; i++) { finger.tap(nav()[i]); await wait(500); if (visible('.scroll').some(function (s) { return s.scrollHeight > s.clientHeight + 40; })) break; }
  var list = visible('.scroll').find(function (s) { return s.scrollHeight > s.clientHeight + 40; }), row = list && Array.from(list.querySelectorAll('.hit')).find(shown);
  if (row) {
    var at = finger.middle(row);
    n = await fresh(); list.scrollTop = 0;
    finger.down(1, at[0], at[1]);
    var free = finger.move([[1, at[0], at[1] - 4]]), later = finger.move([[1, at[0], at[1] - 30]]); finger.up(1); await wait(200);
    ok('a pull on a list is left to Safari', !free && !later && !(await since(n)).length, [free, later]);
    finger.down(1, at[0], at[1]);
    ok('a pull past its end is stopped', finger.move([[1, at[0], at[1] + 6]])); finger.up(1);
  } else ok('a list to scroll', false);
  ok('no script errors', !window.errors.length, window.errors);
  return out;
};
