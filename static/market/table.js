/* Tables, cards and heat maps of live quotes.  mount(el, data, api):

   data = { id, rows: [symbol…] , groups: [[title, [symbols]]], view, extra: {symbol: {...}}, find, limit, href }
   view = price | returns | technical | fundamentals | cards | map | bonds
   Prices come from the shared store in live.js, so every row moves by itself. */

const v = new URL(import.meta.url).search;
const { live, _, ok, esc, num, pct, big, cell, tone, flash, flag, same, style, gapOf } = await import('./live.js' + v);

const PRICE = ['p', 'h', 'l', 'c', 'pc', 'v', 'st'];
const heads = () => ({
  n: _('Name', 'Nombre'), p: _('Last', 'Último'), h: _('High', 'Máx.'), l: _('Low', 'Mín.'), c: _('Change', 'Var.'), pc: _('% change', '% var.'), v: _('Volume', 'Volumen'), st: _('Time', 'Hora'), b: _('Previous', 'Anterior'),
  bp: _('Change, hundredths', 'Var. (p. b.)'), w1: _('1 week', '1 semana'), m1: _('1 month', '1 mes'), m3: _('3 months', '3 meses'), m6: _('6 months', '6 meses'), ytd: _('This year', 'En el año'), y1: _('1 year', '1 año'), y3: _('3 years', '3 años'), y5: _('5 years', '5 años'),
  th: _('Hour', 'Hora'), td: _('Day', 'Día'), tw: _('Week', 'Semana'), tm: _('Month', 'Mes'), rsi: 'RSI', mc: _('Value', 'Capitalización'), pe: _('P/E', 'PER'), pf: _('P/E next year', 'PER próximo'), pb: _('P/B', 'P/VC'), dy: _('Dividend', 'Dividendo'),
  fv: _('Fair value', 'V. razonable'), up: _('Gap', 'Potencial'), ver: _('Valuation', 'Valoración'), dayrange: _('Range of the day', 'Rango del día'), yearrange: _('Range of the year', 'Rango del año'), x: _('Outside hours', 'Fuera de hora'), w: _('Weight', 'Peso'), ex: _('Expiry', 'Vencimiento'), vsx: _('Against spot', 'Frente al contado'), oi: _('Open interest', 'Interés abierto'), spark: _('One year', 'Un año'),
});
const VIEWS = {
  price: PRICE, returns: ['p', 'pc', 'w1', 'm1', 'm3', 'ytd', 'y1', 'y3', 'y5'], technical: ['p', 'pc', 'td', 'tw', 'tm', 'rsi'], fundamentals: ['p', 'pc', 'mc', 'pe', 'pf', 'pb', 'dy', 'fv', 'up', 'ver'],
  futures: ['ex', 'p', 'c', 'pc', 'vsx', 'v', 'st'], bonds: ['p', 'b', 'h', 'l', 'bp', 'st'], mini: ['p', 'pc', 'st'], range: ['p', 'pc', 'dayrange', 'yearrange'], funds: ['p', 'pc', 'm1', 'ytd', 'y1', 'y3', 'y5', 'st'],
};
const LIVE = new Set(['x', 'vsx', 'ex', 'oi', 'p', 'h', 'l', 'c', 'pc', 'v', 'st', 'b', 'bp', 'dayrange', 'yearrange']);
const PCT = new Set(['w1', 'm1', 'm3', 'm6', 'ytd', 'y1', 'y3', 'y5']);

