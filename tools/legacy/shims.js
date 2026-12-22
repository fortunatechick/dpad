// What Safari 9.3 to 15.3 lacks and the pad page uses, or is likely to use. ES5 only: this runs before everything else.
// Every shim tests for the feature itself, so newer Safari keeps its own version. Original code, no dependencies.
(function () {
  'use strict';
  var w = window, d = document, root = d.documentElement;
  var E = w.Element.prototype, A = Array.prototype, S = String.prototype;
  function def(o, name, value) {
    if (!o || name in o) return;
    try { Object.defineProperty(o, name, { value: value, configurable: true, writable: true, enumerable: false }); } catch (e) { o[name] = value; }
  }
  function getter(o, name, get) {
    if (!o || name in o) return;
    try { Object.defineProperty(o, name, { get: get, configurable: true }); } catch (e) { /* the page can do without */ }
  }
  root.classList.add('legacy');
  def(w, 'globalThis', w);

  // ---------------------------------------------------------------- iterators (for-of and spread compile down to these)
  if (typeof w.Symbol === 'function') {
    if (!w.Symbol.iterator) { try { w.Symbol.iterator = w.Symbol('iterator'); } catch (e) { /* frozen */ } }
    if (!w.Symbol.asyncIterator) { try { w.Symbol.asyncIterator = w.Symbol('asyncIterator'); } catch (e) { /* frozen */ } }
  }
  var IT = w.Symbol && w.Symbol.iterator;
  function indexed() {
    var list = this, i = 0, it = { next: function () { return i < list.length ? { value: list[i++], done: false } : { value: undefined, done: true }; } };
    if (IT) it[IT] = function () { return it; };
    return it;
  }
  function self() { return this; }
  if (IT) {
    def(A, IT, indexed);
    def(S, IT, indexed);
    [w.Map, w.Set].forEach(function (C) {
      def(C.prototype, IT, C === w.Map ? C.prototype.entries : C.prototype.values);
      [new C().entries(), new C().values(), new C().keys()].forEach(function (it) {
        if (!it[IT]) def(Object.getPrototypeOf(it), IT, self);
      });
    });
    ['NodeList', 'HTMLCollection', 'DOMTokenList', 'NamedNodeMap', 'TouchList', 'FileList', 'CSSRuleList', 'DOMRectList'].forEach(function (n) { if (w[n]) def(w[n].prototype, IT, indexed); });
  }
  if (w.NodeList) def(w.NodeList.prototype, 'forEach', A.forEach);
  if (w.DOMTokenList) def(w.DOMTokenList.prototype, 'forEach', A.forEach);

  // ---------------------------------------------------------------- language
  function index(list, i) { i = Math.trunc(i) || 0; return i < 0 ? i + list.length : i; }
  function flat(list, depth, out) {
    for (var i = 0; i < list.length; i++) if (i in list) { if (depth > 0 && Array.isArray(list[i])) flat(list[i], depth - 1, out); else out.push(list[i]); }
    return out;
  }
  def(A, 'at', function (i) { return this[index(this, i)]; });
  def(A, 'includes', function (x) { return this.indexOf(x) >= 0 || (x !== x && this.some(function (v) { return v !== v; })); });
  def(A, 'flat', function (depth) { return flat(this, depth === undefined ? 1 : depth, []); });
  def(A, 'flatMap', function (fn, self) { return flat(this.map(fn, self), 1, []); });
  def(A, 'values', IT ? A[IT] : indexed);
  def(A, 'findLast', function (fn, self) { for (var i = this.length - 1; i >= 0; i--) if (fn.call(self, this[i], i, this)) return this[i]; });
  def(A, 'findLastIndex', function (fn, self) { for (var i = this.length - 1; i >= 0; i--) if (fn.call(self, this[i], i, this)) return i; return -1; });
  def(S, 'at', function (i) { return this.charAt(index(this, i)) || undefined; });
  function pad(before) {
    return function (length, fill) {
      var s = String(this), more = length - s.length, f = fill === undefined ? ' ' : String(fill);
      if (!(more > 0) || !f) return s;
      f = f.repeat(Math.ceil(more / f.length)).slice(0, more);
      return before ? f + s : s + f;
    };
  }
  def(S, 'padStart', pad(true));
  def(S, 'padEnd', pad(false));
  def(S, 'trimStart', function () { return this.replace(/^[\s\uFEFF\xA0]+/, ''); });
  def(S, 'trimEnd', function () { return this.replace(/[\s\uFEFF\xA0]+$/, ''); });
  def(S, 'replaceAll', function (a, b) { return a instanceof RegExp ? this.replace(a, b) : this.split(a).join(typeof b === 'function' ? b(a) : b); });
  def(Object, 'entries', function (o) { return Object.keys(o).map(function (k) { return [k, o[k]]; }); });
  def(Object, 'values', function (o) { return Object.keys(o).map(function (k) { return o[k]; }); });
  def(Object, 'fromEntries', function (list) { var o = {}; Array.from(list).forEach(function (e) { o[e[0]] = e[1]; }); return o; });
  def(w.Promise.prototype, 'finally', function (fn) {
    return this.then(function (v) { return Promise.resolve(fn()).then(function () { return v; }); },
      function (e) { return Promise.resolve(fn()).then(function () { throw e; }); });
  });
  def(w.Promise, 'allSettled', function (list) {
    return Promise.all(Array.from(list).map(function (p) {
      return Promise.resolve(p).then(function (v) { return { status: 'fulfilled', value: v }; }, function (e) { return { status: 'rejected', reason: e }; });
    }));
  });
  def(w, 'queueMicrotask', function (fn) { Promise.resolve().then(fn).catch(function (e) { setTimeout(function () { throw e; }); }); });
  def(w, 'structuredClone', function (v) { return v === undefined ? v : JSON.parse(JSON.stringify(v)); });      // plain data only
  def(w, 'requestIdleCallback', function (fn) { return setTimeout(function () { fn({ didTimeout: false, timeRemaining: function () { return 5; } }); }, 50); });
  def(w, 'cancelIdleCallback', function (id) { clearTimeout(id); });
  if (w.crypto) def(w.crypto, 'randomUUID', function () {
    var b = w.crypto.getRandomValues(new Uint8Array(16)), s = '';
    b[6] = b[6] & 15 | 64; b[8] = b[8] & 63 | 128;
    for (var i = 0; i < 16; i++) s += (i === 4 || i === 6 || i === 8 || i === 10 ? '-' : '') + ('0' + b[i].toString(16)).slice(-2);
    return s;
  });

  // ---------------------------------------------------------------- dates: no Intl before iOS 10, no hourCycle before 13
  var DAYS = ['Sunday', 'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday'];
  var MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
  function hours24(o) { return o.hour12 !== undefined ? !o.hour12 : o.hourCycle ? /^h2/.test(o.hourCycle) : false; }
  function english(date, o) {
    var two = function (n, style) { return style === '2-digit' && n < 10 ? '0' + n : String(n); }, out = [], day = [], time = [];
    if (o.weekday) out.push(o.weekday === 'long' ? DAYS[date.getDay()] : DAYS[date.getDay()].slice(0, 3));
    if (o.day) day.push(two(date.getDate(), o.day));
    if (o.month) day.push(/long|short/.test(o.month) ? (o.month === 'long' ? MONTHS[date.getMonth()] : MONTHS[date.getMonth()].slice(0, 3)) : two(date.getMonth() + 1, o.month));
    if (o.year) day.push(o.year === '2-digit' ? String(date.getFullYear()).slice(-2) : date.getFullYear());
    if (day.length) out.push(day.join(' '));
    if (o.hour) time.push(hours24(o) ? two(date.getHours(), '2-digit') : two(date.getHours() % 12 || 12, o.hour));
    if (o.minute) time.push(two(date.getMinutes(), o.hour ? '2-digit' : o.minute));
    if (o.second) time.push(two(date.getSeconds(), '2-digit'));
    if (time.length) out.push(time.join(':') + (o.hour && !hours24(o) ? (date.getHours() < 12 ? ' AM' : ' PM') : ''));
    return out.join(', ');
  }
  function has(o) { return !!o && !!(o.weekday || o.day || o.month || o.year || o.hour || o.minute || o.second); }
  if (!w.Intl) {
    var Format = function (where, o) { if (!(this instanceof Format)) return new Format(where, o); this.o = has(o) ? o : { day: 'numeric', month: 'short', year: 'numeric' }; var me = this; this.format = function (t) { return english(t === undefined ? new Date() : new Date(t), me.o); }; };
    Format.prototype.resolvedOptions = function () { return { locale: 'en', timeZone: undefined, hour12: !hours24(this.o) }; };
    Format.prototype.formatToParts = function (t) { return [{ type: 'literal', value: this.format(t) }]; };
    var Num = function (where, o) { if (!(this instanceof Num)) return new Num(where, o); this.format = function (n) { return o && o.maximumFractionDigits !== undefined ? String(Number(n.toFixed(o.maximumFractionDigits))) : String(n); }; };
    w.Intl = { DateTimeFormat: Format, NumberFormat: Num };
    [['toLocaleTimeString', { hour: 'numeric', minute: '2-digit', second: '2-digit' }], ['toLocaleDateString', { day: 'numeric', month: 'short', year: 'numeric' }],
      ['toLocaleString', { day: 'numeric', month: 'short', year: 'numeric', hour: 'numeric', minute: '2-digit' }]].forEach(function (m) {
      Date.prototype[m[0]] = function (where, o) { return english(this, has(o) ? o : m[1]); };
    });
  } else {
    var cycles = false;
    try { cycles = new w.Intl.DateTimeFormat('en-US', { hour: 'numeric', hourCycle: 'h23' }).resolvedOptions().hourCycle === 'h23'; } catch (e) { /* old */ }
    if (!cycles) {
      var Real = w.Intl.DateTimeFormat;
      var fix = function (o) { if (!o || !o.hourCycle || o.hour12 !== undefined) return o; o = Object.assign({}, o); o.hour12 = !hours24(o); delete o.hourCycle; return o; };
      var Fixed = function (where, o) { return new Real(where, fix(o)); };
      Fixed.prototype = Real.prototype;
      Fixed.supportedLocalesOf = Real.supportedLocalesOf;
      try { w.Intl.DateTimeFormat = Fixed; } catch (e) { /* read-only */ }
      var time = Date.prototype.toLocaleTimeString;
      Date.prototype.toLocaleTimeString = function (where, o) { return time.call(this, where, fix(o)); };
    }
  }

  // ---------------------------------------------------------------- DOM
  function frag(args) {
    var f = d.createDocumentFragment();
    for (var i = 0; i < args.length; i++) f.appendChild(args[i] && args[i].nodeType ? args[i] : d.createTextNode(String(args[i])));
    return f;
  }
  [E, w.Document.prototype, w.DocumentFragment.prototype].forEach(function (P) {
    def(P, 'append', function () { this.appendChild(frag(arguments)); });
    def(P, 'prepend', function () { this.insertBefore(frag(arguments), this.firstChild); });
    def(P, 'replaceChildren', function () {
      var f = frag(arguments);
      while (this.lastChild) this.removeChild(this.lastChild);
      this.appendChild(f);
    });
  });
  [E, w.CharacterData.prototype].forEach(function (P) {
    def(P, 'before', function () { if (this.parentNode) this.parentNode.insertBefore(frag(arguments), this); });
    def(P, 'after', function () { if (this.parentNode) { var next = this.nextSibling, f = frag(arguments); this.parentNode.insertBefore(f, next && next.parentNode === this.parentNode ? next : null); } });
    def(P, 'replaceWith', function () { var p = this.parentNode, next = this.nextSibling; if (p) { p.removeChild(this); p.insertBefore(frag(arguments), next); } });
    def(P, 'remove', function () { if (this.parentNode) this.parentNode.removeChild(this); });
  });
  def(E, 'matches', E.webkitMatchesSelector);
  def(E, 'closest', function (s) { var n = this; while (n && n.nodeType === 1) { if (n.matches(s)) return n; n = n.parentNode; } return null; });
  def(E, 'toggleAttribute', function (name, on) {
    if (on === undefined) on = !this.hasAttribute(name);
    if (on) { if (!this.hasAttribute(name)) this.setAttribute(name, ''); } else this.removeAttribute(name);
    return !!on;
  });
  def(E, 'getAttributeNames', function () { return A.map.call(this.attributes, function (a) { return a.name; }); });
  def(E, 'scrollTo', function (x, y) { var o = typeof x === 'object' ? x : { left: x, top: y }; if (o.left !== undefined) this.scrollLeft = o.left; if (o.top !== undefined) this.scrollTop = o.top; });
  def(E, 'scrollBy', function (x, y) { var o = typeof x === 'object' ? x : { left: x, top: y }; this.scrollLeft += o.left || 0; this.scrollTop += o.top || 0; });
  getter(w.Node.prototype, 'isConnected', function () { return d.contains(this); });
  if (w.CSS) def(w.CSS, 'escape', function (s) { return String(s).replace(/[^\w\u0080-\uffff-]/g, '\\$&').replace(/^(-?)(\d)/, '$1\\3$2 '); });

  // A <button> cannot lay out its children with flexbox before iOS 11. The build renames it in the CSS as well.
  var create = d.createElement;
  d.createElement = function (name) {
    if (String(name).toLowerCase() !== 'button') return create.apply(d, arguments);
    var b = create.call(d, 'x-button');
    b.setAttribute('role', 'button');
    return b;
  };

  // addEventListener options before iOS 10: an object counts as "capture", and once is unknown.
  var options = false;
  try { w.addEventListener('dpad-test', null, Object.defineProperty({}, 'once', { get: function () { options = true; return false; } })); w.removeEventListener('dpad-test', null); } catch (e) { /* old */ }
  if (!options) {
    [w.EventTarget && w.EventTarget.prototype, w.Node.prototype, w, w.XMLHttpRequest.prototype, w.WebSocket.prototype].forEach(function (P) {
      if (!P || !P.addEventListener || P.addEventListener.dpad) return;
      var add = P.addEventListener, remove = P.removeEventListener;
      P.addEventListener = function (type, fn, o) {
        var use = fn, capture = o && typeof o === 'object' ? !!o.capture : !!o, me = this;
        if (o && o.once && fn) use = function (e) { remove.call(me, type, use, capture); return (fn.handleEvent || fn).call(fn.handleEvent ? fn : me, e); };
        return add.call(this, type, use, capture);
      };
      P.removeEventListener = function (type, fn, o) { return remove.call(this, type, fn, o && typeof o === 'object' ? !!o.capture : !!o); };
      P.addEventListener.dpad = true;
    });
  }
  if (w.matchMedia) {
    var M = Object.getPrototypeOf(w.matchMedia('all'));
    if (!('addEventListener' in M)) {
      def(M, 'addEventListener', function (type, fn) { this.addListener(fn); });
      def(M, 'removeEventListener', function (type, fn) { this.removeListener(fn); });
    }
  }
  if (w.KeyboardEvent) getter(w.KeyboardEvent.prototype, 'key', function () {
    var c = this.keyCode || this.which, named = { 8: 'Backspace', 9: 'Tab', 13: 'Enter', 27: 'Escape', 32: ' ', 37: 'ArrowLeft', 38: 'ArrowUp', 39: 'ArrowRight', 40: 'ArrowDown', 46: 'Delete' };
    return named[c] || (c >= 96 && c <= 105 ? String(c - 96) : c >= 48 && c <= 90 ? String.fromCharCode(c).toLowerCase() : 'Unidentified');
  });

  // CSS variables set from JavaScript, in case this Safari only takes them in text.
  var probe = create.call(d, 'i');
  probe.style.setProperty('--x', '1');
  if (!probe.style.getPropertyValue('--x')) {
    var P = w.CSSStyleDeclaration.prototype, set = P.setProperty, drop = P.removeProperty;
    var without = function (style, name) { return style.cssText.split(/;\s*(?=[\w-]+\s*:|$)/).filter(function (x) { return x && x.split(':')[0].trim() !== name; }); };
    P.setProperty = function (name, value, how) { if (name.slice(0, 2) !== '--') return set.call(this, name, value, how || ''); this.cssText = without(this, name).concat(name + ':' + value).join(';'); };
    P.removeProperty = function (name) { if (name.slice(0, 2) !== '--') return drop.call(this, name); this.cssText = without(this, name).join(';'); return ''; };
  }

  // Private browsing before iOS 11 refuses every write. Keep the values in memory then: pairing lasts until the page closes.
  try { w.localStorage.setItem('dpad.test', '1'); w.localStorage.removeItem('dpad.test'); } catch (e) {
    var memory = {};
    if (w.Storage) {
      w.Storage.prototype.getItem = function (k) { return Object.prototype.hasOwnProperty.call(memory, k) ? memory[k] : null; };
      w.Storage.prototype.setItem = function (k, v) { memory[k] = String(v); };
      w.Storage.prototype.removeItem = function (k) { delete memory[k]; };
      w.Storage.prototype.clear = function () { memory = {}; };
    }
  }

  // ---------------------------------------------------------------- network
  def(w, 'AbortController', function () {
    var list = [], signal = { aborted: false, onabort: null, addEventListener: function (t, fn) { list.push(fn); }, removeEventListener: function (t, fn) { list = list.filter(function (x) { return x !== fn; }); } };
    this.signal = signal;
    this.abort = function () { if (signal.aborted) return; signal.aborted = true; if (signal.onabort) signal.onabort(); list.forEach(function (fn) { fn({ type: 'abort' }); }); };
  });
  if (!w.fetch) {
    w.fetch = function (url, o) {
      o = o || {};
      return new Promise(function (done, fail) {
        var x = new XMLHttpRequest(), sent = o.headers || {}, broken = function (name, text) { return function () { var e = new TypeError(text); e.name = name; fail(e); }; };
        x.open(o.method || 'GET', url, true);
        x.responseType = 'blob';
        Object.keys(sent).forEach(function (k) { x.setRequestHeader(k, sent[k]); });
        x.onload = function () {
          var blob = x.response, read = function (how) { return function () {
            return new Promise(function (ok, bad) { var f = new FileReader(); f.onload = function () { ok(f.result); }; f.onerror = function () { bad(f.error); }; f[how](blob); });
          }; };
          var res = { ok: x.status >= 200 && x.status < 300, status: x.status, statusText: x.statusText, url: String(url),
            headers: { get: function (k) { return x.getResponseHeader(k); }, has: function (k) { return x.getResponseHeader(k) !== null; } },
            blob: function () { return Promise.resolve(blob); }, text: read('readAsText'), arrayBuffer: read('readAsArrayBuffer'),
            json: function () { return res.text().then(JSON.parse); } };
          done(res);
        };
        x.onerror = broken('TypeError', 'Load failed');
        x.ontimeout = x.onerror;
        x.onabort = broken('AbortError', 'Aborted');
        if (o.signal) { if (o.signal.aborted) return x.onabort(); o.signal.addEventListener('abort', function () { x.abort(); }); }
        x.send(o.body === undefined ? null : o.body);
      });
    };
  }
  def(w, 'URLSearchParams', (function () {
    function Q(text) {
      var list = this.list = [];
      if (text && typeof text === 'object') Object.keys(text).forEach(function (k) { list.push([k, String(text[k])]); });
      else String(text || '').replace(/^\?/, '').split('&').forEach(function (p) {
        if (!p) return;
        var i = p.indexOf('='), read = function (s) { try { return decodeURIComponent(s.replace(/\+/g, ' ')); } catch (e) { return s; } };
        list.push(i < 0 ? [read(p), ''] : [read(p.slice(0, i)), read(p.slice(i + 1))]);
      });
    }
    Q.prototype = {
      get: function (k) { var e = this.list.filter(function (x) { return x[0] === k; })[0]; return e ? e[1] : null; },
      has: function (k) { return this.get(k) !== null; },
      append: function (k, v) { this.list.push([k, String(v)]); },
      'delete': function (k) { this.list = this.list.filter(function (x) { return x[0] !== k; }); },
      set: function (k, v) { this['delete'](k); this.append(k, v); },
      forEach: function (fn) { this.list.forEach(function (x) { fn(x[1], x[0]); }); },
      toString: function () { return this.list.map(function (x) { return encodeURIComponent(x[0]) + '=' + encodeURIComponent(x[1]); }).join('&'); },
    };
    return Q;
  })());

  // ---------------------------------------------------------------- observers and sound
  if (!w.ResizeObserver) {
    var watched = [], sweeping = 0;
    var sweep = function () {
      watched.slice().forEach(function (o) {
        var hits = [];
        o.seen.forEach(function (s) {
          var b = s.el.clientWidth, h = s.el.clientHeight;
          if (b === s.w && h === s.h) return;
          s.w = b; s.h = h;
          hits.push({ target: s.el, contentRect: { x: 0, y: 0, left: 0, top: 0, width: b, height: h, right: b, bottom: h } });
        });
        if (hits.length) o.fn(hits, o.api);
      });
    };
    var soon = function () { requestAnimationFrame(sweep); setTimeout(sweep, 350); };       // iOS turns the page before it settles
    w.ResizeObserver = function (fn) {
      var o = { fn: fn, seen: [], api: this };
      this.observe = function (el) {
        this.unobserve(el);
        o.seen.push({ el: el, w: -1, h: -1 });
        if (watched.indexOf(o) < 0) watched.push(o);
        if (!sweeping) { sweeping = setInterval(sweep, 500); w.addEventListener('resize', soon); w.addEventListener('orientationchange', soon); }
        requestAnimationFrame(sweep);
      };
      this.unobserve = function (el) { o.seen = o.seen.filter(function (s) { return s.el !== el; }); };
      this.disconnect = function () { o.seen = []; watched = watched.filter(function (x) { return x !== o; }); };
    };
  }
  if (!w.IntersectionObserver) {          // everything counts as visible: right for lazy loading, merely slower
    w.IntersectionObserver = function (fn) {
      var me = this;
      this.observe = function (el) { requestAnimationFrame(function () { fn([{ target: el, isIntersecting: true, intersectionRatio: 1 }], me); }); };
      this.unobserve = this.disconnect = function () {};
    };
  }
  if (!w.AudioContext && w.webkitAudioContext) w.AudioContext = w.webkitAudioContext;

  // Home-screen app before iOS 11: the page runs under the status bar and no env() tells how tall that is.
  var env = w.CSS && w.CSS.supports && (w.CSS.supports('top', 'env(safe-area-inset-top)') || w.CSS.supports('top', 'constant(safe-area-inset-top)'));
  if (w.navigator.standalone && !env) root.classList.add('statusbar');
})();
