/* The interactive price chart: candles and lines, any length of bar, indicators, comparisons,
   drawings that stay, and live prices.  Drawing of the bars themselves: Lightweight Charts™ by
   TradingView (Apache 2.0); everything around it is ours.

   mount(el, data, api) is called again every time the app has something new.  ``api.ask(list)``
   requests price histories; they come back in ``data.sets``. */

const v = new URL(import.meta.url).search;
const LW = await import('./lightweight-charts.js' + v);
const { live, _, ok, esc, num, pct, big, clock, dayOf, monthOf, two, style } = await import('./live.js' + v);

const SECONDS = { '1m': 60, '5m': 300, '15m': 900, '30m': 1800, '1h': 3600, '4h': 14400 };
const INTERVALS = ['1m', '5m', '15m', '30m', '1h', '4h', '1d', '1w', '1mo'];
const iName = i => ({ '1m': '1 min', '5m': '5 min', '15m': '15 min', '30m': '30 min', '1h': _('1 hour', '1 hora'), '4h': _('4 hours', '4 horas'), '1d': _('1 day', '1 día'), '1w': _('1 week', '1 semana'), '1mo': _('1 month', '1 mes') }[i]);
const RANGES = [['1D', '1m', 1], ['5D', '5m', 5], ['1M', '30m', 31], ['3M', '1d', 92], ['6M', '1d', 183], ['YTD', '1d', 0], ['1Y', '1d', 366], ['5Y', '1w', 1827], ['MAX', '1mo', 1e6]];
const rName = r => live.lang === 'es' ? { '1D': '1D', '5D': '5D', '1M': '1M', '3M': '3M', '6M': '6M', YTD: 'Año', '1Y': '1A', '5Y': '5A', MAX: 'Máx.' }[r] : { YTD: 'YTD', MAX: 'Max' }[r] || r;
const rLong = r => ({ '1D': _('One day', 'Un día'), '5D': _('Five days', 'Cinco días'), '1M': _('One month', 'Un mes'), '3M': _('Three months', 'Tres meses'), '6M': _('Six months', 'Seis meses'), YTD: _('This year', 'En lo que va de año'), '1Y': _('One year', 'Un año'), '5Y': _('Five years', 'Cinco años'), MAX: _('Everything there is', 'Todo el histórico') }[r]);
const KINDS = ['candle', 'bar', 'line', 'area', 'ha'];
const kName = k => ({ candle: _('Candles', 'Velas'), bar: _('Bars', 'Barras'), line: _('Line', 'Línea'), area: _('Area', 'Área'), ha: 'Heikin Ashi' }[k]);
const store = { get(k, or) { try { return JSON.parse(localStorage.getItem('mk-' + k)) ?? or; } catch { return or; } }, set(k, x) { try { localStorage.setItem('mk-' + k, JSON.stringify(x)); } catch { /* private window */ } } };
const ICON = {
  cursor: '<path d="M5 3l14 8-6 2-2 6z"/>', trend: '<path d="M5 19L19 5"/><circle cx="5" cy="19" r="2"/><circle cx="19" cy="5" r="2"/>', hline: '<path d="M3 12h18"/><circle cx="12" cy="12" r="2"/>',
  ray: '<path d="M5 19L21 6"/><circle cx="5" cy="19" r="2"/><circle cx="12" cy="13.3" r="2"/>', rect: '<rect x="4" y="6" width="16" height="12"/>', fib: '<path d="M4 4h16M4 9h16M4 13h16M4 20h16"/>',
  measure: '<path d="M4 20L20 4M9 4H4v5M15 20h5v-5"/>', bin: '<path d="M5 7h14M10 7V4h4v3M7 7l1 13h8l1-13"/>', camera: '<path d="M4 8h4l2-3h4l2 3h4v11H4z"/><circle cx="12" cy="13" r="3.5"/>',
  full: '<path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5"/>', pen: '<path d="M4 20l4-1L20 7l-3-3L5 16z"/>',
};
const icon = n => `<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${ICON[n]}</svg>`;

/* ══ indicators ═════════════════════════════════════════════════════════ */
const mean = (x, n) => { const o = new Array(x.length).fill(null); let s = 0, c = 0; for (let i = 0; i < x.length; i++) { if (x[i] === null) continue; s += x[i]; c++; if (i >= n && x[i - n] !== null) { s -= x[i - n]; c--; } if (c === n) o[i] = s / n; } return o; };
function ema(x, n, a = 2 / (n + 1)) {
  const o = new Array(x.length).fill(null); let p = null, s = 0, c = 0;
  for (let i = 0; i < x.length; i++) { if (x[i] === null) continue; if (p === null) { s += x[i]; if (++c === n) o[i] = p = s / n; } else o[i] = p = a * x[i] + (1 - a) * p; }
  return o;
}
const wilder = (x, n) => ema(x, n, 1 / n);
const close = b => b.map(x => x.close);
const trueRange = b => b.map((x, i) => i ? Math.max(x.high - x.low, Math.abs(x.high - b[i - 1].close), Math.abs(x.low - b[i - 1].close)) : null);
const IND = {
  sma1: { group: 0, n: 20, name: n => _(`Average ${n}`, `Media ${n}`), calc: (b, n) => [{ v: mean(close(b), n) }] },
  sma2: { group: 0, n: 50, name: n => _(`Average ${n}`, `Media ${n}`), calc: (b, n) => [{ v: mean(close(b), n) }] },
  sma3: { group: 0, n: 200, name: n => _(`Average ${n}`, `Media ${n}`), calc: (b, n) => [{ v: mean(close(b), n) }] },
  ema1: { group: 0, n: 21, name: n => _(`Exp. average ${n}`, `Media exp. ${n}`), calc: (b, n) => [{ v: ema(close(b), n) }] },
  bb: { group: 0, n: 20, name: n => `Bollinger ${n}`, calc(b, n) { const c = close(b), m = mean(c, n), s = c.map((_x, i) => m[i] === null ? null : Math.sqrt(c.slice(i - n + 1, i + 1).reduce((a, x) => a + (x - m[i]) ** 2, 0) / n)); return [{ v: m.map((x, i) => x === null ? null : x + 2 * s[i]) }, { v: m, thin: true }, { v: m.map((x, i) => x === null ? null : x - 2 * s[i]) }]; } },
  vwap: { group: 0, intraday: true, name: () => 'VWAP', calc(b) { let day = null, pv = 0, vol = 0; return [{ v: b.map(x => { const d = Math.floor(x.time / 86400); if (d !== day) { day = d; pv = vol = 0; } pv += (x.high + x.low + x.close) / 3 * x.volume; vol += x.volume; return vol ? pv / vol : null; }) }]; } },
  ichi: { group: 0, name: () => 'Ichimoku', calc(b) { const mid = n => b.map((_x, i) => { if (i < n - 1) return null; let h = -1e99, l = 1e99; for (let j = i - n + 1; j <= i; j++) { h = Math.max(h, b[j].high); l = Math.min(l, b[j].low); } return (h + l) / 2; }), t = mid(9), k = mid(26), s = mid(52), shift = x => x.map((_y, i) => i < 26 ? null : x[i - 26]); return [{ v: t }, { v: k, thin: true }, { v: shift(t.map((x, i) => x === null || k[i] === null ? null : (x + k[i]) / 2)), thin: true }, { v: shift(s), thin: true }]; } },
  vol: { group: 0, name: () => _('Volume', 'Volumen'), volume: true },
  rsi: { group: 1, n: 14, name: n => `RSI ${n}`, levels: [30, 70], calc(b, n) { const c = close(b), d = c.map((x, i) => i ? x - c[i - 1] : null), g = wilder(d.map(x => x === null ? null : Math.max(x, 0)), n), l = wilder(d.map(x => x === null ? null : Math.max(-x, 0)), n); return [{ v: g.map((x, i) => x === null ? null : l[i] === 0 ? x === 0 ? 50 : 100 : 100 - 100 / (1 + x / l[i])) }]; } },
  macd: { group: 1, name: () => 'MACD 12 26 9', levels: [0], calc(b) { const c = close(b), f = ema(c, 12), s = ema(c, 26), m = f.map((x, i) => x === null || s[i] === null ? null : x - s[i]), g = ema(m, 9); return [{ v: m.map((x, i) => x === null || g[i] === null ? null : x - g[i]), bars: true }, { v: m }, { v: g, thin: true }]; } },
  stoch: { group: 1, name: () => _('Stochastic 14 3', 'Estocástico 14 3'), levels: [20, 80], calc(b) { const k = b.map((x, i) => { if (i < 13) return null; let h = -1e99, l = 1e99; for (let j = i - 13; j <= i; j++) { h = Math.max(h, b[j].high); l = Math.min(l, b[j].low); } return h > l ? (x.close - l) / (h - l) * 100 : 50; }), s = mean(k, 3); return [{ v: s }, { v: mean(s, 3), thin: true }]; } },
  adx: { group: 1, n: 14, name: n => `ADX ${n}`, levels: [25], calc(b, n) { const up = b.map((x, i) => { if (!i) return null; const u = x.high - b[i - 1].high, d = b[i - 1].low - x.low; return u > d && u > 0 ? u : 0; }), dn = b.map((x, i) => { if (!i) return null; const u = x.high - b[i - 1].high, d = b[i - 1].low - x.low; return d > u && d > 0 ? d : 0; }), a = wilder(trueRange(b), n), p = wilder(up, n), m = wilder(dn, n); return [{ v: wilder(a.map((x, i) => { if (!x || p[i] === null) return null; const s = p[i] + m[i]; return s ? Math.abs(p[i] - m[i]) / s * 100 : 0; }), n) }]; } },
  atr: { group: 1, n: 14, name: n => `ATR ${n}`, calc: (b, n) => [{ v: wilder(trueRange(b), n) }] },
  obv: { group: 1, name: () => _('Volume balance (OBV)', 'Balance de volumen (OBV)'), whole: true, calc(b) { let s = 0; return [{ v: b.map((x, i) => i ? (s += Math.sign(x.close - b[i - 1].close) * x.volume) : 0) }]; } },
};
const heikin = b => { let o, c; return b.map((x, i) => { const cl = (x.open + x.high + x.low + x.close) / 4; o = i ? (o + c) / 2 : (x.open + x.close) / 2; c = cl; return { time: x.time, open: o, high: Math.max(x.high, o, cl), low: Math.min(x.low, o, cl), close: cl }; }); };