export function mount(el, data, api) {
  style();
  if (data.feed) live.take(data.feed);
  const me = el.__mkt ??= { sort: null, shown: data.limit || 60, find: '' };
  me.data = data; me.api = api;
  const symbols = data.groups ? data.groups.flatMap(g => g[1]) : data.rows || [];
  if (!me.sub) {
    me.sub = { symbols: new Set(), fn: now => ticks(el, me, now) };
    me.leave = live.join(me.sub);
    el.addEventListener('click', e => click(el, me, e));
    el.addEventListener('input', e => { if (e.target.type === 'search') { me.find = e.target.value; body(el, me); } });
    el.addEventListener('pointerdown', e => grab(el, me, e));
    el.addEventListener('keydown', e => step(el, me, e));
    el.addEventListener('keydown', e => { if (e.key === 'Enter' && e.target.matches('a[data-s]')) { e.preventDefault(); me.api.open(e.target.dataset.s); } });
    if (window.ResizeObserver) { me.size = new ResizeObserver(() => { const w = el.clientWidth; if (me.width && Math.abs(w - me.width) > 8 && me.data.view === 'map') { me.width = w; body(el, me); } else if (w !== me.width) fit(el); me.width = w; }); me.size.observe(el); }
  }
  me.under = new Map(); if ((data.columns || []).includes('vsx')) for (const r of data.feed?.rows || []) if (r.of) me.under.set(r.s, r.of);          // a future also changes with what it follows
  me.sub.symbols = new Set([...symbols, ...me.under.values()]); live.plan();
  if (me.key !== data.id + data.view) { me.sort = null; me.key = data.id + data.view; me.shown = data.limit || 60; }
  body(el, me);
  return () => setTimeout(() => { if (!el.isConnected) { me.leave?.(); me.size?.disconnect(); el.__mkt = null; } }, 50);
}

const fold = s => String(s).normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase();
const row = (me, s) => ({ ...(me.data.extra?.[s] || {}), ...(live.Q.get(s) || { s, n: s }) });
function value(q, c) { return c === 'n' ? fold(q.n) : c === 'st' ? q.t : c === 'dayrange' ? (q.p - q.l) / (q.h - q.l) : c === 'yearrange' ? (q.p - q.yl) / (q.yh - q.yl) : c === 'up' && ok(q.fv, q.p) ? q.fv / q.p - 1 : c === 'bp' ? q.c : c === 'x' ? (ok(q.x) ? q.xp : undefined) : c === 'vsx' ? gapOf(q) : ['td', 'tw', 'tm', 'th'].includes(c) ? q[c]?.[0] : c === 'ver' ? (ok(q.fv, q.p) ? q.fv / q.p : undefined) : q[c]; }

function arrange(me, symbols) {
  const q = fold(me.find.trim());
  let list = q ? symbols.filter(s => fold(row(me, s).n).includes(q) || fold(s).startsWith(q)) : symbols.slice();
  if (me.sort) {
    const [c, way] = me.sort;
    list = list.map(s => [s, value(row(me, s), c)]).sort(([, a], [, b]) => { const x = a === undefined || a === null || Number.isNaN(a), y = b === undefined || b === null || Number.isNaN(b); return x || y ? x - y : (a < b ? -1 : a > b ? 1 : 0) * way; }).map(x => x[0]);
  }
  return list;
}

