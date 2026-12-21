/* One store of live prices for everything on the page.

   Trades arrive straight from Yahoo's stream, without passing through the app.  For an
   exchange that is 15 minutes late the app says what to use instead (see
   src/research/realtime.py): the same share on Cboe Europe, the companies of an index,
   or the fund that moves with a future.  The app also sends its own quotes every few
   seconds, which covers what the stream leaves out. */

const STREAM = 'wss://streamer.finance.yahoo.com/?version=2', PER_SOCKET = 100;

function create() {
  const Q = new Map();                       // symbol → quote, under the short names of quote_row()
  const raw = new Map();                     // last trade of every streamed symbol, also of the helpers
  const subs = new Set();
  const recipe = { twins: {}, parts: {}, proxies: {} };
  const homeOf = new Map(), partOf = new Map(), proxyOf = new Map();
  const changed = new Map();                 // symbol → 1 up, -1 down, 0 something else
  let lang = 'en', socks = [], want = [], failed = 0, last = 0, stop = false, still = false;

  /* ── what Python sends ─────────────────────────────────────────────── */
  function take({ rows = [], recipe: r, lang: l, still: quiet }) {
    if (l) lang = l;
    if (quiet !== undefined && quiet !== still) { still = quiet; if (still) hangUp(); }               // the reader has turned live updates off
    if (r) {
      for (const kind of ['twins', 'parts', 'proxies']) Object.assign(recipe[kind], r[kind] || {});
      homeOf.clear(); partOf.clear(); proxyOf.clear();
      for (const [home, other] of Object.entries(recipe.twins)) homeOf.set(other, home);
      for (const [index, x] of Object.entries(recipe.parts)) for (const [t, other] of x.rows) { const k = other || t; partOf.set(k, [...(partOf.get(k) || []), index]); }
      for (const [future, x] of Object.entries(recipe.proxies)) proxyOf.set(x.of, [...(proxyOf.get(x.of) || []), future]);
    }
    for (const row of rows) {
      const old = Q.get(row.s);
      if (!old) { Q.set(row.s, { ...row }); changed.set(row.s, 0); continue; }
      const keep = old.t > (row.t || 0) && old.b === row.b && old.st !== 'closed' && row.st !== 'closed';        // the stream is already further on
      if (row.x && old.x && old.xt > row.xt) for (const k of ['x', 'xc', 'xp', 'xt', 'xk']) row[k] = old[k];
      const way = Math.sign((row.p || 0) - (old.p || 0));
      Object.assign(old, row, keep ? { p: old.p, c: old.c, pc: old.pc, t: old.t, h: Math.max(old.h || 0, row.h || 0) || row.h, l: Math.min(old.l || 1e99, row.l || 1e99) } : {});
      if (!keep && way) changed.set(row.s, way); else if (!changed.has(row.s)) changed.set(row.s, 0);
    }
    plan();
  }

  /* ── a new price ───────────────────────────────────────────────────── */
  function put(s, p, t) {
    const q = Q.get(s);
    if (!q || !(p > 0) || t < (q.t || 0) || q.p && !(p / q.p > .5 && p / q.p < 2)) return;
    if (q.st === 'closed' && t - q.t > 4 * 3600 && q.k !== 'crypto' && q.k !== 'fx') return;       // a new session: the app knows its starting point
    if (p !== q.p) changed.set(s, Math.sign(p - q.p) || 0);
    q.p = p; q.t = Math.round(t);
    if (q.b) { q.c = p - q.b; q.pc = (p / q.b - 1) * 100; }
    if (q.h) q.h = Math.max(q.h, p); if (q.l) q.l = Math.min(q.l, p);
    if (q.yh) q.yh = Math.max(q.yh, p); if (q.yl) q.yl = Math.min(q.yl, p);
    if (q.st === 'late') { q.st = recipe.parts[s] || recipe.proxies[s] ? 'calc' : 'live'; q.lt = 0; }
  }
  /* Before the open and after the close: the price of the session stays, and this goes beside it. */
  function outside(s, p, t, hours) {
    const q = Q.get(s);
    if (!q || q.st !== 'closed' || !(q.p > 0) || t <= (q.t || 0) || t < (q.xt || 0) || !(p / q.p > .4 && p / q.p < 2.5)) return;
    q.xw = Math.sign(p - (q.x || p)); q.x = p; q.xc = p - q.p; q.xp = (p / q.p - 1) * 100; q.xt = Math.round(t); q.xk = hours === 2 ? 'post' : 'pre';
    if (!changed.has(s)) changed.set(s, 0);
  }
  function fromParts(index) {
    const x = recipe.parts[index]; if (!x) return;
    let total = 0, moved = 0, t = 0;
    for (const [home, other, w, base] of x.rows) {
      total += w;
      const r = raw.get(other || home), q = Q.get(home), p = r?.p || q?.p;
      if (p && p / base > .7 && p / base < 1.4) { moved += w * (p / base - 1); t = Math.max(t, r?.t || 0); }
    }
    if (total && t > x.base[1]) { const p = x.base[0] * (1 + moved / total); put(index, p, t); follow(index, p, t); }
  }
  /* The futures that move with an index, a share or a fund. */
  function follow(id, p, at) {
    for (const f of proxyOf.get(id) || []) { const x = recipe.proxies[f]; if (x?.then && at > x.base[1]) put(f, x.base[0] * p / x.then, at); }
  }
  function tick({ id, p, at, hours }) {
    if (!id || !(p > 0)) return;
    last = Date.now();
    raw.set(id, { p, t: at });
    const around = /=X$|-USD$|-EUR$/.test(id);
    follow(id, p, at);
    if (hours !== 1 && !around) { if ((hours ?? 0) === 0 || hours === 2) outside(id, p, at, hours); return; }
    if (homeOf.has(id)) { put(homeOf.get(id), p, at); follow(homeOf.get(id), p, at); }
    if (Q.has(id) && Q.get(id).st !== 'late') put(id, p, at);
    for (const index of partOf.get(id) || []) dirty.add(index);
  }
  const dirty = new Set();

  /* Yahoo's binary message: only the fields needed here. */
  function decode(text) {
    const b = Uint8Array.from(atob(text), c => c.charCodeAt(0)), v = new DataView(b.buffer), o = {}; let i = 0;
    const varint = () => { let r = 0, m = 1, x; do { x = b[i++]; r += (x & 127) * m; m *= 128; } while (x & 128 && i < b.length); return r; };
    while (i < b.length) {
      const key = varint(), f = Math.floor(key / 8), w = key & 7;
      if (w === 2) { const n = varint(); if (f === 1) o.id = new TextDecoder().decode(b.subarray(i, i + n)); i += n; }
      else if (w === 5) { const x = v.getFloat32(i, true); i += 4; if (f === 2) o.p = x; }
      else if (w === 1) i += 8; else if (w === 0) { const x = varint(); if (f === 3) o.at = x / 2 / 1000; else if (f === 7) o.hours = x; } else break;
    }
    if (o.p) o.p = Number(o.p.toPrecision(8));
    return o;
  }

  /* ── connections ───────────────────────────────────────────────────── */
  function plan() {
    const shown = new Set();
    for (const s of subs) for (const x of s.symbols) shown.add(x);
    const list = new Set();
    for (const s of shown) {
      const q = Q.get(s);
      if (recipe.twins[s]) list.add(recipe.twins[s]);
      if (recipe.parts[s]) for (const [t, other] of recipe.parts[s].rows) list.add(other || t);
      if (recipe.proxies[s]) list.add(recipe.proxies[s].of);
      if (q && q.st !== 'late' && q.k !== 'fund' && q.k !== 'bond') list.add(s);
    }
    want = [...list].filter(s => !/^X..=$|^\./.test(s)).slice(0, 900);
    connect();
  }
  function connect() {
    if (document.hidden || stop || still) return;
    const need = Math.ceil(want.length / PER_SOCKET);
    while (socks.length > need) socks.pop()?.close();
    for (let i = 0; i < need; i++) { const s = socks[i]; if (!s) open(i); else if (s.readyState === 1) ask(s, i); }
  }
  function ask(s, i) {
    const now = want.slice(i * PER_SOCKET, (i + 1) * PER_SOCKET), had = s.had || [], gone = had.filter(x => !now.includes(x)), fresh = now.filter(x => !had.includes(x));
    if (gone.length) s.send(JSON.stringify({ unsubscribe: gone }));
    if (fresh.length) s.send(JSON.stringify({ subscribe: fresh }));
    s.had = now;
  }
  function open(i) {
    let s; try { s = new WebSocket(STREAM); } catch { stop = true; return; }
    socks[i] = s;
    s.onopen = () => { failed = 0; ask(s, i); };
    s.onmessage = e => { try { tick(decode(JSON.parse(e.data).message || '')); } catch { /* a message of another kind */ } };
    s.onclose = () => { if (socks[i] !== s) return; socks[i] = undefined; failed++; setTimeout(connect, Math.min(2000 * 2 ** Math.min(failed, 5), 6e4)); };
  }
  setInterval(() => socks.forEach(s => { if (s?.readyState === 1 && s.had?.length) s.send(JSON.stringify({ subscribe: s.had })); }), 20000);
  document.addEventListener('visibilitychange', () => { if (document.hidden) hangUp(); else connect(); });
  function hangUp() { const old = socks; socks = []; old.forEach(s => s?.close()); }

  /* ── telling the page ──────────────────────────────────────────────── */
  function flush() {
    if (still) return;
    for (const index of dirty) fromParts(index);
    dirty.clear();
    if (!changed.size) return;
    const now = new Map(changed); changed.clear();
    for (const s of [...subs]) { try { s.fn(now); } catch (e) { console.error(e); } }
  }
  setInterval(flush, 400);

  /* Plain HTML written by the app can have live numbers too: <span data-q="SAN.MC" data-f="p">. */
  const plain = { symbols: new Set(), fn: now => paint(document, now) };
  let had = '';
  function look() {                                                       // also puts back what the app has just drawn again
    const found = [...new Set([...document.querySelectorAll('[data-q]')].map(x => x.dataset.q))], key = found.join();
    if (key !== had) { had = key; plain.symbols = new Set(found); subs.add(plain); plan(); }
    if (found.length) paint(document, new Map(found.map(s => [s, 0])), still);
  }
  setInterval(look, 800);

  function paint(root, now, onlyNew) {
    for (const el of root.querySelectorAll('[data-q]')) {
      const way = now.get(el.dataset.q); if (way === undefined || onlyNew && el.textContent.trim()) continue;
      const q = Q.get(el.dataset.q); if (!q) continue;
      const html = cell(q, el.dataset.f || 'p', el.dataset.d);
      if (html === null || same(el, html)) continue;
      el.innerHTML = html;
      if (way && (el.dataset.f || 'p') === 'p') flash(el, way);
    }
  }

  return {
    Q, raw, recipe, take, tick, paint, plan,
    get lang() { return lang; }, set lang(l) { lang = l; },
    get fresh() { return Date.now() - last < 6e4; }, look,
    join(sub) { subs.add(sub); plan(); return () => { subs.delete(sub); plan(); }; },
  };
}