/* ══ the chart ══════════════════════════════════════════════════════════ */
export function mount(el, data, api) {
  style();
  if (data.feed) live.take(data.feed);
  if (!el.__mk) el.__mk = new PriceChart(el, data, api);
  el.__mk.update(data, api);
  return () => { /* the app removes the element when the page changes */ setTimeout(() => { if (!el.isConnected) { el.__mk?.close(); el.__mk = null; } }, 50); };
}

class PriceChart {
  constructor(el, data, api) {
    this.el = el; this.api = api; this.data = data; this.sets = new Map(); this.waiting = new Map();
    const saved = store.get('chart', {});
    this.o = { kind: 'candle', on: ['vol', 'sma2', 'sma3'], n: {}, log: false, fair: true, events: true, ...saved };
    this.range = data.range || '1Y'; this.interval = this.startOf(this.range); this.rivals = []; this.tool = 'cursor'; this.picked = null;
    this.draws = store.get('draw-' + data.s, []);
    this.symbol = data.s;
    this.dom();
    this.leave = live.join(this.sub = { symbols: new Set([data.s]), fn: now => this.ticks(now) });
    this.clock = setInterval(() => this.again(), 60000);
    this.watch = setInterval(() => this.follow(), 120);
    this.wide = 0;
    if (window.ResizeObserver) (this.size = new ResizeObserver(() => { const w = this.$canvas.clientWidth; if (this.wide && Math.abs(w - this.wide) > 30 && this.range && this.chart && this.set?.bars?.length) requestAnimationFrame(() => this.chart && this.frame()); this.wide = w; })).observe(this.$canvas);
  }
  close() { this.leave(); this.size?.disconnect(); clearInterval(this.clock); clearInterval(this.watch); this.chart?.remove(); this.chart = null; document.removeEventListener('pointerdown', this.away); }
  get days() { return this.data.k === 'fund' || this.data.daily; }                          // no prices within the day
  startOf(r) { const i = RANGES.find(x => x[0] === r)[1]; return SECONDS[i] && (this.days || r === '1M' && this.data.short) ? '1d' : i; }         // short: prices within the day reach back a week only

  update(data, api) {
    this.api = api;
    const look = JSON.stringify([data.theme, data.lang]);
    if (data.s !== this.symbol) {                                                            // another asset on the same page
      this.symbol = data.s; this.sets.clear(); this.waiting.clear(); this.rivals = []; this.draws = store.get('draw-' + data.s, []); this.picked = null;
      this.range = data.range || '1Y'; this.data = data; this.interval = this.startOf(this.range); this.sub.symbols = new Set([data.s]); live.plan(); this.drawn = null;
    }
    this.data = data;
    for (const [key, x] of Object.entries(data.sets || {})) {
      if (this.sets.get(key)?.stamp === x.stamp && !x.err) continue;
      this.sets.set(key, x.err ? x : this.unpack(x)); this.waiting.delete(key); if (key === this.key(this.symbol) || this.rivals.some(r => key === this.key(r.s))) this.stale = true;
    }
    if (this.look !== look) { this.look = look; this.words(); this.build(); }
    else if (this.stale) this.fill(true);
    else this.draw();
  }
  key(s) { return s + '|' + this.interval; }
  unpack(x) {                                                                                // columns → bars, on the clock of the reader
    const day = !SECONDS[x.i], bars = x.t.map((t, i) => ({ time: day ? Math.floor((t + x.off) / 86400) * 86400 : t - new Date(t * 1000).getTimezoneOffset() * 60, open: x.o[i], high: x.h[i], low: x.l[i], close: x.c[i], volume: x.v[i] || 0 }));
    const clean = []; for (const b of bars) if (!clean.length || b.time > clean[clean.length - 1].time) clean.push(b); else clean[clean.length - 1] = { ...b, time: clean[clean.length - 1].time };
    return { stamp: x.stamp, off: x.off, bars: clean };
  }
  ask(...symbols) {
    const missing = symbols.filter(s => !this.sets.has(this.key(s)) && !(Date.now() - (this.waiting.get(this.key(s)) || 0) < 20000));
    if (!missing.length) return;
    missing.forEach(s => this.waiting.set(this.key(s), Date.now()));
    this.api.ask(missing.map(s => [s, this.interval]));
  }
  again() {                                                                                  // bars of today get their final volume
    if (document.hidden || !SECONDS[this.interval] || this.waiting.size || live.Q.get(this.symbol)?.st === 'closed') return;
    this.api.ask([[this.symbol, this.interval], ...this.rivals.map(r => [r.s, this.interval])]);
  }