/* ── one cell ────────────────────────────────────────────────────────── */
const TONE = ['fall', 'fall', '', 'rise', 'rise'];
function verdict(t) { return t ? `<span class="pill ${TONE[t[0] + 2] ? 'pill-' + TONE[t[0] + 2] : ''}">${esc(live.lang === 'es' ? t[2] : t[1])}</span>` : '<span class="dim">–</span>'; }
function content(q, c) {
  if (c === 'x' && !ok(q.x)) return '';
  if (LIVE.has(c)) return q.p === undefined ? '–' : cell(q, c) ?? '–';
  if (PCT.has(c)) return ok(q[c]) ? `<span class="${tone(q[c] * 100)}">${pct(q[c] * 100, Math.abs(q[c]) >= 10 ? 0 : 1)}</span>` : '<span class="dim">–</span>';
  switch (c) {
    case 'td': case 'tw': case 'tm': case 'th': return verdict(q[c]);
    case 'rsi': return ok(q.rsi) ? num(q.rsi, 0) : '–';
    case 'mc': return big(q.mc);
    case 'pe': case 'pf': case 'pb': return ok(q[c]) && q[c] > 0 && q[c] < 2000 ? num(q[c], 1) + '×' : '<span class="dim">–</span>';
    case 'dy': return ok(q.dy) && q.dy > 0 ? pct(q.dy * 100, 1, false) : '<span class="dim">–</span>';
    case 'fv': return ok(q.fv) ? num(q.fv, 2) : '<span class="dim">–</span>';
    case 'up': return ok(q.fv, q.p) ? pct((q.fv / q.p - 1) * 100, 0) : '<span class="dim">–</span>';
    case 'ver': return q.ver ? `<span class="pill ${['', 'pill-cheap', 'pill-dear'][q.ver[2]] || ''}">${esc(live.lang === 'es' ? q.ver[1] : q.ver[0])}</span>` : '<span class="dim">–</span>';
    case 'w': return ok(q.w) ? pct(q.w * 100, 1, false) : '–';
    case 'spark': return line(q.spark, 110, 28);
    default: return '–';
  }
}
export function line(points, W, H, area) {
  if (!points || points.length < 3) return `<svg class="spark" width="${W}" height="${H}"></svg>`;
  const lo = Math.min(...points), hi = Math.max(...points), x = i => 1 + i / (points.length - 1) * (W - 2), y = p => H - 2 - (p - lo) / (hi - lo || 1) * (H - 4), c = points[points.length - 1] >= points[0] ? 'var(--up)' : 'var(--down)';
  const d = points.map((p, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)} ${y(p).toFixed(1)}`).join('');
  return `<svg class="spark" viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" preserveAspectRatio="none" aria-hidden="true">${area ? `<path d="${d}L${W - 1} ${H}L1 ${H}Z" fill="${c}" opacity=".11"/>` : ''}<path d="${d}" fill="none" stroke="${c}" stroke-width="1.6" stroke-linejoin="round" vector-effect="non-scaling-stroke"/></svg>`;
}
const link = (me, q) => `href="${me.data.href || 'asset?s='}${encodeURIComponent(q.s)}" target="_self" data-s="${esc(q.s)}"`;
const flags = q => (q.f || []).map(flag).join('');

