// Pointer events from touch events, for iOS 9.3 to 12. Original code.
// One touch is one pointer, captured by the element it started on, as touch pointers are in newer Safari.
//   --ta        the build copies touch-action into this variable, because old Safari drops values it does not know
//   scrolling   a mostly vertical move inside a pan-y scroller belongs to Safari: the pointer is cancelled
//   clicks      Safari's own delayed click is prevented; a tap sends one click at once instead
(function () {
  'use strict';
  var w = window, d = document, touches = {}, next = 2, SLOP = 8;
  var passive = { passive: false };

  // Where a finger on this node may scroll: the nearest scroller, unless something on the way wants every move.
  function scrollerOf(node) {
    var ta = w.getComputedStyle(node).getPropertyValue('--ta').trim();
    if (ta === 'none') return null;
    for (var n = node; n && n.nodeType === 1 && n !== d.body; n = n.parentNode) {
      var s = w.getComputedStyle(n), y = /auto|scroll/.test(s.overflowY), x = /auto|scroll/.test(s.overflowX);
      if (y || x) return { el: n, y: y && ta !== 'pan-x', x: x && ta !== 'pan-y' };
    }
    return null;
  }
  function canMove(s, dx, dy) {       // is there anything left to scroll that way?
    var e = s.el;
    if (Math.abs(dy) >= Math.abs(dx)) return s.y && (dy > 0 ? e.scrollTop > 0 : e.scrollTop + e.clientHeight < e.scrollHeight - 1);
    return s.x && (dx > 0 ? e.scrollLeft > 0 : e.scrollLeft + e.clientWidth < e.scrollWidth - 1);
  }
  function element(n) { return n && n.nodeType !== 1 ? n.parentNode : n; }
  function native(n) { return !!n.closest('input,textarea,select,option,label,a[href],[contenteditable]'); }

  // Rubber-banding: once a list is at its end, a further pull would drag the whole page. Needed on every Safari before 16.
  var edge = null;
  function edgeStart(e) {
    var n = element(e.target), t = e.touches[0];
    edge = e.touches.length === 1 && n && n.closest ? { x: t.clientX, y: t.clientY, s: scrollerOf(n), stop: null } : null;
  }
  function edgeMove(e) {
    if (!edge || !edge.s) return;
    var dx = e.touches[0].clientX - edge.x, dy = e.touches[0].clientY - edge.y;
    if (edge.stop === null && Math.max(Math.abs(dx), Math.abs(dy)) > 2) edge.stop = !canMove(edge.s, dx, dy);
    if (edge.stop && e.cancelable) e.preventDefault();
  }
  if (w.PointerEvent) {
    d.addEventListener('touchstart', edgeStart, passive);
    d.addEventListener('touchmove', edgeMove, passive);
    return;
  }

  w.PointerEvent = function PointerEvent(type, o) { return make(type, o || {}); };
  function make(type, o) {
    var e = d.createEvent('Event');
    e.initEvent(type, o.bubbles !== false, o.cancelable !== false);
    var set = { pointerId: 1, pointerType: 'touch', isPrimary: true, button: 0, buttons: 0, clientX: 0, clientY: 0, pageX: 0, pageY: 0, screenX: 0, screenY: 0,
      width: 1, height: 1, pressure: 0, altKey: false, ctrlKey: false, metaKey: false, shiftKey: false, detail: 0, relatedTarget: null, timeStamp: w.performance.now() };
    Object.keys(set).forEach(function (k) {
      var v = o[k] === undefined ? set[k] : o[k];
      try { Object.defineProperty(e, k, { value: v, configurable: true }); } catch (x) { try { e[k] = v; } catch (y) { /* keep Safari's */ } }
    });
    return e;
  }
  function send(p, type, t) {
    var down = type === 'pointerdown' || type === 'pointermove';
    var to = p.capture && d.contains(p.capture) ? p.capture : d.contains(p.target) ? p.target : d;       // a redrawn list drops the node under the finger
    var e = make(type, { pointerId: p.id, isPrimary: p.primary, buttons: down ? 1 : 0, button: type === 'pointermove' ? -1 : 0, pressure: down ? 0.5 : 0, clientX: t.clientX, clientY: t.clientY,
      pageX: t.pageX, pageY: t.pageY, screenX: t.screenX, screenY: t.screenY, cancelable: type !== 'pointercancel' });
    to.dispatchEvent(e);
    return e;
  }
  function each(list, fn) { for (var i = 0; i < list.length; i++) fn(list[i]); }
  function finish(p, type, t) {
    delete touches[p.key];
    if (!p.gone) send(p, type, t);
    if (p.capture) p.capture.dispatchEvent(make('lostpointercapture', { pointerId: p.id }));
    // The touch's own node may be out of the page by now, so it carried the listeners itself.
    if (!Object.keys(touches).some(function (k) { return touches[k].node === p.node; })) {
      p.node.removeEventListener('touchmove', moved, passive);
      p.node.removeEventListener('touchend', ended, passive);
      p.node.removeEventListener('touchcancel', cancelled, passive);
    }
  }

  d.addEventListener('touchstart', function (e) {
    // Alerts and Notification Centre can swallow a touchend: a finger that is no longer down is let go here.
    var live = {};
    each(e.touches, function (t) { live[t.identifier] = true; });
    each(e.changedTouches, function (t) { live[t.identifier] = false; });        // the number may be used again
    Object.keys(touches).forEach(function (k) { if (!live[k]) finish(touches[k], 'pointercancel', touches[k].last); });
    edgeStart(e);
    each(e.changedTouches, function (t) {
      var node = t.target, target = element(node);
      if (!target || touches[t.identifier]) return;
      var s = scrollerOf(target), own = native(target);
      var p = touches[t.identifier] = { key: t.identifier, id: next++, node: node, target: target, primary: Object.keys(touches).length === 0, x: t.clientX, y: t.clientY, last: t,
        scroller: s, ours: !s, own: own, far: false, gone: false, capture: null };
      node.addEventListener('touchmove', moved, passive);
      node.addEventListener('touchend', ended, passive);
      node.addEventListener('touchcancel', cancelled, passive);
      if (!s && !own && e.cancelable) e.preventDefault();       // no delayed click, zoom, callout or selection
      send(p, 'pointerdown', t);
    });
  }, passive);

  function moved(e) {
    each(e.changedTouches, function (t) {
      var p = touches[t.identifier];
      if (!p || (t.clientX === p.last.clientX && t.clientY === p.last.clientY)) return;
      p.last = t;
      var dx = t.clientX - p.x, dy = t.clientY - p.y;
      if (Math.abs(dx) > SLOP || Math.abs(dy) > SLOP) p.far = true;
      if (!p.ours && !p.gone && p.far) {
        var up = Math.abs(dy) >= Math.abs(dx);
        if (up ? p.scroller.y : p.scroller.x) { p.gone = true; send(p, 'pointercancel', t); return; }
        p.ours = true;
      }
      if (p.gone) return;
      if (p.ours && !p.own && e.cancelable) e.preventDefault();
      send(p, 'pointermove', t);
    });
    edgeMove(e);
  }
  function ended(e) {
    each(e.changedTouches, function (t) {
      var p = touches[t.identifier];
      if (!p) return;
      var gone = p.gone, r = p.target.getBoundingClientRect();
      if (!p.own && !gone && e.cancelable) e.preventDefault();
      finish(p, 'pointerup', t);
      if (p.own || gone || (p.scroller && p.far) || !d.contains(p.target) || t.clientX < r.left || t.clientX > r.right || t.clientY < r.top || t.clientY > r.bottom) return;
      var c = d.createEvent('MouseEvents');
      c.initMouseEvent('click', true, true, w, 1, t.screenX, t.screenY, t.clientX, t.clientY, false, false, false, false, 0, null);
      p.target.dispatchEvent(c);
    });
  }
  function cancelled(e) { each(e.changedTouches, function (t) { var p = touches[t.identifier]; if (p) finish(p, 'pointercancel', t); }); }
  // Safari took the touch for scrolling before the finger had moved far enough for us to notice.
  d.addEventListener('scroll', function (e) {
    Object.keys(touches).forEach(function (k) {
      var p = touches[k];
      if (!p.gone && !p.ours && e.target.contains && e.target !== d && e.target.contains(p.target)) { p.gone = true; send(p, 'pointercancel', p.last); }
    });
  }, true);
  w.addEventListener('blur', function () { Object.keys(touches).forEach(function (k) { finish(touches[k], 'pointercancel', touches[k].last); }); });

  function find(id) { for (var k in touches) if (touches[k].id === id) return touches[k]; return null; }
  var E = w.Element.prototype;
  E.setPointerCapture = function (id) {
    var p = find(id);
    if (!p) { var x = new Error('No such pointer'); x.name = 'NotFoundError'; throw x; }
    p.capture = this;
    this.dispatchEvent(make('gotpointercapture', { pointerId: id }));
  };
  E.releasePointerCapture = function (id) { var p = find(id); if (p && p.capture === this) { p.capture = null; this.dispatchEvent(make('lostpointercapture', { pointerId: id })); } };
  E.hasPointerCapture = function (id) { var p = find(id); return !!p && p.capture === this; };
})();