  /* ── the frame around it ───────────────────────────────────────────── */
  dom() {
    this.el.classList.add('mkc');
    this.el.innerHTML = `<div class="mkc-bar"><div class="mkc-ranges" role="group"></div><div class="mkc-tools"></div></div>
      <div class="mkc-stage"><div class="mkc-canvas"></div><svg class="mkc-ink"></svg><div class="mkc-legend"></div><div class="mkc-draw" role="toolbar"></div><p class="mkc-wait"></p></div><p class="mkc-said"></p>`;
    const $ = s => this.el.querySelector(s);
    [this.$ranges, this.$tools, this.$stage, this.$canvas, this.$ink, this.$legend, this.$draw, this.$wait, this.$said] = ['ranges', 'tools', 'stage', 'canvas', 'ink', 'legend', 'draw', 'wait', 'said'].map(x => $('.mkc-' + x));
    this.el.addEventListener('click', e => this.click(e));
    this.el.addEventListener('change', e => this.changed(e));
    this.el.addEventListener('input', e => { if (e.target.matches('.mkc-find')) this.find(e.target.value); });
    this.el.addEventListener('keydown', e => {
      if (e.key === 'Escape') { this.shut(); this.use('cursor'); }
      if ((e.key === 'Delete' || e.key === 'Backspace') && this.picked !== null && !e.target.matches('input')) this.erase(this.picked);
    });
    this.away = e => { if (!this.el.contains(e.target)) this.shut(); };
    document.addEventListener('pointerdown', this.away);
    this.inking();
    this.el.tabIndex = -1;
  }
  words() {
    const b = (act, html, title, on) => `<button type="button" data-do="${act}" title="${esc(title)}" aria-label="${esc(title)}" class="${on ? 'on' : ''}">${html}</button>`;
    this.$ranges.innerHTML = RANGES.filter(r => !this.days || !SECONDS[r[1]] || r[0] === '1M').map(([r]) => `<button type="button" data-range="${r}" title="${esc(rLong(r))}" class="${r === this.range ? 'on' : ''}">${rName(r)}</button>`).join('');
    const pop = (name, label, inside) => `<span class="mkc-pop"><button type="button" data-pop="${name}" aria-expanded="false">${label}</button><div class="mkc-menu" data-menu="${name}" hidden>${inside}</div></span>`;
    const tick = (k, name) => { const d = IND[k], n = this.o.n[k] || d.n; return `<label><input type="checkbox" data-ind="${k}" ${this.o.on.includes(k) ? 'checked' : ''}><span>${esc(name)}</span>${d.n ? `<input type="number" min="2" max="400" value="${n}" data-n="${k}" aria-label="${_('Number of bars', 'Número de barras')}">` : ''}</label>`; };
    const bare = k => ({ sma1: _('Moving average', 'Media móvil'), sma2: _('Moving average', 'Media móvil'), sma3: _('Moving average', 'Media móvil'), ema1: _('Exponential average', 'Media exponencial'), bb: _('Bollinger bands', 'Bandas de Bollinger'), rsi: 'RSI', adx: _('Strength of the trend (ADX)', 'Fuerza de la tendencia (ADX)'), atr: _('Typical move (ATR)', 'Movimiento típico (ATR)'), vwap: _('Average price of the day (VWAP)', 'Precio medio del día (VWAP)') }[k] || IND[k].name(IND[k].n));
    this.$tools.innerHTML =
      pop('interval', `<b>${iName(this.interval)}</b>`, INTERVALS.filter(i => !this.days || !SECONDS[i]).map(i => `<button type="button" data-interval="${i}" class="${i === this.interval ? 'on' : ''}">${iName(i)}</button>`).join(''))
      + pop('kind', kName(this.o.kind), KINDS.map(k => `<button type="button" data-kind="${k}" class="${k === this.o.kind ? 'on' : ''}">${kName(k)}</button>`).join(''))
      + pop('ind', _('Indicators', 'Indicadores'), `<p>${_('On the price', 'Sobre el precio')}</p>${Object.keys(IND).filter(k => !IND[k].group).map(k => tick(k, bare(k))).join('')}<p>${_('Below the price', 'Debajo del precio')}</p>${Object.keys(IND).filter(k => IND[k].group).map(k => tick(k, bare(k))).join('')}`)
      + pop('rival', _('Compare', 'Comparar'), `<input class="mkc-find" type="search" placeholder="${_('Name or ticker', 'Nombre o ticker')}" aria-label="${_('Compare with', 'Comparar con')}"><div class="mkc-found"></div>`)
      + pop('more', _('View', 'Vista'), `<label><input type="checkbox" data-opt="log" ${this.o.log ? 'checked' : ''}><span>${_('Logarithmic scale', 'Escala logarítmica')}</span></label>${this.data.fair ? `<label><input type="checkbox" data-opt="fair" ${this.o.fair ? 'checked' : ''}><span>${_('Fair value', 'Valor razonable')}</span></label>` : ''}${this.data.events?.length ? `<label><input type="checkbox" data-opt="events" ${this.o.events ? 'checked' : ''}><span>${_('Dividends and splits', 'Dividendos y splits')}</span></label>` : ''}<button type="button" data-do="reset">${_('Back to the start view', 'Volver a la vista inicial')}</button>`)
      + `<span class="mkc-icons">${b('pen', icon('pen'), _('Drawing tools', 'Herramientas de dibujo'), this.drawing)}${b('photo', icon('camera'), _('Save as picture', 'Guardar como imagen'))}${document.fullscreenEnabled ? b('full', icon('full'), _('Full screen', 'Pantalla completa')) : ''}</span>`;
    const tools = { cursor: _('Select and move', 'Seleccionar y mover'), trend: _('Trend line', 'Línea de tendencia'), ray: _('Endless line', 'Línea infinita'), hline: _('Price level', 'Nivel de precio'), rect: _('Zone', 'Zona'), fib: _('Fibonacci retracement', 'Retroceso de Fibonacci'), measure: _('Measure a move', 'Medir un movimiento') };
    this.$draw.innerHTML = Object.entries(tools).map(([k, t]) => `<button type="button" data-tool="${k}" title="${esc(t)}" aria-label="${esc(t)}" class="${k === this.tool ? 'on' : ''}">${icon(k)}</button>`).join('') + b('clear', icon('bin'), _('Delete the selected drawing, or all of them', 'Borrar el dibujo elegido, o todos'));
    this.$draw.hidden = !this.drawing;
    this.find('');
  }
  shut() { this.el.querySelectorAll('.mkc-menu').forEach(m => { m.hidden = true; m.previousElementSibling.setAttribute('aria-expanded', 'false'); }); }
  click(e) {
    const t = e.target.closest('button'); if (!t || !this.el.contains(t)) { if (!e.target.closest('.mkc-menu')) this.shut(); return; }
    const d = t.dataset;
    if (d.pop) { const m = t.nextElementSibling, open = m.hidden; this.shut(); m.hidden = !open; t.setAttribute('aria-expanded', String(open)); if (open) { m.classList.toggle('left', m.getBoundingClientRect().left < this.el.getBoundingClientRect().left); m.querySelector('input[type=search]')?.focus(); } return; }
    if (d.range) { this.range = d.range; this.interval = this.startOf(d.range); this.words(); this.build(); return; }
    if (d.interval) { this.interval = d.interval; this.range = ''; this.words(); this.build(); return; }
    if (d.kind) { this.o.kind = d.kind; this.keep(); this.words(); this.build(); return; }
    if (d.tool) { this.use(d.tool); return; }
    if (d.rival) { this.rivals.push({ s: d.rival, n: t.dataset.name }); this.shut(); this.words(); this.build(); return; }
    if (d.drop !== undefined) { this.rivals.splice(+d.drop, 1); this.build(); return; }
    if (d.do === 'pen') { this.drawing = !this.drawing; this.use('cursor'); this.words(); }
    if (d.do === 'full') { document.fullscreenElement ? document.exitFullscreen() : this.el.requestFullscreen?.(); }
    if (d.do === 'photo') this.photo();
    if (d.do === 'clear') { if (this.picked !== null) this.erase(this.picked); else { this.draws = []; this.saveDraws(); } }
    if (d.do === 'reset') { this.range = this.data.range || '1Y'; this.interval = this.startOf(this.range); this.rivals = []; this.shut(); this.words(); this.build(); }
  }
  changed(e) {
    const d = e.target.dataset;
    if (d.ind) { this.o.on = e.target.checked ? [...new Set([...this.o.on, d.ind])] : this.o.on.filter(x => x !== d.ind); this.keep(); this.build(); }
    if (d.n) { const n = Math.round(+e.target.value); if (n >= 2 && n <= 400) { this.o.n[d.n] = n; this.keep(); this.build(); } }
    if (d.opt) { this.o[d.opt] = e.target.checked; this.keep(); this.build(); }
  }
  keep() { const { kind, on, n, log, fair, events } = this.o; store.set('chart', { kind, on, n, log, fair, events }); }
  find(text) {
    const box = this.el.querySelector('.mkc-found'); if (!box) return;
    const fold = s => String(s).normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase(), q = fold(text.trim());
    const list = (this.data.rivals || []).filter(([s, n]) => s !== this.symbol && !this.rivals.some(r => r.s === s) && (!q || fold(n).includes(q) || fold(s).startsWith(q))).slice(0, 8);
    box.innerHTML = list.map(([s, n]) => `<button type="button" data-rival="${esc(s)}" data-name="${esc(n)}">${esc(n)} <small>${esc(s)}</small></button>`).join('')
      + (q && /^[\w.^=-]{1,15}$/.test(text.trim()) && !list.some(([s]) => fold(s) === q) ? `<button type="button" data-rival="${esc(text.trim().toUpperCase())}" data-name="${esc(text.trim().toUpperCase())}">${_('Ticker', 'Ticker')} <b>${esc(text.trim().toUpperCase())}</b></button>` : '')
      || `<p>${_('Nothing found', 'Sin resultados')}</p>`;
  }