/* ── the whole thing ─────────────────────────────────────────────────── */
function body(el, me) {
  if (me.drag) { me.late = true; return; }                      // not under the reader's finger
  const d = me.data, view = VIEWS[d.view] ? d.view : d.view;
  const top = d.find ? `<div class="mkt-top"><input type="search" value="${esc(me.find)}" placeholder="${_('Find in this list', 'Buscar en esta lista')}" aria-label="${_('Find in this list', 'Buscar en esta lista')}"><span class="mkt-count dim"></span></div>` : '';
  let root = el.querySelector('.mkt-body');
  if (!root || el.dataset.find !== String(!!d.find)) { el.innerHTML = `<div class="mkt">${top}<div class="mkt-body"></div></div>`; el.dataset.find = String(!!d.find); root = el.querySelector('.mkt-body'); }
  el.firstChild.classList.toggle('dense', !!d.dense);
  const scroll = root.querySelector('.mkt-wrap')?.scrollLeft || 0;
  me.narrow = el.clientWidth > 0 && el.clientWidth < 560;
  if (view === 'cards') root.innerHTML = cards(me);
  else if (view === 'map') { root.innerHTML = map(el, me); }
  else root.innerHTML = table(me) + (d.move && me.sort && !me.find ? `<button type="button" class="mkt-more" data-keep>${_('Keep this order', 'Guardar este orden')}</button>` : '');
  fit(el);
  if (scroll) root.querySelector('.mkt-wrap').scrollLeft = scroll;
  const n = el.querySelector('.mkt-count'); if (n) n.textContent = `${me.total} ${_(me.total === 1 ? 'result' : 'results', me.total === 1 ? 'valor' : 'valores')}`;
}
/* a table slightly too wide gives up the codes beside the names before it needs to be dragged */
function fit(el) {
  const box = el.firstChild, wrap = box?.querySelector?.('.mkt-wrap'); if (!wrap) return;
  box.classList.remove('tight'); if (wrap.clientWidth && wrap.scrollWidth > wrap.clientWidth + 1) box.classList.add('tight');
}
function table(me) {
  const d = me.data, cols = (d.columns || VIEWS[d.view] || PRICE).filter(c => c !== 'v' || !d.novolume), H = heads(), all = d.groups || [['', d.rows || []]];
  if (me.narrow) for (const c of ['pc', 'bp']) if (cols.includes(c) && cols.includes('p')) { cols.splice(cols.indexOf(c), 1); cols.splice(cols.indexOf('p') + 1, 0, c); }      // on a phone the move comes right after the price
  me.far = cols.includes('st') && d.view !== 'bonds' ? all.some(([, list]) => list.some(s => ok(live.Q.get(s)?.x))) : null;          // New York before its open or after its close
  if (me.far) cols.splice(cols.indexOf('st'), 0, 'x');
  const th = (c, label) => `<th ${me.sort?.[0] === c ? `aria-sort="${me.sort[1] > 0 ? 'ascending' : 'descending'}"` : ''}><button type="button" data-sort="${c}">${label}</button></th>`;
  let left = me.shown, total = 0, html = '';
  const grip = d.move && !me.sort && !me.find && me.total !== 1 ? s => `<button type="button" class="mkt-grip" data-grip aria-label="${_('Move', 'Mover')} ${esc(s)}" title="${_('Drag to change the order', 'Arrastra para cambiar el orden')}"><svg viewBox="0 0 10 16" width="10" height="16" aria-hidden="true">${[3, 8, 13].map(y => `<circle cx="2.500" cy="${y}" r="1.400"/><circle cx="7.500" cy="${y}" r="1.400"/>`).join('')}</svg></button>` : () => '';
  me.bare = new Set();                                          // rows whose quote has not arrived: they have no name yet
  for (const [title, symbols] of all) {
    const list = arrange(me, symbols); total += list.length; if (!list.length || left <= 0) continue;
    if (title && all.length > 1) html += `<tr class="mkt-group"><td colspan="${cols.length + 1}">${esc(title)}</td></tr>`;
    for (const s of list.slice(0, left)) { const q = row(me, s); if (!live.Q.has(s)) me.bare.add(s); html += `<tr data-s="${esc(s)}"><td><div class="mkt-n">${grip(s)}${flags(q)}<a ${link(me, q)} title="${esc(q.n)}">${esc(q.n)}</a>${q.k === 'stock' ? `<small>${esc(s)}</small>` : ''}</div></td>${cols.map(c => `<td data-c="${c}" class="${c === 'p' ? 'price' : ''}">${content(q, c)}</td>`).join('')}</tr>`; }
    left -= list.length;
  }
  me.total = total;
  if (!total) return `<p class="mkt-none">${me.find ? _('Nothing matches', 'Nada coincide') : _('No prices have arrived yet.', 'Aún no han llegado precios.')}</p>`;
  return `<div class="mkt-wrap"><table><thead><tr>${th('n', H.n)}${cols.map(c => th(c, H[c] || c)).join('')}</tr></thead><tbody>${html}</tbody></table></div>${total > me.shown ? `<button type="button" class="mkt-more" data-more>${_(`Show more (${total - me.shown})`, `Mostrar más (${total - me.shown})`)}</button>` : ''}`;
}
function cards(me) {
  const list = arrange(me, me.data.groups ? me.data.groups.flatMap(g => g[1]) : me.data.rows || []).slice(0, me.shown); me.total = list.length;
  return `<div class="mkt-cards">${list.map(s => { const q = row(me, s); return `<a class="mkt-card" ${link(me, q)}><header>${flags(q)}<span>${esc(q.n)}</span></header><b data-c="p">${content(q, 'p')}</b><p><span data-c="pc">${content(q, 'pc')}</span><span data-c="st">${content(q, 'st')}</span></p>${ok(q.x) ? `<p><span data-c="x">${content(q, 'x')}</span></p>` : ''}${line(q.spark, 200, 46, true)}</a>`; }).join('')}</div>`;
}

