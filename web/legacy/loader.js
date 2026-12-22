// Runs before anything else, in every browser: ES5 only, no inline code, no dependencies.
// Modern page: iPadOS 15.4 and later. Built page in this folder: iOS 9.3 to iPadOS 15.3.
(function () {
  var w = window, d = document, root = d.documentElement, me = d.getElementById('loader'), failed = false;
  var forced = /[?&]legacy=([01])(?:&|$)/.exec(location.search);

  function modern() {
    var s = d.createElement('script');
    // The version number is not asked for: these are the newest things the modern page relies on.
    return 'noModule' in s && !!w.PointerEvent && !!w.ResizeObserver && !!Element.prototype.replaceChildren && typeof w.structuredClone === 'function' &&
      typeof [].at === 'function' && !!w.CSS && CSS.supports('inset', '0') && CSS.supports('aspect-ratio', '1') && CSS.supports('width', 'clamp(1px,2px,3px)');
  }
  function tooOld() {
    if (!w.WebSocket || !w.Promise || !w.Map || !w.Set || !w.WeakMap || !w.Symbol || !Object.assign || !Array.from || !w.requestAnimationFrame || !w.performance || !performance.now) return true;
    var p = d.createElement('i'), css;
    p.className = 'probe';
    root.appendChild(p);
    css = getComputedStyle(p);
    var no = css.position === 'absolute' && String(css.zIndex) !== '7';       // boot.css is there, but variables are not
    root.removeChild(p);
    return no;
  }

  function running() {
    var main = d.getElementById('main'), pair = d.getElementById('pair');
    return (main && !main.hidden) || (pair && !pair.hidden);
  }
  function say(text, link, to) {
    failed = true;
    function put() {
      var p = d.getElementById('bootText'), a;
      if (!p || running()) return;
      root.className += ' failed-boot';
      p.textContent = text + ' ';
      if (!link) return;
      a = d.createElement('a');
      a.href = to;
      a.textContent = link;
      p.appendChild(a);
    }
    if (d.body && d.getElementById('bootText')) put(); else d.addEventListener('DOMContentLoaded', put);
  }

  function load(css, js, module) {
    var wait = css.length, begun = false;
    function begin() {
      if (begun) return;
      begun = true;
      var s = d.createElement('script');
      if (module) s.type = 'module';
      s.async = false;
      s.src = js;
      s.onerror = function () { say('Part of DPAD did not load. Check the Wi-Fi and that DPAD is running on the PC.', 'Try again', location.pathname + location.search); };
      d.head.appendChild(s);
    }
    function one() { if (--wait <= 0) begin(); }
    css.forEach(function (href) {
      var l = d.createElement('link');
      l.rel = 'stylesheet';
      l.href = href;
      l.onload = l.onerror = one;
      d.head.appendChild(l);
    });
    setTimeout(begin, 6000);        // unstyled is better than nothing
  }

  // Pairing belongs to the place it was done in: the home-screen icon and Safari do not share it.
  d.addEventListener('DOMContentLoaded', function () {
    var tip = d.getElementById('pairTip');
    if (tip && 'standalone' in navigator && !navigator.standalone) tip.hidden = false;
  });

  var old = forced ? forced[1] === '1' : !modern();
  if (old && tooOld()) return say('This browser is too old for DPAD. It needs iOS 9.3 or later: look in Settings, General, Software Update.');
  w.addEventListener('error', function (e) {
    if (failed || running() || !e.message) return;
    if (old) say('DPAD could not start on this browser.', 'Try again', location.pathname + location.search);
    else say('DPAD could not start on this browser.', 'Open the simple version', location.pathname + '?legacy=1');
  });
  var data = function (name) { return me.getAttribute('data-' + name); };
  if (old) {
    root.className += ' legacy' + (w.PointerEvent ? '' : ' slow');
    load(data('old-css').split(' '), data('old-js'), false);
  } else load(data('css').split(' '), data('js'), true);
})();
