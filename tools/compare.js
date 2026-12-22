// Test only: the modern and the built page side by side, element by element. Differences are mistakes in css.mjs or in the pad's fallbacks.
window.compare = async function (limit) {
  const wait = (ms) => new Promise((r) => setTimeout(r, ms)), out = [];
  localStorage.setItem('dpad.token', 'fake-token');
  const frames = [0, 1].map((n) => { const f = document.createElement('iframe'); f.style.cssText = 'width:1024px;height:768px;border:0;position:absolute;left:0;top:' + n * 780 + 'px'; f.src = '/?legacy=' + n; document.body.append(f); return f; });
  await wait(3500);
  const docs = frames.map((f) => f.contentDocument);
  const name = (n) => (n.id ? '#' + n.id : n.tagName.toLowerCase().replace('x-', '') + [...n.classList].map((c) => '.' + c).join(''));
  const walk = (a, b, path) => {
    const r = [a, b].map((n) => n.getBoundingClientRect());
    if (!r[0].width && !r[1].width) return;
    const d = ['left', 'top', 'width', 'height'].map((k) => Math.round((r[1][k] - r[0][k]) * 10) / 10);
    const grown = !d[0] && !d[1] && b.ownerDocument.defaultView.getComputedStyle(b).marginRight[0] === '-';      // a wrapping row: only its box is larger
    if (!grown && d.some((v) => Math.abs(v) > (limit || 2))) return out.push(path + name(a) + '  ' + d.join(' '));      // its children would only repeat it
    if (a.namespaceURI.includes('svg')) return;
    if (a.children.length !== b.children.length) return out.push(path + name(a) + '  children ' + a.children.length + ' / ' + b.children.length);
    [...a.children].forEach((c, i) => walk(c, b.children[i], path + name(a) + ' > '));
  };
  const count = docs[0].querySelectorAll('#nav > *').length;
  for (let i = 0; i < count; i++) {
    docs.forEach((d, j) => {
      const b = d.querySelectorAll('#nav > *')[i], r = b.getBoundingClientRect(), W = frames[j].contentWindow;
      for (const t of ['pointerdown', 'pointerup']) b.dispatchEvent(new W.PointerEvent(t, { bubbles: true, pointerId: 5, clientX: r.left + 9, clientY: r.top + 9 }));
      const s = d.createElement('style'); s.textContent = '*{transition:none!important}'; d.head.append(s);
    });
    await wait(700);
    out.push('--- page ' + i);
    walk(docs[0].getElementById('main'), docs[1].getElementById('main'), '');
  }
  return [...new Set(out)];
};