/* ── heat map: area = market value, colour = move ────────────────────── */
function shade(x, span) {
  if (!ok(x)) return 'rgb(120 120 120)';
  const k = Math.min(1, Math.abs(x) / span), [a, b] = [[112, 112, 112], x >= 0 ? [10, 122, 40] : [190, 38, 42]];
  return `rgb(${a.map((y, i) => Math.round(y + (b[i] - y) * (.25 + .75 * k) * (k > .03 ? 1 : 0))).join(' ')})`;
}
function squares(items, x, y, w, h, out) {                    // squarified tree map
  if (!items.length) return;
  const total = items.reduce((s, i) => s + i.a, 0); let rowed = [], best = 1e99, i = 0;
  const short = Math.min(w, h), k = w * h / total;
  for (; i < items.length; i++) {
    const r = [...rowed, items[i]], sum = r.reduce((s, z) => s + z.a * k, 0), side = sum / short, worst = Math.max(...r.map(z => { const o = z.a * k / side; return Math.max(side / o, o / side); }));
    if (worst > best) break; rowed = r; best = worst;
  }
  const sum = rowed.reduce((s, z) => s + z.a * k, 0), side = sum / short; let at = 0;
  for (const z of rowed) { const o = z.a * k / side; out.push(w >= h ? { ...z, x, y: y + at, w: side, h: o } : { ...z, x: x + at, y, w: o, h: side }); at += o; }
  w >= h ? squares(items.slice(i), x + side, y, w - side, h, out) : squares(items.slice(i), x, y + side, w, h - side, out);
}
function map(el, me) {
  const W = el.clientWidth || 900, H = Math.round(Math.max(340, Math.min(640, W * .52))), field = me.data.colour || 'pc', span = me.data.span || 3;
  const items = (me.data.rows || []).map(s => ({ q: row(me, s) })).map(x => ({ ...x, a: x.q.w || x.q.mc || 0 })).filter(x => x.a > 0 && x.q.p).sort((a, b) => b.a - a.a).slice(0, 120), out = [];
  me.total = items.length; squares(items, 0, 0, W, H, out);
  if (!items.length) return `<p class="mkt-none">${_('No prices have arrived yet.', 'Aún no han llegado precios.')}</p>`;
  return `<div class="mkt-map" style="height:${H}px">${out.map(z => { const x = field === 'pc' ? z.q.pc : (z.q[field] ?? NaN) * 100, size = Math.max(10, Math.min(22, Math.sqrt(z.w * z.h) / 6.2)), big_ = z.w > 46 && z.h > 30;
    return `<a ${link(me, z.q)} data-map title="${esc(z.q.n)}: ${pct(x)}" style="left:${z.x.toFixed(1)}px;top:${z.y.toFixed(1)}px;width:${z.w.toFixed(1)}px;height:${z.h.toFixed(1)}px;background:${shade(x, span)};font-size:${size.toFixed(1)}px">${big_ ? `<b>${esc(z.w > 110 ? z.q.n : z.q.s.split('.')[0])}</b><span>${pct(x, 2)}</span>` : z.w > 30 && z.h > 15 ? `<b style="font-size:10px">${esc(z.q.s.split('.')[0])}</b>` : ''}</a>`; }).join('')}</div>
    <p class="mkt-scale"><span>−${num(span, 0)}%</span><i style="background:linear-gradient(90deg,${[-1, -.5, 0, .5, 1].map(k => shade(k * span, span)).join(',')})"></i><span>+${num(span, 0)}%</span><span>${_('Size: market value', 'Tamaño: capitalización')}</span></p>`;
}

