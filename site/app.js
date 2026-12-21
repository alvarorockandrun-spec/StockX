/* The phone page.  Everything it shows was worked out beforehand (see src/phone/export.py);
   here the prices move live, and with them the gap to fair value and the verdict. */
'use strict';
{
const $ = (s, at = document) => at.querySelector(s), $$ = (s, at = document) => [...at.querySelectorAll(s)];
const store = {
  get(k, or) { try { const v = localStorage.getItem('analyzer-' + k); return v === null ? or : JSON.parse(v); } catch { return or; } },
  set(k, v) { try { localStorage.setItem('analyzer-' + k, JSON.stringify(v)); return true; } catch { return false; } }
};
let lang = store.get('lang', (document.documentElement.dataset.lang || navigator.language || '').toLowerCase().startsWith('es') ? 'es' : 'en');
const _ = (en, es) => lang === 'es' ? es : en;
const tx = v => Array.isArray(v) ? v[lang === 'es' ? 1 : 0] : v ?? '';                 // [english, spanish]
const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const ok = (...v) => v.every(x => typeof x === 'number' && isFinite(x));
const embedded = (() => { try { return window.top !== window; } catch { return true; } })();
const hosted = /^https?:$/.test(location.protocol) && !embedded;
const alone = matchMedia('(display-mode: standalone)').matches || navigator.standalone, ios = /iPhone|iPad/.test(navigator.userAgent);

/* ── numbers and dates ─────────────────────────────────────────────────── */
const SIGN = { EUR: '€', USD: '$', GBP: '£' }, NB = ' ';
function digits(x, n) {
  const [a, b] = Math.abs(x).toFixed(n).split('.'), g = a.replace(/\B(?=(\d{3})+(?!\d))/g, _(',', '.'));
  return g + (b ? _('.', ',') + b : '');
}
const minus = (x, n = 0) => x < 0 && Number(Math.abs(x).toFixed(n)) !== 0 ? '−' : '';
function money(x, cur, n) {
  if (!ok(x)) return '–';
  n ??= Math.abs(x) < 1 ? 3 : Math.abs(x) < 10000 ? 2 : 0;
  const s = SIGN[cur] || '';
  return minus(x, n) + _(s + digits(x, n), digits(x, n) + (s ? NB + s : ''));
}
function big(x, cur) {
  if (!ok(x)) return '–';
  const s = SIGN[cur] || '', v = Math.abs(x), m = minus(x), f = y => digits(y, y < 10 ? 2 : y < 100 ? 1 : 0);
  if (lang === 'es') return m + (v >= 1e12 ? f(v / 1e12) + NB + 'bill.' + (s ? NB + s : '') : v >= 1e6 ? digits(v / 1e6, v >= 1e8 ? 0 : 1) + NB + 'M' + s : digits(v, 0) + (s ? NB + s : ''));
  for (const [size, u] of [[1e12, 'tn'], [1e9, 'bn'], [1e6, 'm'], [1e3, 'k']]) if (v >= size) return m + s + f(v / size) + u;
  return m + s + digits(v, 0);
}
const pct = (x, n = 1, plus = false) => ok(x) ? (minus(x * 100, n) || (plus && Number((x * 100).toFixed(n)) > 0 ? '+' : '')) + digits(x * 100, n) + '%' : '–';
const times = x => ok(x) ? minus(x, 1) + digits(x, 1) + '×' : '–';
const tone = x => !ok(x) || Math.abs(x) < 0.005 ? 'flat' : x > 0 ? 'up' : 'down';
const move = (x, n = 2) => `<span class="num ${tone(x)}">${ok(x) ? pct(x / 100, n, true) : '–'}</span>`;
const MONTHS = { en: 'Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec'.split(' '), es: 'ene feb mar abr may jun jul ago sep oct nov dic'.split(' ') };
const WEEK = { en: 'Sun Mon Tue Wed Thu Fri Sat'.split(' '), es: 'dom lun mar mié jue vie sáb'.split(' ') };
const when = iso => { const [y, m, d] = iso.split('-').map(Number); return new Date(y, m - 1, d); };
const day = (d, year) => { d = typeof d === 'string' ? when(d) : d; return `${d.getDate()} ${MONTHS[lang][d.getMonth()]}${year ? ' ' + d.getFullYear() : ''}`; };
const today = () => { const d = new Date(); return new Date(d.getFullYear(), d.getMonth(), d.getDate()); };
const until = iso => Math.round((when(iso) - today()) / 864e5);
const soon = iso => { const n = until(iso); return n === 0 ? _('Today', 'Hoy') : n === 1 ? _('Tomorrow', 'Mañana') : (n > 0 && n < 7 ? WEEK[lang][when(iso).getDay()] + ' ' : '') + day(iso, n > 300); };
const clock = s => { const d = new Date(s * 1000); return `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`; };
const stamp = s => { const d = new Date(s * 1000); return (d.toDateString() === new Date().toDateString() ? '' : day(d) + ', ') + clock(s); };
/* the session a day's move belongs to: "today" only when that is true */
const sameDay = cur => D.last?.[cur] === iso(new Date()) || D.companies.some(c => c.at_ && c.cur === cur && iso(new Date(c.at_ * 1000)) === iso(new Date()));
const iso = d => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
const session = (...curs) => curs.every(sameDay) ? _('today', 'hoy') : curs.length > 1 || !D.last?.[curs[0]] ? _('last session', 'última sesión') : _('on ', 'el ') + day(D.last[curs[0]]);
const both = () => sameDay('EUR') && sameDay('USD');
const fold = s => s.normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase();

/* ── data ──────────────────────────────────────────────────────────────── */
let D = null, texts = {}, charts = null, C = new Map(), byId = new Map(), K = null, A = new Map(), assetOf = new Map();      // K: the markets file, A: its assets and their companies
async function load(name, fresh) {
  const here = document.getElementById('d-' + name);
  if (here) {
    const raw = Uint8Array.from(atob(here.textContent.trim()), c => c.charCodeAt(0));
    return JSON.parse(await new Response(new Blob([raw]).stream().pipeThrough(new DecompressionStream('gzip'))).text());
  }
  const r = await fetch(`data/${name}.json`, { cache: fresh ? 'no-cache' : 'default' });
  if (!r.ok) throw Error(name + ' ' + r.status);
  return r.json();
}
const slug = t => t.replace(/[^A-Za-z0-9]/g, '-');
function take(core) {
  const old = C;
  D = core; C = new Map(); byId = new Map();
  for (const c of core.companies) {
    const was = old.get(c.t);
    if (was?.at_ && was.at_ > core.built) Object.assign(c, { p: was.p, c: was.c, at_: was.at_ });   // a live price is newer than the file
    C.set(c.t, c); byId.set(slug(c.t), c.t);
  }
  for (const m of core.markets) m.mk = true;
  freshen();
}
const M = t => D.markets.find(m => m.t === t), X = t => C.get(t) || A.get(t) || M(t);
const marketsReady = async () => {
  if (K) return false;
  const k = await load('markets'); A = new Map(); assetOf = new Map();
  for (const x of k.items) { x.mk = x.as = true; x.p0_ = x.p; x.a0_ = x.at; x.b0_ = ok(x.c) && x.c > -99 ? x.p / (1 + x.c / 100) : NaN; A.set(x.t, x); assetOf.set(slug(x.t), x.t); }
  for (const list of Object.values(k.members)) for (const [t, n, p, c, cur] of list) if (!A.has(t)) A.set(t, { t, n, p, c, cur, k: 'part', mk: true });
  for (const x of A.values()) if (!assetOf.has(slug(x.t)) && cnbc(x.t)) assetOf.set(slug(x.t), x.t);
  for (const x of A.values()) { const now = C.get(x.t) || M(x.t); if (now?.at_ > (x.at || 0)) Object.assign(x, { p: now.p, c: now.c, at_: now.at_ }); }
  K = k; freshen(); askRates(); return true;
};
const said = async () => texts[lang] ??= await load('text-' + lang);
const drawn = async () => charts ??= await load('charts');
const NEWS = {};                                            // first letter → {ticker → [english, spanish] headlines about the company}
const shard = t => /^[A-Za-z0-9]/.test(t) ? t[0].toUpperCase() : '_';
const heard = async t => NEWS[shard(t)] ??= await load('news-' + shard(t)).catch(() => ({}));

/* ── the verdict, with the price of this moment (same rule as the app) ─── */
const gap = c => ok(c.fv, c.p) ? c.fv / c.p - 1 : NaN;
function verdict(c) {                                       // 0 cheap … 2 fair … 4 dear, -1 unknown
  const u = gap(c);
  if (!ok(u, c.sp)) return -1;
  const g = Math.log(Math.max(1 + u, 0.02)), s = g / Math.max(c.sp, 0.12);
  return g > 0.15 && s > 0.8 ? 0 : g > 0.08 && s > 0.35 ? 1 : g < -0.18 && s < -0.8 ? 4 : g < -0.09 && s < -0.35 ? 3 : 2;
}
const side = v => v < 0 ? '' : v < 2 ? 'cheap' : v > 2 ? 'dear' : '';
const since = (c, p) => p === 'day' ? (ok(c.c) ? c.c / 100 : NaN) : p === 'week' ? c.p / c.wk - 1 : p === 'month' ? c.p / c.mo - 1 : c.p / Math.max(c.yh, c.p) - 1;

/* ── the user's own list, kept on this phone only ──────────────────────── */
let mine = store.get('mine', {});                           // ticker → {n: shares, c: paid, lo, hi, note}
const keep = () => store.set('mine', mine);
function crossed(c) {
  const m = mine[c.t];
  return !m ? '' : ok(m.lo) && c.p <= m.lo ? _('Below your ', 'Por debajo de tus ') + money(m.lo, c.cur) : ok(m.hi) && c.p >= m.hi ? _('Above your ', 'Por encima de tus ') + money(m.hi, c.cur) : '';
}

/* ── small pieces; the ones marked data-l change with every price ──────── */
const LIVE = {
  px: c => c.as ? `${money(c.p, c.k === 'index' || c.k === 'fx' ? '' : c.cur, c.d)}${c.k === 'bond' ? '%' : ''}` : money(c.p, c.cur, c.mk && c.k !== 'part' ? (c.t === 'EURUSD=X' ? 4 : c.p < 1000 ? 2 : 0) : c.p < 1 ? 4 : 3),          // shares with three decimals
  ch: c => c.k === 'bond' ? `<span class="num ${tone(c.c)}">${ok(c.c) ? (c.c > 0.04 ? '+' : c.c < -0.04 ? '−' : '') + digits(c.c, 1) + NB + _('bp', 'p. b.') : '–'}</span>` : move(c.c),
  st: c => fresh(c), sh: c => fresh(c, true), chg: c => change(c), fa: c => facts(c.t), hl: c => { const f = F.get(c.t), n = c.d ?? (c.p < 1 ? 3 : 2); return ok(f?.h, f?.l) ? `<span>${digits(f.h, n)}</span><span>${digits(f.l, n)}</span><span>${ok(f.v) && f.v ? big(f.v) : '–'}</span>` : '<span>–</span><span>–</span><span>–</span>'; }, rg: c => range(c.l, c.h, c), ry: c => range(Math.min(c.yl ?? c.p, c.p), Math.max(c.yh ?? c.p, c.p), c),
  gp: c => pct(gap(c), 0, true),
  pl: c => pill(c), vb: c => bar(c), vB: c => bar(c, true), al: c => esc(crossed(c)),
  hv: c => { const m = mine[c.t]; return m && ok(m.n) ? money(m.n * c.p, c.cur) : ''; },
  af: c => beyond(c) ? `<i class="dot night"></i>${digits(c.xp, dec(c))} ${move((c.xp / c.p - 1) * 100)}` : '',
  aF: c => beyond(c) ? `<i class="dot night"></i>${c.xk === 'pre' ? _('Before the open', 'Antes de la apertura') : _('After the close', 'Después del cierre')} <b class="num">${money(c.xp, c.cur)}</b> ${move((c.xp / c.p - 1) * 100)} · ${stamp(c.xt)}` : '',
  vs: c => { const x = overSpot(c); return ok(x) ? `<span class="num ${tone(x)}">${pct(x / 100, 2, true)}</span>` : '–'; },
};
const dec = c => c.d ?? (c.p < 1 ? 4 : c.p < 5 ? 3 : 2);
/* trades before the open or after the close: the price of the session stays and this goes next to it */
const beyond = c => ok(c?.xp, c?.p) && c.xt > timeOf(c);          // xp, xt, xk: that price, its moment and which side of the session
const outer = c => beyond(c) ? [c.xp, c.xt] : [c.p, timeOf(c)];
/* a future against what it follows, in percent; not when its last trade is from before */
function overSpot(c) { const u = c.of && X(c.of); if (!u || !ok(u.p, c.p)) return NaN; const [p, at] = outer(u); return timeOf(c) < at - 2700 ? NaN : (c.p / p - 1) * 100; }
/* where a price comes from and how old it is: every asset says it */
const timeOf = x => x.at_ || (x.mk && x.at) || 0;
function fresh(c, short) {
  const now = Date.now() / 1000;
  if (c.how === 'close' && now - c.at_ < 16 * 3600) return `<i class="dot shut"></i>${short ? stamp(c.at_) : _(`Official close, ${stamp(c.at_)}`, `Cierre oficial, ${stamp(c.at_)}`)}`;
  if (twin(c.t) && c.at_ && now - c.at_ < 1800 && madrid(now)[1] >= 1050 && madrid(now)[1] < 1075)
    return `<i class="dot calc"></i>${short ? _('Closing auction', 'Subasta de cierre') : _('Closing auction at 17:35. The exchange gives the official close free 15 minutes later, about 17:50', 'Subasta de cierre a las 17:35. La bolsa da el cierre oficial gratis 15 minutos después, hacia las 17:50')}`;
  const at = timeOf(c), age = Date.now() / 1000 - at, late = c.at_ ? c.how === 'late' ? c.lt || 15 : 0 : c.lt;
  const open = c.at_ ? age < (late + 5) * 60 : false, calc = open && c.how === 'calc';
  const dot = `<i class="dot${open ? calc ? ' calc' : late ? ' late' : ' on' : at && age > (late + 20) * 60 ? ' shut' : ''}"></i>`;
  if (short) return dot + (at ? stamp(at) : D.last?.[c.cur] ? day(D.last[c.cur]) : '');
  return dot + (open ? calc ? c.of && !K?.via?.[c.t] ? c.of[0] === '^' ? _('Worked out to the second from what its index does', 'Calculado al segundo con lo que hace su índice') : _('Worked out to the second from what its share does', 'Calculado al segundo con lo que hace su acción') : K?.via?.[c.t] ? _('Worked out to the second from a price that moves with it', 'Calculado al segundo con un precio que se mueve igual') : _('Worked out to the second from its companies', 'Calculado al segundo con sus empresas') : late ? _(`The exchange delivers it ${late} minutes late`, `La bolsa lo entrega con ${late} minutos de retraso`) : _('Live', 'En directo') : at && age > (late + 20) * 60 ? _('Closed', 'Cerrado') : _('Last price', 'Último precio')) + (at ? `. ${stamp(at)}` : '');
}
function change(c) {                                          // +0,18 (+1,82%)
  if (c.k === 'bond') return LIVE.ch(c);
  if (!ok(c.c, c.p)) return '<span class="flat">–</span>';
  const x = c.p - c.p / (1 + c.c / 100), n = c.d ?? (c.p < 1 ? 4 : c.p < 10000 ? 2 : 0);
  return `<span class="num ${tone(c.c)}">${x > 0 && Number(x.toFixed(n)) ? '+' : minus(x, n)}${digits(x, n)} (${pct(c.c / 100, 2, true)})</span>`;
}
function range(lo, hi, c) {
  if (!ok(lo, hi, c.p) || hi <= lo) return '–';
  return `<span class="ra"><em>${digits(lo, c.d ?? 2)}</em><u><i style="left:${Math.max(0, Math.min(100, (c.p - lo) / (hi - lo) * 100)).toFixed(1)}%"></i></u><em>${digits(hi, c.d ?? 2)}</em></span>`;
}
const live = (kind, c, tag = 'span', cls = '') => `<${tag} data-l="${kind}" data-t="${esc(c.t)}"${cls ? ` class="${cls}"` : ''}>${LIVE[kind](c)}</${tag}>`;
function pill(c) {
  const v = verdict(c);
  return `<span class="pl ${c.cf === 'L' ? 'weak' : side(v)}">${esc(v < 0 ? _('Not enough data', 'Datos insuficientes') : tx(D.verdicts[v]))}</span>`;
}
function bar(c, large) {
  if (!ok(c.p, c.lo, c.fv, c.hi)) return '<span class="s">–</span>';
  let lo = Math.log(Math.min(c.p, c.lo)), hi = Math.log(Math.max(c.p, c.hi)); const pad = Math.max((hi - lo) * .08, .02); lo -= pad; hi += pad;
  const at = v => (Math.log(v) - lo) / (hi - lo) * 100, x = v => at(v).toFixed(1) + '%';
  const tag = (v, text, where) => `<span class="${where}${at(v) < 18 ? ' l' : at(v) > 82 ? ' r' : ''}" style="left:${x(v)}">${text} <b>${money(v, c.cur)}</b></span>`;
  let tags = '';
  if (large) {
    tags = tag(c.p, _('Price', 'Precio'), 'ov') + tag(c.fv, _('Fair value', 'Valor razonable'), 'un');
  }
  return `<span class="vb${large ? ' big' : ''} ${side(verdict(c))}" role="img" aria-label="${esc(`${_('Price', 'Precio')} ${money(c.p, c.cur)}, ${_('fair value', 'valor razonable')} ${money(c.fv, c.cur)}`)}"><i class="tr"></i><i class="rg" style="left:${x(c.lo)};width:${(at(c.hi) - at(c.lo)).toFixed(1)}%"></i><i class="fr" style="left:${x(c.fv)}"></i><i class="at" style="left:${x(c.p)}"></i>${tags}</span>`;
}
function row(c, o = {}) {
  return `<a class="rw${o.n ? ' n' : ''}${o.cls ? ' ' + o.cls : ''}" href="#c-${slug(c.t)}">${o.n ? `<span class="rk">${o.n}</span>` : ''}<span class="nm"><b>${esc(c.n)}</b><span class="s">${esc(c.t)} · ${esc(o.sub ?? tx(D.sectors[c.s]))}</span></span>`
    + `<span class="pr">${o.right ?? live('px', c, 'b', 'num') + live('ch', c)}</span>`
    + (o.slim ? '' : `<span class="ex">${live('vb', c, 'span', 'vbx')}${live('gp', c, 'b', 'num')}${live('pl', c)}</span>`)
    + (o.why ? `<span class="wy">${esc(o.why)}</span>` : '') + '</a>';
}
const list = (cs, f = c => row(c)) => cs.length ? `<div class="ls">${cs.map(f).join('')}</div>` : `<p class="s">${_('Nothing here right now.', 'Ahora mismo no hay nada aquí.')}</p>`;
const reading = r => !r ? '' : `<div class="rd ${esc(r.t)}"><h3><span>${esc(tx(r.h))}</span></h3>${r.p.length ? `<ul>${r.p.map(p => `<li>${esc(tx(p))}</li>`).join('')}</ul>` : ''}</div>`;
const points = (items, cls = '') => `<ul class="pt ${cls}">${items.map(i => `<li><span>${esc(tx(i))}</span></li>`).join('')}</ul>`;
const block = (title, body, more = '') => `<section>${title ? `<div class="hd"><h2>${esc(title)}</h2>${more}</div>` : ''}${body}</section>`;
const chips = (items, on, act, cls = '') => `<div class="ch ${cls}">${items.map(([k, n]) => `<button data-do="${act}" data-v="${esc(k)}" aria-pressed="${k === on}">${esc(n)}</button>`).join('')}</div>`;
const seg = (items, on, act) => `<div class="sg">${items.map(([k, n]) => `<button data-do="${act}" data-v="${esc(k)}" aria-pressed="${k === on}">${esc(n)}</button>`).join('')}</div>`;
const news = items => !items?.length ? '' : `<ul class="hl">${items.map(([title, link, source, at, kind]) => `<li><a href="${/^https?:/.test(link) ? esc(link) : '#'}" target="_blank" rel="noopener noreferrer">${esc(title)}</a><span class="s">${[kind ? `<b>${esc(kind)}</b>` : '', at ? (Date.now() / 1000 - at < 86400 ? stamp(at) : day(new Date(at * 1000))) : '', esc(source)].filter(Boolean).join(' · ')}</span></li>`).join('')}</ul>`;
// Every theme's headlines in one list, newest first, each story once.
const allNews = (themes, count = 60) => {
  const seen = new Set(), out = [];
  for (const n of themes.flatMap(t => (t[lang] || []).map(([title, link, source, at]) => [title, link, source, at, tx(t.title)])).sort((a, b) => (b[3] || 0) - (a[3] || 0))) {
    const key = n[0].toLowerCase().replace(/[^a-z0-9áéíóúñü]+/g, ' ').trim().slice(0, 60);
    if (seen.has(n[1]) || seen.has(key)) continue;
    seen.add(n[1]); seen.add(key); out.push(n);
  }
  return out.slice(0, count);
};
const ICON = {
  home: '<path d="M4 11l8-7 8 7v9h-5v-6H9v6H4z"/>', all: '<path d="M4 6h16M4 12h16M4 18h10"/>', ideas: '<path d="M5 20v-6h4v6M10 20V5h4v15M15 20v-9h4v9"/>',
  world: '<circle cx="12" cy="12" r="8.5"/><path d="M3.5 12h17M12 3.5c5 5 5 12 0 17M12 3.5c-5 5-5 12 0 17"/>', star: '<path d="M12 4l2.5 5.2 5.6.7-4.1 3.9 1 5.6-5-2.7-5 2.7 1-5.6L3.900 9.900l5.600-.7z"/>',
  up: '<path d="M12 19V5M6 11l6-6 6 6"/>', down: '<path d="M12 5v14M6 13l6 6 6-6"/>', grip: '<path d="M5 8h14M5 12h14M5 16h14"/>',
  markets: '<path d="M4 19h16M6 15l4-5 3.500 3L19 6M19 6h-4M19 6v4"/>', back: '<path d="M15 5l-7 7 7 7"/>', find: '<circle cx="11" cy="11" r="6.500"/><path d="M16 16l4.500 4.500"/>', more: '<circle cx="12" cy="12" r="8.500"/><path d="M12 11v5M12 7.800v.1"/>', edit: '<path d="M4 20h4L19 9l-4-4L4 16z"/>' };
const icon = k => `<svg class="i" viewBox="0 0 24 24" aria-hidden="true">${ICON[k]}</svg>`;

/* ── what is on screen ─────────────────────────────────────────────────── */
const S = { scope: store.get('scope', 'all'), period: 'day', dir: 'up', q: '', view: 'any', sector: 'any', sort: 'gap', shown: 40, rank: 'long', short: 'best', fall: 'week', range: '1y', tab: 'sum', mk: 'index', face: store.get('face', 'an'), mv: store.get('mv', 'q'), order: store.get('order', 'own'), days: '^IBEX', theme: 'all', cal: 'ne', res: 'q', fig: 'sales', arr: false, irs: '5y', irb: '10y', iry: 0 };
const SCOPES = () => [['all', _('All', 'Todos')], ['ibex', 'IBEX 35'], ['sp', 'S&P 500'], ['ndx', 'Nasdaq-100']];
const BIT = { all: 0, ibex: 1, sp: 2, ndx: 4 };
const inScope = c => !BIT[S.scope] || (c.x & BIT[S.scope]);
const pool = () => [...C.values()].filter(inScope);
const pick = ts => ts.map(t => C.get(t)).filter(c => c && inScope(c));
const route = () => { let h = location.hash.slice(1) || 'today'; try { h = decodeURIComponent(h); } catch { h = 'today'; } const [a, b, ...r] = h.split('-'); return a === 'c' ? ['c', byId.get([b, ...r].join('-'))] : a === 'm' ? ['m', [b, ...r].join('-')] : [a, b, r.join('-')]; };

/* ── interest rates: the Today block and the Rates tab of Markets ── */
const MONTH_NAMES = { en: 'January February March April May June July August September October November December'.split(' '), es: 'enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre diciembre'.split(' ') };
const monthName = m => { const [y, k] = m.split('-').map(Number); return _(`${MONTH_NAMES.en[k - 1]} ${y}`, `${MONTH_NAMES.es[k - 1]} de ${y}`); };
const rt = (x, n = 2) => ok(x) ? digits(x, n) + '%' : '–';
const pts = (x, n = 2) => !ok(x) ? '–' : Math.abs(x) < .5 * 10 ** -n ? '0' : (x > 0 ? '+' : '−') + digits(Math.abs(x), n);
const sinceText = s => !s ? '–' : s.length === 7 ? monthName(s) : day(s, true);
const bankRate = b => ok(b.lo, b.hi) ? `${digits(b.lo, 2)}–${digits(b.hi, 2)}%` : rt(b.r);
const payment = (a, years, r) => { const n = Math.round(years * 12), i = r / 1200; return !(n > 0) ? NaN : Math.abs(i) < 1e-12 ? a / n : a * i / (1 - (1 + i) ** -n); };
const monthsBack = (m, n) => { let [y, k] = m.split('-').map(Number); k -= n; while (k <= 0) { y--; k += 12; } return `${y}-${String(k).padStart(2, '0')}`; };
const monthValue = (ms, m) => ms.find(x => x[0] === m)?.[1];
const bankName = k => ({ XM: _('ECB, deposit rate', 'BCE, facilidad de depósito'), US: _('Fed, target range', 'Fed, rango objetivo'), GB: _('Bank of England', 'Banco de Inglaterra'), JP: _('Bank of Japan', 'Banco de Japón') })[k];
function review(ms, ex) {                                       // what the latest monthly euribor does to the example mortgage
  const cur = ms.at(-1); if (!cur) return '';
  const pay = payment(ex[0], ex[1], cur[1] + ex[2]), said = [];
  for (const [back, en, es] of [[12, 'at the yearly review', 'en la revisión anual'], [6, 'at the half-yearly one', 'en la semestral']]) {
    const then = monthValue(ms, monthsBack(cur[0], back)); if (!ok(then)) continue;
    const d = pay - payment(ex[0], ex[1], then + ex[2]);
    said.push(Math.abs(d) < .5 ? _(`${en} it stays the same`, `${es} se queda igual`) : _(`${en} it ${d > 0 ? 'rises' : 'falls'} ${digits(Math.abs(d), 0)} €`, `${es} ${d > 0 ? 'sube' : 'baja'} ${digits(Math.abs(d), 0)} €`));
  }
  return _(`A mortgage of ${digits(ex[0], 0)} € over ${ex[1]} years at euribor + ${digits(ex[2], 2)} pays ${digits(pay, 0)} € a month`, `Una hipoteca de ${digits(ex[0], 0)} € a ${ex[1]} años con Euríbor + ${digits(ex[2], 2)} paga ${digits(pay, 0)} € al mes`)
    + (said.length ? _(`: ${said.join(' and ')} a month.`, `: ${said.join(' y ')} al mes.`) : '.');
}
const irRow = (name, sub, value, right) => `<div class="rw"><span class="nm"><b>${esc(name)}</b>${sub ? `<span class="s">${sub}</span>` : ''}</span><span class="pr"><b class="num">${value}</b>${right ? `<span class="s">${right}</span>` : ''}</span></div>`;
function bankLine(b, name) {
  const sub = b.nx ? _(`To ${rt(b.nx[1])} from ${day(b.nx[0])}`, `Pasa al ${rt(b.nx[1])} el ${day(b.nx[0])}`) : _(`Since ${sinceText(b.s)}`, `Desde el ${sinceText(b.s)}`);
  return irRow(name, sub, bankRate(b), ok(b.w) ? pts(b.r - b.w) : '');
}
/* The official euribor and €STR of the day before, which the phone reads itself: the analysis may be hours older.
   Today's euribor comes with the analysis, as one site publishes it; until then there is a link to it. */
const FRESH = { eur: [], estr: [] }, askedRates = { eur: 0, estr: 0 }, TERM_KEYS = ['eur1m', 'eur3m', 'eur6m', 'eur12m'];
const isoOf = d => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
const daysBefore = (iso, n) => { const d = when(iso); d.setDate(d.getDate() - n); return isoOf(d); };
const workday = iso => { do iso = daysBefore(iso, 1); while (when(iso).getDay() % 6 === 0); return iso; };             // the working day before
function freshen() {                                         // adds the days the files do not have yet
  const r = D?.ir, R = K?.rates;
  const average = (ms, rows) => { const ym = rows.at(-1)[0].slice(0, 7), mean = Math.round(rows.reduce((s, x) => s + x[1], 0) / rows.length * 1e3) / 1e3, last = ms.at(-1);
    if (last?.[0] === ym) { last[1] = mean; last[2] = 1; } else { if (last) last[2] = 0; ms.push([ym, mean, 1]); } return rows.length; };
  const moved = (m, rows, i, x) => { if (!m || !ok(x[i]) || x[0] < m.on) return;
    const upTo = at => rows.filter(y => y[0] <= at && ok(y[i])).at(-1)?.[i], than = (at, or) => { const was = upTo(at); return ok(was) ? x[i] - was : or; };
    m.d = than(daysBefore(x[0], 1), x[i] - m.v); m.v = x[i]; m.on = x[0]; m.m = than(daysBefore(x[0], 30), m.m); m.y = than(daysBefore(x[0], 365), m.y); };
  if (r?.e12 && r.mo) for (const x of FRESH.eur) {
    const same = !!r.press?.by && x[0] === r.press.on; if (!ok(x[4]) || x[0] <= r.e12[2] && !same) continue;      // the official figure of a day the press gave takes its place
    r.e12 = [x[4], x[4] - (same ? r.e12[0] - r.e12[1] : r.e12[0]), x[0], 3];
    if (r.press && x[0] === r.press.on && Math.abs(x[4] - r.press.v) > 5e-4) r.fixed = { on: x[0], was: r.press.v, v: x[4] };
    if (r.press && x[0] >= r.press.on) r.press = null;
    r.mo = [...r.mo.filter(y => y[0].slice(0, 7) === x[0].slice(0, 7) && y[0] !== x[0]), [x[0], x[4]]]; r.days = average(r.months, r.mo);
  }
  if (R?.dd?.length) for (const x of FRESH.eur) {
    const at = R.dd.at(-1)[0], same = !!R.press?.by && x[0] === R.press.on; if (!ok(x[4]) || x[0] <= at && !same) continue;
    if (!same || R.dd.at(-1)[4] !== x[4]) R.written ??= at;
    if (same) { R.dd.pop(); R.daily.pop(); } if (R.press && x[0] >= R.press.on) R.press = null;
    R.dd.push(x); TERM_KEYS.forEach((k, i) => moved(R.money.find(m => m.k === k), R.dd, i + 1, x)); R.daily.push([x[0], x[4]]);
    R.days = average(R.months, R.dd.filter(y => y[0].slice(0, 7) === x[0].slice(0, 7) && ok(y[4])).map(y => [y[0], y[4]]));
  }
  if (R?.es?.length) for (const x of FRESH.estr) if (x[0] > R.es.at(-1)[0]) { R.es.push(x); moved(R.money.find(m => m.k === 'estr'), R.es, 1, x); }
}
function askRates() {
  if (!D?.ir?.e12 || document.hidden) return;
  const now = Date.now(), [, minute, today] = madrid(now / 1e3), due = workday(today), es = K?.rates?.es?.at(-1)?.[0]; if (when(today).getDay() % 6 === 0) return;
  const landed = () => { freshen(); const seen = ratesSeen(); if (seen !== S.irseen && (route()[0] === 'today' || route()[0] === 'markets' && S.mk === 'rate') && !$('#box').open && !document.activeElement?.matches?.('input, select, textarea')) render(true); };
  const official = D.ir.press?.by ? daysBefore(D.ir.press.on, 1) : D.ir.e12[2];
  if (official < due && minute >= 540 && now - askedRates.eur > 6e5) { askedRates.eur = now; fetch('https://www.suomenpankki.fi/api/interestrates/euribor', { cache: 'no-store' }).then(x => x.json()).then(b => {
    const rows = new Map(); ['euribor1kk', 'euribor3kk', 'euribor6kk', 'euribor12kk'].forEach((k, i) => { for (const p of b[k] || []) if (ok(p.value)) { if (!rows.has(p.date)) rows.set(p.date, [p.date, null, null, null, null]); rows.get(p.date)[i + 1] = p.value; } });
    FRESH.eur = [...rows.values()].sort((a, b) => a[0] < b[0] ? -1 : 1); landed(); }).catch(() => {}); }
  if (es && es < due && minute >= 480 && now - askedRates.estr > 6e5) { askedRates.estr = now; fetch('https://data-api.ecb.europa.eu/service/data/EST/B.EU000A2X2A25.WT?lastNObservations=10&format=csvdata&detail=dataonly', { cache: 'no-store' }).then(x => x.text()).then(t => {
    FRESH.estr = t.trim().split(/\r?\n/).slice(1).map(l => l.split(',').slice(-2)).map(([d, v]) => [d, Number(v)]).filter(x => /^\d{4}-\d\d-\d\d$/.test(x[0]) && ok(x[1])); landed(); }).catch(() => {}); }
  if (S.irseen !== undefined) landed();
}
const missing = () => { const [, minute, today] = madrid(Date.now() / 1e3); return when(today).getDay() % 6 && minute >= 660 && D.ir?.e12 && (D.ir.press?.on || D.ir.e12[2]) < today ? today : ''; };
const ratesSeen = () => [D.ir?.e12?.[2], K?.rates?.es?.at(-1)?.[0], D.ir?.press?.on, D.ir?.press?.by, missing()].join();
const starred = on => D.ir?.press?.by && D.ir.press.on === on ? ' *' : '';                                          // two outlets agree, not official yet
const dueWord = () => { const [y, m, d] = D.ir.press.due.split('-').map(Number), at = new Date(y, m - 1, d), left = Math.round((at - when(madrid(Date.now() / 1e3)[2])) / 864e5);
  return left <= 0 ? _('today', 'hoy') : left === 1 ? _('tomorrow', 'mañana') : at.toLocaleDateString(lang === 'es' ? 'es-ES' : 'en-GB', { weekday: 'long' }); };
const doubtful = () => D.ir?.press && !D.ir.press.by ? D.ir.press : null;
const pressNote = () => { const p = D.ir?.press, f = D.ir?.fixed, line = x => `<p class="s" style="margin-top:.6rem">${x}</p>`, link = p && `<a href="${esc(p.url)}" target="_blank" rel="noopener noreferrer">${esc(p.src)}</a>`;
  return (!p ? '' : line(p.by ? _(`* Euribor of ${day(p.on)}: ${link} and ${esc(p.by)} give the same figure. The official one takes its place the next working day at about 10:00.`, `* Euríbor del ${day(p.on)}: ${link} y ${esc(p.by)} dan la misma cifra. El oficial lo sustituye al día hábil siguiente hacia las 10:00.`)
    : _(`<b>Not confirmed yet:</b> only ${link} gives the euribor of ${day(p.on)}. Do not rely on it until another outlet gives the same figure.`, `<b>Todavía sin confirmar:</b> solo ${link} da el euríbor del ${day(p.on)}. No te fíes de él hasta que otro medio dé la misma cifra.`)))
    + (!f ? '' : line(`<b>${_(`Correction: the euribor of ${day(f.on)} was given here as ${digits(f.was, 3)}% and the official one is ${digits(f.v, 3)}%.`, `Corrección: el euríbor del ${day(f.on)} salió aquí como ${digits(f.was, 3)}% y el oficial es ${digits(f.v, 3)}%.`)}</b>`)); };
const todayLink = () => { const d = missing(); return d ? `<a class="bt wide" href="https://www.euribor.com.es/dia/${d}/" target="_blank" rel="noopener noreferrer">${_(`See the euribor of today, ${day(d)}`, `Ver el euríbor de hoy, ${day(d)}`)} ↗</a>` : ''; };
setInterval(askRates, 6e4);

function ratesToday() {
  const r = D.ir; if (!r || !(r.months?.length || r.e12)) return '';
  const ms = r.months || [], cur = ms.at(-1), prev = ms.at(-2), banks = new Map((r.banks || []).map(b => [b.k, b]));
  let rows = ''; S.irseen = ratesSeen(); const q = doubtful();
  if (q) rows += irRow(_(`Euribor of ${day(q.on)}, 12 months`, `Euríbor del ${day(q.on)}, 12 meses`), `<b style="display:inline">${_('NOT CONFIRMED', 'SIN CONFIRMAR')}</b>`, rt(q.v, 3), `${pts(q.d, 3)} ${_('on', 'frente al')} ${day(q.from)}`);
  if (r.e12) { const p = r.e12[3] || 2; rows += irRow(_('Daily euribor, 12 months', 'Euríbor diario, 12 meses'), day(r.e12[2]) + starred(r.e12[2]), rt(r.e12[0], p), `${pts(r.e12[1], p)} ${_('on the day', 'en el día')}`); }
  if (cur) rows += irRow(_(`Euribor, ${MONTH_NAMES.en[Number(cur[0].slice(5)) - 1]} average`, `Euríbor, media de ${MONTH_NAMES.es[Number(cur[0].slice(5)) - 1]}`), cur[2] ? _(`So far: ${r.days} days`, `Provisional: ${r.days} días`) : _('Final', 'Definitiva'), rt(cur[1], 3), prev ? `${pts(cur[1] - prev[1], 3)} ${_('on', 'frente a')} ${MONTHS[lang][Number(prev[0].slice(5)) - 1]}` : '');
  for (const k of ['XM', 'US', 'GB', 'JP']) if (banks.has(k)) rows += bankLine(banks.get(k), bankName(k));
  return block(_('Interest rates', 'Tipos de interés'), `<div class="ls">${rows}</div>${pressNote()}${todayLink()}${ms.length > 12 ? `<p class="s" style="margin-top:.6rem">${esc(review(ms, r.ex))}</p>` : ''}`, `<a href="#markets-rate">${_('All', 'Ver todos')}</a>`);
}
function ratesTab() {
  const R = K.rates;
  if (!R || !(R.money?.length || R.banks?.length)) return `<p class="s">${_('The interest rates did not arrive when the analysis was made. They will be back with the next one.', 'Los tipos de interés no llegaron al hacer el análisis. Volverán con el siguiente.')}</p>`;
  const money = new Map(R.money.map(m => [m.k, m])), ms = R.months, cur = ms.at(-1), prev = ms.at(-2), banks = new Map(R.banks.map(b => [b.k, b]));
  const fig = (label, value, note) => `<div><span>${esc(label)}</span><b class="num">${value}</b>${note ? `<i>${note}</i>` : ''}</div>`;
  let figs = ''; S.irseen = ratesSeen(); const q = doubtful();
  if (q) figs += fig(_(`Euribor of ${day(q.on)}, NOT CONFIRMED`, `Euríbor del ${day(q.on)}, SIN CONFIRMAR`), rt(q.v, 3), `${pts(q.d, 3)} ${_('on', 'frente al')} ${day(q.from)}`);
  const e12 = money.get('eur12m');
  if (e12) figs += fig(_('Daily euribor, 12 months', 'Euríbor diario, 12 meses'), rt(e12.v, e12.p || 2), `${day(e12.on)}${starred(e12.on)} · ${pts(e12.d, e12.p || 2)}`);
  if (cur) figs += fig(_(`Average of ${MONTHS[lang][Number(cur[0].slice(5)) - 1]}`, `Media de ${MONTH_NAMES.es[Number(cur[0].slice(5)) - 1]}`) + (cur[2] ? ' *' : ''), rt(cur[1], 3), prev ? `${pts(cur[1] - prev[1], 3)} ${_('on the month before', 'frente al mes anterior')}` : '');
  for (const k of ['XM', 'US']) { const b = banks.get(k); if (b) figs += fig(bankName(k), bankRate(b), b.nx ? _(`To ${rt(b.nx[1])} on ${day(b.nx[0])}`, `Al ${rt(b.nx[1])} el ${day(b.nx[0])}`) : _(`Since ${sinceText(b.s)}`, `Desde el ${sinceText(b.s)}`)); }
  const terms = ['eur1m', 'eur3m', 'eur6m', 'eur12m'].map(k => money.get(k)).filter(Boolean);
  const newest = terms.reduce((a, m) => m.on > a ? m.on : a, ''), dp = m => m.p || 2;
  const termTable = `<div class="tbl"><table class="rt"><tr><th>${_('Term', 'Plazo')}</th><th class="r">${newest ? day(newest) + starred(newest) : _('Latest', 'Último')}</th><th class="r">${_('Day', 'Día')}</th><th class="r">${_('Month', 'Mes')}</th><th class="r">${_('Year', 'Año')}</th></tr>`
    + terms.map(m => `<tr><td>${esc(tx(m.n).replace(/^Eur[ií]bor (a )?/, ''))}${m.on < newest ? ` <span class="s">${day(m.on)}</span>` : ''}</td><td class="r num"><b>${rt(m.v, dp(m))}</b></td><td class="r num">${pts(m.d, dp(m))}</td><td class="r num">${pts(m.m, dp(m))}</td><td class="r num">${pts(m.y, dp(m))}</td></tr>`).join('') + '</table></div>';
  const years = [...new Set(ms.map(m => Number(m[0].slice(0, 4))))].reverse(); if (!years.includes(S.iry)) S.iry = years[0];
  const inYear = ms.filter(m => Number(m[0].slice(0, 4)) === S.iry);
  const monthTable = `<div class="tbl"><table class="rt"><tr><th>${_('Month', 'Mes')}</th><th class="r">${_('Average', 'Media')}</th><th class="r">${_('A year before', 'Un año antes')}</th><th class="r">${_('Change', 'Cambio')}</th></tr>`
    + inYear.map(m => { const then = monthValue(ms, monthsBack(m[0], 12)); return `<tr><td>${esc(MONTH_NAMES[lang][Number(m[0].slice(5)) - 1])}${m[2] ? ' *' : ''}</td><td class="r num"><b>${rt(m[1], 3)}</b></td><td class="r num">${rt(then, 3)}</td><td class="r num">${ok(then) ? pts(m[1] - then, 3) : '–'}</td></tr>`; }).join('') + '</table></div>';
  const groups = (rows, key, draw) => [...rows.reduce((m, x) => m.set(tx(x[key]), [...(m.get(tx(x[key])) || []), x]), new Map())].map(([g, xs]) => `<h3 class="ig">${esc(g)}</h3><div class="ls">${xs.map(draw).join('')}</div>`).join('');
  const moneyRows = groups(R.money, 'g', m => irRow(tx(m.n), `${tx(m.a) ? esc(tx(m.a)) + ' ' : ''}${day(m.on)}`, rt(m.v, m.p || (Math.abs(m.v * 100 - Math.round(m.v * 100)) > 1e-6 ? 3 : 2)), `${pts(m.m, Math.min(m.p || 2, 3))} ${_('in a month', 'en un mes')}`));
  const bankRows = groups(R.banks, 'g', b => irRow(`${FLAG(b.f)} ${tx(b.n)}`.trim(), `${esc(tx(b.c))} · ${b.nx ? _(`to ${rt(b.nx[1])} on ${day(b.nx[0])}`, `al ${rt(b.nx[1])} el ${day(b.nx[0])}`) : b.mt ? _(`next decision ${day(b.mt)}`, `próxima decisión ${day(b.mt)}`) : _(`since ${sinceText(b.s)}`, `desde ${sinceText(b.s)}`)}`, bankRate(b), ok(b.w) ? `${pts(b.r - b.w)} ${_('last change', 'último cambio')}` : ''));
  const spans = [['1y', _('1 year', '1 año')], ['5y', _('5 years', '5 años')], ['10y', _('10 years', '10 años')], ['all', _('Since 1999', 'Desde 1999')]];
  return `<section><div class="fg">${figs}</div>${cur?.[2] ? `<p class="s" style="margin-top:.6rem">* ${_(`So far: the average of the ${R.days} days published this month.`, `Provisional: la media de los ${R.days} días publicados este mes.`)}</p>` : ''}${pressNote()}${todayLink()}</section>`
    + block(_('Euribor', 'Euríbor'), seg(spans, S.irs, 'irs') + `<div class="cv" data-rc="eur"></div>` + termTable + `<p class="s" style="margin-top:.4rem">${newest ? _(`Each day's euribor is fixed at 11:00. The 12-month one appears that same day, once two sources agree; those of 1, 3 and 6 months, the next working day at about 10:00. Changes in percentage points.`, `El euríbor de cada día se fija a las 11:00. El de 12 meses sale ese mismo día, cuando dos fuentes coinciden; los de 1, 3 y 6 meses, al día hábil siguiente hacia las 10:00. Variaciones en puntos porcentuales.`) : _('Changes in percentage points.', 'Variaciones en puntos porcentuales.')}</p>`)
    + block(_('Euribor day by day', 'Euríbor día a día'), dayTable(R))
    + block(_('€STR day by day', '€STR día a día'), estrTable(R))
    + block(_('What it means for mortgages', 'Qué supone para las hipotecas'), reading(R.note) + (R.written ? `<p class="s" style="margin-top:.4rem">${_(`Written with the figures up to ${day(R.written)}.`, `Escrito con los datos hasta el ${day(R.written)}.`)}</p>` : ''))
    + block(_('Month by month, 12 months', 'Mes a mes, a 12 meses'), chips(years.slice(0, 10).map(y => [y, String(y)]), S.iry, 'iry', 'small') + monthTable)
    + block(_('Mortgage calculator', 'Simulador de hipoteca'), mortgage(R))
    + block(_('Money markets', 'Mercado interbancario'), moneyRows)
    + block(_('Central banks of the world', 'Bancos centrales del mundo'), reading(R.world) + bankRows)
    + block(_('Official rates over time', 'Tipos oficiales en el tiempo'), seg([['5y', _('5 years', '5 años')], ['10y', _('10 years', '10 años')], ['all', _('Since 2005', 'Desde 2005')]], S.irb, 'irb') + `<div class="cv" data-rc="banks"></div><p class="s">${_('United States: the middle of the Fed\'s range. Euro area: the ECB\'s deposit facility.', 'Estados Unidos: el centro del rango de la Fed. Zona euro: la facilidad de depósito del BCE.')}</p>`)
    + `<p class="s" style="margin-top:1rem">${esc(tx(R.src))}</p>`;
}
function dayTable(R) {                                          // every euribor of a month at its five terms
  const dd = R.dd || []; if (!dd.length) return `<p class="s">${_('No daily figures this time.', 'Esta vez no llegaron las cifras diarias.')}</p>`;
  const months = [...new Set(dd.map(r => r[0].slice(0, 7)))].sort().reverse(); if (!months.includes(S.ird)) S.ird = months[0];
  const label = m => MONTHS[lang][Number(m.slice(5)) - 1] + (m.slice(0, 4) !== months[0].slice(0, 4) ? ' ' + m.slice(0, 4) : '');
  const rows = dd.filter(r => r[0].startsWith(S.ird)).reverse(), cell = (v, on) => ok(v) ? digits(v, 3) : on && starred(on) ? `<span class="s">${dueWord()}</span>` : '–';
  const avg = i => { const xs = rows.map(r => r[i]).filter(x => ok(x)); return xs.length ? xs.reduce((a, b) => a + b, 0) / xs.length : NaN; };
  const running = S.ird === months[0] && R.months.at(-1)?.[2];
  return chips(months.map(m => [m, label(m)]), S.ird, 'ird', 'small')
    + `<div class="tbl"><table class="rt dd"><tr><th>${_('Day', 'Día')}</th>${[_('1 m', '1 mes'), _('3 m', '3 meses'), _('6 m', '6 meses'), _('12 m', '12 meses')].map(h => `<th class="r">${h}</th>`).join('')}</tr>`
    + rows.map(r => `<tr><td>${day(r[0])}${starred(r[0])}</td>${r.slice(1, 5).map((v, i) => `<td class="r num">${i === 3 ? `<b>${cell(v)}</b>` : cell(v, r[0])}</td>`).join('')}</tr>`).join('')
    + `<tr class="av"><td><b>${_('Average', 'Media')}</b></td>${[1, 2, 3, 4].map(i => `<td class="r num"><b>${cell(avg(i))}</b></td>`).join('')}</tr></table></div>`
    + `<p class="s" style="margin-top:.4rem">${_(`In percent. ${rows.length} ${running ? 'days published so far' : 'working days'}. The 12-month average is the one mortgages use.`, `En porcentaje. ${rows.length} ${running ? 'días publicados hasta ahora' : 'días hábiles'}. La media a 12 meses es la que usan las hipotecas.`)}</p>`;
}
function estrTable(R) {                                         // the €STR of every day of a month
  const es = R.es || []; if (!es.length) return `<p class="s">${_('No daily figures this time.', 'Esta vez no llegaron las cifras diarias.')}</p>`;
  const months = [...new Set(es.map(r => r[0].slice(0, 7)))].sort().reverse(); if (!months.includes(S.ire)) S.ire = months[0];
  const label = m => MONTHS[lang][Number(m.slice(5)) - 1] + (m.slice(0, 4) !== months[0].slice(0, 4) ? ' ' + m.slice(0, 4) : '');
  const rows = es.map((r, i) => [r[0], r[1], i ? r[1] - es[i - 1][1] : NaN]).filter(r => r[0].startsWith(S.ire)).reverse();
  const mean = rows.reduce((s, r) => s + r[1], 0) / rows.length;
  return chips(months.map(m => [m, label(m)]), S.ire, 'ire', 'small')
    + `<div class="tbl"><table class="rt dd"><tr><th>${_('Day', 'Día')}</th><th class="r">€STR</th><th class="r">${_('Change', 'Cambio')}</th></tr>`
    + rows.map(r => `<tr><td>${day(r[0])}</td><td class="r num"><b>${digits(r[1], 3)}%</b></td><td class="r num">${pts(r[2], 3)}</td></tr>`).join('')
    + `<tr class="av"><td><b>${_('Average', 'Media')}</b></td><td class="r num"><b>${digits(mean, 3)}%</b></td><td></td></tr></table></div>`
    + `<p class="s" style="margin-top:.4rem">${_('What banks pay to borrow euros for one day. The ECB publishes at 8:00, each working day, the rate of the working day before.', 'Lo que pagan los bancos por pedir euros prestados un día. El BCE publica a las 8:00, cada día hábil, el del día hábil anterior.')}</p>`;
}
function mortgage(R) {
  const ms = R.months.slice(-25).reverse(), ex = R.ex;
  S.moE = ms.some(m => m[0] === S.moE) ? S.moE : ms[0]?.[0];
  return `<div id="mo" class="mo"><div class="two"><label>${_('Amount (€)', 'Importe (€)')}<input id="mo-a" inputmode="decimal" autocomplete="off" value="${digits(S.moA ?? ex[0], 0)}"></label><label>${_('Years', 'Años')}<input id="mo-y" inputmode="numeric" autocomplete="off" value="${S.moY ?? ex[1]}"></label></div>`
    + `<div class="two"><label>${_('Euribor', 'Euríbor')}<select id="mo-e">${ms.map(m => `<option value="${m[0]}"${m[0] === S.moE ? ' selected' : ''}>${esc(MONTHS[lang][Number(m[0].slice(5)) - 1])} ${m[0].slice(0, 4)}: ${rt(m[1], 3)}${m[2] ? ' *' : ''}</option>`).join('')}</select></label><label>${_('Margin (points)', 'Diferencial (puntos)')}<input id="mo-d" inputmode="decimal" autocomplete="off" value="${digits(S.moD ?? ex[2], 2)}"></label></div>`
    + `<div id="mo-out">${mortgageOut()}</div></div>`;
}
function mortgageOut() {
  const R = K?.rates; if (!R) return '';
  const a = S.moA ?? R.ex[0], y = S.moY ?? R.ex[1], d = S.moD ?? R.ex[2], e = monthValue(R.months, S.moE);
  if (!(a > 0 && y > 0 && y <= 50 && ok(d, e))) return `<p class="s">${_('Write an amount and the years.', 'Escribe un importe y los años.')}</p>`;
  const pay = payment(a, y, e + d), interest = pay * Math.round(y * 12) - a, lines = [];
  for (const [back, en, es] of [[12, 'yearly', 'anual'], [6, 'half-yearly', 'semestral']]) {
    const m = monthsBack(S.moE, back), then = monthValue(R.months, m); if (!ok(then)) continue;
    const diff = pay - payment(a, y, then + d);
    lines.push(_(`At a ${en} review, against ${monthName(m)} (${rt(then, 3)}): ${pts(diff, 0)} € a month.`, `En una revisión ${es}, frente a ${monthName(m)} (${rt(then, 3)}): ${pts(diff, 0)} € al mes.`));
  }
  return `<div class="fg"><div><span>${_('Monthly payment', 'Cuota mensual')}</span><b class="num">${digits(pay, 2)} €</b></div><div><span>${_('Rate', 'Tipo')}</span><b class="num">${rt(e + d)}</b></div><div><span>${_('Total interest', 'Intereses totales')}</span><b class="num">${digits(interest, 0)} €</b></div><div><span>${_('Total repaid', 'Total a pagar')}</span><b class="num">${digits(a + interest, 0)} €</b></div></div>`
    + (lines.length ? `<ul class="s mo-l">${lines.map(l => `<li>${esc(l)}</li>`).join('')}</ul>` : '')
    + `<p class="s">${_('Equal monthly payments (the French system). The review compares the same loan and term.', 'Cuotas mensuales iguales (sistema francés). La revisión compara el mismo préstamo y plazo.')}</p>`;
}
function mortgageRead() {
  const v = id => $('#' + id)?.value;
  const whole = x => { const t = String(x ?? '').replace(/[\s€]/g, ''); return /^\d{1,3}([.,]\d{3})+$/.test(t) ? Number(t.replace(/\D/g, '')) : amount(t); };       // 200.000 and 200,000 are both thousands
  S.moA = whole(v('mo-a')); S.moY = amount(v('mo-y')); S.moD = amount(v('mo-d')); S.moE = v('mo-e') || S.moE;
  $('#mo-out').innerHTML = mortgageOut();
}
function rateChart(el) {
  const R = K?.rates; if (!R) return;
  const now = new Date(), ago = n => { const d = new Date(now); d.setFullYear(d.getFullYear() - n); return d.toISOString().slice(0, 10); };
  let lines, step = false, note;
  if (el.dataset.rc === 'eur') {
    const from = S.irs === 'all' ? '0' : ago({ '1y': 1, '5y': 5, '10y': 10 }[S.irs]);
    lines = [{ n: _('12-month euribor', 'Euríbor a 12 meses'), p: S.irs === '1y' ? R.daily.filter(p => p[0] >= from) : R.months.filter(m => m[0] >= from.slice(0, 7)).map(m => [m[0] + '-15', m[1]]) }];
    note = S.irs === '1y' ? _('Each day', 'Cada día') : _('Monthly averages', 'Medias mensuales');
  } else {
    step = true;
    const from = S.irb === 'all' ? '2005-01-01' : ago(S.irb === '5y' ? 5 : 10), today = now.toISOString().slice(0, 10);
    lines = ['XM', 'US', 'GB', 'JP'].map(k => R.banks.find(b => b.k === k)).filter(Boolean).map(b => {
      const ev = b.e.map(([d, v]) => [d.length === 7 ? d + '-01' : d, v]), before = ev.filter(e => e[0] <= from).at(-1);
      return { n: tx(b.c), p: [...(before ? [[from, before[1]]] : []), ...ev.filter(e => e[0] > from && e[0] <= today), [today, (ev.filter(e => e[0] <= today).at(-1) || [0, NaN])[1]]] };
    }).filter(l => l.p.length > 1);
  }
  lines = lines.filter(l => l.p.length > 1); if (!lines.length) { el.innerHTML = ''; return; }
  const W = el.clientWidth || 340, H = 210, L = 2, Rr = W - 2, T = 12, B = H - 24, t = d => when(d).getTime();
  const all = lines.flatMap(l => l.p), t0 = Math.min(...all.map(p => t(p[0]))), t1 = Math.max(...all.map(p => t(p[0])));
  let lo = Math.min(...all.map(p => p[1])), hi = Math.max(...all.map(p => p[1])); const pad = Math.max((hi - lo) * .08, .1); lo -= pad; hi += pad;
  const x = d => L + (Rr - L) * (t(d) - t0) / ((t1 - t0) || 1), y = v => B - (B - T) * (v - lo) / (hi - lo);
  const stepV = [.1, .2, .25, .5, 1, 2, 2.5, 5, 10, 20].find(s => (hi - lo) / s <= 5) || 50, grid = []; for (let v = Math.ceil(lo / stepV) * stepV; v < hi; v += stepV) grid.push(v);
  const path = l => 'M' + l.p.map((p, i) => step && i ? `H${x(p[0]).toFixed(1)}V${y(p[1]).toFixed(1)}` : `${i ? 'L' : ''}${x(p[0]).toFixed(1)},${y(p[1]).toFixed(1)}`).join('');
  const colour = i => lines.length === 1 ? 'var(--cheap)' : `var(--s${i + 1})`;
  const years = [], y0 = new Date(t0).getFullYear(), y1 = new Date(t1).getFullYear(), every = Math.max(1, Math.ceil((y1 - y0) / 5));
  for (let yr = y0 + 1; yr <= y1; yr += every) years.push(yr);
  const valueAt = (l, ms) => { let v; for (const p of l.p) { if (t(p[0]) > ms) break; v = p[1]; } return v; };
  const key = lines.length > 1 ? `<p class="ky">${lines.map((l, i) => `<span><i style="--c:${colour(i)}"></i>${esc(l.n)} <b class="num">${rt(l.p.at(-1)[1])}</b></span>`).join('')}</p>` : '';
  const base = lines.length > 1 ? `<span class="s">${_('Touch the chart to see each date.', 'Toca el gráfico para ver cada fecha.')}</span>` : `<b class="num">${rt(lines[0].p.at(-1)[1], el.dataset.rc === 'eur' ? 3 : 2)}</b> <span class="s">${note}</span>`;
  el.innerHTML = key + `<p class="tip">${base}</p><svg viewBox="0 0 ${W} ${H}" height="${H}" role="img" aria-label="${esc(lines.map(l => `${l.n}: ${rt(l.p[0][1])} → ${rt(l.p.at(-1)[1])}`).join('; '))}">`
    + grid.map(v => `<line x1="${L}" x2="${Rr}" y1="${y(v)}" y2="${y(v)}" stroke="var(--grid)"/><text x="${L}" y="${y(v) - 4}">${rt(v, stepV < 1 ? (stepV < .25 ? 2 : 1) : 0)}</text>`).join('')
    + lines.map((l, i) => `<path d="${path(l)}" fill="none" stroke="${colour(i)}" stroke-width="2" stroke-linejoin="round"/>`).join('')
    + years.map(yr => { const d = `${yr}-01-01`, px = x(d); return px > 24 && px < W - 24 ? `<text x="${px}" y="${H - 6}" text-anchor="middle">${yr}</text>` : ''; }).join('')
    + `<g class="cr" visibility="hidden"><line y1="${T}" y2="${B}" stroke="var(--ink2)"/></g></svg>`;
  const svg = $('svg', el), tip = $('.tip', el), cr = $('.cr', el);
  const at = e => { const px = Math.max(L, Math.min(Rr, e.clientX - svg.getBoundingClientRect().left)), ms = t0 + (px - L) / (Rr - L) * (t1 - t0), d = new Date(ms);
    cr.setAttribute('visibility', 'visible'); cr.firstChild.setAttribute('x1', px); cr.firstChild.setAttribute('x2', px);
    tip.innerHTML = `<span class="s">${el.dataset.rc === 'eur' && S.irs !== '1y' ? esc(monthName(d.toISOString().slice(0, 7))) : day(d, true)}:</span> ` + lines.map(l => `<b class="num">${lines.length > 1 ? esc(l.n) + ' ' : ''}${rt(valueAt(l, ms), el.dataset.rc === 'eur' ? 3 : 2)}</b>`).join(' · '); };
  const off = () => { cr.setAttribute('visibility', 'hidden'); tip.innerHTML = base; };
  svg.onpointerdown = at; svg.onpointermove = at; svg.onpointerleave = off; svg.onpointercancel = off;
}

const PAGES = {
  today() {
    const m = D.markets.map(x => `<a href="#m-${slug(x.t === '^TNX' ? 'US10Y' : x.t)}"><span class="s">${esc(tx(x.n))}</span><span class="num">${live('px', x, 'b')}${x.t === '^TNX' ? '%' : ''} ${live('ch', x)}</span></a>`).join('');
    const stacks = D.index.map(i => `<div><p><b>${esc(i.n)}</b><span class="s">${_('typical gap', 'diferencia típica')} ${pct(i.gap, 0, true)}</span></p><div style="display:flex">${[['cheap', i.cheap, '#fff'], ['middle', i.fair, 'var(--ink)'], ['dear', i.dear, '#191919']].map(([k, v, t]) => `<i style="--c:var(--${k});--t:${t};flex:${v || .001}">${v >= .08 ? pct(v, 0) : ''}</i>`).join('')}</div></div>`).join('');
    const own = Object.keys(mine).map(X).filter(Boolean), best = pick(D.lists[0].list).slice(0, 6);
    const next = D.world.ahead.filter(e => D.world.kinds[e[2]].w >= 2 && until(e[0]) >= 0).slice(0, 4);
    const head = ['long', 'medium', 'short', 'dividends', 'real_rise', 'buybacks'].map(k => D.rankings.find(r => r.k === k)).filter(Boolean);
    return warnOld() + `<section><div class="mk">${m}</div></section>` + ratesToday()
      + block(_('How each market is priced', 'Cómo está valorado cada mercado'), `<div class="sk">${stacks}</div><p class="ky"><span><i style="--c:var(--cheap)"></i>${_('Below fair value', 'Por debajo de su valor')}</span><span><i style="--c:var(--middle)"></i>${_('Near it', 'Cerca')}</span><span><i style="--c:var(--dear)"></i>${_('Above it', 'Por encima')}</span></p><div style="margin-top:1rem">${reading(D.market)}</div>`)
      + (own.length ? block(_('My list', 'Mi lista'), `<div class="ls qs">${own.slice(0, 6).map(quoteRow).join('')}</div>`, `<a href="#mine">${_('All', 'Ver toda')}</a>`) : '')
      + block(_('Worth a closer look', 'Merecen una mirada más atenta'), chips(SCOPES(), S.scope, 'scope', 'small') + list(best, c => row(c, { why: brief(c) })) + `<p class="note s">${_('Research leads, not buy signals. In tests over 2011 to 2025, a gap to fair value was only a weak guide to the next 12 months.', 'Son pistas para investigar, no señales de compra. En las pruebas de 2011 a 2025, la diferencia con el valor razonable fue solo una guía débil para los 12 meses siguientes.')} <a href="#about-record">${_('See the test', 'Ver la prueba')}</a></p>`, `<a href="#ideas-lists">${_('All lists', 'Todas las listas')}</a>`)
      + block(_('First by goal', 'Las primeras según tu objetivo'), `<div class="ls">${head.map(r => { const c = pick(r.lists[S.scope].map(x => x[0]))[0]; return c ? `<a class="rw" href="#ideas-rankings-${r.k}"><span class="nm"><b>${esc(tx(r.title))}</b><span class="s">${esc(tx(r.time))}</span></span><span class="pr"><b>${esc(c.n)}</b>${live('pl', c)}</span></a>` : ''; }).join('')}</div>`, `<a href="#ideas-rankings">${_('Rankings', 'Clasificaciones')}</a>`)
      + (next.length ? block(_('Next dates', 'Próximas fechas'), `<div class="ls">${next.map(dateRow).join('')}</div>`, `<a href="#world">${_('Effects', 'Efectos')}</a>`) : '')
      + (D.world.top[lang].length ? block(_('In the news', 'En las noticias'), news(D.world.top[lang]), `<a href="#world-news">${_('By theme', 'Por temas')}</a>`) : '');
  },

  companies() {
    const VIEWS = [['any', _('Any valuation', 'Cualquier valoración')], ['cheap', _('Undervalued', 'Infravaloradas')], ['fair', _('Fairly valued', 'Bien valoradas')], ['dear', _('Overvalued', 'Sobrevaloradas')], ['sure', _('Not low confidence', 'Sin confianza baja')]];
    const SORTS = [['gap', _('Largest gap first', 'Mayor diferencia primero')], ['quality', _('Best quality', 'Mejor calidad')], ['size', _('Largest companies', 'Mayores empresas')], ['rise', _('Rising most on the day', 'Más suben en el día')], ['fall', _('Falling most on the day', 'Más bajan en el día')], ['div', _('Highest dividend yield', 'Mayor rentabilidad por dividendo')], ['pe', _('Lowest P/E', 'Menor PER')], ['name', _('Name', 'Nombre')]];
    const choose = (id, items, on) => `<select id="${id}" data-do="${id}" aria-label="${id}">${items.map(([k, n]) => `<option value="${k}"${String(k) === String(on) ? ' selected' : ''}>${esc(n)}</option>`).join('')}</select>`;
    return `<section><div class="fd"><input id="q" type="search" autocomplete="off" placeholder="${_('Company, index, currency…', 'Empresa, índice, divisa…')}" aria-label="${_('Find a company', 'Busca una empresa')}" value="${esc(S.q)}">${choose('view', VIEWS, S.view)}${choose('sort', SORTS, S.sort)}${choose('sector', [['any', _('All sectors', 'Todos los sectores')], ...D.sectors.map((s, i) => [i, tx(s)])], S.sector)}<span></span></div>${chips(SCOPES(), S.scope, 'scope', 'small')}<div id="found">${found()}</div></section>`.replace('<span></span></div>', '</div>');
  },

  ideas(sub = 'rankings', key) {
    S.sub = sub;
    const tabs = chips([['rankings', _('Rankings', 'Clasificaciones')], ['lists', _('Shortlists', 'Selecciones')], ['falls', _('After a fall', 'Tras las caídas')], ['movers', _('Winners and losers', 'Subidas y bajadas')]], sub, 'ideas');
    const scope = chips(SCOPES(), S.scope, 'scope', 'small');
    if (sub === 'rankings') {
      if (key && D.rankings.some(r => r.k === key)) S.rank = key;
      const r = D.rankings.find(x => x.k === S.rank), cs = r.lists[S.scope].map(([t, pts]) => [C.get(t), pts]).filter(x => x[0]);
      return tabs + chips(D.rankings.map(x => [x.k, tx(x.title)]), S.rank, 'rank', 'small') + `<section><h1>${esc(tx(r.title))}</h1><p class="s">${esc(tx(r.time))}</p><p class="lead">${esc(tx(r.rule))}</p></section>${scope}`
        + list(cs, ([c, pts]) => row(c, { n: cs.findIndex(x => x[0] === c) + 1, why: tx(r.why[c.t]) + '.' })) + `<div class="note">${reading(r.note[S.scope])}</div>`;
    }
    if (sub === 'lists') {
      if (key && D.lists.some(r => r.k === key)) S.short = key;
      const l = D.lists.find(x => x.k === S.short), cs = pick(l.list);
      return tabs + chips(D.lists.map(x => [x.k, tx(x.title)]), S.short, 'short', 'small') + `<section><h1>${esc(tx(l.title))}</h1><p class="lead">${esc(tx(l.rule))}</p>${l.caution ? `<p class="s">${esc(tx(l.caution))}</p>` : ''}</section>${scope}`
        + list(cs, c => row(c, { why: tx(c.why) })) + `<div class="note">${reading(l.note[S.scope])}</div>`;
    }
    if (sub === 'falls') {
      const f = D.falls.lists[S.fall], good = f.good.filter(([t]) => inScope(C.get(t))), rest = f.rest.filter(([t]) => inScope(C.get(t)));
      const fell = c => `<b class="num">${move(since(c, S.fall) * 100, 1)}</b><span class="s num">${money(c.p, c.cur)}</span>`;
      const index = { ibex: 'IBEX 35', sp: 'S&P 500', ndx: 'Nasdaq-100' }[S.scope] || 'S&P 500';
      return tabs + seg([['day', both() ? _('Today', 'Hoy') : _('Day', 'Día')], ['week', _('Week', 'Semana')], ['month', _('Month', 'Mes')], ['high', _('From high', 'Desde máximo')]], S.fall, 'fall') + scope
        + `<section>${written()}<p class="lead">${esc(tx(f.line))}</p>${D.falls.past ? `<p class="s" style="margin-top:.5rem">${esc(tx(D.falls.past))}</p>` : ''}</section>`
        + block(_('Fell, and the business still looks sound', 'Han caído, y el negocio sigue pareciendo sólido'), list(good, ([t, a, b]) => { const c = C.get(t); return row(c, { right: fell(c), why: (b ? _(`Passes ${a} of ${b} tests of its business. `, `Pasa ${a} de ${b} pruebas de su negocio. `) : '') + brief(c), cls: caused(S.fall, t) }) + cause(S.fall, t); }))
        + block(_('Fell, with a reason to be careful', 'Han caído, con motivos para tener cuidado'), list(rest, ([t, why]) => row(C.get(t), { right: fell(C.get(t)), why: tx(why) })))
        + (D.falls.proof ? block(_('Has buying after a fall worked?', '¿Ha funcionado comprar tras una caída?'), reading(D.falls.proof)) + block(_('When the whole market falls', 'Cuando cae todo el mercado'), reading(D.falls.index[index])) : '');
    }
    const cs = pool().filter(c => ok(since(c, S.period))).sort((a, b) => since(b, S.period) - since(a, S.period)), up = S.dir === 'up';
    const top = (up ? cs.filter(c => since(c, S.period) > 0) : cs.filter(c => since(c, S.period) < 0).reverse()).slice(0, 15), k = { day: 0, week: 1, month: 2 }[S.period];
    return tabs + seg([['day', both() ? _('Today', 'Hoy') : _('Day', 'Día')], ['week', _('Week', 'Semana')], ['month', _('Month', 'Mes')]], S.period, 'period') + scope + seg([['up', _('Biggest winners', 'Mayores subidas')], ['down', _('Biggest losers', 'Mayores bajadas')]], S.dir, 'dir')
      + (S.period === 'day' && D.last && !both() ? `<p class="s" style="margin:.6rem 0 0">${_('Last session with prices: Madrid', 'Última sesión con precios: Madrid')} ${sameDay('EUR') ? _('today', 'hoy') : day(D.last.EUR)}, ${_('New York', 'Nueva York')} ${sameDay('USD') ? _('today', 'hoy') : day(D.last.USD)}.</p>` : '')
      + list(top, c => { const near = tx(D.with[+c.cx?.[k] || 0]); return row(c, { n: top.indexOf(c) + 1, sub: tx(D.sectors[c.s]), right: `<b class="num">${move(since(c, S.period) * 100, 1)}</b><span class="s num">${money(c.p, c.cur)}</span>`, why: near ? near + '.' : '', cls: caused(S.period, c.t) }) + cause(S.period, c.t); })
      + `<p class="s" style="margin-top:.8rem">${_('The headline is from the day that did most of the move. It is the likely reason, not a proven one.', 'El titular es del día que explica la mayor parte del movimiento. Es el motivo probable, no uno demostrado.')}</p><div class="note">${written()}${reading(D.movers[S.period]?.[S.scope])}</div>`;
  },

  markets(tab) {
    const tabs = [['index', _('Indices', 'Índices')], ['ifut', _('Index futures', 'Futuros de índices')], ['commodity', _('Raw materials', 'Materias primas')], ['fx', _('Currencies', 'Divisas')], ['crypto', _('Crypto', 'Cripto')], ['bond', _('Bonds', 'Bonos')], ['rate', _('Rates', 'Tipos')], ['etf', 'ETF'], ['future', _('Other futures', 'Otros futuros')]];
    if (tabs.some(x => x[0] === tab)) S.mk = tab;
    const top = twoSides('markets') + chips(tabs, S.mk, 'mk');
    if (!K) return top + `<p class="s">${_('Loading…', 'Cargando…')}</p>`;
    if (S.mk === 'rate') return top + ratesTab();
    const of = x => x.fk === 'i' ? 'ifut' : x.k, mine = K.items.filter(x => of(x) === S.mk).sort((a, b) => (b.fk === 's') - (a.fk === 's')), groups = new Map();
    for (const x of mine) { const g = S.mk === 'bond' ? tx(x.n).replace(/^(Bono de )?/, '').replace(/ (a )?\d+[- ](year|años).*$/, '') : tx(x.g) || ''; groups.set(g, [...(groups.get(g) || []), x]); }
    if (!mine.length) return top + `<p class="s">${_('The prices of this section did not arrive when the analysis was made. They will be back with the next one.', 'Los precios de esta sección no llegaron al hacer el análisis. Volverán con el siguiente.')}</p>`;
    const about = S.mk === 'ifut' ? `<p class="s">${_('A future is another market: it trades at other hours and its price is not the price of the index. Its change is against the future\'s own close of the day before, not the index\'s. One that expires months away usually trades a little above its index, because it carries the interest until then less the dividends: it can be falling today and still be above where the index closed.', 'Un futuro es otro mercado: cotiza en otras horas y su precio no es el del índice. Su cambio se mide frente al cierre de ayer del propio futuro, no del índice. El que vence dentro de unos meses suele cotizar algo por encima de su índice, porque lleva los intereses hasta entonces menos los dividendos: puede estar bajando hoy y seguir por encima de donde cerró el índice.')}</p>` : '';
    return top + about + [...groups].map(([g, xs]) => block(g, `<div class="ls">${xs.map(x => x.k === 'future' ? futureRow(x, S.mk === 'ifut', true) : assetRow(x)).join('')}</div>`)).join('')
      + (S.mk === 'ifut' && K.nofree?.length ? `<p class="s" style="margin-top:1rem">${_('These also have futures, but their exchanges do not give the price for free: ', 'También tienen futuros, pero sus bolsas no dan el precio gratis: ')}${esc(K.nofree.map(([n, v]) => `${n} (${v})`).join('; '))}.</p>` : '')
      + `<p class="s" style="margin-top:1rem"><i class="dot on"></i>${_('Live', 'En directo')} &nbsp; <i class="dot calc"></i>${_('Worked out to the second', 'Calculado al segundo')} &nbsp; <i class="dot late"></i>${_('Late', 'Con retraso')} &nbsp; <i class="dot shut"></i>${_('Closed', 'Cerrado')}</p>`;
  },

  m(s) {
    if (!K) return `<p class="s">${_('Loading…', 'Cargando…')}</p>`;
    const x = A.get(assetOf.get(s)); if (!x) return `<p class="s">${_('This market is not in this copy of the page.', 'Este mercado no está en esta copia de la página.')}</p>`;
    const names = [_('1 week', '1 semana'), _('1 month', '1 mes'), _('3 months', '3 meses'), _('6 months', '6 meses'), _('This year', 'En el año'), _('1 year', '1 año'), _('3 years', '3 años'), _('5 years', '5 años')];
    const then = (x.r || []).map((r, i) => ok(r) ? `<div><span>${names[i]}</span><b class="${tone(r)}">${pct((1 + r) * x.p / x.p0_ - 1, 1, true)}</b></div>` : '').join('');
    const members = K.members[x.t] || [], weigh = new Map(K.parts[x.t] || []), known = members.map(([t]) => A.get(t)).filter(Boolean);
    const push = weigh.size ? known.filter(c => weigh.has(c.t) && ok(c.c)).map(c => [c, weigh.get(c.t) / 1000 * c.c / 100 * x.p]).sort((a, b) => b[1] - a[1]) : [], bars = [...push.slice(0, 4).filter(p => p[1] > 0), ...push.slice(-4).filter(p => p[1] < 0)];
    return `<section><p class="price num">${live('px', x)}</p><p>${live('chg', x)}</p><p class="s" style="margin-top:.3rem">${live('st', x)}</p>${live('aF', x, 'p', 'afl')}${x.a ? `<p class="lead" style="margin-top:.7rem">${esc(tx(x.a))}</p>` : ''}</section>`
      + (x.k === 'future' && drawnBy(x) === x.t && !x.cs && !(x.D?.length > 20) ? block(_('Figures', 'Datos'), live('fa', x, 'div') + `<p class="s" style="margin-top:.6rem">${_('There is no chart: its exchange does not give the history for free.', 'No hay gráfico: su bolsa no da el histórico gratis.')}</p>`) : drawnBy(x) === x.t ? board(x.t) : `<p class="s" style="margin:1.4rem 0 -.6rem">${_(`The chart is that of ${tx(X(x.of).n)}: its future follows it almost point by point.`, `El gráfico es el de ${tx(X(x.of).n)}: su futuro lo sigue casi punto por punto.`)}</p>` + board(x.of, x.t))
      + futuresOf(x.t)
      + (then && x.k !== 'bond' ? block(_('Return', 'Rentabilidad'), `<div class="fg">${then}</div>`) : '')
      + `<div id="more" data-t="${esc(x.t)}">${more_.get(x.t + lang) || ''}</div>`
      + (bars.length ? block(_('What moves it today', 'Qué lo mueve hoy'), split(bars.map(([c, v]) => [c.n, v]), v => v > 0 ? 'var(--up)' : 'var(--down)', v => (v > 0 ? '+' : '−') + digits(v, Math.abs(v) < 10 ? 1 : 0)) + `<p class="s" style="margin-top:.5rem">${_('Index points, with estimated weights.', 'Puntos del índice, con pesos estimados.')}</p>`) : '')
      + (x.k === 'part' ? block(_('News', 'Noticias'), `<div class="bts"><a class="bt" target="_blank" rel="noopener noreferrer" href="${esc(`https://news.google.com/search?q=${encodeURIComponent(`"${tx(x.n)}"`)}${lang === 'es' ? '&hl=es&gl=ES&ceid=ES:es' : '&hl=en-US&gl=US&ceid=US:en'}`)}">${_('Its news on Google News', 'Sus noticias en Google News')}</a></div>`) : '')
      + (known.length ? block(known.length >= 40 ? _('Its largest companies', 'Sus mayores empresas') : _('Its companies', 'Sus empresas'), `<div class="ls">${known.map(c => partRow(c)).join('')}</div>`) : '');
  },

  world(sub = 'dates', key) {
    const w = D.world, tabs = twoSides('world') + chips([['dates', _('Dates', 'Fechas')], ['news', _('News', 'Noticias')], ['results', _('Company results', 'Resultados')], ['days', _('Days that moved prices', 'Días que movieron los precios')]], sub, 'world');
    if (sub === 'news') {
      if (key && (key === 'all' || w.themes.some(x => x.k === key))) S.theme = key;
      const pills = chips([['all', _('All', 'Todas')], ...w.themes.map(x => [x.k, tx(x.title)])], S.theme, 'theme', 'small');
      if (S.theme === 'all' || !w.themes.some(x => x.k === S.theme)) {
        const all = allNews(w.themes);
        return tabs + pills + `<section><h1>${_('All the news', 'Todas las noticias')}</h1><p class="s">${_(`${all.length} headlines about markets, companies, the economy, politics and everything else that moves prices, newest first.`, `${all.length} titulares de bolsa, empresas, economía, política y todo lo que mueve los precios, los más nuevos primero.`)}</p></section><section>${news(all) || `<p class="s">${_('No headlines have arrived yet.', 'Todavía no han llegado titulares.')}</p>`}</section>`;
      }
      const t = w.themes.find(x => x.k === S.theme), side = (title, rows) => rows?.length ? block(title, list(rows.filter(([x]) => C.has(x)), ([x, v]) => row(C.get(x), { slim: true, right: `<b>${move(v * 100, 1)}</b>${live('pl', C.get(x))}` }))) : '';
      return tabs + pills + `<section><h1>${esc(tx(t.title))}</h1></section><section>${news(t[lang]) || `<p class="s">${_('No headlines have arrived yet.', 'Todavía no han llegado titulares.')}</p>`}</section><section>${reading(t.note)}</section>`
        + (t.with ? `<section><p class="s">${esc(_(`Below: extra move in the same week with ${tx(t.with)}, beyond the general market, averaged over three years.`, `Debajo: movimiento extra en la misma semana con ${tx(t.with)}, aparte del mercado general, de media en tres años.`))}</p></section>` : '')
        + side(_('Gained most', 'Las que más ganaron'), t.gain) + side(_('Lost most', 'Las que más perdieron'), t.lose);
    }
    if (sub === 'results') {
      const cs = pool().filter(c => c[S.cal] && until(c[S.cal]) >= 0 && until(c[S.cal]) <= 45).sort((a, b) => a[S.cal] < b[S.cal] ? -1 : a[S.cal] > b[S.cal] ? 1 : (b.cap || 0) - (a.cap || 0)).slice(0, 90);
      const groups = [...cs.reduce((m, c) => m.set(c[S.cal], [...(m.get(c[S.cal]) || []), c]), new Map())];
      const rv = c => !ok(c.rv) || Math.abs(c.rv) < .01 ? _('Forecasts unchanged in three months', 'Previsiones sin cambios en tres meses') : _(`Forecasts ${c.rv > 0 ? 'up' : 'down'} ${pct(Math.abs(c.rv), 0)} in three months`, `Previsiones ${c.rv > 0 ? 'al alza' : 'a la baja'} un ${pct(Math.abs(c.rv), 0)} en tres meses`);
      return tabs + seg([['ne', _('Results', 'Resultados')], ['xd', _('Ex-dividend', 'Ex-dividendo')]], S.cal, 'cal') + chips(SCOPES(), S.scope, 'scope', 'small')
        + (S.cal === 'xd' ? `<p class="s">${_('You must own the share before this day to receive the payment. The price usually drops by about the same amount, so buying just for the dividend gains nothing.', 'Hay que tener la acción antes de ese día para cobrar. El precio suele bajar más o menos lo mismo, así que comprar solo por el dividendo no aporta nada.')}</p>` : '')
        + (groups.map(([d, g]) => block(soon(d), list(g, c => row(c, { slim: true, why: S.cal === 'ne' ? rv(c) : ok(c.dy) ? _(`Pays ${pct(c.dy)} a year`, `Paga un ${pct(c.dy)} al año`) : '', right: live('gp', c, 'b', 'num') + live('pl', c) })))).join('') || `<p class="s">${_('No dates are known for the next weeks.', 'No hay fechas conocidas para las próximas semanas.')}</p>`)
        + `<p class="s" style="margin-top:1rem">${_('Dates come from Yahoo Finance. Some are estimates until the company confirms them.', 'Las fechas vienen de Yahoo Finance. Algunas son estimaciones hasta que la empresa las confirma.')}</p>`;
    }
    if (sub === 'days') {
      return tabs + chips([['^IBEX', 'IBEX 35'], ['^GSPC', 'S&P 500'], ['^NDX', 'Nasdaq-100']], S.days, 'days', 'small') + `<p class="s">${_('The largest moves of the last year and that day\'s headlines.', 'Los mayores movimientos del último año y los titulares de ese día.')}</p>`
        + (w.days[S.days] || []).map(([d, x, en, es]) => `<section><div class="hd"><h3>${day(d, true)}</h3><b>${move(x * 100, 1)}</b></div>${news((lang === 'es' && es.length ? es : en).map(n => [n[0], n[1], n[2], 0])) || `<p class="s">${_('No clear headline was found.', 'No se encontró un titular claro.')}</p>`}</section>`).join('');
    }
    const ahead = w.ahead.filter(e => until(e[0]) >= 0), main = ahead.filter(e => w.kinds[e[2]].w === 3).filter((e, i, a) => a.findIndex(x => x[2] === e[2]) === i).slice(0, 4);
    const next = ahead.find(e => w.kinds[e[2]].w >= 2), week = ahead.filter(e => w.kinds[e[2]].w >= 2 && until(e[0]) <= 7).length;
    const agenda = !next ? { h: _('No major dates are known for the next weeks', 'No se conocen fechas importantes para las próximas semanas'), p: [] } : { h: `${_('Next', 'Lo próximo')}: ${tx(w.kinds[next[2]].title)} (${soon(next[0]).toLowerCase()}${next[1] ? ', ' + next[1] : ''})`,
      p: [week ? _(`${week} important ${week === 1 ? 'date' : 'dates'} in the next seven days.`, `${week} ${week === 1 ? 'fecha importante' : 'fechas importantes'} en los próximos siete días.`) : _('Nothing important in the next seven days.', 'Nada importante en los próximos siete días.'), _('Prices react to the surprise and not to the number itself. A result in line with the forecast often changes little.', 'Los precios reaccionan a la sorpresa y no al dato en sí. Un resultado en línea con lo previsto suele cambiar poco.')] };
    return tabs + `<section>${reading(agenda)}</section>` + main.map(([d, time, k, due]) => { const x = w.kinds[k]; return block(tx(x.title), `<p class="pls"><span class="pl">${soon(d)}${time ? ', ' + esc(time) : ''}</span></p><p class="lead">${esc(tx(x.what))}</p><p class="s" style="margin:.3rem 0 .6rem">${esc(cap(tx(due)))}.</p><table><tr><th>${x.rate ? _('If higher or tougher', 'Si es más alto o más duro') : _('If higher', 'Si es más alto')}</th><td>${esc(tx(x.up))}</td></tr><tr><th>${x.rate ? _('If lower or softer', 'Si es más bajo o más suave') : _('If lower', 'Si es más bajo')}</th><td>${esc(tx(x.down))}</td></tr></table>${x.seen || x.more ? `<details><summary>${_('What was measured', 'Lo que se ha medido')}</summary><p class="s">${esc([tx(x.seen), tx(x.more)].filter(Boolean).join(' '))}</p></details>` : ''}`); }).join('')
      + block(_('All dates', 'Todas las fechas'), `<div class="ls">${ahead.slice(0, 40).map(dateRow).join('')}</div><p class="s" style="margin-top:.6rem">${_('Madrid time. Forecasts fill in about two weeks ahead.', 'Hora de Madrid. Las previsiones aparecen unas dos semanas antes.')}</p>`)
      + (w.past.length ? block(_('Published in the last week', 'Publicado en la última semana'), `<div class="ls">${w.past.map(([d, k, got]) => `<div class="rw"><span class="nm"><b>${esc(tx(w.kinds[k].title))}</b></span><span class="pr s">${day(d)}</span><span class="wy">${esc(cap(tx(got)))}</span></div>`).join('')}</div>`) : '');
  },

  mine() {
    const own = Object.keys(mine).map(t => C.get(t)).filter(Boolean), held = own.filter(c => ok(mine[c.t].n) && mine[c.t].n > 0), rate = M('EURUSD=X')?.p;
    const eur = (x, cur) => cur === 'USD' && ok(rate) ? x / rate : x, worth = held.reduce((s, c) => s + eur(mine[c.t].n * c.p, c.cur), 0), known = held.filter(c => ok(mine[c.t].c));
    const paid = known.reduce((s, c) => s + eur(mine[c.t].n * mine[c.t].c, c.cur), 0), now = known.reduce((s, c) => s + eur(mine[c.t].n * c.p, c.cur), 0), dayGain = held.reduce((s, c) => s + (ok(c.c) ? eur(mine[c.t].n * c.p, c.cur) * (1 - 1 / (1 + c.c / 100)) : 0), 0);
    const back = held.reduce((s, c) => s + (ok(gap(c)) ? eur(mine[c.t].n * c.p, c.cur) * gap(c) : 0), 0);
    const total = held.length ? `<section><p class="s">${_('Value now', 'Valor ahora')}</p><p class="price">${money(worth, 'EUR')}</p><p>${move(dayGain / (worth - dayGain) * 100)} <span class="s">${session(...new Set(held.map(c => c.cur)))} (${money(dayGain, 'EUR')})</span></p><div class="fg"><div><span>${_('Gain since you bought', 'Ganancia desde la compra')}</span><b class="${tone(now - paid)}">${paid ? pct(now / paid - 1, 1, true) : '–'}</b><em>${paid ? money(now - paid, 'EUR') : _('Add what you paid', 'Añade lo que pagaste')}</em></div><div><span>${_('Gap to fair value', 'Diferencia con el valor razonable')}</span><b>${pct(back / worth, 0, true)}</b><em>${_('weighted by size', 'ponderada por tamaño')}</em></div></div></section>` : '';
    const all = Object.keys(mine).map(X).filter(Boolean), by = { own: null, pc: (a, b) => (b.c ?? -999) - (a.c ?? -999), name: (a, b) => tx(a.n).localeCompare(tx(b.n)) }[S.order]; if (by) all.sort(by);
    const then = c => C.has(c.t) ? [since(c, 'week'), since(c, 'month'), c.ret?.[2] ?? NaN] : c.r ? [c.r[0], c.r[1], c.r[5]] : back_.get(c.t) || [];
    if (S.mv === 'r') reach(all.filter(c => !C.has(c.t) && !c.r && !back_.has(c.t) && cnbc(c.t)));
    const quotes = `<div class="ls qs"><div class="qh s"><span>${_('Name', 'Nombre')}</span><i><span>${_('High', 'Máx.')}</span><span>${_('Low', 'Mín.')}</span><span>${_('Volume', 'Volumen')}</span></i><span class="r">${_('Last', 'Último')}</span></div>${all.map(quoteRow).join('')}</div>`;
    const returns = `<div class="tbl"><table class="rt"><tr><th>${_('Name', 'Nombre')}</th><th class="r">${_('Today', 'Hoy')}</th><th class="r">${_('Week', 'Semana')}</th><th class="r">${_('Month', 'Mes')}</th><th class="r">${_('Year', 'Año')}</th></tr>${all.map(c => `<tr><td><a href="${hrefOf(c.t)}">${esc(tx(c.n))}</a></td><td class="r">${live('ch', c)}</td>${[0, 1, 2].map(i => { const x = then(c)[i]; return `<td class="r num ${tone(x * 100)}">${pct(x, 1, true)}</td>`; }).join('')}</tr>`).join('')}</table></div>`;
    const heads = all.length ? seg([['q', _('Quotes', 'Cotización')], ['r', _('Return', 'Rentabilidad')], ['v', _('Fair value', 'Valor razonable')]], S.mv, 'mv') + (S.mv === 'v' ? '' : chips([['own', _('My order', 'Mi orden')], ['pc', _('% today', '% de hoy')], ['name', _('Name', 'Nombre')], ...(all.length > 1 ? [['arr', _('⇅ Arrange', '⇅ Ordenar')]] : [])], S.order, 'order', 'small')) : '';
    if (S.arr && all.length > 1) return total + block(_('Arrange my list', 'Ordenar mi lista'), arranger(Object.keys(mine).map(X).filter(Boolean)));
    const empty = `<p class="lead">${_('Nothing here yet. Open a company and tap the star to follow it. Tap the pencil there to write down your shares, what you paid and the prices you are waiting for.', 'Todavía no hay nada. Abre una empresa y toca la estrella para seguirla. Con el lápiz puedes apuntar tus acciones, lo que pagaste y los precios que esperas.')}</p><a class="bt main" style="margin-top:1rem" href="#companies">${_('Find a company', 'Busca una empresa')}</a>`;
    const values = () => own.length ? `<div class="ls">${own.map(c => { const m = mine[c.t], g = ok(m.n, m.c) && m.n > 0 ? c.p / m.c - 1 : NaN; return row(c, { why: [crossed(c), ok(m.n) && m.n > 0 ? `${digits(m.n, m.n % 1 ? 2 : 0)} ${_('shares', 'acciones')}, ${money(m.n * c.p, c.cur)}${ok(g) ? ` (${pct(g, 1, true)})` : ''}` : '', m.note].filter(Boolean).join(' · ') }); }).join('')}</div>` : `<p class="s">${_('A fair value exists only for the companies that the app analyses.', 'Solo tienen valor razonable las empresas que analiza la aplicación.')}</p>`;
    return total + block(_('My list', 'Mi lista'), heads + (!all.length ? empty : S.mv === 'r' ? returns : S.mv === 'v' ? values() : quotes))
      + dates(own) + block(_('Move or save this list', 'Mover o guardar esta lista'), moveText());
  },

  about(sub) {
    const r = D.record;
    const rows = r.rows ? `<table><tr><th>${_('Ranking', 'Clasificación')}</th><th class="r">${_('First 20', 'Primeras 20')}</th><th class="r">${_('All', 'Todas')}</th><th class="r">${_('Led', 'Delante')}</th></tr>${r.rows.map(([n, p, a, b, c]) => `<tr><td>${esc(tx(n))}<br><span class="s">${esc(tx(p))}</span></td><td class="r num">${pct(a, 0, true)}</td><td class="r num">${pct(b, 0, true)}</td><td class="r num">${pct(c, 0)}</td></tr>`).join('')}</table><p class="s" style="margin-top:.5rem">${_('“Led” is the share of past dates on which the first 20 did better than all companies.', '«Delante» es el porcentaje de fechas pasadas en que las primeras 20 lo hicieron mejor que todas las empresas.')}</p>` : '';
    const names = [_('Dearest fifth', 'Quinta parte más cara'), _('Second', 'Segunda'), _('Middle', 'Intermedia'), _('Fourth', 'Cuarta'), _('Cheapest fifth', 'Quinta parte más barata')];
    const record = r.all ? block(_('Can you trust these values?', '¿Puedes fiarte de estos valores?'), reading(r.all) + `<details${sub === 'record' ? ' open' : ''}><summary>${_('Fair value against what happened next', 'El valor razonable frente a lo que pasó después')}</summary><p class="s" style="margin-bottom:.7rem">${_('Return over 12 months beyond the average company.', 'Rentabilidad a 12 meses por encima de la empresa media.')}</p>${split(names.map((n, i) => [n, r.fifths[i]]), x => x > 0 ? 'var(--up)' : 'var(--down)', x => pct(x, 1, true))}<div style="margin-top:1rem">${reading(r.gap)}${reading(r.reach)}${reading(r.range)}${reading(r.inputs)}</div></details>${r.spain ? `<details><summary>${_('The same test in Spain', 'La misma prueba en España')}</summary>${split(r.spain_rows.map(([n, x]) => [tx(n), x]), x => x > 0 ? 'var(--up)' : 'var(--down)', x => pct(x, 0, true))}<div style="margin-top:1rem">${reading(r.spain)}</div></details>` : ''}<details><summary>${_('The rankings, tested', 'Las clasificaciones, a prueba')}</summary>${reading(r.ranks)}${rows}</details><details><summary>${_('What these tests cannot show', 'Lo que estas pruebas no pueden demostrar')}</summary>${points(r.limits)}</details>`) : '';
    const install = !hosted || alone ? '' : block(_('Put it on your home screen', 'Ponla en tu pantalla de inicio'), `<p>${ios ? _('In Safari, tap the Share button and choose “Add to Home Screen”.', 'En Safari, toca el botón Compartir y elige «Añadir a pantalla de inicio».') : _('In Chrome, open the ⋮ menu and choose “Add to Home screen” or “Install app”.', 'En Chrome, abre el menú ⋮ y elige «Añadir a pantalla de inicio» o «Instalar aplicación».')} ${_('It then opens like any other app, also without a connection.', 'Después se abre como cualquier otra aplicación, también sin conexión.')}</p>${installer ? `<div class="bts"><button class="bt main" data-do="install">${_('Install', 'Instalar')}</button></div>` : ''}`);
    return `<section><h2>${_('Language', 'Idioma')}</h2>${seg([['es', 'Español'], ['en', 'English']], lang, 'lang')}</section>`
      + block(_('Data', 'Datos'), `<table><tr><th>${_('Prices', 'Precios')}</th><td id="feed">${feedText()}</td></tr><tr><th>${_('Analysis', 'Análisis')}</th><td>${_('Made', 'Hecho')} ${stamp(D.built)}</td></tr><tr><th>${_('Companies', 'Empresas')}</th><td>${D.companies.length}</td></tr></table>`
        + (hosted ? `<div class="bts"><button class="bt" data-do="check">${_('Look for newer data', 'Buscar datos más recientes')}</button></div>` : `<p class="s" style="margin-top:.6rem">${embedded ? _('This copy is a snapshot: prices stay as they were when it was made.', 'Esta copia es una foto fija: los precios se quedan como estaban al hacerla.') : _('This file keeps the analysis of the day it was made. Download a new one from the computer app to renew it. Prices update by themselves while the markets are open.', 'Este archivo conserva el análisis del día en que se hizo. Descarga otro desde la aplicación del ordenador para renovarlo. Los precios se actualizan solos mientras los mercados están abiertos.')}</p>`)) + install + record
      + block(_('How to read it', 'Cómo leerla'), points([
        _('Fair value is an estimate of what the business is worth per share, from its future profits and from what similar companies cost. The grey band is the plausible range.', 'El valor razonable es una estimación de lo que vale el negocio por acción, a partir de sus beneficios futuros y de lo que cuestan empresas parecidas. La banda gris es el rango razonable.'),
        _('The dot is the price. Blue means it looks cheap, orange that it looks dear.', 'El punto es el precio. Azul significa que parece barata; naranja, que parece cara.'),
        _('An outlined label means low confidence: the methods disagree or the profits are hard to predict.', 'Una etiqueta sin relleno significa confianza baja: los métodos no coinciden o el beneficio es difícil de prever.'),
        _('“Buy below” is 20% under the fair value, a margin for being wrong.', '«Comprar por debajo de» está un 20% por debajo del valor razonable: un margen por si la estimación falla.'),
        _('Prices move by the second. Those of Madrid and the rest of Europe come from Cboe Europe, where the same shares trade; at the close the official price replaces them. What an exchange delivers late says so.', 'Los precios cambian al segundo. Los de Madrid y el resto de Europa vienen de Cboe Europe, donde cotizan las mismas acciones; al cierre los sustituye el precio oficial. Lo que una bolsa entrega con retraso lo indica.')]))
      + `<p class="s" style="margin-top:1.5rem">${_('Estimates from public data, for research only. This is not financial advice.', 'Estimaciones a partir de datos públicos, solo para investigar. No es asesoramiento financiero.')}</p>`;
  },

  c(t) {
    const c = C.get(t);
    if (!c) return `<p class="lead">${_('This company is not covered.', 'Esta empresa no está cubierta.')}</p>`;
    const a = texts[lang]?.[t], up = c.p && c.y?.[1];
    const analysts = ok(c.at, c.an) ? `${c.an} ${_('analysts', 'analistas')}, ${pct(c.at / c.p - 1, 0, true)}` : '';
    const top = `<section><h1>${esc(c.n)}</h1><p class="s">${esc([c.t, SCOPES().filter(([k]) => BIT[k] && c.x & BIT[k]).map(x => x[1]).join(', '), tx(D.sectors[c.s]), tx(c.i)].filter((x, i, l) => x && l.indexOf(x) === i).join(' · '))}</p><p style="margin-top:.7rem">${live('px', c, 'span', 'price num')} ${live('ch', c)} <span class="s">${session(c.cur)}</span></p>${live('aF', c, 'p', 'afl')}${live('al', c, 'p', 's')}${live('vB', c, 'div')}<p class="pls">${live('pl', c)}<span class="pl">${{ H: _('High confidence', 'Confianza alta'), M: _('Medium confidence', 'Confianza media'), L: _('Low confidence', 'Confianza baja') }[c.cf]}</span><span class="pl">${esc(tx(D.trends[c.tr]))}</span></p>${a ? `<p class="lead">${esc(a.lead)}</p>` : ''}<div class="fg"><div><span>${_('Fair value', 'Valor razonable')}</span><b>${money(c.fv, c.cur)}</b><em>${live('gp', c)}. ${ok(c.lo, c.hi) ? `${_('Range', 'Rango')} ${money(c.lo, c.cur)} – ${money(c.hi, c.cur)}` : ''}</em></div><div><span>${_('Buy below', 'Comprar por debajo de')}</span><b>${money(c.bb, c.cur)}</b><em>${_('20% margin of safety', 'margen de seguridad del 20%')}</em></div><div><span>${_('In 12 months', 'A 12 meses')}</span><b>${money(c.y?.[1], c.cur)}</b><em>${up ? _('8 in 10: ', '8 de cada 10: ') + money(c.y[0], c.cur) + _(' to ', ' a ') + money(c.y[2], c.cur) : ''}</em></div><div><span>${_('Analysts\' target', 'Objetivo de los analistas')}</span><b>${money(c.at, c.cur)}</b><em>${analysts}</em></div></div></section>`;
    const tabs = chips([['sum', _('Summary', 'Resumen')], ['news', _('News', 'Noticias')], ['why', _('Why', 'Por qué')], ['res', _('Results', 'Resultados')], ['biz', _('Business', 'Negocio')], ['next', _('Forecast', 'Previsión')], ['more', _('Dates and more', 'Fechas y más')]], S.tab, 'tab');
    if (S.face === 'gr') return faces() + `<section><h1>${esc(c.n)}</h1><p class="s">${esc([c.t, tx(D.sectors[c.s])].join(' · '))}</p><p style="margin-top:.6rem">${live('px', c, 'span', 'price num')} ${live('chg', c)}</p><p class="s" style="margin-top:.2rem">${live('st', c)}</p>${live('aF', c, 'p', 'afl')}${live('al', c, 'p', 's')}</section>` + board(t) + futuresOf(t) + `<div id="more" data-t="${esc(t)}">${more_.get(t + lang) || ''}</div>`
      + `<section><button class="bt wide" data-do="face" data-v="an">${_('See what it is worth', 'Ver cuánto vale')}</button></section>`;
    return faces() + top + `<div style="margin-top:1.4rem">${tabs}</div><div id="part">${a ? PARTS[S.tab](c, a) : `<p class="s">${texts[lang] ? _('There is no written analysis for this company.', 'No hay análisis escrito de esta empresa.') : _('Loading the analysis…', 'Cargando el análisis…')}</p>`}</div>`;
  }
};
const moveText = () => `<p class="s">${_('The list is kept only on this phone. Nobody else can see it. Copy the code to keep a copy, or paste the one from the computer app (page “On your phone”).', 'La lista se guarda solo en este móvil. Nadie más puede verla. Copia el código para tener una copia, o pega el de la aplicación del ordenador (página «En tu móvil»).')}</p><div class="bts"><button class="bt" data-do="copy">${_('Copy my list', 'Copiar mi lista')}</button><button class="bt" data-do="paste">${_('Paste a list', 'Pegar una lista')}</button></div>${hosted && ios && !alone ? `<p class="s" style="margin-top:.6rem">${_('On an iPhone, the icon on the home screen keeps a list of its own: copy this one here and paste it there.', 'En el iPhone, el icono de la pantalla de inicio guarda su propia lista: copia esta aquí y pégala allí.')}</p>` : ''}`;
const hrefOf = t => C.has(t) ? `#c-${slug(t)}` : `#m-${slug(t)}`;
const quoteRow = c => { const m = mine[c.t] || {}, g = ok(m.n, m.c) && m.n > 0 ? c.p / m.c - 1 : NaN, note = [crossed(c), ok(m.n) && m.n > 0 ? `${digits(m.n, m.n % 1 ? 2 : 0)} ${_('shares', 'acciones')}${ok(g) ? `, ${pct(g, 1, true)} ${_('since you bought', 'desde la compra')}` : ''}` : '', m.note].filter(Boolean).join(' · ');
  return `<a class="rw qt" href="${hrefOf(c.t)}"><span class="nm"><b>${c.f?.length ? `<span class="fl">${c.f.map(FLAG).join('')}</span>` : ''}${esc(tx(c.n))}</b><span class="s">${live('sh', c)} · ${esc(c.t)}</span></span><i class="num s" data-l="hl" data-t="${esc(c.t)}">${LIVE.hl(c)}</i><span class="pr">${live('px', c, 'b', 'num')}${live('chg', c)}${live('af', c, 'span', 'af')}</span>${note ? `<span class="wy">${esc(note)}</span>` : ''}</a>`; };
const faces = () => seg([['an', _('Analysis', 'Análisis')], ['gr', _('Chart and data', 'Gráfico y datos')]], S.face, 'face');
/* the figures an exchange gives of any asset, from F */
function facts(t) {
  const f = F.get(t) || {}, x = X(t); if (!x) return '';
  const n = x.d ?? (x.p < 1 ? 4 : 2), u = v => ok(v) ? digits(v, n) : '–', was = ok(x.c) && x.k !== 'bond' ? x.p / (1 + x.c / 100) : f.b, hi = Math.max(f.yh ?? x.yh ?? -1, x.p), lo = Math.min(f.yl ?? x.yl ?? 1e99, x.p), h = f.h ?? x.h, l = f.l ?? x.l;
  const rows = [[_('Previous close', 'Cierre anterior'), u(was)], [_('Open', 'Apertura'), u(f.o)], [_('Range of the day', 'Rango del día'), ok(h, l) && h > l ? range(Math.min(l, x.p), Math.max(h, x.p), { ...x, d: n }) : '–'], [_('Range of the year', 'Rango del año'), hi > 0 && lo < 1e98 ? range(lo, hi, { ...x, d: n }) : '–'],
    [_('Volume', 'Volumen'), ok(f.v) && f.v ? big(f.v) : '–'], [_('Usual volume', 'Volumen medio'), f.av || '–'], [_('Market value', 'Capitalización'), f.mc || '–'], [_('P/E', 'PER'), ok(f.pe) ? times(f.pe) : '–'], [_('P/E, next year', 'PER previsto'), ok(x.pe) ? times(x.pe) : ok(f.fpe) ? times(f.fpe) : '–'],
    [_('Earnings per share', 'Beneficio por acción'), ok(f.eps) ? digits(f.eps, 2).replace(/^/, minus(f.eps, 2)) : '–'], [_('Dividend', 'Dividendo'), ok(f.dy) ? pct(f.dy / 100, 2) : ok(x.dy) ? pct(x.dy, 2) : '–'], ['Beta', ok(f.beta) ? digits(f.beta, 2) : '–'], [_('Results', 'Resultados'), x.ne ? day(x.ne, true) : '–'], [_('Ex-dividend', 'Ex-dividendo'), x.xd && until(x.xd) >= 0 ? day(x.xd, true) : '–']];
  if (x.k === 'future') rows.unshift([_('Follows', 'Sigue a'), x.of && X(x.of) ? `<a href="${hrefOf(x.of)}">${esc(tx(X(x.of).n))}</a>` : '–'], [_('Against spot', 'Frente al contado'), x.of ? LIVE.vs(x) : '–'], [_('Expiry', 'Vencimiento'), expiry(x.ex) || '–'], [_('One contract', 'Un contrato'), esc(tx(x.sz)) || '–'], [_('Exchange', 'Bolsa'), esc(x.vn) || '–'], [_('Open interest', 'Interés abierto'), x.oi ? big(x.oi) : '–']);
  return `<table class="rg">${rows.filter(r => r[1] !== '–').map(([k, v]) => `<tr><th>${k}</th><td class="num">${v}</td></tr>`).join('')}</table>`;
}
/* the live chart with its figures, for a company or for any other asset */
const board = (t, own = t) => `<section><div id="board" data-t="${esc(t)}"><p class="s" style="padding:7rem 0;text-align:center">${_('Loading the chart…', 'Cargando el gráfico…')}</p></div></section>`
  + block(_('Figures', 'Datos'), live('fa', X(own), 'div'));
/* futures: on their own list, and on the page of the index or the share they follow */
const expiry = ex => { const [y, m] = String(ex || '').split('-'); return m ? `${MONTHS[lang][m - 1]} ${y.slice(2)}` : ''; };
const drawnBy = x => x.of && X(x.of) && (x.fk === 's' || x.own || !x.cs && !(x.D?.length > 20)) ? x.of : x.t;          // the symbol whose history draws it
const futureRow = (x, more, short) => `<a class="rw as" href="#m-${slug(x.t)}"><span class="nm"><b>${x.f?.length ? `<span class="fl" aria-hidden="true">${x.f.map(FLAG).join('')}</span>` : ''}${esc(tx(x.n))}</b><span class="s">${live('sh', x)}${expiry(x.ex) ? ` · ${_('expires', 'vence')} ${expiry(x.ex)}` : ''}</span></span><span class="pr">${live('px', x, 'b', 'num')}${live('ch', x)}</span>${more ? `<span class="wy">${x.fk === 'i' ? _('Against its index', 'Frente a su índice') : _('Against spot', 'Frente al contado')} ${live('vs', x)}${short ? '' : x.sz ? ` · ${esc(x.vn)}, ${esc(tx(x.sz))}` : ` · ${esc(x.vn)}`}</span>` : ''}</a>`;
function futuresOf(t) {
  const xs = K ? [...A.values()].filter(x => x.of === t) : [], eu = K?.eurex?.[t], mute = K?.mute?.[t]; if (!xs.length && !eu && !mute) return '';
  const notes = [mute && _(`${mute[0]} has a future on it (${tx(mute[1])}), but its price did not arrive when this analysis was made.`, `${mute[0]} tiene un futuro sobre ella (${tx(mute[1])}), pero su precio no llegó al hacer este análisis.`),
    eu && _(`It ${xs.length || mute ? 'also has' : 'has'} a future on Eurex (code ${eu[0]}, ${digits(eu[1], 0)} shares, settled ${eu[2] ? 'in cash' : 'with shares'}), but that exchange does not give its price for free.`, `${xs.length || mute ? 'También tiene' : 'Tiene'} futuro en Eurex (código ${eu[0]}, ${digits(eu[1], 0)} acciones, se liquida ${eu[2] ? 'en dinero' : 'con acciones'}), pero esa bolsa no da su precio gratis.`)].filter(Boolean);
  return block(_('Futures', 'Futuros'), (xs.length ? `<div class="ls">${xs.map(x => futureRow(x, true)).join('')}</div>` : '') + notes.map(n => `<p class="s" style="margin-top:.6rem">${esc(n)}</p>`).join('')
    + `<p class="s" style="margin-top:.6rem">${_('A contract to buy or sell later at a price fixed today. Only a small deposit is paid, so gains and losses are many times larger. Its distance to the spot price is mostly interest less dividends; it is not a forecast.', 'Un contrato para comprar o vender más adelante a un precio fijado hoy. Solo se deposita una pequeña garantía, así que las ganancias y las pérdidas se multiplican. Su distancia con el contado son sobre todo intereses menos dividendos; no es una previsión.')}</p>`);
}
/* putting the list in another order: drag, or the two arrows */
const arranger = all => `<p class="s">${_('Drag a line by its handle, or use the arrows.', 'Arrastra cada línea por las rayas o usa las flechas.')}</p><div class="ls arr">${all.map((c, i) => `<div class="rw" data-k="${esc(c.t)}"><span class="nm"><b>${c.f?.length ? `<span class="fl">${c.f.map(FLAG).join('')}</span> ` : ''}${esc(tx(c.n))}</b><span class="s">${esc(c.t)}</span></span><span class="mvs"><button class="ib" data-do="up" data-v="${esc(c.t)}" aria-label="${_('Up', 'Subir')}: ${esc(tx(c.n))}"${i ? '' : ' disabled'}>${icon('up')}</button><button class="ib" data-do="down" data-v="${esc(c.t)}" aria-label="${_('Down', 'Bajar')}: ${esc(tx(c.n))}"${i < all.length - 1 ? '' : ' disabled'}>${icon('down')}</button><i class="ib" data-grip>${icon('grip')}</i></span></div>`).join('')}</div><button class="bt main wide" data-do="arranged">${_('Done', 'Listo')}</button>`;
function arrange(keys) { const old = mine; mine = {}; for (const k of [...keys, ...Object.keys(old)]) if (old[k]) mine[k] = old[k]; keep(); }
function step_(t, by) { const seen = Object.keys(mine).filter(X), i = seen.indexOf(t), j = i + by; if (i < 0 || j < 0 || j >= seen.length) return; [seen[i], seen[j]] = [seen[j], seen[i]]; arrange(seen); render(true); $(`[data-do=${by < 0 ? 'up' : 'down'}][data-v="${CSS.escape(t)}"]`)?.focus(); }
document.addEventListener('pointerdown', e => {
  const line = e.target.closest?.('[data-grip]')?.closest('[data-k]'); if (!line || e.button) return;
  const box = line.parentElement, middle = x => { const r = x.getBoundingClientRect(); return r.top + r.height / 2; }; let y = e.clientY;
  e.preventDefault(); line.classList.add('held');
  const place = () => {                                        // the line stays put in the page and the others go round it, so that the finger never loses it
    for (let n; (n = line.nextElementSibling) && y > middle(n);) box.insertBefore(n, line);
    for (let n; (n = line.previousElementSibling) && y < middle(n);) line.after(n);
  };
  const roll = setInterval(() => { const by = y < 120 ? -9 : y > innerHeight - 130 ? 9 : 0; if (by) { scrollBy(0, by); place(); } }, 16);
  const move_ = e => { y = e.clientY; place(); }, end = () => { clearInterval(roll); removeEventListener('pointermove', move_); removeEventListener('pointerup', end); removeEventListener('pointercancel', end); line.classList.remove('held'); arrange([...box.children].map(x => x.dataset.k)); if (S.arr) render(true); };
  addEventListener('pointermove', move_); addEventListener('pointerup', end); addEventListener('pointercancel', end);
});
const twoSides = on => seg([['markets', _('Prices', 'Precios')], ['world', _('World events', 'Actualidad')]], on, 'both');
const FLAG = f => f === 'un' ? '🌐' : /^[a-z]{2}$/.test(f) ? String.fromCodePoint(...[...f.toUpperCase()].map(c => 0x1F1A5 + c.charCodeAt(0))) : '';
const assetRow = x => `<a class="rw as" href="#m-${slug(x.t)}"><span class="nm"><b>${x.f?.length ? `<span class="fl" aria-hidden="true">${x.f.map(FLAG).join('')}</span>` : ''}${esc(tx(x.n))}</b><span class="s" data-l="sh" data-t="${esc(x.t)}">${LIVE.sh(x)}</span></span><span class="pr">${live('px', x, 'b', 'num')}${live('ch', x)}</span></a>`;
const partRow = c => { const own = C.get(c.t), inside = `<span class="nm"><b>${esc(c.n)}</b><span class="s">${esc(c.t)}</span></span><span class="pr">${live('px', c, 'b', 'num')}${live('ch', c)}</span>`; return own || assetOf.get(slug(c.t)) === c.t ? `<a class="rw" href="${hrefOf(c.t)}">${inside}</a>` : `<div class="rw">${inside}</div>`; };
const brief = c => tx(c.why).split(/(?<=\.) (?=[A-ZÁÉÍÓÚ])/).slice(0, 2).join(' ');
const cap = s => s ? s[0].toUpperCase() + s.slice(1) : s;
const dateRow = ([d, time, k, due]) => `<div class="rw"><span class="nm"><b>${esc(tx(D.world.kinds[k].title))}</b></span><span class="pr s num">${soon(d)}${time ? `, ${esc(time)}` : ''}</span><span class="wy">${esc(cap(tx(due)))}</span></div>`;
const told = (period, t) => { const x = D.causes[period]?.[t]; return x ? lang === 'es' && x[3].length ? x[3] : x[2] : []; };
const caused = (period, t) => told(period, t).length ? 'mv' : '', cause = (period, t) => told(period, t).length ? `<div class="mvn${S.sub === 'movers' ? ' n' : ''}">${news(told(period, t).slice(0, 1))}</div>` : '';
const written = () => `<p class="s" style="margin-bottom:.5rem">${_('Written', 'Escrito')}: ${stamp(D.built)}</p>`;
const dates = own => { const rows = own.flatMap(c => [[c.ne, _('Results', 'Resultados'), c], [c.xd, _('Ex-dividend', 'Ex-dividendo'), c]]).filter(([d]) => d && until(d) >= 0 && until(d) <= 120).sort((a, b) => a[0] < b[0] ? -1 : 1); return rows.length ? block(_('Their next dates', 'Sus próximas fechas'), `<div class="ls">${rows.map(([d, what, c]) => `<a class="rw" href="#c-${slug(c.t)}"><span class="nm"><b>${esc(c.n)}</b></span><span class="pr"><b class="num">${soon(d)}</b><span class="s">${what}</span></span></a>`).join('')}</div>`) : ''; };
function warnOld() {
  const hours = (Date.now() / 1000 - D.built) / 3600, d = new Date().getDay(), slack = d === 0 ? 48 : d === 1 ? 72 : d === 6 ? 36 : 30;
  return hours > slack ? `<p class="note">${_(`The analysis is from ${stamp(D.built)}.`, `El análisis es del ${stamp(D.built)}.`)} ${feed.on ? _('Prices are live.', 'Los precios sí son en directo.') : _('Prices may be old too.', 'Los precios también pueden ser antiguos.')}</p>` : '';
}
function found() {
  const q = fold(S.q.trim()), key = { gap: c => ok(gap(c)) ? (c.cf === 'L' && !q ? 100 : 0) - gap(c) : 999, quality: c => -(c.sc?.[1] ?? -1), size: c => -(c.cap || 0), rise: c => -(c.c ?? -99), fall: c => c.c ?? 99, div: c => -(c.dy || 0), pe: c => c.pe > 0 ? c.pe : 1e9, name: null }[S.sort];
  let cs = pool().filter(c => (!q || fold(c.n).includes(q) || fold(c.t).startsWith(q)) && (S.sector === 'any' || c.s === +S.sector));
  if (S.view === 'cheap') cs = cs.filter(c => side(verdict(c)) === 'cheap'); else if (S.view === 'dear') cs = cs.filter(c => side(verdict(c)) === 'dear'); else if (S.view === 'fair') cs = cs.filter(c => verdict(c) === 2); else if (S.view === 'sure') cs = cs.filter(c => c.cf !== 'L');
  cs.sort(key ? (a, b) => key(a) - key(b) : (a, b) => a.n.localeCompare(b.n));
  if (q) cs.sort((a, b) => (fold(b.t) === q) - (fold(a.t) === q) || fold(b.n).startsWith(q) - fold(a.n).startsWith(q));
  const extra = { div: c => _(`Dividend yield ${pct(c.dy)}`, `Rentabilidad por dividendo ${pct(c.dy)}`), pe: c => _(`P/E, next 12 months ${times(c.pe)}`, `PER, próximos 12 meses ${times(c.pe)}`), quality: c => _(`Quality ${c.sc?.[1] ?? '–'} of 100`, `Calidad ${c.sc?.[1] ?? '–'} de 100`), size: c => _(`Worth ${big(c.cap, 'USD')} on the market`, `Vale ${big(c.cap, 'USD')} en bolsa`) }[S.sort];
  const others = elsewhere(q); if (others && !cs.length) return others;
  return `<p class="s" style="margin-bottom:.4rem">${cs.length} ${cs.length === 1 ? _('company', 'empresa') : _('companies', 'empresas')}</p>` + list(cs.slice(0, S.shown), c => row(c, { why: extra?.(c) })) + (cs.length > S.shown ? `<button class="bt wide" data-do="longer">${_('Show more', 'Ver más')}</button>` : '') + others;
}
/* the same search among the markets and the companies of every index */
function elsewhere(q) {
  if (q.length < 2) return ''; if (!K) { marketsReady().then(yes => { if (yes && $('#found')) { $('#found').innerHTML = found(); follow(); } }).catch(() => {}); return ''; }
  const score = x => fold(x.t) === q || fold(x.t).split('.')[0] === q ? 0 : fold(tx(x.n)).startsWith(q) ? 1 : fold(tx(x.n)).includes(q) || fold(x.t).startsWith(q) ? 2 : 9;
  const hits = [...A.values()].filter(x => !C.has(x.t)).map(x => [score(x) + (x.as ? 0 : .5), x]).filter(h => h[0] < 9).sort((a, b) => a[0] - b[0]).slice(0, 15).map(h => h[1]);
  return hits.length ? block(_('In the markets', 'En los mercados'), `<div class="ls">${hits.map(x => x.as ? assetRow(x) : partRow(x)).join('')}</div>`) : '';
}

/* ── one company ───────────────────────────────────────────────────────── */
const PARTS = {
  sum: (c, a) => block('', `${seg([['1m', _('1M', '1M')], ['6m', '6M'], ['1y', _('1Y', '1A')], ['3y', _('3Y', '3A')], ['5y', _('5Y', '5A')], ['max', _('Max', 'Máx.')]], S.range, 'range')}<div class="cv" id="line"></div><div style="margin-top:.8rem">${reading(a.price)}</div>`)
    + block(_('For', 'A favor'), points(a.for.length ? a.for : [_('Nothing stands out in its favour in the numbers checked here.', 'Nada destaca a su favor en los números que se revisan aquí.')], 'for'))
    + block(_('Against', 'En contra'), points(a.against.length ? a.against : [_('No weakness shows in the numbers checked here. That is not the same as no risk.', 'No se ve ninguna debilidad en los números que se revisan aquí. Eso no significa que no haya riesgo.')], 'ag'))
    + block(_('Scores', 'Puntuaciones'), `<div class="sc">${[_('Value', 'Precio/valor'), _('Quality', 'Calidad'), _('Growth', 'Crecimiento'), _('Financial health', 'Solvencia'), _('Momentum', 'Momento')].map((n, i) => `<span>${n}</span><i style="--w:${c.sc?.[i] ?? 0}%"></i><b>${c.sc?.[i] ?? '–'}</b>`).join('')}</div><p class="s" style="margin:.6rem 0 .9rem">${_('0 to 100 against all companies and the same sector.', 'De 0 a 100 frente a todas las empresas y a su sector.')}</p>${reading(a.score)}`)
    + block(_('What would change this view', 'Qué cambiaría esta opinión'), points(a.watch)),
  why: (c, a) => {
    const y = a.why, v = a.value, word = { C: ['cheap', _('Looks cheap', 'Parece barata')], D: ['dear', _('Looks dear', 'Parece cara')], N: ['', _('Normal', 'Normal')] };
    return block(y.title, reading(y.note))
      + (y.bridge.length ? block(_('Where the gap comes from', 'De dónde sale la diferencia'), `<p class="s" style="margin-bottom:.7rem">${_('How far each method puts the fair value above (blue) or below (orange) the price.', 'Cuánto sitúa cada método el valor razonable por encima (azul) o por debajo (naranja) del precio.')}</p>` + split(y.bridge, x => x > 0 ? 'var(--cheap)' : 'var(--dear)', x => pct(x, 0, true))) : '')
      + (y.proof.length ? block(_('The evidence', 'Las pruebas'), `<div class="ls">${y.proof.map(([label, here, yard, what, s]) => `<div class="rw"><span class="nm" style="white-space:normal"><b style="white-space:normal">${esc(label)}</b></span><span class="pl ${word[s][0]}">${word[s][1]}</span><span class="wy"><b class="num" style="color:var(--ink)">${esc(here)}</b> ${_('against', 'frente a')} <b class="num" style="color:var(--ink)">${esc(yard)}</b>, ${esc(what)}</span></div>`).join('')}</div>`) : '')
      + (y.checks.length ? block(`${gap(c) > 0 ? _('Bargain or trap', '¿Ganga o trampa?') : _('Does it earn its price', '¿Merece su precio?')} ${y.checks.filter(x => x[0]).length}/${y.checks.length}`, `<table>${y.checks.map(([p, test, shown]) => `<tr><td class="${p ? 'yes' : 'no'}">${p ? _('Yes', 'Sí') : 'No'}</td><td>${esc(test)}<br><span class="s">${esc(shown)}</span></td></tr>`).join('')}</table>`) : '')
      + (y.doubts.length ? block(gap(c) > 0 ? _('Why the low price may be right', 'Por qué el precio bajo puede ser correcto') : _('Why the high price may be right', 'Por qué el precio alto puede ser correcto'), points(y.doubts)) : '')
      + (y.closers.length ? block(_('What could close the gap', 'Qué podría cerrar la diferencia'), points(y.closers)) : '')
      + (v ? block(_('What each method says it is worth', 'Cuánto vale según cada método'), span(v.methods.map(([n, x, w, how]) => ({ name: n, value: x, text: money(x, c.cur), sub: how })), c.p, c) + `<div style="margin-top:1.2rem">${reading(v.note)}</div>`) : '');
  },
  res: (c, a) => {
    const r = charts?.of[c.t]?.r, said = a.res || {}; if (!charts) return `<p class="s">${_('Loading…', 'Cargando…')}</p>`;
    const kinds = ['q', 'y'].filter(k => r?.[k]?.e?.length); if (!kinds.length) return `<p class="s">${_('There are no accounts of this company yet.', 'Aún no hay cuentas de esta empresa.')}</p>`;
    const on = kinds.includes(S.res) ? S.res : kinds[0], d = r[on], cur = r.cur, names = FIG(), has = Object.keys(names).filter(k => d[k]), fig = has.includes(S.fig) ? S.fig : has[0];
    const top = r.y?.e && (!r.q?.e || r.y.e.at(-1) > r.q.e.at(-1)) ? 'y' : 'q', t = r[top], z = t.e.length - 1, n = r.n || {};
    const cells = ['sales', 'op', 'profit', 'eps'].filter(k => ok(t[k]?.[z])).map(k => { const g = yoy(t, k, z); return `<div><span>${names[k]}</span><b>${amountOf(k, t[k][z], cur)}</b><em>${ok(g) ? `${move(g * 100, 1)} ${_('in a year', 'en un año')}` : ''}</em></div>`; }).join('');
    const next = c.ne && until(c.ne) >= 0 ? [`<div><span>${_('Date', 'Fecha')}</span><b>${day(c.ne, true)}</b></div>`, ok(n.eps) && `<div><span>${_('Expected profit per share', 'Beneficio por acción previsto')}</span><b>${money(n.eps, cur, 2)}</b><em>${ok(n.lo, n.hi) && n.lo < n.hi ? `${money(n.lo, cur, 2)} – ${money(n.hi, cur, 2)}` : ''}</em></div>`,
      ok(n.rev) && `<div><span>${_('Expected sales', 'Ventas previstas')}</span><b>${big(n.rev, cur)}</b><em>${ok(n.grow) ? `${move(n.grow * 100, 1)} ${_('in a year', 'en un año')}` : ''}</em></div>`].filter(Boolean).join('') : '';
    const order = d.e.map((e, i) => i).reverse().slice(0, 6), margin = (k, i) => ok(d[k]?.[i], d.sales?.[i]) && d.sales[i] > 0 && Math.abs(d[k][i] / d.sales[i]) < 10 ? pct(d[k][i] / d.sales[i]) : '–';
    const line = (name, cell) => { const cs = order.map(cell); return cs.every(x => x === '–') ? '' : `<tr><th>${name}</th>${cs.map(x => `<td class="r num">${x}</td>`).join('')}</tr>`; };
    const table = `<div class="tbl"><table class="per"><tr><th></th>${order.map(i => `<th class="r">${periodOf(d.e[i], on)}</th>`).join('')}</tr>${has.map(k => line(names[k], i => { const g = yoy(d, k, i); return !ok(d[k][i]) ? '–' : amountOf(k, d[k][i], cur) + (ok(g) && Math.abs(g) < 10 ? `<br><span class="s">${move(g * 100, 1)}</span>` : ''); })
      + (k === 'op' ? line(_('Operating margin', 'Margen operativo'), i => margin('op', i)) : k === 'profit' ? line(_('Net margin', 'Margen neto'), i => margin('profit', i)) : '')).join('')}</table></div>`;
    const days = r.d || [], eps = x => ok(x) ? minus(x, 3) + digits(x, Math.abs(x) < 1 ? 3 : 2) : '–', dated = days.some(x => x[0]), used = [2, 3, 4, 5].filter(i => days.some(x => ok(x[i])));
    const heads = { 2: _('Expected', 'Previsto'), 3: _('Reported', 'Publicado'), 4: _('Differ.', 'Difer.'), 5: _('Share', 'Acción') };
    return block(_('Latest results', 'Últimos resultados'), `<p class="s">${top === 'y' ? _('Year to ', 'Año hasta ') : _('Quarter to ', 'Trimestre hasta ')}${day(t.e[z], true)}</p><div class="fg" style="margin-top:.6rem">${cells}</div>${said.latest ? `<div style="margin-top:1.1rem">${reading(said.latest)}</div>` : ''}`)
      + block(_('Next results', 'Próximos resultados'), next ? `<div class="fg" style="margin-top:.4rem">${next}</div>${said.ahead ? `<div style="margin-top:1.1rem">${reading({ ...said.ahead, h: c.ne ? soonText(c.ne) : said.ahead.h })}</div>` : ''}` : `<p class="s">${_('The next date is not known yet.', 'Aún no se sabe la próxima fecha.')}</p>`)
      + block(_('Results one by one', 'Resultados uno a uno'), (kinds.length > 1 ? seg([['q', _('By quarter', 'Por trimestres')], ['y', _('By year', 'Por años')]], on, 'res') : '') + (d.e.length > 1 ? chips(has.map(k => [k, names[k]]), fig, 'fig', 'small') + `<div class="cv" data-bars="${fig}" data-from="${on}"></div>` : '') + table
        + `<p class="s" style="margin-top:.5rem">${on === 'q' ? _('The small figure is the change against the same quarter a year earlier.', 'La cifra pequeña es el cambio frente al mismo trimestre del año anterior.') : _('The small figure is the change against the year before.', 'La cifra pequeña es el cambio frente al año anterior.')}</p>`)
      + (days.length && used.length ? block(_('Against forecasts, and what the share did', 'Frente a lo previsto, y qué hizo la acción'), `<table class="dys"><tr><th>${dated ? _('First session', 'Primera sesión') : _('Quarter to', 'Trimestre hasta')}</th>${used.map(i => `<th class="r">${heads[i]}</th>`).join('')}</tr>${days.map(x => `<tr><td>${x[0] ? day(x[0], true) : dated ? '–' : periodOf(x[1], 'q')}${dated && x[1] ? `<br><span class="s">${_('quarter to ', 'trim. hasta ')}${periodOf(x[1], 'q')}</span>` : ''}</td>${used.map(i => `<td class="r num">${i < 4 ? eps(x[i]) : ok(x[i]) ? move(x[i] * 100, 1) : '–'}</td>`).join('')}</tr>`).join('')}</table><p class="s" style="margin:.5rem 0 1rem">${_('Expected and reported: profit per share. Analysts leave out one-off items, so it can differ from the accounts.', 'Previsto y publicado: beneficio por acción. Los analistas quitan lo extraordinario, así que puede no coincidir con las cuentas.')}</p>${said.moves ? reading(said.moves) : ''}`) : '');
  },
  biz: (c, a) => {
    const n = a.notes, d = charts?.of[c.t]?.a, columns = (key, name) => d?.[key] ? `<h3 style="margin:.2rem 0 .3rem">${name}</h3><div class="cv" data-bars="${key}"></div>` : '';
    const part = (key, name, r) => d?.[key] || r ? `<section>${columns(key, name)}<div style="margin-top:.6rem">${reading(r)}</div></section>` : '';
    return part('sales', _('Sales', 'Ventas'), n.growth) + part('profit', _('Net profit', 'Beneficio neto'), n.margin) + part('cash', _('Free cash flow', 'Flujo de caja libre'), n.cash)
      + (d?.debt ? part('debt', _('Net debt', 'Deuda neta'), n.debt) : part('equity', _('Shareholders\' equity', 'Patrimonio neto'), n.debt)) + (n.dividend ? block(_('Dividend', 'Dividendo'), reading(n.dividend)) : '')
      + (a.trends.length ? block(_('Trends in the business', 'Tendencias del negocio'), `<div class="ls">${a.trends.map(([l, dir, good, detail]) => `<div class="rw"><span class="nm"><b>${esc(l)}</b></span><b class="${good === null ? '' : good ? 'up' : 'down'}">${esc(dir)}</b><span class="wy">${esc(detail)}</span></div>`).join('')}</div>`) : '');
  },
  next: (c, a) => (a.steps.length ? block(_('Where the price could be', 'Dónde podría estar el precio'), span(a.steps.map(([l, lo, mid, hi]) => ({ name: l, lo, hi, mid, text: `${money(lo, c.cur)} – ${money(hi, c.cur)}`, sub: _('Centre ', 'Centro ') + money(mid, c.cur) })), c.p, c) + `<p class="s" style="margin:.8rem 0">${_('8 in 10 results should land inside each band.', '8 de cada 10 resultados deberían caer dentro de cada banda.')}</p>${reading(a.ahead)}`) : `<p class="s">${_('There is not enough data for a forecast.', 'No hay datos suficientes para una previsión.')}</p>`)
    + (a.cases.length ? block(_('Three business scenarios, three years out', 'Tres escenarios del negocio a tres años'), `<table><tr><th></th><th class="r">${_('Profit a year', 'Beneficio al año')}</th><th class="r">${_('Price', 'Precio')}</th><th class="r">${_('Return a year', 'Rentab. anual')}</th></tr>${a.cases.map(([n, p, r, g]) => `<tr><td><b>${esc(n)}</b></td><td class="r num">${pct(g, 1, true)}</td><td class="r num">${money(p, c.cur)}</td><td class="r num ${tone(r)}">${pct(r, 1, true)}</td></tr>`).join('')}</table><div style="margin-top:.9rem">${reading(a.scenes)}</div>`) : ''),
  news: c => {
    const got = NEWS[shard(c.t)];
    if (!got) return `<p class="s">${_('Loading the news…', 'Cargando las noticias…')}</p>`;
    const [en, es] = got[c.t] || [[], []], first = lang === 'es' ? es : en, second = lang === 'es' ? en : es;
    const own = first.length ? first : second, rest = first.length ? second : [];
    const search = `https://news.google.com/search?q=${encodeURIComponent(`"${c.n}"`)}${lang === 'es' ? '&hl=es&gl=ES&ceid=ES:es' : '&hl=en-US&gl=US&ceid=US:en'}`;
    const themes = affects(c).map(([k, why]) => { const t = D.world.themes.find(x => x.k === k); return t?.[lang]?.length ? block(tx(t.title), `<p class="s" style="margin-bottom:.3rem">${esc(why)}</p>` + news(t[lang].slice(0, 4)), `<a href="#world-news-${k}">${_('More', 'Más')}</a>`) : ''; }).join('');
    return block(_(`About ${c.n}`, `Sobre ${c.n}`), news(own) || `<p class="s">${_('No headlines about this company in the last three weeks.', 'No hay titulares sobre esta empresa en las tres últimas semanas.')}</p>`)
      + (rest.length ? block(lang === 'es' ? 'En la prensa en inglés' : 'In the Spanish press', news(rest)) : '')
      + `<div class="bts"><a class="bt" target="_blank" rel="noopener noreferrer" href="${esc(search)}">${_('More on Google News', 'Más en Google News')}</a></div>`
      + (themes ? block(_('News that affects it', 'Noticias que le afectan'), `<p class="s">${_('The themes that move this share most: first those measured on its own price, then those of its country and its sector.', 'Los temas que más mueven esta acción: primero los medidos en su propio precio, después los de su país y su sector.')}</p>`) + themes : '');
  },
  more: (c, a) => {
    const fx = c.fx?.map((x, i) => [tx(D.world.factors[i]), x]).filter(x => ok(x[1])) || [], ahead = [[c.ne, _('Company results', 'Resultados de la empresa'), _('Results days bring the largest moves of the year for most shares.', 'Los días de resultados traen los mayores movimientos del año en casi todas las acciones.')], [c.xd, _('Ex-dividend', 'Ex-dividendo'), _('Own it before this day to receive the next dividend.', 'Tenla antes de ese día para cobrar el próximo dividendo.')],
      ...D.world.ahead.filter(e => ['fed', 'us_cpi', ...(c.cur === 'EUR' ? ['ecb'] : [])].includes(e[2])).filter((e, i, l) => l.findIndex(x => x[2] === e[2]) === i).map(e => [e[0], tx(D.world.kinds[e[2]].title), cap(tx(e[3]))])].filter(([d]) => d && until(d) >= 0).sort((x, y) => x[0] < y[0] ? -1 : 1);
    const causes = ['day', 'week', 'month', 'high'].map(p => D.causes[p]?.[c.t]).filter(Boolean).filter((x, i, l) => l.findIndex(y => y[0] === x[0]) === i);
    const items = causes.map(([d, m, en, es]) => [d, m, lang === 'es' && es.length ? es : en]).filter(x => x[2].length);
    const facts = [[_('Market value', 'Valor en bolsa'), big(c.cap, 'USD')], [_('P/E, next 12 months', 'PER, próximos 12 meses'), times(c.pe)], [_('Dividend yield', 'Rentabilidad por dividendo'), pct(c.dy)], [c.kind === 'bank' || c.kind === 'insurer' ? _('Return on equity', 'Rentabilidad sobre recursos propios (ROE)') : _('Return on capital', 'Rentabilidad sobre el capital'), pct(c.rc, 0)], [_('Expected profit growth', 'Crecimiento esperado del beneficio'), pct(c.eg, 0, true)], [_('Net debt / EBITDA', 'Deuda neta / EBITDA'), ok(c.nd) ? times(c.nd) : '–'], [_('Usual yearly swing', 'Oscilación anual habitual'), pct(c.vol, 0)],
      ...[[2, _('Last year', 'Último año')], [4, _('Last five years', 'Últimos cinco años')]].map(([i, l]) => [l + _(' (with dividends)', ' (con dividendos)'), `<span class="${tone(c.ret?.[i])}">${pct(c.ret?.[i], 0, true)}</span>`])];
    return (ahead.length ? block(_('Dates ahead', 'Próximas fechas'), `<div class="ls">${ahead.map(([d, what, why]) => `<div class="rw"><span class="nm"><b>${esc(what)}</b></span><span class="num s">${soon(d)}</span><span class="wy">${esc(why)}</span></div>`).join('')}</div>`) : '')
      + items.map(([d, m, ns]) => block(`${day(d)}: ${pct(m, 1, true)}`, news(ns.map(n => [n[0], n[1], n[2], 0])))).join('')
      + block(_('What the world does to this share', 'Cómo afecta el mundo a esta acción'), (fx.length ? split(fx.map(([n, x]) => [cap(n), x]), x => x > 0 ? 'var(--up)' : 'var(--down)', x => pct(x, 1, true)) + '<div style="height:.8rem"></div>' : '') + (a.world ? reading(a.world) : ''))
      + (a.peers.length ? block(_('Similar companies', 'Empresas parecidas'), list(a.peers.map(t => C.get(t)).filter(Boolean))) : '') + block(_('Facts', 'Datos básicos'), `<table>${facts.map(([k, v]) => `<tr><td>${k}</td><td class="r num">${v}</td></tr>`).join('')}</table>`)
      + (a.about?.text ? block(_('What it does', 'A qué se dedica'), `<p>${esc(a.about.text)}</p>`) : '') + `<div class="bts"><a class="bt" target="_blank" rel="noopener noreferrer" href="https://finance.yahoo.com/quote/${encodeURIComponent(c.t)}">Yahoo Finance</a></div>`;
  }
};

/* the news themes that touch a company: measured links first, then its country, its sector and the whole market */
const FX_THEME = { rates: 'rates', oil: 'oil', dollar: 'dollar', chips: 'ai', china: 'china' };
const SECTOR_THEMES = { 'Financial Services': ['rates'], 'Real Estate': ['rates'], Utilities: ['rates', 'oil'], Energy: ['oil', 'conflict'], Technology: ['ai'], 'Basic Materials': ['commodities', 'china'],
  Industrials: ['economy', 'trade'], 'Consumer Cyclical': ['economy', 'trade'], 'Consumer Defensive': ['economy'], Healthcare: ['politics'], 'Communication Services': ['ai', 'politics'] };
function affects(c) {
  const out = [], add = (k, why) => { if (k && !out.some(x => x[0] === k) && D.world.themes.some(t => t.k === k)) out.push([k, why]); };
  (c.fx || []).map((x, i) => [x, i]).filter(([x]) => ok(x)).sort((p, q) => Math.abs(q[0]) - Math.abs(p[0]))
    .forEach(([x, i]) => add(FX_THEME[D.world.fk?.[i]], _(`In weeks with ${tx(D.world.factors[i])}, it did ${pct(Math.abs(x), 1)} ${x > 0 ? 'better' : 'worse'} than its market.`, `En semanas con ${tx(D.world.factors[i])}, le fue un ${pct(Math.abs(x), 1)} ${x > 0 ? 'mejor' : 'peor'} que a su mercado.`)));
  if (c.t.endsWith('.MC')) add('spain', _('It is a Spanish company.', 'Es una empresa española.'));
  const sector = D.sectors[c.s];
  for (const k of SECTOR_THEMES[sector?.[0]] || []) add(k, _(`It touches its sector, ${tx(sector).toLowerCase()}.`, `Afecta a su sector, ${tx(sector).toLowerCase()}.`));
  add('markets', _('The mood of the whole market moves almost every share.', 'El ánimo de todo el mercado mueve casi todas las acciones.'));
  return out.slice(0, 4);
}

/* the figures of a period, and their change against the same one a year earlier */
const FIG = () => ({ sales: _('Sales', 'Ventas'), gross: _('Gross profit', 'Beneficio bruto'), op: _('Operating profit', 'Beneficio operativo'), profit: _('Net profit', 'Beneficio neto'), eps: _('Profit per share', 'Beneficio por acción'), cash: _('Free cash flow', 'Caja libre') });
const amountOf = (k, v, cur) => !ok(v) ? '–' : k === 'eps' ? money(v, cur, 2) : big(v, cur);
const yoy = (d, k, i) => { const j = d.e.findIndex(e => Math.abs((when(d.e[i]) - when(e)) / 864e5 - 365) <= 20), v = d[k]; return j >= 0 && ok(v?.[i], v?.[j]) && v[j] > 0 ? v[i] / v[j] - 1 : NaN; };
const periodOf = (e, kind) => { const [y, m] = String(e || '').split('-'); return !m ? '–' : kind === 'y' && m === '12' ? y : `${MONTHS[lang][m - 1]} ${kind === 'y' ? y : y.slice(2)}`; };
const soonText = iso => { const n = until(iso); return n === 0 ? _('They come out today', 'Salen hoy') : n === 1 ? _('They come out tomorrow', 'Salen mañana') : _(`They come out in ${n} days`, `Salen en ${n} días`); };

/* ── drawings ──────────────────────────────────────────────────────────── */
function split(rows, colour, text) {                         // bars to both sides of zero
  const top = Math.max(...rows.map(r => Math.abs(r[1] || 0)), 1e-9);
  return `<div class="bb">${rows.map(([n, x]) => `<div><span>${esc(tx(n))}</span><i><u style="--c:${colour(x)};${x >= 0 ? 'left' : 'right'}:50%;width:${(Math.abs(x || 0) / top * 49).toFixed(1)}%"></u></i><b class="num">${text(x)}</b></div>`).join('')}</div>`;
}
function span(rows, now, c) {                                // values or ranges on one shared scale, with today's price
  const all = rows.flatMap(r => [r.value, r.lo, r.hi]).filter(v => ok(v)).concat(now); let lo = Math.log(Math.min(...all)), hi = Math.log(Math.max(...all)); const pad = (hi - lo) * .04 + .01; lo -= pad; hi += pad;
  const x = v => ((Math.log(v) - lo) / (hi - lo) * 100).toFixed(1) + '%';
  return `<p class="ky"><span><i style="width:0;height:1rem;border-left:2px dashed var(--ink2);border-radius:0;background:none;vertical-align:-2px"></i>${_('Price now', 'Precio ahora')} ${money(now, c.cur)}</span></p><div class="sp">${rows.map(r => `<div><p><span>${esc(r.name)}</span><b>${r.text}</b></p><div class="ax"><i class="tr"></i>${ok(r.lo) ? `<i class="rg" style="left:${x(r.lo)};width:${(parseFloat(x(r.hi)) - parseFloat(x(r.lo))).toFixed(1)}%"></i><i class="md" style="left:${x(r.mid)}"></i>` : ''}<i class="nw" style="left:${x(now)}"></i>${ok(r.value) ? `<i class="dt" style="left:${x(r.value)};--c:var(--${r.value >= now ? 'cheap' : 'dear'})"></i>` : ''}</div>${r.sub ? `<span class="s">${esc(r.sub)}</span>` : ''}</div>`).join('')}</div>`;
}
function series(t) {
  if (S.range === 'max') {                                    // since the start: asked for the first time it is needed
    const d = DEEP.get(t);
    if (!d) {
      if (!DEEP.has(t)) { DEEP.set(t, null); deepRows(t).then(r => { DEEP.set(t, r); const l = $('#line'); if (l && S.range === 'max') line(l, t); }).catch(() => DEEP.delete(t)); }
      return [];
    }
    const pts = d.map(b => [new Date(b[0] * 1000).toISOString().slice(0, 10), b[4]]), now = X(t)?.p;
    if (pts.length && ok(now)) pts[pts.length - 1] = [pts.at(-1)[0], now];
    return pts;
  }
  if (!C.has(t) && A.get(t)?.as) {
    const c = A.get(t), [row, dates, n] = { '1m': [c.D, K.day, 22], '6m': [c.D, K.day, 130], '1y': [c.W, K.week, 53], '3y': [c.W, K.week, 157], '5y': [c.W, K.week, 262] }[S.range];
    const pts = !row?.length ? [] : dates.map((d, i) => [d, row[i + 1] === null ? null : row[i + 1] / row[0]]).filter(p => p[1] !== null).slice(-n);
    if (pts.length && ok(c.p)) pts[pts.length - 1] = [pts.at(-1)[0], c.p];
    return pts;
  }
  const of = charts?.of[t], c = C.get(t) || M(t);
  if (!of) return [];
  const [src, dates, n] = { '1m': ['d', 'day', 22], '6m': ['d', 'day', 130], '1y': ['w', 'week', 53], '3y': ['w', 'week', 157], '5y': ['w', 'week', 262] }[S.range], k = of[src][0];
  const pts = charts[dates].map((d, i) => [d, of[src][i + 1] === null ? null : of[src][i + 1] / k]).filter(p => p[1] !== null).slice(-n);
  if (pts.length && ok(c?.p)) pts[pts.length - 1] = [pts.at(-1)[0], c.p];
  return pts;
}
function line(el, t) {
  const c = X(t), pts = series(t);
  if (pts.length < 3) { el.innerHTML = `<p class="s">${charts && !(S.range === 'max' && !DEEP.get(t)) ? _('No price history.', 'Sin histórico de precios.') : _('Loading the chart…', 'Cargando el gráfico…')}</p>`; return; }
  const W = el.clientWidth || 340, H = 230, L = 2, R = W - 2, T = 14, B = H - 24, ps = pts.map(p => p[1]);
  let lo = Math.min(...ps), hi = Math.max(...ps); const room = hi - lo || hi * .1;
  const seen = ok(c.fv) && c.fv > lo - room * .9 && c.fv < hi + room * .9;
  if (seen) { lo = Math.min(lo, c.fv); hi = Math.max(hi, c.fv); }
  const pad = (hi - lo) * .07; lo -= pad; hi += pad;
  const x = i => L + (R - L) * i / (pts.length - 1), y = v => B - (B - T) * (v - lo) / (hi - lo), clip = v => Math.max(T, Math.min(B, y(v)));
  const step = [1, 2, 2.5, 5, 10].map(k => k * 10 ** Math.floor(Math.log10((hi - lo) / 3))).find(s => (hi - lo) / s <= 4) || hi - lo, grid = []; for (let v = Math.ceil(lo / step) * step; v < hi; v += step) grid.push(v);
  const first = pts[0][1], change = c.p / first - 1, ticks = [0, .33, .66, 1].map(f => Math.round(f * (pts.length - 1)));
  const label = i => { const d = when(pts[i][0]); return S.range === '1m' || S.range === '6m' ? day(d) : S.range === 'max' ? String(d.getFullYear()) : `${MONTHS[lang][d.getMonth()]} ${String(d.getFullYear()).slice(2)}`; };
  const fairText = `${_('Fair value', 'Valor razonable')} ${money(c.fv, c.cur)}`, wide = fairText.length * 7.2;
  const spot = !seen ? null : [[R, 'end', -6], [R, 'end', 16], [L, 'start', -6], [L, 'start', 16]].map(([px, anchor, dy]) => {     // the corner the price line leaves free
    const at = y(c.fv) + dy - 4, hit = pts.filter((p, i) => (anchor === 'end' ? x(i) > R - wide - 6 : x(i) < wide + 6) && Math.abs(y(p[1]) - at) < 13).length;
    return { px, anchor, dy, hit: hit + (at < T + 4 || at > B - 4 ? 99 : 0) };
  }).reduce((a, b) => b.hit < a.hit ? b : a);
  const base = `<b>${pct(change, 1, true)}</b> <span class="s">${_('in this period', 'en este periodo')}${ok(c.fv) ? (seen ? '' : `. ${_('The fair value', 'El valor razonable')} (${money(c.fv, c.cur)}) ${_('is off this chart', 'queda fuera del gráfico')}`) : ''}</span>`;
  el.innerHTML = `<p class="tip">${base}</p><svg viewBox="0 0 ${W} ${H}" height="${H}" role="img" aria-label="${esc(`${c.n}: ${money(first, c.cur)} → ${money(c.p, c.cur)}`)}">`
    + grid.map(v => `<line x1="${L}" x2="${R}" y1="${y(v)}" y2="${y(v)}" stroke="var(--grid)"/>${spot && Math.abs(y(v) - y(c.fv)) < 20 ? '' : `<text x="${L}" y="${y(v) - 4}">${money(v, c.cur, step < 1 ? 2 : 0)}</text>`}`).join('')
    + (ok(c.lo, c.hi) && clip(c.lo) - clip(c.hi) > 1 ? `<rect x="${L}" width="${R - L}" y="${clip(c.hi)}" height="${clip(c.lo) - clip(c.hi)}" fill="var(--axis)" opacity=".22"/>` : '')
    + (seen ? `<line x1="${L}" x2="${R}" y1="${y(c.fv)}" y2="${y(c.fv)}" stroke="var(--ink2)" stroke-dasharray="5 4" stroke-width="1.5"/>` : '')
    + `<path d="M${pts.map((p, i) => `${x(i).toFixed(1)},${y(p[1]).toFixed(1)}`).join('L')}" fill="none" stroke="var(--cheap)" stroke-width="2" stroke-linejoin="round"/><circle cx="${R - 3}" cy="${y(c.p)}" r="4.500" fill="var(--cheap)" stroke="var(--page)" stroke-width="2"/>`
    + (spot ? `<text x="${spot.px}" y="${y(c.fv) + spot.dy}" text-anchor="${spot.anchor}" style="fill:var(--ink);font-weight:600">${fairText}</text>` : '')
    + ticks.map((i, k) => `<text x="${x(i)}" y="${H - 6}" text-anchor="${k === 0 ? 'start' : k === 3 ? 'end' : 'middle'}">${label(i)}</text>`).join('') + `<g class="cr" visibility="hidden"><line y1="${T}" y2="${B}" stroke="var(--ink2)"/><circle r="5" fill="var(--cheap)" stroke="var(--page)" stroke-width="2"/></g></svg>`;
  const svg = $('svg', el), tip = $('.tip', el), cr = $('.cr', el);
  const at = e => { const i = Math.max(0, Math.min(pts.length - 1, Math.round((e.clientX - svg.getBoundingClientRect().left - L) / (R - L) * (pts.length - 1)))); cr.setAttribute('visibility', 'visible'); const l = cr.firstChild; l.setAttribute('x1', x(i)); l.setAttribute('x2', x(i)); cr.lastChild.setAttribute('cx', x(i)); cr.lastChild.setAttribute('cy', y(pts[i][1])); tip.innerHTML = `<b class="num">${money(pts[i][1], c.cur)}</b> <span class="s">${day(pts[i][0], true)}, ${pct(c.p / pts[i][1] - 1, 1, true)} ${_('until now', 'hasta ahora')}</span>`; };
  const off = () => { cr.setAttribute('visibility', 'hidden'); tip.innerHTML = base; };
  svg.onpointerdown = at; svg.onpointermove = at; svg.onpointerleave = off; svg.onpointercancel = off;
}
function columns(el, t) {
  const from = el.dataset.from, r = charts?.of[t]?.r, a = from ? { ...r[from], y: r[from].e.map(e => periodOf(e, from)), cur: r.cur } : charts?.of[t]?.a, v = a?.[el.dataset.bars]; if (!v) return;
  const big = (x, cur) => amountOf(el.dataset.bars, x, cur);
  const W = el.clientWidth || 340, H = 170, T = 22, B = H - 22, hi = Math.max(0, ...v.filter(v => ok(v))), lo = Math.min(0, ...v.filter(v => ok(v))), y = x => T + (B - T) * (hi - x) / (hi - lo || 1), w = W / v.length, bw = Math.min(w * .68, 46);
  const last = v.length - 1, shown = new Set([0, last, v.indexOf(Math.max(...v.filter(v => ok(v))))]), room = W / v.length > 62;
  el.innerHTML = `<svg viewBox="0 0 ${W} ${H}" height="${H}" role="img" aria-label="${esc(a.y.map((q, i) => `${q}: ${big(v[i], a.cur)}`).join(', '))}"><line x1="0" x2="${W}" y1="${y(0)}" y2="${y(0)}" stroke="var(--axis)"/>${v.map((x, i) => !ok(x) ? '' : `<rect data-i="${i}" x="${i * w + (w - bw) / 2}" width="${bw}" y="${Math.min(y(x), y(0))}" height="${Math.max(Math.abs(y(x) - y(0)), 1)}" rx="3" fill="${i === last ? 'var(--cheap)' : 'var(--axis)'}"/>${room || (shown.has(i) && (i === last || last - i > 1)) ? `<text x="${Math.max(0, Math.min(W, i * w + w / 2))}" y="${x >= 0 ? y(x) - 6 : y(x) + 15}" text-anchor="${!room && i === 0 ? 'start' : !room && i === last ? 'end' : 'middle'}" ${!room && (i === 0 || i === last) ? `dx="${i ? w / 2 : -w / 2}"` : ''} style="fill:var(--ink)">${big(x, a.cur)}</text>` : ''}`).join('')}${a.y.map((q, i) => `<text x="${i * w + w / 2}" y="${H - 5}" text-anchor="middle">${from ? v.length > 7 && (last - i) % 2 ? '' : q : v.length > 6 ? "'" + String(q).slice(2) : q}</text>`).join('')}</svg><p class="tip s"></p>`;
  $('svg', el).onpointerdown = e => { const i = Math.max(0, Math.min(last, Math.floor((e.clientX - $('svg', el).getBoundingClientRect().left) / w))); $('.tip', el).textContent = `${a.y[i]}: ${big(v[i], a.cur)}${i && ok(v[i], v[i - 1]) && v[i - 1] > 0 ? ` (${pct(v[i] / v[i - 1] - 1, 0, true)})` : ''}`; };
}
function draw() { $$('[data-rc]').forEach(rateChart); mountBoard(); let [p, t] = route(); if (p === 'm') t = assetOf.get(t); if (!(p === 'c' ? C : p === 'm' ? A : new Map()).has(t)) return; const l = $('#line'); if (l) line(l, t); $$('[data-bars]').forEach(el => columns(el, t)); }

/* ── putting it on screen ──────────────────────────────────────────────── */
let installer = null, lastRoute = '';
const TITLES = () => ({ markets: _('Markets', 'Mercados'), today: 'Stock Analyzer', companies: _('Companies', 'Empresas'), ideas: _('Ideas', 'Ideas'), world: _('World events', 'Actualidad mundial'), mine: _('My list', 'Mi lista'), about: _('About and settings', 'Ajustes y fiabilidad') });
function render(keepScroll) {
  if (!D) return;
  let [p, a, b] = route(); if (!PAGES[p]) { p = 'today'; a = b = undefined; }
  const c = p === 'c' ? C.get(a) : null, as = p === 'm' ? A.get(assetOf.get(a)) : null, at = scrollY, tabsAt = $$('.ch').map(x => x.scrollLeft);
  document.documentElement.lang = lang; document.title = c ? c.n : as ? tx(as.n) : TITLES()[p] || 'Stock Analyzer';
  $('#top').innerHTML = (p === 'c' || p === 'm' || p === 'about' ? `<button class="ib" data-do="back" aria-label="${_('Back', 'Volver')}">${icon('back')}</button>` : '') + `<div class="ttl">${esc(c ? c.n : as ? tx(as.n) : p === 'm' ? _('Markets', 'Mercados') : TITLES()[p] || '')}<span class="now" id="now">${nowText()}</span></div>`
    + (c ? `${mine[c.t] ? `<button class="ib" data-do="edit" data-v="${esc(c.t)}" aria-label="${_('My shares and alerts', 'Mis acciones y avisos')}">${icon('edit')}</button>` : ''}<button class="ib${mine[c.t] ? ' on' : ''}" data-do="star" data-v="${esc(c.t)}" aria-pressed="${!!mine[c.t]}" aria-label="${_('Follow', 'Seguir')}">${icon('star')}</button>` : as ? `<button class="ib${mine[as.t] ? ' on' : ''}" data-do="star" data-v="${esc(as.t)}" aria-pressed="${!!mine[as.t]}" aria-label="${_('Follow', 'Seguir')}">${icon('star')}</button>` : p === 'about' ? '' : `${p === 'companies' ? '' : `<a class="ib" href="#companies" aria-label="${_('Find a company', 'Busca una empresa')}">${icon('find')}</a>`}<a class="ib" href="#about" aria-label="${_('About and settings', 'Ajustes y fiabilidad')}">${icon('more')}</a>`);
  $('#tabs').innerHTML = [['today', 'home', _('Today', 'Hoy')], ['companies', 'all', _('Companies', 'Empresas')], ['ideas', 'ideas', _('Ideas', 'Ideas')], ['markets', 'markets', _('Markets', 'Mercados')], ['mine', 'star', _('My list', 'Mi lista')]].map(([k, i, n]) => `<a href="#${k}"${k === p || k === 'markets' && (p === 'm' || p === 'world') ? ' aria-current="page"' : ''}>${icon(i)}${n}</a>`).join('');
  const had = $('#board'); $('#page').innerHTML = PAGES[p](a, b);
  const now = $('#board'); if (now && had?.busy === lang && had.dataset.t === now.dataset.t) now.replaceWith(had);       // the chart stays as the reader left it
  if (keepScroll) { scrollTo(0, at); $$('.ch').forEach((x, i) => { x.scrollLeft = tabsAt[i] || 0; }); }
  $$('.ch [aria-pressed="true"]').forEach(x => { const box = x.parentElement; if (x.offsetLeft + x.offsetWidth > box.scrollLeft + box.clientWidth || x.offsetLeft < box.scrollLeft) box.scrollLeft = x.offsetLeft - 24; });
  draw(); follow(); askCnbc();
  if (p === 'm' || p === 'markets' || p === 'c' && S.face === 'gr' || (p === 'mine' || p === 'today') && Object.keys(mine).some(t => !C.has(t))) marketsReady().then(yes => { if (yes && ['m', 'markets', 'mine', 'today', 'c'].includes(route()[0])) render(true); }).catch(() => { if (p === 'm' || p === 'markets') $('#page').innerHTML = `<p class="s">${_('The markets could not be loaded. Check the connection.', 'No se pudieron cargar los mercados. Comprueba la conexión.')}</p>`; });
  if (p === 'c' && a && !NEWS[shard(a)]) heard(a).then(() => { if (route()[1] === a && S.tab === 'news') render(true); });
  if (p === 'c' && S.face !== 'gr') Promise.all([texts[lang] ? null : said(), charts ? null : drawn()]).then(r => { if (r.some(Boolean) && route()[1] === a) render(true); }).catch(() => { const x = $('#part'); if (x) x.innerHTML = `<p class="s">${_('The analysis could not be loaded. Check the connection and open the company again.', 'No se pudo cargar el análisis. Comprueba la conexión y vuelve a abrir la empresa.')}</p>`; });
}
const scrolls = {};
/* Every screen carries its number in the browser's own history, so the arrow knows whether there is one to go back to, also after the page was closed and opened again. */
let steps = history.state?.step ?? 0;
const mark = n => { steps = n; try { history.replaceState({ step: n }, ''); } catch { /* a page inside another one */ } };
addEventListener('hashchange', () => {
  const now = location.hash, to = history.state?.step, back = to !== undefined && to < steps; if (to === undefined) mark(steps + 1); else steps = to;
  scrolls[lastRoute] = scrollY; lastRoute = now; S.arr = false; if (!back) S.shown = 40; if ($('#box').open) $('#box').close(); render(); scrollTo(0, back ? scrolls[now] || 0 : 0); offered();
});
function up_() {                                              // nothing behind: the list this screen belongs to
  const to = { c: '#companies', m: '#markets' }[route()[0]] || '#today'; try { history.replaceState({ step: 0 }, '', to); } catch { location.hash = to; return; }
  steps = 0; lastRoute = to; S.arr = false; render(); scrollTo(0, 0);
}
/* the computer app draws a square code that opens the page with the user's list in the address, after the #, which is never sent anywhere */
function offered() { const code = /^#list-(SA1\.[\w-]+)$/.exec(location.hash)?.[1]; if (!code) return; history.replaceState(history.state, '', '#mine'); lastRoute = '#mine'; render(); ACT.paste(null, code); $('#box h2').textContent = _('Add the list from your computer?', '¿Añadir la lista del ordenador?'); }
const go = h => { location.hash = h; };

const ACT = {
  scope: v => { S.scope = v; store.set('scope', v); S.shown = 40; render(true); }, period: v => { S.period = v; render(true); }, dir: v => { S.dir = v; render(true); }, fall: v => { S.fall = v; render(true); }, range: v => { S.range = v; $$('[data-do=range]').forEach(b => b.setAttribute('aria-pressed', b.dataset.v === v)); draw(); },
  rank: v => { S.rank = v; go('ideas-rankings-' + v); }, short: v => { S.short = v; go('ideas-lists-' + v); }, theme: v => { S.theme = v; go('world-news-' + v); }, mk: v => { S.mk = v; go('markets-' + v); }, face: v => { S.face = v; store.set('face', v); render(true); if (v === 'an' || scrollY > 300) scrollTo(0, 0); }, mv: v => { S.mv = v; store.set('mv', v); render(true); }, order: v => { if (v === 'arr') { S.arr = true; v = 'own'; } S.order = v; store.set('order', v); render(true); }, both: v => go(v), ideas: v => go('ideas-' + v), world: v => go('world-' + v), days: v => { S.days = v; render(true); }, cal: v => { S.cal = v; render(true); },
  tab: v => { S.tab = v; render(true); }, longer: () => { S.shown += 40; $('#found').innerHTML = found(); follow(); }, lang: v => { lang = v; store.set('lang', v); render(true); },
  back: () => { if (!(steps > 0)) { up_(); return; } const was = location.hash; history.back(); setTimeout(() => { if (location.hash === was) up_(); }, 600); },
  up: t => step_(t, -1), down: t => step_(t, 1), arranged: () => { S.arr = false; render(); scrollTo(0, 0); }, res: v => { S.res = v; render(true); }, fig: v => { S.fig = v; render(true); },
  irs: v => { S.irs = v; render(true); }, irb: v => { S.irb = v; render(true); }, iry: v => { S.iry = Number(v); render(true); }, ird: v => { S.ird = v; render(true); }, ire: v => { S.ire = v; render(true); },
  star: t => { if (mine[t]) { const m = mine[t]; if (Object.keys(m).some(k => m[k] !== undefined && m[k] !== '') && !sure) { ask(t); return; } delete mine[t]; } else mine[t] = {}; sure = false; if (!keep()) tell(_('This browser does not let the page save anything, so the list will be lost when you close it.', 'Este navegador no deja que la página guarde nada, así que la lista se perderá al cerrarla.')); render(true); },
  edit: t => form(t), drop: t => { sure = true; $('#box').close(); ACT.star(t); }, close: () => $('#box').close(),
  copy: async () => { const code = pack(); try { await navigator.clipboard.writeText(code); tell(_('Copied. Paste it wherever you want to keep it.', 'Copiado. Pégalo donde quieras guardarlo.')); } catch { box(`<h2>${_('Copy this code', 'Copia este código')}</h2><textarea readonly id="code">${esc(code)}</textarea><div class="bts"><button class="bt main" data-do="close">${_('Done', 'Hecho')}</button></div>`); $('#code').select(); } },
  paste: (b, code = '') => { box(`<h2>${_('Paste a list', 'Pegar una lista')}</h2><form id="in"><textarea id="code" required placeholder="${_('Paste the code here', 'Pega aquí el código')}">${esc(code)}</textarea><p class="s" id="err">${_('It is added to what you already have.', 'Se añade a lo que ya tienes.')}</p><div class="two"><button class="bt" type="button" data-do="close">${_('Cancel', 'Cancelar')}</button><button class="bt main">${_('Add', 'Añadir')}</button></div></form>`); },
  install: async () => { installer?.prompt(); installer = null; }, check: async b => { const old = D.built; await renew(true); tell(D.built > old ? _('New data loaded.', 'Datos nuevos cargados.') : _('This is the newest analysis there is.', 'Este es el análisis más reciente que hay.')); },
};
let sure = false;
const box = html => { const d = $('#box'); d.innerHTML = html; if (!d.open) d.showModal(); };
const tell = text => box(`<p>${esc(text)}</p><div class="bts"><button class="bt main" data-do="close">${_('OK', 'Vale')}</button></div>`);
const ask = t => box(`<p>${_('Remove it from your list, with its shares and alerts?', '¿Quitarla de tu lista, con sus acciones y avisos?')}</p><div class="bts"><button class="bt" data-do="close">${_('Keep it', 'Dejarla')}</button><button class="bt main" data-do="drop" data-v="${esc(t)}">${_('Remove', 'Quitar')}</button></div>`);
const amount = s => { s = String(s).replace(/[\s€$]/g, ''); if (!s) return undefined; if (s.includes(',') && s.includes('.')) s = s.lastIndexOf(',') > s.lastIndexOf('.') ? s.replace(/\./g, '').replace(',', '.') : s.replace(/,/g, ''); else s = s.replace(',', '.'); const x = Number(s); return isFinite(x) && x >= 0 ? x : undefined; };
function form(t) {
  const c = C.get(t), m = mine[t] || {}, f = (id, name, v) => `<label>${name}<input id="${id}" inputmode="decimal" autocomplete="off" value="${ok(v) ? String(v).replace('.', _('.', ',')) : ''}"></label>`;
  box(`<h2>${esc(c.n)}</h2><form id="own" data-t="${esc(t)}"><div class="two">${f('own-n', _('Shares you own', 'Acciones que tienes'), m.n)}${f('own-c', _('Paid for each', 'Pagado por cada una') + ` (${SIGN[c.cur] || c.cur})`, m.c)}</div><div class="two">${f('own-lo', _('Mark it below', 'Avisar por debajo de'), m.lo)}${f('own-hi', _('Mark it above', 'Avisar por encima de'), m.hi)}</div><label>${_('Note', 'Nota')}<input id="own-note" maxlength="200" value="${esc(m.note || '')}"></label><p class="s">${_('The mark shows when you open the page. A web page cannot send you a notice while it is closed.', 'El aviso se ve al abrir la página. Una web no puede avisarte mientras está cerrada.')}</p><div class="two"><button class="bt" type="button" data-do="close">${_('Cancel', 'Cancelar')}</button><button class="bt main">${_('Save', 'Guardar')}</button></div></form>`);
}
document.addEventListener('click', e => { const b = e.target.closest('button[data-do]'); if (b) ACT[b.dataset.do]?.(b.dataset.v); });
document.addEventListener('change', e => { if (e.target.closest?.('#mo')) { mortgageRead(); return; } const k = e.target.dataset?.do; if (e.target.tagName === 'SELECT' && k) { S[k] = e.target.value; S.shown = 40; $('#found').innerHTML = found(); follow(); } });
document.addEventListener('input', e => { if (e.target.closest?.('#mo')) { mortgageRead(); return; } if (e.target.id === 'q') { S.q = e.target.value; S.shown = 40; $('#found').innerHTML = found(); follow(); } });
document.addEventListener('submit', async e => {
  e.preventDefault();
  if (e.target.id === 'own') { const t = e.target.dataset.t, v = i => amount($('#own-' + i).value); mine[t] = { n: v('n'), c: v('c'), lo: v('lo'), hi: v('hi'), note: $('#own-note').value.trim() || undefined }; keep(); $('#box').close(); render(true); }
  if (e.target.id === 'in') { await marketsReady().catch(() => {}); const n = unpack($('#code').value); if (n < 0) $('#err').textContent = _('That is not a valid code. Copy it whole, from the first character to the last.', 'Ese código no es válido. Cópialo entero, del primer carácter al último.'); else { keep(); $('#box').close(); if (route()[0] !== 'mine') go('mine'); render(true); tell(_(`${n} added.`, `${n} añadidas.`) + (unpack.missed ? ' ' + _(`Not covered by this page: ${unpack.missed}.`, `No están en esta página: ${unpack.missed}.`) : '')); } }
});
/* the code is the list itself: [[ticker, shares, paid, below, above, note], …] */
const pack = () => { const b = new TextEncoder().encode(JSON.stringify(Object.entries(mine).map(([t, m]) => { const r = [t, m.n ?? null, m.c ?? null, m.lo ?? null, m.hi ?? null, m.note || null]; while (r.at(-1) === null) r.pop(); return r; })));
  return 'SA1.' + btoa(String.fromCharCode(...b)).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, ''); };
function unpack(code) {
  try {
    const raw = code.trim().replace(/\s/g, ''); if (!raw.startsWith('SA1.')) return -1;
    const rows = JSON.parse(new TextDecoder().decode(Uint8Array.from(atob(raw.slice(4).replace(/-/g, '+').replace(/_/g, '/')), c => c.charCodeAt(0)))), good = rows.filter(r => typeof r[0] === 'string' && (C.has(r[0]) || A.has(r[0]))), n = x => typeof x === 'number' && isFinite(x) && x >= 0 ? x : undefined;
    for (const [t, s, c, lo, hi, note] of good) mine[t] = { n: n(s), c: n(c), lo: n(lo), hi: n(hi), note: typeof note === 'string' && note ? note.slice(0, 200) : undefined };
    unpack.missed = rows.filter(r => typeof r[0] === 'string' && !C.has(r[0]) && !A.has(r[0])).map(r => r[0].slice(0, 12)).join(', ');
    return good.length;
  } catch { return -1; }
}

/* ── live prices, straight from Yahoo's stream ─────────────────────────── */
const feed = { on: false, last: 0, socks: [], failed: 0, opened: false, want: [], timer: 0, shown: [], asked: new Map() };
const feedText = () => { const fresh = Date.now() - feed.last < 9e4; return `<span class="dot${fresh ? ' on' : ''}"></span>${fresh ? _('Live prices', 'Precios en directo') : `${_('Prices at', 'Precios de las')} ${stamp(Math.max(D.built, feed.last / 1000))}`}`; };
const nowText = () => { const [p, t] = route(), c = p === 'c' && C.get(t); return c ? `<span class="dot${Date.now() - feed.last < 9e4 ? ' on' : ''}"></span><b class="num">${money(c.p, c.cur)}</b> ${move(c.c)}` : feedText(); };
function decode(text) {                                       // the few fields needed from Yahoo's binary message
  const b = Uint8Array.from(atob(text), c => c.charCodeAt(0)), v = new DataView(b.buffer), o = {}; let i = 0;
  const varint = () => { let r = 0, m = 1, x; do { x = b[i++]; r += (x & 127) * m; m *= 128; } while (x & 128 && i < b.length); return r; };
  while (i < b.length) {
    const key = varint(), f = Math.floor(key / 8), w = key & 7;
    if (w === 2) { const n = varint(); if (f === 1) o.id = new TextDecoder().decode(b.subarray(i, i + n)); i += n; }
    else if (w === 5) { const x = v.getFloat32(i, true); i += 4; if (f === 2) o.p = x; else if (f === 8) o.c = x; }
    else if (w === 1) i += 8; else if (w === 0) { const x = varint(); if (f === 3) o.at = x / 2 / 1000; else if (f === 7) o.hours = x; } else break;
  }
  return o;
}
const SHARP = new Set(['^VIX', '^GSPC', '^NDX', '^DJI', '^IXIC', '^SP400', '^SOX', '^DJT', '^DJU', '^990100-USD-STRD', 'DX-Y.NYB']);          // live there, to the second
/* Shares of Madrid, Frankfurt, Paris… reach Yahoo 15 minutes late.  The same shares also trade on Cboe Europe, whose prices arrive at once. */
const CBOE = { MC: 'E.XD', DE: 'D.XD', PA: 'P.XD', AS: 'A.XD', MI: 'M.XD', BR: 'B.XD', LS: 'U.XD', VI: 'V.XD', IR: 'I.XD', OL: 'O.XD', L: 'L.XC', SW: 'Z.XC' };
const twin = t => { const at = t.lastIndexOf('.'), end = at > 0 && CBOE[t.slice(at + 1)]; return end ? t.slice(0, at).replace(/-/g, '') + end : ''; };
const homeOf = new Map(), raw = new Map();                     // Cboe symbol → home symbol; symbol → its last trade
const partsOf = index => { const all = K?.parts[index] || [], some = route()[0] === 'm' || index === '^IBEX' ? all : all.slice(0, 20); return some.reduce((s, p) => s + p[1], 0) > 550 ? some : []; };
let cet = [0, 0, ''];                                          // [minute of the clock, minute of the day in Madrid, its date]
function madrid(at) {
  const m = Math.floor(at / 60); if (cet[0] === m) return cet;
  const p = Object.fromEntries(new Intl.DateTimeFormat('en-GB', { timeZone: 'Europe/Madrid', hour: '2-digit', minute: '2-digit', hourCycle: 'h23', year: 'numeric', month: '2-digit', day: '2-digit' }).formatToParts(new Date(at * 1000)).map(x => [x.type, x.value]));
  return cet = [m, +p.hour * 60 + +p.minute, `${p.year}-${p.month}-${p.day}`];
}
function follow() {                                           // what is on screen, and the user's own list
  const all = route()[1] === 'movers' || ['rise', 'fall'].includes(S.sort) && route()[0] === 'companies';
  feed.want = [...new Set([...D.markets.map(m => m.t), ...Object.keys(mine), ...$$('[data-t]').map(x => x.dataset.t), ...(all ? pool().map(c => c.t) : [])])];
  feed.shown = [...feed.want, ...feed.want.filter(t => t === '^IBEX' || route()[0] === 'm').flatMap(t => partsOf(t).map(p => p[0]))];          // with the companies an index on screen is worked out from
  feed.based = feed.want.filter(t => A.get(t)?.of && !K.via[t] && A.get(t).of !== '^VIX'); feed.under = new Map();                  // futures with what they follow
  for (const t of feed.want) { const of = A.get(t)?.of; if (of) feed.under.set(of, [...(feed.under.get(of) || []), t]); } feed.want = [...new Set([...feed.want, ...feed.under.keys()])];
  const parts = [...new Set(feed.want.flatMap(t => partsOf(t).map(p => p[0])))], others = [...feed.want, ...parts].map(t => [twin(t), t]).filter(x => x[0]);
  for (const [other, t] of others) homeOf.set(other, t);
  const closeUp = route()[0] === 'c' ? [route()[1]] : route()[0] === 'm' ? [assetOf.get(route()[1]), A.get(assetOf.get(route()[1]))?.of] : route()[0] === 'mine' || route()[0] === 'today' ? Object.keys(mine) : [];
  feed.via = feed.want.filter(t => K?.via?.[t]);
  feed.cnbc = [...new Set([...feed.want.filter(t => A.get(t)?.cn || SHARP.has(t)), ...feed.via.filter(cnbc), ...closeUp.filter(t => t && cnbc(t)), ...feed.want.filter(t => C.has(t) && !C.get(t).at_ && cnbc(t))])].slice(0, 90);          // the last ones: shares whose market is shut send nothing, so their close is asked for
  feed.want = [...new Set([...feed.want.filter(t => !A.get(t)?.cn && !A.get(t)?.own), ...others.map(x => x[0]), ...parts])].slice(0, 900);
  if (document.hidden || feed.failed >= 3 && !feed.opened) return;
  const need = Math.ceil(feed.want.length / 100);
  while (feed.socks.length > need) feed.socks.pop().close();
  for (let i = 0; i < need; i++) { const s = feed.socks[i]; if (!s) connect(i); else if (s.readyState === 1) subscribe(s, i); }
}
function subscribe(s, i) {
  const now = feed.want.slice(i * 100, i * 100 + 100), gone = (s.had || []).filter(t => !now.includes(t));
  if (gone.length) s.send(JSON.stringify({ unsubscribe: gone }));
  if (now.length) s.send(JSON.stringify({ subscribe: now })); s.had = now;
}
function connect(i) {
  let s; try { s = new WebSocket('wss://streamer.finance.yahoo.com/?version=2'); } catch { feed.failed = 9; return; }
  feed.socks[i] = s;
  s.onopen = () => { feed.opened = true; feed.failed = 0; subscribe(s, i); };
  s.onmessage = e => { try { const t = decode(JSON.parse(e.data).message || ''); if (t.id) tick(t); } catch { /* a message of another kind */ } };
  s.onclose = () => { if (feed.socks[i] !== s) return; feed.socks[i] = undefined; feed.socks = feed.socks.filter(Boolean); feed.failed++; if (!document.hidden && (feed.opened || feed.failed < 3)) setTimeout(follow, Math.min(3000 * 2 ** Math.min(feed.failed, 5), 6e4)); };
}
const dirty = new Map();
function put(t, p, c, at, how) {                              // a price of now, wherever this asset is shown
  for (const x of new Set([C.get(t), A.get(t), M(t)])) {
    if (!x || ok(x.p) && !(p / x.p > .5 && p / x.p < 2) || at < Math.max(x.at_ || 0, x.mk && x.at || 0)) continue;                          // a bad print, or older than what is there
    if (x.p !== p) dirty.set(t, p > x.p ? 'f-up' : 'f-down'); else if (!dirty.has(t)) dirty.set(t, '');
    x.p = p; if (ok(c)) x.c = c; x.at_ = at; x.how = how; if (x.xt <= at) x.xp = x.xt = undefined; if (ok(x.h)) x.h = Math.max(x.h, p); if (ok(x.l)) x.l = Math.min(x.l, p);
  }
}
/* before the open and after the close: noted next to the price, which does not change */
function around(t, p, at, side) {
  for (const x of new Set([C.get(t), A.get(t), M(t)])) if (x && ok(x.p) && at > timeOf(x) && at >= (x.xt || 0) && p / x.p > .4 && p / x.p < 2.5) { x.xp = p; x.xt = at; x.xk = side; if (!dirty.has(t)) dirty.set(t, ''); }
  remember(t, p, at);
}
/* A future whose own price is late, or comes once a day, moved by what its index or share has done since then. */
const trail = new Map();                                       // what is under a future → its last minutes
function remember(t, p, at) {
  const fs = feed.under?.get(t); if (!fs) return; for (const f of fs) if (!dirty.has(f)) dirty.set(f, '');
  let l = trail.get(t); if (!l) trail.set(t, l = []); if (!l.length || at >= l[l.length - 1][0] + 5) l.push([at, p]); if (l.length > 500) l.splice(0, 100);
}
function based(t) {
  const x = A.get(t), u = x && X(x.of); if (!u) return;
  const late = raw.get(t), from = ok(late?.p) ? late : { p: x.p0_, at: x.a0_ || 0, b: x.b }, [now, at] = outer(u); if (!ok(now, from.p) || at < from.at + 45 || Date.now() / 1000 - at > 21600) return;
  const l = trail.get(x.of) || []; let i = l.length - 1; while (i >= 0 && l[i][0] > from.at) i--;
  const over = i >= 0 && from.at - l[i][0] < 240 ? from.p / l[i][1] : x.gp && at > from.at + 1200 ? x.gp : NaN; if (!ok(over)) return;
  const same = iso(new Date(at * 1000)) === iso(new Date(from.at * 1000)), was = same && ok(from.b) ? from.b : ok(u.c) ? u.p / (1 + u.c / 100) * over : from.p;
  if (now * over / from.p > .8 && now * over / from.p < 1.25) put(t, now * over, (now * over / was - 1) * 100, at, 'calc');
}
/* ── the interactive chart: the same one as in the computer app, with histories asked from here ── */
let kit_ = null; const F = new Map(), history_ = new Map(), more_ = new Map();
function kit() {
  return kit_ ??= (async () => {
    const own = n => document.getElementById('m-' + n);
    if (!own('chart')) { const at = n => new URL(`market/${n}.js`, document.baseURI).href, [l, c] = [await import(at('live')), await import(at('chart'))]; return { live: l.live, mount: c.mount }; }
    const text = async n => new Response(new Blob([Uint8Array.from(atob(own(n).textContent.trim()), x => x.charCodeAt(0))]).stream().pipeThrough(new DecompressionStream('gzip'))).text();          // everything in one file
    const url = s => URL.createObjectURL(new Blob([s.replaceAll('import.meta.url', "'https://page.invalid/'")], { type: 'text/javascript' })), lw = url(await text('lightweight-charts')), lv = url(await text('live'));
    const ch = url((await text('chart')).replace("'./lightweight-charts.js' + v", `'${lw}'`).replace("'./live.js' + v", `'${lv}'`));
    return { live: (await import(lv)).live, mount: (await import(ch)).mount };
  })();
}
const PLACE = { MC: 'ES', DE: 'DE', PA: 'FR', L: 'GB', MI: 'IT', AS: 'NL', BR: 'BE', LS: 'PT', SW: 'CH', ST: 'SE', HE: 'FI', OL: 'NO', IR: 'IE', AT: 'GR', TO: 'CA', SA: 'BR', AX: 'AU', NZ: 'NZ', NS: 'IN', SS: 'CN', SZ: 'CN', TW: 'TW', SI: 'SG', BK: 'TH', TA: 'IL', HK: 'HK', T: 'JP' };
const ODD = { 'BP.L': 'BP.-GB', 'NG.L': 'NG.-GB', 'BA.L': 'BA.-GB', 'QQ.L': 'QQ.-GB', 'LOGN.SW': '', 'NDA-FI.HE': '' };
function cnbc(t) {                                             // the name of an asset at CNBC, or ''
  const a = A.get(t); if (a?.as) return a.cs || '';
  if (t === '^VIX') return '.VIX'; if (t === '^IBEX') return '.IBEX'; if (t === '^GSPC') return '.SPX'; if (t === '^NDX') return '.NDX';
  if (t in ODD) return ODD[t];
  const dot = t.lastIndexOf('.'), end = dot > 0 && PLACE[t.slice(dot + 1)], code = t.slice(0, dot).replace(/-R$/, '').replace(/-/g, '.');
  return end === 'JP' ? `${code}.T-JP` : end === 'HK' ? `${code.replace(/^0+/, '')}-HK` : end ? `${code}-${end}` : /^[A-Z-]+$/.test(t) ? t.replace('-', '.') : '';
}
const LONG = { '15m': 900, '30m': 1800, '1h': 3600, '4h': 14400 };
const minuteIn = (at, zone, memo) => { const h = Math.floor(at / 3600); if (memo.h !== h) { const p = new Intl.DateTimeFormat('en-GB', { timeZone: zone, hour: '2-digit', hourCycle: 'h23' }).format(new Date(h * 36e5)); memo.h = h; memo.v = +p * 60; } return memo.v + Math.floor(at % 3600 / 60); };
async function rowsOf(name, span) {                            // [time, open, high, low, close, volume] as CNBC has them
  const key = name + '|' + span, had = history_.get(key); if (had && Date.now() - had.at < (span.endsWith('D') ? 4e4 : 18e5)) return had.x;
  const r = await fetch(`https://ts-api.cnbc.com/harmony/app/charts/${span}.json?symbol=${encodeURIComponent(name)}`); if (!r.ok) throw Error(r.status);
  const x = ((await r.json()).barData?.priceBars || []).map(b => [+b.tradeTimeinMills / 1000, +b.open, +b.high, +b.low, +b.close, +b.volume || 0]).filter(b => b[4] > 0)
    .map(b => { const o = b[1] > 0 ? b[1] : b[4]; return [b[0], o, Math.max(b[2] > 0 ? b[2] : 0, o, b[4]), Math.min(b[3] > 0 ? b[3] : Infinity, o, b[4]), b[4], b[5]]; });     // old bars sometimes carry a zero
  history_.set(key, { at: Date.now(), x }); return x;
}
const DAY = 86400, monday = t => t - (new Date(t * 1000).getUTCDay() + 6) % 7 * DAY, monthOf = (t, more = 0) => { const d = new Date(t * 1000); return Date.UTC(d.getUTCFullYear(), d.getUTCMonth() + more, 1) / 1000; };
async function bars(t, interval) {                             // price history as columns, the way the chart reads it
  const long = ['1d', '1w', '1mo'].includes(interval), name = cnbc(t), share = C.has(t) || ['part', 'etf', 'index'].includes(A.get(t)?.k), off = /-(AU|NZ)$|^\.(AXJO|NZ50)$/.test(name) ? 39600 : 0;
  const zone = !share ? null : /-(ES|DE|FR|GB|IT|NL|BE|PT|CH|SE|FI|NO)$/.test(name) ? ['Europe/Madrid', 540, 1060] : /^[A-Z.]+$/.test(name) && !name.startsWith('.') || /^\.(SPX|NDX|DJI|IXIC|RUT|MID|SOX|DJT|DJU)$/.test(name) ? ['America/New_York', interval === '1m' ? 570 : 566, 961] : null;                // its five-minute bars start at 9:28
  const session = rows => { if (!zone) return rows; const memo = {}; return rows.filter(b => { const m = minuteIn(b[0], zone[0], memo); return m >= zone[1] && m < zone[2]; }).map(b => zone[1] > 560 && minuteIn(b[0], zone[0], memo) > 957 ? [...b.slice(0, 5), 0] : b); };       // without the trades before and after hours, nor the volume of the New York close, which is wrong there
  let rows = [];
  if (name && !long) { rows = session(await rowsOf(name, interval === '1m' ? '1D' : '5D')); if (LONG[interval]) rows = join(rows, b => Math.floor(b[0] / LONG[interval]) * LONG[interval]); }
  else if (name) {
    const at = b => Math.floor((b[0] + off) / DAY) * DAY, [days, near, weeks, ages] = await Promise.all([rowsOf(name, '6M').catch(() => []), A.get(t)?.dy1 ? [] : rowsOf(name, '5D').catch(() => []),
      interval === '1d' ? [] : rowsOf(name, '10Y').catch(() => rowsOf(name, '5Y')).catch(() => []), interval === '1mo' ? rowsOf(name, 'ALL').catch(() => []) : []]);          // weeks of 15 years; a bar a quarter since the start
    rows = join(days, at); const last = rows[rows.length - 1]?.[0] || 0;
    if (last) rows.push(...join(session(near), at).filter(b => b[0] > last && (A.get(t)?.k === 'crypto' || new Date(b[0] * 1000).getUTCDay() % 6)));        // the latest sessions, which its daily file does not have yet
    const z = rows[rows.length - 1], f = F.get(t); if (z && z[0] > last && ok(f?.o, f?.h, f?.l) && Math.floor((timeOf(X(t)) + off) / DAY) * DAY === z[0]) z.splice(1, 3, f.o, f.h, f.l);          // official figures of today
    if (interval !== '1d') {
      const old = join(weeks, b => monday(at(b) + (new Date(at(b) * 1000).getUTCDay() ? 0 : DAY))), from = !rows.length ? Infinity : interval === '1w' ? monday(rows[0][0]) + 7 * DAY : monthOf(rows[0][0], 1);
      const cut = old.length ? monthOf(old[0][0]) : from, ancient = ages.filter(b => monthOf(b[0]) < cut);
      rows = join([...ancient, ...old.filter(b => b[0] < from), ...rows.filter(b => b[0] >= from)], b => interval === '1w' ? monday(b[0]) : monthOf(b[0]));
    }
  }
  if (rows.length < 3 && long) {
    if (C.has(t)) await drawn().catch(() => 0);
    rows = kept(t, interval);
    if (interval === '1mo') { await longs(); const m = monthsOf(t), cut = rows.length ? rows[0][0] : Infinity; rows = [...m.filter(b => b[0] < cut), ...rows]; }
  }
  return rows.length < 3 ? { i: interval, stamp: Date.now(), err: true } : { i: interval, stamp: Date.now(), off: long ? off : 0, t: rows.map(b => b[0]), o: rows.map(b => b[1]), h: rows.map(b => b[2]), l: rows.map(b => b[3]), c: rows.map(b => b[4]), v: rows.map(b => b[5]) };
}
/* monthly closes since the start, for what CNBC does not draw; they travel in their own file */
let LONGS = null;
const longs = async () => LONGS ??= await load('long').catch(() => ({}));
function monthsOf(t) {
  const s = LONGS?.[t]; if (!s || s.length < 5) return [];
  const [first, scale, ...v] = s, [y, m] = first.split('-').map(Number), t0 = Date.UTC(y, m - 1, 1) / 1000;
  const closes = v.map((x, i) => x === null ? null : [monthOf(t0, i), x / scale]).filter(Boolean);
  return closes.map(([d, p], i) => { const o = i ? closes[i - 1][1] : p; return [d, o, Math.max(o, p), Math.min(o, p), p, 0]; });           // a month opens where the last one closed
}
/* months since the asset began: CNBC's quarters, then its weeks of the last 15 years */
async function deepRows(t) {
  const name = cnbc(t);
  if (name) {
    const [ages, weeks] = await Promise.all([rowsOf(name, 'ALL').catch(() => []), rowsOf(name, '10Y').catch(() => [])]), cut = weeks.length ? monthOf(weeks[0][0], 1) : Infinity;
    const rows = join([...ages.filter(b => b[0] < cut), ...weeks.filter(b => b[0] >= cut)], b => monthOf(b[0]));
    if (rows.length >= 3) return rows;
  }
  await longs(); return monthsOf(t);
}
const DEEP = new Map();
function join(rows, start) { const out = []; for (const b of rows) { const t = start(b), z = out[out.length - 1]; if (z && z[0] === t) { z[2] = Math.max(z[2], b[2]); z[3] = Math.min(z[3], b[3]); z[4] = b[4]; z[5] += b[5]; } else out.push([t, ...b.slice(1)]); } return out; }
function kept(t, interval) {                                   // the closes that travel with the page, when nobody else has a history
  const a = A.get(t), of = charts?.of[t], src = a?.as ? { d: a.D, w: a.W } : of; if (!src) return [];
  const [row, dates] = interval === '1d' ? [src.d, a?.as ? K.day : charts.day] : [src.w, a?.as ? K.week : charts.week]; if (!row?.length) return [];
  const rows = dates.map((d, i) => [Date.parse(d + 'T00:00:00Z') / 1000, row[i + 1] === null ? 0 : row[i + 1] / row[0]]).filter(b => b[1] > 0).map(([d, p]) => [d, p, p, p, p, 0]);
  return interval === '1mo' ? join(rows, b => monthOf(b[0])) : rows;
}
const css = v => getComputedStyle(document.documentElement).getPropertyValue('--' + v).trim();
const quoteOf = x => { const f = F.get(x.t) || {}, age = Date.now() / 1000 - timeOf(x), b = x.k === 'bond' ? x.p - (x.c || 0) / 100 : x.p / (1 + (x.c || 0) / 100); return { s: x.t, n: tx(x.n), k: x.as ? x.k : 'stock', p: x.p, pc: x.c, c: x.p - b, b, t: timeOf(x), o: f.o, h: f.h ?? x.h, l: f.l ?? x.l, d: x.d ?? 2, st: age < 1800 ? 'late' : 'closed', lt: 0 }; };
let mounted = null;
async function mountBoard() {
  const el = $('#board'); if (el?.busy) return; mounted?.off(); mounted = null; if (!el) return; el.busy = lang;
  const t = el.dataset.t, x = X(t);
  try {
    const k = await kit(); if (!el.isConnected || !x) return;
    const sets = {}, series_ = ['#2a78d6', '#eb6834', '#1baf7a', '#b8860b', '#8a63d2', '#d6457a', '#4d9ca8', '#7a7a7a'];
    const data = () => ({ id: 'board', s: t, n: tx(x.n), d: x.d ?? (x.p < 1 ? 4 : x.p < 5 ? 3 : 2), k: x.as ? x.k : 'stock', cur: x.cur, lang, height: 430, range: '1Y', daily: x.dy1 || !cnbc(t), short: true, fair: ok(x.fv, x.lo, x.hi) ? { low: x.lo, mid: x.fv, high: x.hi } : null, events: [],
      rivals: rivals(t), theme: { ink: css('ink'), ink2: css('ink2'), grid: css('grid'), axis: css('axis'), surface: css('page'), up: css('up'), down: css('down'), series: series_, font: getComputedStyle(document.body).fontFamily }, sets });
    const api = { ask: list => { for (const [s, i] of list) bars(s, i).catch(() => ({ i, stamp: Date.now(), err: true })).then(b => { sets[s + '|' + i] = b; if (el.isConnected) k.mount(el, data(), api); }); } };
    k.live.lang = lang; k.live.take({ rows: [quoteOf(x)], lang }); el.innerHTML = ''; const off = k.mount(el, data(), api); mounted = { t, live: k.live, again: () => k.mount(el, data(), api), off: () => { el.remove(); off(); } };
  } catch (e) { console.warn(e); el.innerHTML = `${seg([['1m', _('1M', '1M')], ['6m', '6M'], ['1y', _('1Y', '1A')], ['3y', _('3Y', '3A')], ['5y', _('5Y', '5A')], ['max', _('Max', 'Máx.')]], S.range, 'range')}<div class="cv" id="line"></div>`; line($('#line'), t); }
  pastOf(t);
}
const rivals = t => { const home = C.get(t)?.cur === 'EUR' || /\.MC$/.test(t) ? '^IBEX' : '^GSPC', first = [home, '^IBEX', '^GSPC', '^NDX', '^STOXX50E', '^GDAXI', 'XAU=', 'BTC-USD', 'EURUSD=X'].filter((s, i, l) => s !== t && l.indexOf(s) === i).map(s => [s, tx(X(s)?.n) || s]); return [...first, ...[...C.values()].map(c => [c.t, c.n])]; };
/* returns of the followed companies that the analysis does not cover */
const back_ = new Map();
async function reach(list) {
  if (!list.length) return; list.forEach(c => back_.set(c.t, []));
  await Promise.allSettled(list.map(async c => { const d = await bars(c.t, '1d'); if (!d.err) back_.set(c.t, [7, 30.4, 365].map(n => { const then = Date.now() / 1000 - n * DAY; let i = d.t.length - 1; while (i >= 0 && d.t[i] > then) i--; return i >= 0 ? c.p / d.c[i] - 1 : NaN; })); }));
  if (route()[0] === 'mine' && S.mv === 'r') render(true);
}
/* returns and a short technical summary, from the daily closes */
async function pastOf(t) {
  const x = X(t); if (!x || more_.has(t + lang)) return;
  const [d, w] = await Promise.all([bars(t, '1d'), bars(t, '1w')]).catch(() => []); if (!d || d.err) return;
  const now = Date.now() / 1000, c = Math.floor((timeOf(x) + d.off) / DAY) * DAY > d.t[d.t.length - 1] ? d.c : d.c.slice(0, -1), p = x.p, jan = Date.UTC(new Date().getFullYear(), 0, 1) / 1000, at = (s, then) => { let i = s.t.length - 1; while (i >= 0 && s.t[i] > then) i--; return i >= 0 ? s.c[i] : NaN; };
  const bond = x.k === 'bond', then = [[_('1 week', '1 semana'), at(d, now - 7 * 864e2)], [_('1 month', '1 mes'), at(d, now - 30.4 * 864e2)], [_('3 months', '3 meses'), at(d, now - 91 * 864e2)], [_('6 months', '6 meses'), at(d, now - 182 * 864e2)], [_('This year', 'En el año'), at(d, jan - 1)], [_('1 year', '1 año'), at(d, now - 365 * 864e2)], [_('3 years', '3 años'), w.err ? NaN : at(w, now - 1096 * 864e2)], [_('5 years', '5 años'), w.err ? NaN : at(w, now - 1827 * 864e2)]].filter(r => ok(r[1]));
  const closes = [...c, p], mean = n => closes.length > n ? closes.slice(-n).reduce((s, v) => s + v, 0) / n : NaN, avg = [10, 20, 50, 100, 200].map(n => [n, mean(n)]).filter(a => ok(a[1])), above = avg.filter(a => p > a[1]).length;
  let up = 0, down = 0; for (let i = Math.max(1, closes.length - 250); i < closes.length; i++) { const m = closes[i] - closes[i - 1]; up += (Math.max(m, 0) - up) / 14; down += (Math.max(-m, 0) - down) / 14; } const rsi = 100 * up / (up + down || 1);
  const high = Math.max(...d.h.slice(-252), p), typical = closes.slice(-60).reduce((s, v, i, l) => i ? s + Math.abs(v / l[i - 1] - 1) : 0, 0) / 59;
  const side_ = above === avg.length ? _('The trend points up on every horizon', 'La tendencia es alcista en todos los plazos') : above === 0 ? _('The trend points down on every horizon', 'La tendencia es bajista en todos los plazos') : _('The trend is not clear', 'La tendencia no está clara');
  const measured = x.as && !bond && x.r?.some(r => ok(r));                                   // an asset that brings its own returns
  more_.set(t + lang, (measured ? '' : block(bond ? _('Change', 'Variación') : _('Return', 'Rentabilidad'), `<div class="fg">${then.map(([n, b]) => `<div><span>${n}</span><b class="${tone(p - b)}">${bond ? `${p > b ? '+' : '−'}${digits((p - b) * 100, 0)} ${_('bp', 'p. b.')}` : pct(p / b - 1, 1, true)}</b></div>`).join('')}</div>`))
    + (avg.length > 2 ? block(_('Technical summary', 'Resumen técnico'), reading({ t: above === avg.length ? 'good' : above === 0 ? 'bad' : 'neutral', h: side_, p: [_(`The price is above ${above} of its ${avg.length} moving averages.`, `El precio está por encima de ${above} de sus ${avg.length} medias móviles.`), _(`RSI ${digits(rsi, 0)}: ${rsi > 70 ? 'it has risen fast' : rsi < 30 ? 'it has fallen fast' : 'neither stretched up nor down'}.`, `RSI ${digits(rsi, 0)}: ${rsi > 70 ? 'ha subido muy deprisa (sobrecompra)' : rsi < 30 ? 'ha bajado muy deprisa (sobreventa)' : 'sin excesos'}.`), _(`It is ${pct(1 - p / high, 0)} below its high of the year. On a normal day it moves ${pct(typical, 1)}.`, `Está un ${pct(1 - p / high, 0)} por debajo de su máximo del año. En un día normal se mueve un ${pct(typical, 1)}.`)] })
      + `<table class="rg" style="margin-top:.6rem">${avg.map(([n, v]) => `<tr><th>${_(`Average ${n} days`, `Media ${n} días`)}</th><td class="num">${digits(v, x.d ?? 2)} <span class="${p > v ? 'up' : 'down'}">${pct(p / v - 1, 1, true)}</span></td></tr>`).join('')}</table><p class="s" style="margin-top:.5rem">${_('In our own test over five years, these signals did not predict the next month.', 'En nuestra prueba de cinco años, estas señales no anticiparon el mes siguiente.')}</p>`) : ''));
  const el = $('#more'); if (el?.dataset.t === t) el.innerHTML = more_.get(t + lang);
}
const isShare = id => C.has(id) || A.get(id)?.k === 'part';
function tick({ id, p, c, at, hours }) {
  if (!(p > 0)) return;
  feed.last = Date.now(); feed.on = true;
  const home = homeOf.get(id);
  if (home) {                                                  // the same share on Cboe; not after the close, when the official auction decides
    const [, minute, d] = madrid(at), own = raw.get(home);
    if (minute < 540 || minute >= 1050 || own && own.at > at) return;
    const base = own && ok(own.b) && madrid(own.at)[2] === d ? own.b : yesterday(X(home), d);
    if (!ok(base) || !(p / base > .8 && p / base < 1.25)) return;
    raw.set(id, { p, at }); put(home, p, (p / base - 1) * 100, at, 'live'); remember(home, p, at); return;
  }
  const shut = isShare(id) && twin(id) && madrid(at)[1] >= 1055 && madrid(at)[1] < 1080;                     // the closing auction of a European market
  if ((isShare(id) || A.get(id)?.k === 'etf') && hours !== 1 && !shut) { if (!(hours > 0) || hours === 2) around(id, p, at, hours === 2 ? 'post' : 'pre'); return; }          // outside normal hours
  raw.set(id, { p, at, b: ok(c) && c > -99 ? p / (1 + c / 100) : NaN, y: 1 });
  if (shut) { put(id, p, c, at, 'close'); return; }
  put(id, p, c, at, A.get(id)?.lt || twin(id) || id === '^IBEX' ? 'late' : 'live'); if (!twin(id)) remember(id, p, at);
}
/* what a share closed at before the day d: from the file, if that close was already in it */
function yesterday(x, d) {
  if (!x) return NaN;
  x.f0 ??= [x.p, x.c];
  const last = D.last.EUR, [, minute, made] = madrid(D.built);
  return last === d ? x.f0[0] / (1 + x.f0[1] / 100) : made > last || minute >= 1060 ? x.f0[0] : NaN;
}
/* an index at this second: its late level moved by what its companies have done since then */
function levels() {
  for (const t of new Set([...$$('[data-l]').map(x => x.dataset.t), ...(feed.under?.keys() || [])])) {
    const parts = partsOf(t), late = raw.get(t); if (!parts.length || !late || !ok(late.b)) continue;
    let total = 0, moved = 0, at = 0;
    for (const [s, w] of parts) { const h = raw.get(s), n = raw.get(twin(s)); if (!h) continue; total += w; if (n && n.at > h.at) { moved += w * (n.p / h.p - 1); at = Math.max(at, n.at); } }
    if (total > .8 * parts.reduce((s, p) => s + p[1], 0) && at > late.at) { const p = late.p * (1 + moved / total); put(t, p, (p / late.b - 1) * 100, at, 'calc'); remember(t, p, at); }
  }
}
/* government bonds, spot gold, the VIX and the dollar index: asked every few seconds */
const suffix = (x, cur) => { const m = /^([\d.,]+)([KMBT]?)$/.exec(String(x ?? '')); return m ? big(parseFloat(m[1].replace(/,/g, '')) * ({ K: 1e3, M: 1e6, B: 1e9, T: 1e12 }[m[2]] || 1), cur) : ''; };
const figure = x => { const v = parseFloat(String(x ?? '').replace(/[%,]/g, '')); return isFinite(v) ? v : NaN; };
const BORN = Date.now();                                       // when this page opened
async function askCnbc() {
  if (document.hidden || embedded || !D) return;
  /* What is on screen without a price of the last minutes is asked for at once, instead of waiting for its first trade on the stream,
     which only speaks when something trades; each such one at most once a minute. */
  const now = Date.now() / 1000, first = [...new Set(feed.shown)].filter(t => !(X(t)?.at_ > now - 300) && !(feed.asked.get(t) > now - 60) && cnbc(t)).slice(0, 150);
  for (const t of first) feed.asked.set(t, now);
  const list = [...new Set([...(feed.cnbc || []), ...first])]; if (!list.length) return;
  const back = Object.fromEntries(list.map(t => [cnbc(t) || t, t])), helpers = [...new Set((feed.via || []).map(t => K.via[t]))], names = [...new Set([...Object.keys(back), ...helpers])], groups = [];
  for (let i = 0; i < names.length; i += 60) groups.push(names.slice(i, i + 60));                    // several small questions at the same time answer sooner than one long one
  try {
    const answers = await Promise.all(groups.map(g => fetch(`https://quote.cnbc.com/quote-html-webservice/restQuote/symbolType/symbol?symbols=${encodeURIComponent(g.join('|'))}&requestMethod=itv&noform=1&partnerId=2&fund=1&exthrs=1&output=json`).then(r => r.json()).catch(() => null)));
    for (const q of answers.flatMap(r => [].concat(r?.FormattedQuoteResult?.FormattedQuote || []))) {
      if (helpers.includes(q.symbol)) helper(q);
      const t = back[q.symbol], x = t && X(t), p = figure(q.last), at = Date.parse(String(q.last_time || '').replace(/([+-]\d\d)(\d\d)$/, '$1:$2')) / 1000; if (!x || !ok(p, at)) continue;
      F.set(t, { o: figure(q.open), h: figure(q.high), l: figure(q.low), v: figure(q.volume), av: suffix(q.tendayavgvol), mc: suffix(q.mktcapView, x.cur), pe: figure(q.pe), fpe: figure(q.fpe), eps: figure(q.eps), dy: figure(q.dividendyield), beta: figure(q.beta), yh: figure(q.yrhiprice), yl: figure(q.yrloprice), b: figure(q.previous_day_closing) });
      for (const k of Object.keys(F.get(t))) if (!F.get(t)[k] && F.get(t)[k] !== 0 || k !== 'v' && F.get(t)[k] === 0) delete F.get(t)[k];
      if (!dirty.has(t)) dirty.set(t, '');
      const e = q.ExtendedMktQuote; if (e && q.curmktstatus !== 'REG_MKT' && ok(figure(e.last), timeIn(e.last_time))) around(t, figure(e.last), timeIn(e.last_time), /PRE/.test(e.type) ? 'pre' : 'post');
      if (isShare(t) && (twin(t) ? q.curmktstatus !== 'REG_MKT' || madrid(at)[1] < 1050 && x.at_ : q.curmktstatus === 'REG_MKT' && x.at_ > at - 60)) continue;                 // a share: its own stream is quicker
      if (x.k === 'crypto') {
        /* One starting point for the day: 00:00 UTC, as Yahoo's stream and the daily candles count it. CNBC counts from another hour
           and rounds the cheap coins (XRP 0.78 for 0.7777), so its price is taken only while the stream is quiet, and measured from that point. */
        const own = raw.get(t), today = Math.floor(at / DAY);
        if (own?.y && at - own.at < 300) continue;
        const base = own?.y && Math.floor(own.at / DAY) === today ? own.b : Math.floor((x.a0_ || 0) / DAY) === today ? x.b0_ : NaN;
        if (!ok(base) && Date.now() - BORN < 20000) continue;        // the stream speaks within seconds: wait for it rather than show another count of the day
        put(t, p, ok(base) ? (p / base - 1) * 100 : figure(q.change_pct), at, 'live'); continue;
      }
      if (!(raw.get(t)?.at >= at)) raw.set(t, { p, at, b: p / (1 + figure(q.change_pct) / 100) });
      if (x.k === 'bond') { let from = p - figure(q.change); if (iso(new Date(at * 1000)) === iso(new Date((x.at || 0) * 1000)) && ok(x.b) && Math.abs(from - p) < Math.abs(from - x.b)) from = x.b; put(t, p, (p - from) * 100, at, 'live'); }
      else put(t, p, figure(q.change_pct), at, q.realTime === 'true' || A.get(t)?.cn && !x.lt || t === '^VIX' ? 'live' : 'late');
    }
    feed.last = Date.now();
    for (const t of feed.via) moved(t);
    paintLive();                                                 // on screen now, not at the next beat
  } catch { /* asked again in a few seconds */ }
}
/* A late price moved by what a live one has done since then: a fund or spot price that follows the same thing. */
const tape = new Map(), timeIn = s => Date.parse(String(s || '').replace(/([+-]\d\d)(\d\d)$/, '$1:$2')) / 1000;
function helper(q) {
  const more = q.ExtendedMktQuote, x = more && timeIn(more.last_time) > timeIn(q.last_time) ? more : q, p = figure(x.last), at = timeIn(x.last_time); if (!ok(p, at)) return;
  let line = tape.get(q.symbol);
  if (!line) { tape.set(q.symbol, line = []); rowsOf(q.symbol, '1D').then(rows => line.unshift(...rows.slice(-90).map(b => [b[0] + 59, b[4]]).filter(b => b[0] < (line[0]?.[0] ?? 1e12)))).catch(() => {}); }
  if (at > (line[line.length - 1]?.[0] || 0)) line.push([at, p]); if (line.length > 900) line.splice(0, 200);
}
function moved(t) {
  const x = X(t), line = tape.get(K.via[t]), late = raw.get(t); if (!x || !line?.length) return;
  const base = late && ok(late.p, late.b) ? late : x.how !== 'calc' && timeOf(x) ? { p: x.p, at: timeOf(x), b: x.p / (1 + x.c / 100) } : null, now = line[line.length - 1]; if (!base || now[0] <= base.at || Date.now() / 1000 - base.at > 1500 || Date.now() / 1000 - now[0] > 300) return;
  if (base !== late) raw.set(t, base);
  let i = line.length - 1; while (i >= 0 && line[i][0] > base.at) i--; if (i < 0 || base.at - line[i][0] > 180) return;
  const p = base.p * now[1] / line[i][1]; if (p / base.p > .95 && p / base.p < 1.05) put(t, p, (p / base.b - 1) * 100, now[0], 'calc');
}
setInterval(askCnbc, 3000);
function paintLive() {
  if (!D) return;
  const n = $('#now'), text = nowText(); if (n && n.innerHTML !== text) n.innerHTML = text;
  levels(); for (const t of feed.based || []) based(t); if (mounted && dirty.has(mounted.t) && X(mounted.t)) mounted.live.take({ rows: [quoteOf(X(mounted.t))] });
  if (!dirty.size) { for (const el of $$('[data-l=sh], [data-l=st]')) { const html = LIVE[el.dataset.l](X(el.dataset.t)); if (el.innerHTML !== html) el.innerHTML = html; } return; }
  for (const el of $$('[data-l]')) {
    const way = dirty.get(el.dataset.t); if (way === undefined) continue;
    const c = X(el.dataset.t), html = LIVE[el.dataset.l](c); if (el.innerHTML === html) continue;
    el.innerHTML = html; if (el.dataset.l === 'px') { el.classList.remove('f-up', 'f-down'); void el.offsetWidth; if (way) el.classList.add(way); }
  }
  let [p, t] = route(); if (p === 'm') t = assetOf.get(t); if ((p === 'c' || p === 'm') && dirty.has(t) && !$('.cr[visibility=visible]')) { const l = $('#line'); if (l) line(l, t); }
  if (p === 'mine' && Object.keys(mine).some(x => dirty.has(x)) && !S.arr && !$('#box').open && Date.now() - (feed.mine || 0) > 5000) { feed.mine = Date.now(); render(true); }
  dirty.clear();
}
setInterval(paintLive, 500);
setInterval(() => feed.socks.forEach((s, i) => { if (s?.readyState === 1 && s.had?.length) s.send(JSON.stringify({ subscribe: s.had })); }), 20000);

/* ── keeping the analysis fresh ────────────────────────────────────────── */
let looked = Date.now();
async function renew(asked) {
  looked = Date.now();
  if (document.getElementById('d-core')) return;
  try {
    const core = await load('core', true);
    if (core.format !== D.format) { location.reload(); return; }
    if (core.built > D.built) { take(core); texts = {}; charts = null; K = null; if (!$('#box').open && document.activeElement?.id !== 'q' || asked) render(true); }
  } catch { /* no connection: what is here still works */ }
}
document.addEventListener('visibilitychange', () => {
  if (document.hidden) { feed.socks.forEach(s => s?.close()); feed.socks = []; return; }
  feed.failed = Math.min(feed.failed, 2); if (D) { follow(); if (Date.now() - looked > 6e5) renew(); }
});
setInterval(() => { if (D && !document.hidden) renew(); }, 9e5);
addEventListener('beforeinstallprompt', e => { e.preventDefault(); installer = e; if (route()[0] === 'about') render(true); });
matchMedia('(prefers-color-scheme: dark)').addEventListener('change', () => mounted?.again());
let wide = innerWidth; addEventListener('resize', () => { if (innerWidth !== wide) { wide = innerWidth; draw(); } });
if (hosted && 'serviceWorker' in navigator) navigator.serviceWorker.register('sw.js').catch(() => {});
window.claude?.hot?.snapshot?.(() => ({ S }));
Object.assign(S, window.claude?.hot?.data?.S || {});

function seed() {                                             // a file made with the user's own list inside
  const code = document.getElementById('d-mine')?.textContent.trim();
  if (code && store.get('seed', '') !== code) { unpack(code); keep(); store.set('seed', code); }
}
load('core').then(async core => { take(core); if (document.getElementById('d-mine')) await marketsReady().catch(() => {}); seed(); if (history.state?.step === undefined) mark(0); lastRoute = location.hash; render(); offered(); said().catch(() => {}); drawn().then(draw).catch(() => {}); if (hosted) setTimeout(renew, 1500); askRates(); })
  .catch(() => { $('#wait').textContent = _('The data could not be loaded. Check your connection and try again.', 'No se pudieron cargar los datos. Comprueba la conexión y vuelve a intentarlo.'); });
window.analyzer = { S, tick, decode, X, LIVE, get data() { return D; }, get feed() { return feed; }, mine: () => mine };
}