export const live = window.__saLive ??= create();

export const same = (el, html) => el.innerHTML.replace(/&nbsp;/g, ' ') === html;

/* ── words, numbers and dates ────────────────────────────────────────── */
export const _ = (en, es) => live.lang === 'es' ? es : en;
export const ok = (...v) => v.every(x => typeof x === 'number' && isFinite(x));
export const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const NB = ' ', SIGN = { EUR: '€', USD: '$', GBP: '£', JPY: '¥', GBp: 'p', GBX: 'p' };
export function digits(x, n) {
  const [a, b] = Math.abs(x).toFixed(n).split('.'), g = a.replace(/\B(?=(\d{3})+(?!\d))/g, _(',', '.'));
  return g + (b ? _('.', ',') + b : '');
}
export const minus = (x, n = 0) => x < 0 && Number(Math.abs(x).toFixed(n)) !== 0 ? '−' : '';
export const num = (x, n = 2) => ok(x) ? minus(x, n) + digits(x, n) : '–';
export function money(x, cur, n = 2) { const s = SIGN[cur] || (cur || ''); return !ok(x) ? '–' : minus(x, n) + (live.lang === 'es' || s.length !== 1 || s === 'p' ? digits(x, n) + (s ? NB + s : '') : s + digits(x, n)); }
export const pct = (x, n = 2, plus = true) => ok(x) ? (minus(x, n) || (plus && Number(x.toFixed(n)) > 0 ? '+' : '')) + digits(x, n) + '%' : '–';
export function big(x) {
  if (!ok(x)) return '–';
  const v = Math.abs(x), f = y => digits(y, y < 10 ? 2 : y < 100 ? 1 : 0);
  if (live.lang === 'es') return minus(x) + (v >= 1e12 ? f(v / 1e12) + NB + 'bill.' : v >= 1e6 ? digits(v / 1e6, v >= 1e8 ? 0 : 1) + NB + 'M' : v >= 1e4 ? digits(v / 1e3, 0) + NB + 'mil' : digits(v, 0));
  for (const [size, u] of [[1e12, 'tn'], [1e9, 'bn'], [1e6, 'm'], [1e3, 'k']]) if (v >= size) return minus(x) + f(v / size) + u;
  return minus(x) + digits(v, 0);
}
export const tone = x => !ok(x) || Math.abs(x) < 0.005 ? 'flat' : x > 0 ? 'up' : 'down';
const MONTHS = { en: 'Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec'.split(' '), es: 'ene feb mar abr may jun jul ago sep oct nov dic'.split(' ') };
export const two = x => String(x).padStart(2, '0');
export const clock = (s, seconds = false) => { const d = new Date(s * 1000); return `${two(d.getHours())}:${two(d.getMinutes())}${seconds ? ':' + two(d.getSeconds()) : ''}`; };
export const dayOf = (d, year = false) => `${d.getUTCDate()} ${MONTHS[live.lang === 'es' ? 'es' : 'en'][d.getUTCMonth()]}${year ? ' ' + d.getUTCFullYear() : ''}`;
export const monthOf = d => MONTHS[live.lang === 'es' ? 'es' : 'en'][d.getUTCMonth()];
const today = () => new Date().toDateString();