/* ── the reader's own order ──────────────────────────────────────────── */
const rowsOf = el => [...el.querySelectorAll('tbody tr[data-s]')];
function settle(el, me) {                                       // what is on screen first, then the rows not shown yet
  const seen = rowsOf(el).map(tr => tr.dataset.s), all = [...seen, ...(me.data.rows || []).filter(s => !seen.includes(s))];
  if (all.join() === (me.data.rows || []).join()) return;
  me.data.rows = all; me.api.move(all);
}
function grab(el, me, e) {
  const grip = e.target.closest('[data-grip]'); if (!grip || e.button) return;
  e.preventDefault();
  const tr = grip.closest('tr'), half = x => { const r = x.getBoundingClientRect(); return r.top + r.height / 2; }, page = el.closest('[data-testid="stMain"]') || document.scrollingElement;
  let y = e.clientY; me.drag = true; tr.classList.add('mkt-moving'); grip.setPointerCapture(e.pointerId);
  const place = () => {                                         // the others step aside: moving this row itself would let go of it
    for (let n = 0; n < 200; n++) {
      const up = tr.previousElementSibling, down = tr.nextElementSibling;
      if (up && y < half(up)) tr.after(up); else if (down && y > half(down)) tr.before(down); else break;
    }
  };
  const edge = setInterval(() => { const by = y < 90 ? -12 : y > innerHeight - 70 ? 12 : 0; if (by) { page.scrollBy(0, by); place(); } }, 30);
  const move = ev => { y = ev.clientY; place(); };
  const end = () => { clearInterval(edge); grip.removeEventListener('pointermove', move); me.drag = false; tr.classList.remove('mkt-moving'); settle(el, me); if (me.late) { me.late = false; body(el, me); } };
  grip.addEventListener('pointermove', move);
  for (const kind of ['pointerup', 'pointercancel']) grip.addEventListener(kind, end, { once: true });
}
function step(el, me, e) {                                      // with the keyboard: up and down
  const grip = e.target.closest('[data-grip]'), way = e.key === 'ArrowUp' ? -1 : e.key === 'ArrowDown' ? 1 : 0; if (!grip || !way) return;
  e.preventDefault();
  const tr = grip.closest('tr'), other = way < 0 ? tr.previousElementSibling : tr.nextElementSibling; if (!other) return;
  way < 0 ? other.before(tr) : other.after(tr); grip.focus();
  clearTimeout(me.soon); me.soon = setTimeout(() => settle(el, me), 900);
}

/* ── events ──────────────────────────────────────────────────────────── */
function click(el, me, e) {
  if (e.target.closest('[data-grip]')) return;
  if (e.target.closest('[data-keep]')) { const all = arrange(me, me.data.rows || []); me.sort = null; me.data.rows = all; body(el, me); me.api.move(all); return; }
  const more = e.target.closest('[data-more]'); if (more) { me.shown += 100; body(el, me); return; }
  const sort = e.target.closest('[data-sort]');
  if (sort) { const c = sort.dataset.sort; me.sort = me.sort?.[0] === c ? me.sort[1] === (c === 'n' ? 1 : -1) ? [c, -me.sort[1]] : null : [c, c === 'n' ? 1 : -1]; body(el, me); return; }
  if (e.ctrlKey || e.metaKey || e.shiftKey || e.button) return;
  const to = e.target.closest('[data-s]'); if (!to) return;
  e.preventDefault(); me.api.open(to.dataset.s);
}
function ticks(el, me, now) {
  if (me.data.view === 'map') { if (Date.now() - (me.mapped || 0) > 5000 && !el.matches(':hover') && [...now.keys()].some(s => me.sub.symbols.has(s))) { me.mapped = Date.now(); body(el, me); } return; }
  if (me.bare && [...me.bare].some(s => live.Q.has(s))) return body(el, me);
  if (!el.querySelector('[data-s]') && [...now.keys()].some(s => me.sub.symbols.has(s))) return body(el, me);          // the first prices
  if (me.far === false && [...now.keys()].some(s => me.sub.symbols.has(s) && ok(live.Q.get(s)?.x))) return body(el, me);
  for (const tr of el.querySelectorAll('[data-s]')) {
    const way = now.get(tr.dataset.s) ?? now.get(me.under.get(tr.dataset.s)); if (way === undefined || tr.tagName === 'A' && !tr.classList.contains('mkt-card')) continue;
    const q = row(me, tr.dataset.s);
    for (const td of tr.querySelectorAll('[data-c]')) { const c = td.dataset.c; if (!LIVE.has(c) && c !== 'up') continue; const html = content(q, c); if (!same(td, html)) { td.innerHTML = html; if (c === 'p' && way) flash(td, way); else if (c === 'x' && q.xw) flash(td, q.xw); } }
  }
}
