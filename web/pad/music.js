// The music tile, for any player. Data: state['music.players'], ['music.library'], ['music.now'] and the player's entry in ['audio.sessions'].
// Every music.* state and op is about the selected player; music.select changes it.
import { el, box, ic, key, bar, throttle, showArt, showLogo, clock, named, setIcon } from './tiles.js';

const NOTHING = { open: false, playlists: [], current: null, shuffle: null, repeat: null };

// The sound of a player in the mixer: by process name, else by the name Windows shows.
const same = (a, b) => !!a && String(a).toLowerCase() === String(b || '').toLowerCase();
export function soundOf(player, sessions) {
  const find = (test) => (sessions || []).find(test);
  return (player && (find((s) => same(player.exe, s.exe)) || find((s) => same(player.name, s.name)))) || null;
}

export function mountMusic(def, ctx) {
  const wanted = def.options.player && def.options.player !== 'auto' ? def.options.player : null;
  const favourites = def.options.favourites || [];
  let lib = NOTHING, now = null, player = null, players = [], seeking = null, shown, opening = '', drawn = '', listed = '', who = '', last = -1e9, asked = 0, tries = 0, chosen = false;
  const op = (name, args, done) => ctx.op('music.' + name, args, done);

  // ---- which player
  const picker = el('div', 'who sideways noswipe');
  function drawPicker() {
    // Only the players someone could use now. The selected one is always there.
    const list = players.filter((p) => p.installed || p.open || p.id === lib.player);
    const text = JSON.stringify([list, player && player.id]);
    if (text === who) return;
    who = text;
    picker.hidden = list.length < 2;
    const at = picker.scrollLeft;
    picker.replaceChildren(...list.map((p) => {
      const mine = !!player && p.id === player.id;
      const b = key(ctx, 'music', p.name, () => { chosen = true; op('select', { player: p.id }); }, mine ? 'on' : p.open ? '' : 'idle');
      b.setAttribute('aria-pressed', String(mine));
      if (p.logo) showLogo(ctx, '/logo/' + p.logo, b.firstChild);
      return b;
    }));
    picker.scrollLeft = at;
  }

  // ---- favourites: links the user saved in the editor
  const favs = (cls) => box('favs ' + cls, ...favourites.map((f, index) => {
    const b = key(ctx, 'star', f.name, () => { b.classList.add('busy'); op('favourite', { tile: def.id, index }, () => b.classList.remove('busy')); });
    return b;
  }));

  // ---- nothing to show yet
  const closedIcon = ic('music'), closedTitle = el('strong'), closedNote = el('div', 'sub');
  const launch = key(ctx, 'play', 'Open', () => op('launch'));
  const closed = box('closed', box('center', closedIcon, closedTitle, closedNote, launch));
  if (favourites.length) closed.append(favs('wide'));

  // ---- playing now
  const cover = el('div', 'art'), title = el('div', 'title'), artist = el('div', 'sub cut'), elapsed = el('span'), total = el('span');
  const seek = bar(ctx, () => { if (canSeek()) seeking = 0; }, (v) => { if (canSeek()) seeking = v; time(); }, (v) => {
    if (seeking !== null && now?.duration) { now = { ...now, position: v * now.duration, ts: ctx.now() }; op('seek', { position: now.position }); }
    seeking = null;
    time();
  }, 'seek');
  named(seek.node, 'Position in the track');
  const canSeek = () => !!now && now.duration > 0 && (player ? player.seek : now.canSeek);
  const cmd = (i, label, c) => named(key(ctx, i, '', () => op('control', { cmd: c })), label);
  const shuffle = cmd('shuffle', 'Shuffle', 'shuffle'), prev = cmd('previous', 'Previous', 'previous'), play = cmd('play', 'Play or pause', 'playPause');
  const next = cmd('next', 'Next', 'next'), repeat = cmd('repeat', 'Repeat', 'repeat'), one = el('span', '', '1');
  play.classList.add('main');
  repeat.append(one);
  let session = null, sliding = false;
  const send = throttle((value) => session && ctx.op('mixer.volume', { session: session.id, value }));
  const vol = bar(ctx, () => { sliding = true; }, send, () => { sliding = false; });
  const mute = named(key(ctx, 'volume', '', () => session && ctx.op('mixer.mute', { session: session.id, muted: !session.muted })), 'Mute this player');
  const volume = box('row vol', mute, vol.node);
  const times = box('times', elapsed, total);
  const playing = box('playing', cover, box('meta', title, artist, seek.node, times,
    box('row ctl', shuffle, prev, play, next, repeat, volume)));

  // ---- below it: playlists and tracks, or the favourites
  const names = el('div', 'scroll'), tracks = el('div', 'scroll');
  const head = el('strong', 'cut'), detail = el('span', 'sub cut');
  const start = key(ctx, 'play', 'Play', () => lib.current && begin(lib.current.id, false));
  const mixed = key(ctx, 'shuffle', 'Shuffle', () => lib.current && begin(lib.current.id, true));
  const again = named(key(ctx, 'reload', '', () => { tries = 1; asked = 0; op('refresh'); }), 'Reload the playlists');
  const back = named(key(ctx, 'arrow-left', '', () => { inList = true; page(); }), 'Back to the playlists');
  const lists = box('lists', box('head', ic('layers'), el('span', 'grow cut', 'Playlists'), again), names);
  const inside = box('inside', box('row top', back, box('grow two', head, detail), start, mixed), tracks);
  const cols = box('cols', lists, inside);
  const own = box('own', el('div', 'sub', 'Favourites'), favs('scroll'));
  const hint = el('div', 'sub hint', 'Tip: add playlists, albums or radio links as favourites in the editor on the PC. They show here as big buttons.');
  const open = box('open', playing, cols, own, hint);
  const node = box('tile mu', box('body', picker, open, closed));
  let inList = true, slim = false;
  function page() { cols.classList.toggle('list', slim && (inList || !lib.current)); cols.classList.toggle('songs', slim && !inList && !!lib.current); back.hidden = !slim; }

  function busy(id) { opening = id; for (const b of names.children) b.classList.toggle('busy', !!id && b.dataset.id === id); }
  const show = (id) => { inList = false; busy(id); page(); op('show', { playlist: id }, () => busy('')); };
  const begin = (id, shuffled) => { busy(id); op('play', { playlist: id, shuffle: shuffled }, () => busy('')); };

  function time() {
    const d = now?.duration || 0;
    let p = now ? now.position + (now.playing ? (ctx.now() - now.ts) / 1000 * now.rate : 0) : 0;
    if (seeking !== null) p = seeking * d;
    p = Math.min(Math.max(p, 0), d || p);
    seek.set(d ? p / d : 0);
    elapsed.textContent = clock(p);
    total.textContent = d ? clock(d) : '--:--';
  }

  function library() {
    const text = JSON.stringify([lib.player, lib.playlists]);
    if (text !== listed) {
      listed = text;
      names.replaceChildren(...lib.playlists.map((p) => {
        const b = key(ctx, 'music', p.name, () => show(p.id));
        b.dataset.id = p.id;
        return b;
      }));
      busy(opening);
    }
    if (!lib.playlists.length) {
      if (!names.firstChild) names.append(el('div', 'sub'));
      names.firstChild.textContent = tries > 0 ? 'Looking for playlists' : `No playlists found. Open the library in ${player ? player.name : 'the app'} once, then tap the reload button.`;
    }
    const c = lib.current;
    for (const b of names.children) b.classList.toggle('on', !!c && b.dataset.id === c.id);
    start.hidden = mixed.hidden = !c;
    head.textContent = c ? c.name : 'Choose a playlist';
    detail.textContent = !c ? 'Its songs show here' : c.detail || `${c.total} songs`;
    const songs = JSON.stringify(c?.tracks || []);
    if (songs !== drawn) {
      const top = c && tracks.dataset.id === c.id ? tracks.scrollTop : 0;
      drawn = songs;
      tracks.dataset.id = c?.id || '';
      tracks.replaceChildren(...(c?.tracks || []).map((t, i) => {
        const r = box('song', el('span', 'nr', i + 1), box('grow two', el('span', 'cut', t.title), el('span', 'sub cut', t.artist)), el('span', 'sub', t.time));
        r.dataset.title = t.title;
        return r;
      }));
      if (c && c.total > c.tracks.length) tracks.append(el('div', 'sub', `Showing ${c.tracks.length} of ${c.total}`));
      tracks.scrollTop = top;
    }
    for (const r of tracks.children) r.classList.toggle('cur', !!now && r.dataset.title === now.title);
  }

  function drawClosed() {
    const none = !player;
    const id = player ? player.id : '';
    if (closedIcon.dataset.player !== id) {
      closedIcon.dataset.player = id;
      setIcon(closedIcon, 'music');
      if (player && player.logo) showLogo(ctx, '/logo/' + player.logo, closedIcon);
    }
    closedTitle.textContent = none ? 'No music app yet' : `${player.name} is not open`;
    closedNote.textContent = none ? 'Start music in any app or browser on the PC and it shows up here.' : '';
    closedNote.hidden = !none;
    launch.hidden = none || !player.installed;
    launch.lastChild.textContent = none ? 'Open' : `Open ${player.name}`;
  }

  return {
    el: node,
    keys: ['music.players', 'music.library', 'music.now', 'audio.sessions'],
    fit(w, h) {
      slim = w < 640;
      node.classList.toggle('roomy', w >= 900 && h >= 560);
      node.classList.toggle('low', h < 520);
      page();
    },
    tick() {
      const t = performance.now(), fresh = t - last > 1500;       // this page has just been opened
      last = t;
      // The tile's own player is selected when its page opens; after that the finger decides.
      if (fresh) chosen = false;
      if (wanted && !chosen && ctx.ready() && players.length) {
        chosen = true;
        if (lib.player !== wanted && players.some((p) => p.id === wanted)) op('select', { player: wanted });
      }
      // An app that is still loading has no playlists yet, so ask a few times.
      if (fresh || !lib.open) { tries = 4; asked = 0; }
      if (lib.open && player?.library && !lib.playlists.length && tries > 0 && (!asked || t - asked > 5000)) { tries--; asked = t; op('refresh'); if (!tries) library(); }
      time();
    },
    reset() { busy(''); seeking = null; sliding = false; },
    update(s) {
      lib = { ...NOTHING, ...s['music.library'] };
      players = s['music.players'] || [];
      player = players.find((p) => p.id === lib.player) || null;
      if (seeking === null) now = s['music.now'] || null;
      const on = lib.open || !!now;
      drawPicker();
      closed.hidden = on;
      open.hidden = !on;
      if (!on) drawClosed();
      const lists = !!(player && player.library), stars = !lists && favourites.length > 0;
      cols.hidden = !lists;
      own.hidden = !stars;
      hint.hidden = lists || stars;
      node.classList.toggle('alone', !lists && !stars);
      title.textContent = now ? now.title || 'Untitled' : 'Nothing playing';
      artist.textContent = now ? now.artist : lists ? 'Choose a playlist, then Play' : stars ? 'Choose a favourite' : `Start something in ${player ? player.name : 'the app'}`;
      setIcon(play.firstChild, now?.playing ? 'pause' : 'play');
      play.classList.toggle('off', !now);
      prev.classList.toggle('off', !now?.canPrevious);
      next.classList.toggle('off', !now?.canNext);
      const mixing = lib.shuffle ?? now?.shuffle ?? null, again = lib.repeat ?? now?.repeat ?? null;     // null: this player has no such button
      shuffle.hidden = mixing === null;
      repeat.hidden = again === null;
      shuffle.classList.toggle('on', !!mixing);
      repeat.classList.toggle('on', !!again && again !== 'off');
      one.hidden = again !== 'one';
      seek.node.classList.toggle('still', !canSeek());
      seek.node.style.visibility = times.style.visibility = now && now.duration ? 'visible' : 'hidden';
      session = soundOf(player || (now && { name: now.app }), s['audio.sessions']);
      volume.style.visibility = session ? 'visible' : 'hidden';
      if (session) {
        named(vol.node, `${session.name} volume`);
        setIcon(mute.firstChild, session.muted ? 'volume-off' : 'volume');
        mute.classList.toggle('on', session.muted);
        if (!sliding) vol.set(session.volume);
      }
      const hash = now?.art || null;
      if (hash !== shown) shown = showArt(ctx, cover, hash);
      if (lists) library();
      page();
      time();
    },
  };
}