/* When the price is from, and how it is known. */
export function stateOf(q) {
  const t = q.t || 0, d = new Date(t * 1000), same = d.toDateString() === today(), local = new Date((t - d.getTimezoneOffset() * 60) * 1000);
  if (q.st === 'live') return { dot: 'on', text: clock(t, true), why: _('Live, to the second', 'En directo, al segundo') };
  if (q.est) return { dot: q.st === 'closed' ? 'shut' : 'calc', text: q.st === 'closed' ? same ? clock(t) : dayOf(local) : clock(t, true), why: (q.of || '').startsWith('^') ? _('Worked out from the last official price of the future and what its index has done since', 'Calculado con el último precio oficial del futuro y lo que ha hecho su índice desde entonces')
    : _('Worked out from the last official price of the future and what its share has done since', 'Calculado con el último precio oficial del futuro y lo que ha hecho su acción desde entonces') };
  if (q.st === 'calc') return { dot: 'calc', text: clock(t, true), why: live.recipe.parts[q.s] || q.k === 'index' && !live.recipe.proxies[q.s] ? _('Worked out to the second from the prices of its companies. The official level arrives 15 minutes late', 'Calculado al segundo con los precios de sus empresas. El nivel oficial llega con 15 minutos de retraso')
    : _('Worked out to the second from a fund or spot price that moves with it. The official price arrives late', 'Calculado al segundo con un fondo o precio al contado que se mueve igual. El precio oficial llega con retraso') };
  if (q.st === 'late') return { dot: 'late', text: clock(t), why: _(`This exchange delivers its prices ${q.lt} minutes late`, `Esta bolsa entrega sus precios con ${q.lt} minutos de retraso`) };
  if (q.st === 'bell') return { dot: 'late', text: clock(t), why: _('Closed. This is the last price before the closing auction; the official close arrives in about 15 minutes', 'Cerrado. Es el último precio antes de la subasta de cierre; el cierre oficial llega en unos 15 minutos') };
  if (q.st === 'daily') return { dot: '', text: dayOf(local), why: _('Funds have one price a day', 'Los fondos tienen un precio al día') };
  return { dot: 'shut', text: same ? clock(t) : dayOf(local), why: _('Closed. Last price of the session', 'Cerrado. Último precio de la sesión') };
}
/* A future against what it follows, in percent.  Not when its last trade is from before. */
export function gapOf(q) {
  const u = q.of && live.Q.get(q.of); if (!u || !ok(q.p, u.p) || !(u.p > 0)) return null;
  const p = u.xt > u.t && ok(u.x) ? u.x : u.p, t = p === u.p ? u.t : u.xt;
  return (q.t || 0) < t - 2700 ? null : (q.p / p - 1) * 100;
}
export const expiry = ex => { const [y, m] = String(ex || '').split('-'); return m ? `${MONTHS[live.lang === 'es' ? 'es' : 'en'][m - 1]} ${y.slice(2)}` : ''; };
const SIDE = { pre: () => _('Before the open', 'Antes de la apertura'), post: () => _('After the close', 'Después del cierre') };
export function cell(q, field, d) {
  const n = d !== undefined && d !== '' ? +d : q.d ?? 2;
  switch (field) {
    case 'p': return num(q.p, n) + (q.k === 'bond' ? '%' : '');
    case 'm': return q.k === 'bond' ? num(q.p, n) + '%' : money(q.p, q.cur, n);
    case 'c': return ok(q.c) ? `<span class="${tone(q.k === 'bond' ? q.c * 10 : q.pc)}">${q.c > 0 ? '+' : ''}${num(q.c, n)}</span>` : '–';
    case 'bp': return ok(q.c) ? `<span class="${tone(q.c)}">${q.c > 0 ? '+' : ''}${num(q.c * 100, 1)}</span>` : '–';
    case 'pc': return ok(q.pc) ? `<span class="${tone(q.pc)}">${pct(q.pc)}</span>` : '–';
    case 'h': return num(q.h, n);
    case 'l': return num(q.l, n);
    case 'o': return num(q.o, n);
    case 'b': return num(q.b, n);
    case 'v': return q.v ? big(q.v) : '–';
    case 'oi': return q.oi ? big(q.oi) : '–';
    case 'ex': return expiry(q.ex) || '–';
    case 'vsx': { const x = gapOf(q); return x === null ? '<span class="dim">–</span>' : `<span class="${tone(x)}">${pct(x)}</span>`; }
    case 'st': { const s = stateOf(q); return `<span class="mk-st" title="${esc(s.why)}"><i class="mk-dot ${s.dot}"></i>${s.text}</span>`; }
    case 'how': { const s = stateOf(q); return `<i class="mk-dot ${s.dot}"></i>${esc(s.why)}. ${s.text}`; }
    case 'x': return ok(q.x, q.xp) ? `<span class="mk-x" title="${esc(SIDE[q.xk]?.() ?? '')}, ${clock(q.xt)}">${num(q.x, n)} <span class="${tone(q.xp)}">${pct(q.xp)}</span></span>` : '<span class="dim">–</span>';
    case 'xl': return ok(q.x, q.xp) && q.st === 'closed' ? `<span class="mk-xl"><i class="mk-dot night"></i>${esc(SIDE[q.xk]?.() ?? '')} <b>${money(q.x, q.cur, n)}</b> <span class="${tone(q.xp)}">${q.xc > 0 ? '+' : ''}${num(q.xc, n)} (${pct(q.xp)})</span> <span class="dim">${clock(q.xt, true)}</span></span>` : '';
    case 'dayrange': return range(q.l, q.h, q.p, n);
    case 'yearrange': return range(q.yl, q.yh, q.p, n);
    default: return null;
  }
}
/* Where the price stands between a low and a high. */
export function range(lo, hi, p, n) {
  if (!ok(lo, hi, p) || hi <= lo) return '–';
  const at = Math.max(0, Math.min(100, (p - lo) / (hi - lo) * 100));
  return `<span class="mk-range"><em>${num(lo, n)}</em><u><i style="left:${at.toFixed(1)}%"></i></u><em>${num(hi, n)}</em></span>`;
}
export function flash(el, way) { el.classList.remove('flash-up', 'flash-down'); void el.offsetWidth; el.classList.add(way > 0 ? 'flash-up' : 'flash-down'); }

const here = new URL('.', import.meta.url).href, version = new URL(import.meta.url).search;
export const asset = name => here + name;
export const flag = f => f ? `<img class="mk-flag" alt="" src="${here}flags/${f}.svg" loading="lazy">` : '';
export function style() {                    // the looks of these pieces, once
  if (document.getElementById('mk-style')) return;
  const l = document.createElement('link'); l.id = 'mk-style'; l.rel = 'stylesheet'; l.href = here + 'market.css' + version; document.head.append(l);
}

/* The app's own quotes.  Mounted once per page, invisible. */
let opener = null;
document.addEventListener('click', e => {
  const a = e.target.closest?.('a[data-asset]');
  if (!a || !opener || e.ctrlKey || e.metaKey || e.shiftKey || e.button) return;
  e.preventDefault(); opener(a.dataset.asset);
});
export function mount(el, data, api) { opener = api?.open; style(); live.take(data); live.look(); }
