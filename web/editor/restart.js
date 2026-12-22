// Restarting DPAD from this page, and finding it again, also when its port has changed.
import { api, dialog, h, note, problem, toast } from './ui.js';
import { S, dirty, save } from './store.js';

const wait = (ms) => new Promise((done) => setTimeout(done, ms));
const PROBE = 500, TRUST = 9000, GIVE_UP = 45000;

// Does anything answer on another port of this PC? null: the browser may not look there.
async function answers(port) {
  let blocked = false;
  const no = () => { blocked = true; };
  document.addEventListener('securitypolicyviolation', no);
  const ok = await fetch(`http://${location.hostname}:${port}/pad/icons.js`, { mode: 'no-cors', cache: 'no-store' }).then(() => true, () => false);
  await wait(0);
  document.removeEventListener('securitypolicyviolation', no);
  return blocked ? null : ok;
}

// port: the one saved in the PC settings. The old one is watched too, because a command-line option can win over it.
export async function restart(port) {
  const here = Number(location.port) || 80, moves = port && port !== here;
  if (dirty()) await save();
  if (dirty()) return toast('Some changes are not saved yet. Finish them or undo them, then restart.', true);
  const text = h('p', { aria: { role: 'status' }, textContent: 'DPAD is restarting. This page comes back by itself.' }), more = h('div', { className: 'stack' });
  S.busy = true;
  const r = await api('/api/restart', 'POST', {});
  if (!r.ok && r.status) { S.busy = false; return toast(problem(r), true); }
  const d = dialog('Restarting DPAD', [text, more], { close: null });
  d.oncancel = (e) => e.preventDefault();
  const start = Date.now();
  let gone = 0;
  while (Date.now() - start < GIVE_UP) {
    await wait(PROBE);
    const back = await api('/api/status');
    if (!back.status) gone ||= Date.now();
    // Back again, or so quick that the gap was never seen.
    else if (gone || (!moves && Date.now() - start > TRUST)) return location.reload();
    if (moves) {
      const there = await answers(port);
      if (there || (there === null && gone && Date.now() - gone > TRUST)) return location.replace(`http://${location.hostname}:${port}/editor`);
    }
  }
  text.textContent = gone ? 'DPAD has not come back yet.' : 'DPAD did not restart.';
  S.busy = false;
  more.replaceChildren(note(gone ? 'Start it from the Start menu, then open the editor from its icon near the clock.' : 'Click its icon near the clock on the taskbar and choose Restart.'),
    h('div', { className: 'line end' }, h('button', { type: 'button', textContent: 'Close', onclick: () => d.close() })));
}