  /* ── drawing the bars ──────────────────────────────────────────────── */
  get set() { return this.sets.get(this.key(this.symbol)); }
  build() {
    const view = this.drawn === this.symbol + this.interval && !this.range ? this.chart?.timeScale().getVisibleLogicalRange() : null;
    this.ask(this.symbol, ...this.rivals.map(r => r.s));
    const T = this.data.theme, have = this.set, d = this.data.d ?? 2;
    this.$wait.textContent = !have ? _('Loading the prices…', 'Cargando los precios…') : have.err ? _('There is no price history of this length. Try another one.', 'No hay histórico de esta duración. Prueba con otra.') : '';
    if (this.chart) { this.chart.remove(); this.chart = null; }
    this.series = null; this.lines = []; this.others = [];
    const panes = this.o.on.filter(k => IND[k]?.group && !(IND[k].intraday && !SECONDS[this.interval]));
    this.$stage.style.setProperty('--h', `${(this.data.height || 440) + panes.length * 105}px`);
    if (!have || have.err) { this.$legend.innerHTML = ''; this.$said.textContent = ''; this.$ink.innerHTML = ''; return; }
    const intraday = !!SECONDS[this.interval], share = this.rivals.length > 0;
    this.chart = LW.createChart(this.$canvas, {
      autoSize: true, layout: { background: { color: 'transparent' }, textColor: T.ink2, fontFamily: T.font, fontSize: 12, panes: { separatorColor: T.grid, separatorHoverColor: T.grid }, attributionLogo: true },
      grid: { vertLines: { visible: false }, horzLines: { color: T.grid } }, crosshair: { mode: LW.CrosshairMode.Normal, vertLine: { color: T.axis, labelBackgroundColor: T.ink2 }, horzLine: { color: T.axis, labelBackgroundColor: T.ink2 } },
      rightPriceScale: { borderVisible: false, mode: share ? 2 : this.o.log ? 1 : 0, scaleMargins: { top: .1, bottom: this.o.on.includes('vol') && this.hasVolume() ? .22 : .06 } },
      timeScale: { borderColor: T.axis, timeVisible: intraday, secondsVisible: false, rightOffset: 4, minBarSpacing: .05, tickMarkFormatter: (t, type) => this.tickMark(t, type) },
      localization: { locale: live.lang === 'es' ? 'es-ES' : 'en-GB', priceFormatter: p => num(p, Math.abs(p) >= 100000 ? 0 : d), percentageFormatter: p => pct(p, 1), timeFormatter: t => this.when(t) },
      kineticScroll: { touch: true, mouse: false }, handleScroll: { mouseWheel: true, pressedMouseMove: true, horzTouchDrag: true, vertTouchDrag: false }, handleScale: { axisPressedMouseMove: true, mouseWheel: true, pinch: true },
    });
    this.top = 0;
    const look = { up: { upColor: T.up, downColor: T.down, borderUpColor: T.up, borderDownColor: T.down, wickUpColor: T.up, wickDownColor: T.down, openVisible: true, thinBars: false } }.up;
    const common = { priceLineVisible: true, lastValueVisible: true, title: '', priceLineColor: T.ink2, priceLineStyle: 1 };
    const k = this.kindNow();
    this.series = this.chart.addSeries({ candle: LW.CandlestickSeries, ha: LW.CandlestickSeries, bar: LW.BarSeries, line: LW.LineSeries, area: LW.AreaSeries }[k],
      { ...common, ...(k === 'line' ? { color: T.series[0], lineWidth: 2 } : k === 'area' ? { lineColor: T.series[0], lineWidth: 2, topColor: T.series[0] + '38', bottomColor: T.series[0] + '05' } : look) }, 0);
    if (this.o.on.includes('vol') && this.hasVolume()) {
      this.vol = this.chart.addSeries(LW.HistogramSeries, { priceScaleId: 'vol', priceFormat: { type: 'custom', formatter: x => big(x), minMove: 1 }, lastValueVisible: false, priceLineVisible: false }, 0);
      this.chart.priceScale('vol').applyOptions({ scaleMargins: { top: .84, bottom: 0 } });
    } else this.vol = null;
    let colour = 1;
    for (const r of this.rivals) { r.colour = T.series[colour++ % 8]; this.others.push({ r, line: this.chart.addSeries(LW.LineSeries, { color: r.colour, lineWidth: 2, priceLineVisible: false, lastValueVisible: true }, 0) }); }
    let pane = 1;
    for (const id of this.o.on) {
      const def = IND[id]; if (!def || def.volume || def.intraday && !intraday || share && !def.group) continue;
      const at = def.group ? pane++ : 0, c = def.group ? T.series[0] : T.series[colour++ % 8], made = [];
      def.calc(this.set.bars, this.o.n[id] || def.n).forEach((l, i) => made.push(this.chart.addSeries(l.bars ? LW.HistogramSeries : LW.LineSeries, l.bars ? { lastValueVisible: false, priceLineVisible: false, priceFormat: this.fine(id) }
        : { color: l.thin ? def.group ? T.series[1] : c + '99' : c, lineWidth: l.thin ? 1 : 1.5, lineStyle: 0, lastValueVisible: !!def.group && !l.thin, priceLineVisible: false, crosshairMarkerVisible: false, ...(def.group ? {} : { autoscaleInfoProvider: () => null }), priceFormat: def.group ? this.fine(id) : undefined }, at)));
      if (def.levels) for (const y of def.levels) made[0].createPriceLine({ price: y, color: T.axis, lineWidth: 1, lineStyle: 2, axisLabelVisible: false });
      this.lines.push({ id, def, made, colour: c, at });
    }
    this.chart.panes().forEach((p, i) => p.setStretchFactor(i ? 1 : Math.max(3.4, 4.2)));
    if (this.data.fair && this.o.fair && !share) {
      const f = this.data.fair;
      this.series.createPriceLine({ price: f.mid, color: T.ink, lineWidth: 1, lineStyle: 2, axisLabelVisible: true, title: _('Fair value', 'Valor razonable') });
      for (const y of [f.low, f.high]) this.series.createPriceLine({ price: y, color: T.axis, lineWidth: 1, lineStyle: 1, axisLabelVisible: false, title: '' });
    }
    this.chart.subscribeCrosshairMove(p => { this.hover = p.time ?? null; this.say(p.logical); });
    this.chart.timeScale().subscribeVisibleLogicalRangeChange(() => { this.draw(); clearTimeout(this.later); this.later = setTimeout(() => this.read(), 180); });
    this.fill(false, view);
    this.drawn = this.symbol + this.interval;
  }
  kindNow() { const b = this.set.bars, flat = b.slice(-60).every(x => x.high === x.low); return this.rivals.length ? 'line' : flat && this.o.kind !== 'area' ? 'line' : this.o.kind; }
  hasVolume() { const b = this.set?.bars?.slice(-80) || []; return b.filter(x => x.volume > 0).length > b.length * .4 && !this.rivals.length; }
  fine(id) { return IND[id].whole ? { type: 'custom', formatter: x => big(x), minMove: 1 } : { type: 'custom', formatter: x => num(x, Math.abs(x) >= 100 ? 0 : Math.abs(x) >= 1 ? 1 : 3), minMove: .0001 }; }
  fill(keepView, view) {
    this.stale = false;
    const have = this.set;
    if (!this.chart) { if (have) this.build(); return; }
    if (!have || have.err) return this.build();
    const scale = this.chart.timeScale(), held = keepView ? scale.getVisibleLogicalRange() : view, T = this.data.theme, b = have.bars, k = this.kindNow(), atEnd = held && held.to >= b.length - 2;
    this.series.setData(k === 'ha' ? heikin(b) : k === 'line' || k === 'area' ? b.map(x => ({ time: x.time, value: x.close })) : b);
    this.vol?.setData(b.map(x => ({ time: x.time, value: x.volume, color: (x.close >= x.open ? T.up : T.down) + '55' })));
    for (const o of this.others) { const s = this.sets.get(this.key(o.r.s)); if (s && !s.err) o.line.setData(s.bars.map(x => ({ time: x.time, value: x.close }))); }
    for (const l of this.lines) l.def.calc(b, this.o.n[l.id] || l.def.n).forEach((line, i) => l.made[i].setData(b.map((x, j) => line.v[j] === null ? { time: x.time } : line.bars ? { time: x.time, value: line.v[j], color: (line.v[j] >= 0 ? T.up : T.down) + '88' } : { time: x.time, value: line.v[j] })));
    this.marks?.setMarkers([]); this.marks = null;
    if (this.o.events && this.data.events?.length && !this.rivals.length) {
      const step = { '1w': 7, '1mo': 31 }[this.interval], notes = [];
      if (!SECONDS[this.interval]) for (const [t, kind] of this.data.events) { let i = b.findIndex(x => x.time > t) - 1; if (i === -2) i = b.length - 1; if (i >= 0 && t - b[i].time < (step || 5) * 86400) notes.push({ time: b[i].time, position: 'belowBar', shape: 'circle', color: T.ink2, text: kind, size: .6 }); }
      if (notes.length < 130) this.marks = LW.createSeriesMarkers(this.series, notes);
    }
    if (held && keepView) { const grown = atEnd ? b.length - 1 - (this.count - 1) : 0; scale.setVisibleLogicalRange({ from: held.from + Math.max(grown, 0), to: held.to + Math.max(grown, 0) }); }
    else if (held) scale.setVisibleLogicalRange(held);
    else this.frame();
    this.count = b.length;
    this.say(); this.draw(); this.read();
  }
  frame() {                                                                                  // the stretch asked for
    const b = this.set.bars, scale = this.chart.timeScale(), end = b.length - 1, r = RANGES.find(x => x[0] === this.range);
    if (!r) { scale.setVisibleLogicalRange({ from: end - Math.min(160, end), to: end + 4 }); return; }
    let from = 0; const last = b[end].time;
    if (r[0] === '1D') from = b.findIndex(x => Math.floor(x.time / 86400) === Math.floor(last / 86400));
    else if (r[0] === '5D') { const days = [...new Set(b.map(x => Math.floor(x.time / 86400)))].slice(-5); from = b.findIndex(x => Math.floor(x.time / 86400) === days[0]); }
    else if (r[0] === 'YTD') { const y = new Date(last * 1000).getUTCFullYear(); from = Math.max(0, b.findIndex(x => new Date(x.time * 1000).getUTCFullYear() === y) - 1); }
    else if (r[0] !== 'MAX') from = Math.max(0, b.findIndex(x => x.time >= last - r[2] * 86400));
    scale.setVisibleLogicalRange({ from: from - .5, to: end + Math.max(1.5, (end - from) * .02) });
  }

  /* ── live ──────────────────────────────────────────────────────────── */
  ticks(now) {
    if (!now.has(this.symbol) || !this.chart || !this.set?.bars) return;
    const q = live.Q.get(this.symbol), b = this.set.bars, last = b[b.length - 1], s = SECONDS[this.interval]; if (!q?.p || !q.t) return;
    let t;
    if (s) { t = q.t - new Date(q.t * 1000).getTimezoneOffset() * 60; t -= t % s; if (q.st === 'closed') return; }
    else { t = Math.floor((q.t + this.set.off) / 86400) * 86400; if (this.interval === '1w') t = t <= last.time + 6 * 86400 ? last.time : t - ((new Date(t * 1000).getUTCDay() + 6) % 7) * 86400; if (this.interval === '1mo') { const d = new Date(t * 1000), e = new Date(last.time * 1000); t = d.getUTCMonth() === e.getUTCMonth() && d.getUTCFullYear() === e.getUTCFullYear() ? last.time : Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), 1) / 1000; } }
    if (t < last.time) return;
    if (s && t - last.time > 40 * s && t - last.time < 12 * 3600) { if (!this.waiting.size) this.api.ask([[this.symbol, this.interval]]); }   // a gap: fetch the bars in between
    if (t > last.time) b.push({ time: t, open: !s && ok(q.o) && this.interval === '1d' ? q.o : q.p, high: !s && ok(q.h) && this.interval === '1d' ? q.h : q.p, low: !s && ok(q.l) && this.interval === '1d' ? q.l : q.p, close: q.p, volume: 0 });
    else { last.close = q.p; last.high = Math.max(last.high, q.p); last.low = Math.min(last.low, q.p); if (this.interval === '1d') { if (ok(q.h)) last.high = Math.max(last.high, q.h); if (ok(q.l)) last.low = Math.min(last.low, q.l); } }
    const x = b[b.length - 1], k = this.kindNow();
    if (k === 'ha') this.series.setData(heikin(b)); else this.series.update(k === 'line' || k === 'area' ? { time: x.time, value: x.close } : x);
    this.count = b.length;
    if (Date.now() - (this.lined || 0) > 4000) { this.lined = Date.now(); for (const l of this.lines) l.def.calc(b.slice(-700), this.o.n[l.id] || l.def.n).forEach((line, i) => { const y = line.v[line.v.length - 1]; if (y !== null && !l.def.whole) l.made[i].update(line.bars ? { time: x.time, value: y, color: (y >= 0 ? this.data.theme.up : this.data.theme.down) + '88' } : { time: x.time, value: y }); }); this.read(); }
    if (this.hover === null || this.hover === undefined) this.say();
  }

  /* ── words ─────────────────────────────────────────────────────────── */
  when(t) { const d = new Date(t * 1000); return dayOf(d, true) + (SECONDS[this.interval] ? ` ${two(d.getUTCHours())}:${two(d.getUTCMinutes())}` : ''); }
  tickMark(t, type) { const d = new Date(t * 1000); return type === 0 ? String(d.getUTCFullYear()) : type === 1 ? monthOf(d) : type === 2 ? dayOf(d) : `${two(d.getUTCHours())}:${two(d.getUTCMinutes())}`; }
  say(at) {                                                                                  // the line above the bars: what is under the cursor, or the latest
    const b = this.set?.bars; if (!b?.length) return;
    const i = at === undefined || at === null ? b.length - 1 : Math.max(0, Math.min(b.length - 1, Math.round(at))), x = b[i], p = b[i - 1], d = this.data.d ?? 2, T = this.data.theme;
    const q = live.Q.get(this.symbol), today = i === b.length - 1 && this.interval === '1d' && ok(q?.pc, q?.b), bond = this.data.k === 'bond';
    const change = bond ? p ? (today ? x.close - q.b : x.close - p.close) * 100 : null : today ? (x.close / q.b - 1) * 100 : p ? (x.close / p.close - 1) * 100 : null, k = this.kindNow(), u = this.data.k === 'bond' ? '%' : '';
    const pair = (n, y) => `<span>${n} <b>${num(y, d)}${u}</b></span>`;
    this.$legend.innerHTML = `<div><strong>${esc(this.data.n)}</strong><span>${this.when(x.time)}</span>${k === 'line' || k === 'area' ? pair(_('Price', 'Precio'), x.close) : pair(_('O', 'A'), x.open) + pair(_('H', 'Máx'), x.high) + pair(_('L', 'Mín'), x.low) + pair(_('C', 'C'), x.close)}`
      + (ok(change) ? `<span class="${change > 0.004 ? 'up' : change < -0.004 ? 'down' : 'flat'}">${bond ? (change > 0 ? '+' : '') + num(change, 1) + ' ' + _('bp', 'p. b.') : pct(change)}</span>` : '') + (x.volume && this.vol ? `<span>Vol <b>${big(x.volume)}</b></span>` : '') + '</div>'
      + (this.lines.length || this.rivals.length ? `<div>${this.rivals.map((r, j) => { const s = this.sets.get(this.key(r.s)), y = s?.bars?.findLast?.(z => z.time <= x.time); return `<span><i style="background:${r.colour}"></i>${esc(r.n)}${s?.err ? ` (${_('no data', 'sin datos')})` : y ? ` <b>${num(y.close, 2)}</b>` : ''}<button type="button" data-drop="${j}" aria-label="${_('Remove', 'Quitar')} ${esc(r.n)}">×</button></span>`; }).join('')}${this.lines.map(l => { const z = this.valueAt(l, i); return `<span><i style="background:${l.colour}"></i>${esc(l.def.name(this.o.n[l.id] || l.def.n))} <b>${z}</b></span>`; }).join('')}</div>` : '');
    void T; this.room();
  }
  room() {                                                                                   // the bars start below the words, however many lines these take
    const pane = this.chart?.panes()[0]?.getHeight(); if (!pane) return;
    const top = Math.min(.4, Math.max(.1, (this.$legend.offsetHeight + 12) / pane)); if (Math.abs(top - (this.top || 0)) < .015) return;
    this.top = top; this.chart.priceScale('right').applyOptions({ scaleMargins: { top, bottom: this.vol ? .22 : .06 } });
  }
  valueAt(l, i) { const y = l.made[l.made.length > 1 && l.id === 'macd' ? 1 : 0].dataByIndex?.(i, -1)?.value; return ok(y) ? l.def.whole ? big(y) : num(y, l.def.group ? Math.abs(y) >= 100 ? 0 : 1 : this.data.d ?? 2) : '–'; }
  read() {                                                                                   // what the visible stretch shows, in a few sentences
    const b = this.set?.bars, r = this.chart?.timeScale().getVisibleLogicalRange(); if (!b?.length || !r) return;
    const from = Math.max(0, Math.ceil(r.from)), to = Math.min(b.length - 1, Math.floor(r.to)); if (to - from < 2) return;
    const part = b.slice(from, to + 1), a = part[0], z = part[part.length - 1], d = this.data.d ?? 2, u = this.data.k === 'bond' ? '%' : '', intra = SECONDS[this.interval];
    const start = from && this.range !== 'MAX' && !intra ? b[from].close : a.open, change = (z.close / start - 1) * 100, hi = part.reduce((m, x) => x.high > m.high ? x : m), lo = part.reduce((m, x) => x.low < m.low ? x : m);
    const oneDay = intra && Math.floor(a.time / 86400) === Math.floor(z.time / 86400), when = x => oneDay ? `${two(new Date(x.time * 1000).getUTCHours())}:${two(new Date(x.time * 1000).getUTCMinutes())}` : dayOf(new Date(x.time * 1000), z.time - a.time > 300 * 86400);
    const off = (z.close / hi.high - 1) * 100, now = to === b.length - 1;
    const years = (z.time - a.time) / 31557600, bond = this.data.k === 'bond';
    const s = [];
    const moved = bond ? `${num(Math.abs(z.close - start), 2)} ${_('points', 'puntos')}` : pct(Math.abs(change), Math.abs(change) >= 100 ? 0 : 1, false);
    const flat = Math.abs(change) < (oneDay ? .05 : .3);
    s.push(flat ? _(`Between ${when(a)} and ${when(z)} it has hardly moved.`, `Entre ${when(a)} y ${when(z)} apenas se ha movido.`)
      : _(`Between ${when(a)} and ${when(z)} it ${change > 0 ? 'rises' : 'falls'} ${moved}, from ${num(start, d)}${u} to ${num(z.close, d)}${u}${years >= 2 && !bond ? `, ${pct((Math.pow(z.close / start, 1 / years) - 1) * 100, 1, true)} a year` : ''}.`,
        `Entre ${when(a)} y ${when(z)} ${change > 0 ? 'sube' : 'baja'} ${bond ? '' : 'un '}${moved}, de ${num(start, d)}${u} a ${num(z.close, d)}${u}${years >= 2 && !bond ? `, un ${pct((Math.pow(z.close / start, 1 / years) - 1) * 100, 1, true)} al año` : ''}.`));
    if (!flat || part.length > 20) {
      const reach = (hi.high - z.close) / (hi.high - lo.low || 1);
      const place = reach < .04 ? _(`It is at the top of this stretch.`, `Está en lo más alto del tramo.`) : reach > .96 ? _(`It is at the bottom of this stretch.`, `Está en lo más bajo del tramo.`)
        : _(`The high was ${num(hi.high, d)}${u} (${when(hi)}) and the low ${num(lo.low, d)}${u} (${when(lo)}). ${now ? 'It is' : 'It ends'} ${bond ? num(hi.high - z.close, 2) + ' points' : pct(-off, 1, false)} below that high.`, `El máximo fue ${num(hi.high, d)}${u} (${when(hi)}) y el mínimo ${num(lo.low, d)}${u} (${when(lo)}). ${now ? 'Está' : 'Acaba'} ${bond ? num(hi.high - z.close, 2) + ' puntos' : 'un ' + pct(-off, 1, false)} por debajo de ese máximo.`);
      s.push(place);
    }
    if (this.interval === '1d' && now && b.length > 200) {
      const c = close(b), a200 = mean(c.slice(-200), 200)[199], a50 = mean(c.slice(-50), 50)[49];
      if (a200 && a50) s.push(z.close > a200 && a50 > a200 ? _('It trades above its 200-day average and the 50-day one is higher still: the long trend points up.', 'Cotiza por encima de su media de 200 días, y la de 50 está más arriba: la tendencia de fondo es alcista.')
        : z.close < a200 && a50 < a200 ? _('It trades below its 200-day average and the 50-day one is lower still: the long trend points down.', 'Cotiza por debajo de su media de 200 días, y la de 50 está más abajo: la tendencia de fondo es bajista.')
          : _('Price and averages do not agree: the long trend is not clear.', 'El precio y sus medias no coinciden: la tendencia de fondo no está clara.'));
    }
    if (this.rivals.length) {
      const all = this.rivals.map(r => { const t = this.sets.get(this.key(r.s))?.bars, x = t?.find(y => y.time >= a.time), y = t?.findLast?.(w => w.time <= z.time); return x && y ? [r.n, (y.close / x.close - 1) * 100] : null; }).filter(Boolean);
      for (const [n, c] of all) s.push(_(`${n} ${c >= 0 ? 'gains' : 'loses'} ${pct(Math.abs(c), 1, false)} in the same stretch.`, `${n} ${c >= 0 ? 'gana' : 'pierde'} un ${pct(Math.abs(c), 1, false)} en el mismo tramo.`));
    }
    const text = s.join(' ');
    if (this.$said.textContent !== text) { this.$said.textContent = text; this.$canvas.setAttribute('role', 'img'); this.$canvas.setAttribute('aria-label', `${this.data.n}. ${text}`); }
  }

  /* ── ink on top: drawings ──────────────────────────────────────────── */
  use(tool) { this.tool = tool; this.draft = null; if (tool !== 'cursor') this.picked = null; this.$stage.classList.toggle('inking', tool !== 'cursor'); this.$draw.querySelectorAll('[data-tool]').forEach(x => x.classList.toggle('on', x.dataset.tool === tool)); this.draw(); }
  saveDraws() { store.set('draw-' + this.symbol, this.draws); this.picked = null; this.draw(); }
  erase(i) { this.draws.splice(i, 1); this.saveDraws(); }
  place(x, y) { const i = this.chart.timeScale().coordinateToLogical(x), b = this.set.bars, n = b.length, k = Math.max(0, Math.min(n - 1, Math.floor(i))), step = n > 1 ? (b[n - 1].time - b[Math.max(0, n - 30)].time) / Math.min(29, n - 1) : 86400; return { t: i >= n - 1 ? b[n - 1].time + (i - n + 1) * step : i < 0 ? b[0].time + i * step : b[k].time + (i - k) * (b[k + 1].time - b[k].time), p: this.series.coordinateToPrice(y) }; }
  spot({ t, p }) {
    const b = this.set.bars, n = b.length; let i;
    if (t >= b[n - 1].time) i = n - 1 + (t - b[n - 1].time) / ((b[n - 1].time - b[Math.max(0, n - 30)].time) / Math.min(29, n - 1) || 86400);
    else { let lo = 0, hi = n - 1; while (hi - lo > 1) { const m = lo + hi >> 1; b[m].time <= t ? lo = m : hi = m; } i = t < b[0].time ? 0 : lo + (t - b[lo].time) / (b[hi].time - b[lo].time || 1); }
    return [this.chart.timeScale().logicalToCoordinate(i), this.series.priceToCoordinate(p)];
  }
  inking() {
    const at = e => { const r = this.$canvas.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top]; };
    this.$ink.addEventListener('pointerdown', e => {
      if (!this.chart) return;
      const [x, y] = at(e), shape = e.target.closest('[data-i]');
      if (this.tool === 'cursor') {
        if (!shape) return;
        this.picked = +shape.dataset.i; const d = this.draws[this.picked], handle = e.target.dataset.h, first = this.place(x, y), old = d.map(q => typeof q === 'object' ? { ...q } : q);
        this.hold = p => { const now = this.place(p[0], p[1]); if (handle !== undefined) d[+handle] = now; else for (let j = 1; j < d.length; j++) d[j] = { t: old[j].t + now.t - first.t, p: old[j].p + now.p - first.p }; };
      } else if (this.draft && this.draft.two) { this.draft.d[2] = this.place(x, y); this.done(); return; }
      else { const p = this.place(x, y); this.draft = { d: this.tool === 'hline' ? [this.tool, p] : [this.tool, p, { ...p }], x, y }; }
      this.$ink.setPointerCapture(e.pointerId); e.preventDefault(); this.draw();
    });
    this.$ink.addEventListener('pointermove', e => {
      if (this.hold) { this.hold(at(e)); this.draw(); }
      else if (this.draft) { const [x, y] = at(e); this.draft.d[this.draft.d.length - 1] = this.place(x, y); this.draw(); }
    });
    this.$ink.addEventListener('pointerup', e => {
      if (this.hold) { this.hold = null; const i = this.picked; this.saveDraws(); this.picked = i; this.draw(); return; }
      if (!this.draft) return;
      const [x, y] = at(e);
      if (this.tool !== 'hline' && Math.hypot(x - this.draft.x, y - this.draft.y) < 6) { this.draft.two = true; return; }     // a click: the second one ends it
      this.done();
    });
  }
  done() { this.draws.push(this.draft.d); this.draft = null; this.saveDraws(); this.use('cursor'); this.picked = this.draws.length - 1; this.draw(); }
  follow() {                                                                                 // the price axis can be dragged without telling anyone
    if (!this.chart || !this.series || !this.draws.length && !this.draft) return;
    const b = this.set?.bars; if (!b?.length) return;
    const size = this.$canvas.clientWidth, key = `${this.series.priceToCoordinate(b[b.length - 1].close)}|${this.series.priceToCoordinate(b[0].close)}|${this.chart.timeScale().logicalToCoordinate(b.length - 1)}|${size}`;
    if (key !== this.seen) { this.seen = key; this.draw(); }
  }
  draw() {
    if (!this.chart || !this.set?.bars?.length) return;
    const all = this.draft ? [...this.draws, this.draft.d] : this.draws; if (!all.length) { this.$ink.innerHTML = ''; return; }
    const W = this.chart.timeScale().width(), H = this.chart.panes()[0].getHeight(), T = this.data.theme, d = this.data.d ?? 2, c = T.series[6];
    const shapes = all.map((s, i) => {
      const [x1, y1] = this.spot(s[1]); if (x1 === null || y1 === null) return '';
      const on = i === this.picked, line = (a, b2, e, f, extra = '') => `<line x1="${a}" y1="${b2}" x2="${e}" y2="${f}" class="hit"/><line x1="${a}" y1="${b2}" x2="${e}" y2="${f}" stroke="${c}" stroke-width="${on ? 2.5 : 1.75}" ${extra}/>`;
      const dot = (x, y, h) => on ? `<circle cx="${x}" cy="${y}" r="5" data-h="${h}" fill="${T.surface}" stroke="${c}" stroke-width="2"/>` : '', note = (x, y, t, end) => `<text x="${x}" y="${y}" text-anchor="${end ? 'end' : 'start'}">${t}</text>`;
      if (s[0] === 'hline') return `<g data-i="${i}">${line(0, y1, W, y1)}${note(W - 6, y1 - 6, num(s[1].p, d), true)}${dot(W / 2, y1, 1)}</g>`;
      const [x2, y2] = this.spot(s[2]); if (x2 === null || y2 === null) return '';
      if (s[0] === 'trend') return `<g data-i="${i}">${line(x1, y1, x2, y2)}${dot(x1, y1, 1)}${dot(x2, y2, 2)}</g>`;
      if (s[0] === 'ray') { const k = x2 === x1 ? 1e6 : (y2 - y1) / (x2 - x1), X = x2 >= x1 ? W + 50 : -50; return `<g data-i="${i}">${line(x1, y1, X, y1 + k * (X - x1))}${dot(x1, y1, 1)}${dot(x2, y2, 2)}</g>`; }
      const L = Math.min(x1, x2), R = Math.max(x1, x2), U = Math.min(y1, y2), B = Math.max(y1, y2);
      if (s[0] === 'rect') return `<g data-i="${i}"><rect x="${L}" y="${U}" width="${R - L}" height="${B - U}" fill="${c}22" stroke="${c}" stroke-width="${on ? 2 : 1}"/>${dot(x1, y1, 1)}${dot(x2, y2, 2)}</g>`;
      if (s[0] === 'fib') return `<g data-i="${i}">${[0, .236, .382, .5, .618, .786, 1].map(f => { const p = s[2].p + (s[1].p - s[2].p) * f, y = this.series.priceToCoordinate(p); return y === null ? '' : `<line x1="${L}" y1="${y}" x2="${R}" y2="${y}" class="hit"/><line x1="${L}" y1="${y}" x2="${R}" y2="${y}" stroke="${c}" stroke-width="${f === 0 || f === 1 ? 1.5 : 1}" opacity="${f === .5 || f === .618 || f === .382 ? 1 : .6}"/>${note(L + 4, y - 4, `${num(f * 100, 1)}%  ${num(p, d)}`)}`; }).join('')}${dot(x1, y1, 1)}${dot(x2, y2, 2)}</g>`;
      if (s[0] === 'measure') {
        const up = s[2].p >= s[1].p, k = up ? T.up : T.down, days = Math.abs(s[2].t - s[1].t) / 86400, bars = Math.round(Math.abs(this.chart.timeScale().coordinateToLogical(x2) - this.chart.timeScale().coordinateToLogical(x1)));
        return `<g data-i="${i}"><rect x="${L}" y="${U}" width="${R - L}" height="${B - U}" fill="${k}20" stroke="${k}" stroke-dasharray="4 3"/><text x="${(L + R) / 2}" y="${up ? U - 8 : B + 17}" text-anchor="middle" class="m">${pct((s[2].p / s[1].p - 1) * 100)} · ${days >= 1 ? `${Math.round(days)} ${_(days >= 1.5 ? 'days' : 'day', days >= 1.5 ? 'días' : 'día')}` : `${bars} ${_('bars', 'barras')}`}</text>${dot(x1, y1, 1)}${dot(x2, y2, 2)}</g>`;
      }
      return '';
    });
    this.$ink.setAttribute('viewBox', `0 0 ${this.$canvas.clientWidth} ${this.$canvas.clientHeight}`);
    this.$ink.innerHTML = `<defs><clipPath id="clip-${this.data.id}"><rect width="${W}" height="${H}"/></clipPath></defs><g clip-path="url(#clip-${this.data.id})">${shapes.join('')}</g>`;
  }
  async photo() {
    const T = this.data.theme, shot = this.chart.takeScreenshot(true), k = shot.width / this.$canvas.clientWidth, c = document.createElement('canvas'), g = c.getContext('2d'), top = 44 * k;
    c.width = shot.width; c.height = shot.height + top; g.fillStyle = T.surface; g.fillRect(0, 0, c.width, c.height);
    g.fillStyle = T.ink; g.font = `600 ${17 * k}px ${T.font}`; let x = 12 * k; const word = (text, colour) => { if (colour) { g.fillStyle = colour; g.fillRect(x, 19 * k, 14 * k, 4 * k); x += 20 * k; } g.fillStyle = T.ink; g.fillText(text, x, 27 * k); x += g.measureText(text).width + 18 * k; };
    word(`${this.data.n} (${this.symbol}) · ${iName(this.interval)}`, this.rivals.length ? T.series[0] : ''); for (const r of this.rivals) word(r.n, r.colour);
    g.drawImage(shot, 0, top);
    if (this.draws.length) {
      const s = this.$ink.cloneNode(true); s.setAttribute('xmlns', 'http://www.w3.org/2000/svg'); s.setAttribute('width', shot.width); s.setAttribute('height', shot.height);
      s.querySelectorAll('.hit').forEach(x => x.remove()); s.querySelectorAll('text').forEach(x => { x.setAttribute('fill', T.ink); x.setAttribute('font-size', 12); x.setAttribute('font-family', 'sans-serif'); });
      const i = new Image(); i.src = 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(new XMLSerializer().serializeToString(s)); await i.decode().catch(() => {}); g.drawImage(i, 0, top);
    }
    const a = document.createElement('a'); a.download = `${this.symbol.replace(/\W+/g, '')}-${this.interval}-${new Date().toISOString().slice(0, 10)}.png`; a.href = c.toDataURL('image/png'); a.click();
  }
}
