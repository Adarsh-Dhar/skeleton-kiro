/* Dependency-free SVG charts for WATTWISE LAB. Every function returns an SVG/HTML string; all dynamic text is escaped. */
const Charts = (() => {
  const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const f = (v, d = 2) => (v === null || v === undefined || Number.isNaN(Number(v)) ? 'n/a' : Number(v).toFixed(d));
  /** Absolute hour (16..40) -> "HH:MM" ("+1d" after midnight), same convention as the backend. */
  const clock = (h) => { const m = Math.round(h * 60); return `${String(Math.floor(m / 60) % 24).padStart(2, '0')}:${String(m % 60).padStart(2, '0')}${m >= 1440 ? '+1d' : ''}`; };

  function niceTicks(min, max, n = 5) {
    if (!(max > min)) max = min + 1;
    const raw = (max - min) / n, mag = 10 ** Math.floor(Math.log10(raw));
    const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= raw) || raw;
    const out = [];
    for (let v = Math.ceil(min / step) * step; v <= max + step * 1e-9; v += step) out.push(+v.toPrecision(12));
    return out;
  }
  /** Smallest "nice" axis maximum that is >= v (niceTicks alone can return a top tick below the data). */
  function niceMax(v, n = 5) {
    const t = niceTicks(0, v, n), step = t.length > 1 ? t[1] - t[0] : 1;
    let top = t[t.length - 1];
    while (top < v - 1e-9) top += step;
    return +top.toPrecision(12);
  }
  const scale = (d0, d1, r0, r1) => (v) => r0 + ((v - d0) / (d1 - d0 || 1)) * (r1 - r0);
  const wrap = (W, H, body, label) => `<svg class="chart" viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(label || 'chart')}">${body}</svg>`;
  const PALETTE = ['var(--accent)', 'var(--violet)', 'var(--amber)', 'var(--night)', 'var(--peak)', 'var(--good)', '#7c3aed', '#0891b2'];
  const palette = (i) => PALETTE[Math.abs(i) % PALETTE.length];
  const num = (v) => (Number.isFinite(Number(v)) ? Number(v) : 0);
  const points = (vals, X, Y) => vals.map((v, i) => [X(i), Y(num(v))]);

  /** Catmull-Rom spline through evenly spaced points, returned as an SVG path. */
  function smoothPath(pts) {
    if (!pts.length) return '';
    if (pts.length === 1) return `M ${pts[0][0]} ${pts[0][1]}`;
    let d = `M ${pts[0][0]} ${pts[0][1]}`;
    for (let i = 0; i < pts.length - 1; i++) {
      const p0 = pts[Math.max(0, i - 1)], p1 = pts[i], p2 = pts[i + 1], p3 = pts[Math.min(pts.length - 1, i + 2)];
      const c1x = p1[0] + (p2[0] - p0[0]) / 6, c1y = p1[1] + (p2[1] - p0[1]) / 6;
      const c2x = p2[0] - (p3[0] - p1[0]) / 6, c2y = p2[1] - (p3[1] - p1[1]) / 6;
      d += ` C ${f(c1x, 2)} ${f(c1y, 2)} ${f(c2x, 2)} ${f(c2y, 2)} ${f(p2[0], 2)} ${f(p2[1], 2)}`;
    }
    return d;
  }

  /** Price colour: cheap = blue, expensive = vermilion (returned as an rgb string). */
  function priceColour(price, lo, hi) {
    const t = hi > lo ? (price - lo) / (hi - lo) : 0.5;
    const a = [58, 90, 155], b = [209, 53, 31];
    return `rgb(${a.map((v, i) => Math.round(v + (b[i] - v) * t)).join(',')})`;
  }
  const periodAt = (tariff, t) => {
    const h = ((t % 24) + 24) % 24;
    return (tariff.periods || []).find((p) => (p.start < p.end ? h >= p.start && h < p.end : h >= p.start || h < p.end));
  };

  /**
   * The signature view: a 24 h window (16:00 -> 16:00) with the tariff price bands behind stacked household load.
   * o: { steps:[{t,base,appliances,ev,kw,price}], tariff, departure, compare:[{t,kw}], height, label }
   */
  function dayProfile(o) {
    const st = o.steps || [];
    if (!st.length) return '<div class="empty">No data yet.</div>';
    const W = o.width || 860, H = o.height || 340, m = { l: 52, r: 14, t: 16, b: 58 };
    const peak = Math.max(...st.map((s) => s.kw), ...(o.compare || []).map((s) => s.kw), 1);
    const ymax = niceMax(peak * 1.08);
    const X = scale(16, 40, m.l, W - m.r), Y = scale(0, ymax, H - m.b, m.t);
    const prices = st.map((s) => s.price).filter((p) => Number.isFinite(p)), lo = Math.min(...prices), hi = Math.max(...prices);
    const dt = 0.25;
    const pcol = (p) => (p === null || p === undefined ? '#ccc' : priceColour(p, lo, hi));
    let b = '';
    st.forEach((s) => { b += `<rect x="${X(s.t)}" y="${m.t}" width="${X(s.t + dt) - X(s.t) + 0.4}" height="${H - m.b - m.t}" fill="${pcol(s.price)}" opacity=".13"/>`; });
    niceTicks(0, ymax, 5).forEach((t) => { b += `<line class="grid" x1="${m.l}" x2="${W - m.r}" y1="${Y(t)}" y2="${Y(t)}"/><text x="${m.l - 7}" y="${Y(t) + 4}" text-anchor="end">${f(t, t % 1 ? 1 : 0)}</text>`; });
    for (let h = 16; h <= 40; h += 2) b += `<line class="grid v" y1="${m.t}" y2="${H - m.b}" x1="${X(h)}" x2="${X(h)}"/><text x="${X(h)}" y="${H - m.b + 15}" text-anchor="middle">${clock(h).replace('+1d', '')}</text>`;
    const layers = [['base', 'c-base'], ['appliances', 'c-app'], ['ev', 'c-ev']];
    st.forEach((s) => {
      let acc = 0;
      layers.forEach(([k, cls]) => {
        const v = s[k] || 0;
        if (v > 0) b += `<rect class="${cls}" x="${X(s.t)}" y="${Y(acc + v)}" width="${X(s.t + dt) - X(s.t) + 0.4}" height="${Y(acc) - Y(acc + v)}"><title>${esc(clock(s.t))} ${esc(k)} ${f(v, 2)} kW</title></rect>`;
        acc += v;
      });
    });
    if (o.compare && o.compare.length) {
      const pts = o.compare.flatMap((s) => [`${X(s.t)},${Y(s.kw)}`, `${X(s.t + dt)},${Y(s.kw)}`]).join(' ');
      b += `<polyline class="cmp" fill="none" points="${pts}"/>`;
    }
    b += `<line class="axis" x1="${m.l}" x2="${W - m.r}" y1="${H - m.b}" y2="${H - m.b}"/><line class="axis" x1="${m.l}" x2="${m.l}" y1="${m.t}" y2="${H - m.b}"/>`;
    b += `<text x="${m.l}" y="${m.t - 4}" text-anchor="start">kW</text>`;
    if (o.departure !== undefined && o.departure !== null) {
      const d = o.departure >= 16 ? o.departure : o.departure + 24;
      b += `<line class="dep" y1="${m.t}" y2="${H - m.b}" x1="${X(d)}" x2="${X(d)}"/><text class="deptxt" x="${X(d) - 4}" y="${m.t + 10}" text-anchor="end">car leaves ${esc(clock(d))}</text>`;
    }
    // tariff ribbon: contiguous runs of the same period under the axis
    let i = 0;
    while (i < st.length) {
      let j = i;
      while (j + 1 < st.length && st[j + 1].price === st[i].price) j++;
      const x0 = X(st[i].t), x1 = X(st[j].t + dt), p = o.tariff ? periodAt(o.tariff, st[i].t) : null;
      const pl = st[i].price === null || st[i].price === undefined ? 'unpriced' : f(st[i].price, 3);
      b += `<rect x="${x0}" y="${H - m.b + 24}" width="${Math.max(0, x1 - x0 - 1)}" height="22" fill="${pcol(st[i].price)}" opacity=".85"><title>${esc((p && p.label) || 'price')} ${pl} per kWh</title></rect>`;
      if (x1 - x0 > (((p && p.label) || '').length + 5) * 6.6 + 8) b += `<text class="ribbon" x="${(x0 + x1) / 2}" y="${H - m.b + 39}" text-anchor="middle">${esc((p && p.label) || (st[i].price == null ? 'unpriced' : ''))} ${pl}</text>`;
      i = j + 1;
    }
    const leg = `<div class="legend"><span><i class="c-base"></i>base load</span><span><i class="c-app"></i>appliances</span><span><i class="c-ev"></i>EV charging</span>`
      + `${o.compare ? '<span><i class="cmpkey"></i>today\'s schedule</span>' : ''}<span class="dim">background and ribbon: price per kWh, cheap (blue) to dear (red)</span></div>`;
    return wrap(W, H, b, o.label || 'household load over 24 hours against tariff') + leg;
  }

  /** Cost of each schedule, cheapest first. rows:[{id,cost,feasible,best,label}] baseline: number */
  function runCosts(o) {
    const rows = [...(o.rows || [])].sort((a, b) => a.cost - b.cost);
    if (!rows.length) return '<div class="empty">No completed schedules yet.</div>';
    const W = o.width || 560, H = o.height || 300, m = { l: 52, r: 14, t: 14, b: 34 };
    const vals = rows.map((r) => r.cost).concat(o.baseline ? [o.baseline] : []);
    const ymin = 0, ymax = niceMax(Math.max(...vals) * 1.08);
    const Y = scale(ymin, ymax, H - m.b, m.t), bw = Math.max(2, Math.min(26, (W - m.l - m.r) / rows.length - 2));
    const X = (i) => m.l + ((i + 0.5) * (W - m.l - m.r)) / rows.length;
    let b = '';
    niceTicks(ymin, ymax, 5).forEach((t) => { b += `<line class="grid" x1="${m.l}" x2="${W - m.r}" y1="${Y(t)}" y2="${Y(t)}"/><text x="${m.l - 7}" y="${Y(t) + 4}" text-anchor="end">${f(t, 1)}</text>`; });
    rows.forEach((r, i) => { b += `<rect class="${r.best ? 'bar-best' : r.feasible ? 'bar-ok' : 'bar-bad'}" x="${X(i) - bw / 2}" y="${Y(r.cost)}" width="${bw}" height="${Y(ymin) - Y(r.cost)}"><title>${esc(r.label)}: ${f(r.cost, 2)}${r.feasible ? '' : ' (car not charged enough)'}</title></rect>`; });
    if (o.baseline) b += `<line class="base" x1="${m.l}" x2="${W - m.r}" y1="${Y(o.baseline)}" y2="${Y(o.baseline)}"/><text class="basetxt" x="${W - m.r - 4}" y="${Y(o.baseline) - 5}" text-anchor="end">today's schedule ${f(o.baseline, 2)}</text>`;
    b += `<line class="axis" x1="${m.l}" x2="${W - m.r}" y1="${H - m.b}" y2="${H - m.b}"/><text x="${(m.l + W - m.r) / 2}" y="${H - 8}" text-anchor="middle">schedules, cheapest first</text>`;
    return wrap(W, H, b, 'daily cost of each schedule') + `<div class="legend"><span><i class="bar-ok"></i>meets departure charge</span><span><i class="bar-bad"></i>car not charged enough</span><span><i class="bar-best"></i>cheapest feasible</span></div>`;
  }

  /** Cost vs peak demand. points:[{x:peak,y:cost,feasible,best,title}] */
  function costPeak(o) {
    const pts = o.points || [];
    if (!pts.length) return '<div class="empty">No completed schedules yet.</div>';
    const W = o.width || 520, H = o.height || 320, m = { l: 52, r: 14, t: 14, b: 40 };
    const xs = pts.map((p) => p.x), ys = pts.map((p) => p.y);
    const x0 = Math.min(...xs) * 0.9, x1 = Math.max(...xs) * 1.05 || 1, y0 = Math.min(...ys) * 0.9, y1 = Math.max(...ys) * 1.05 || 1;
    const X = scale(x0, x1, m.l, W - m.r), Y = scale(y0, y1, H - m.b, m.t);
    let b = '';
    niceTicks(y0, y1, 5).forEach((t) => { b += `<line class="grid" x1="${m.l}" x2="${W - m.r}" y1="${Y(t)}" y2="${Y(t)}"/><text x="${m.l - 7}" y="${Y(t) + 4}" text-anchor="end">${f(t, 1)}</text>`; });
    niceTicks(x0, x1, 6).forEach((t) => { b += `<line class="grid v" y1="${m.t}" y2="${H - m.b}" x1="${X(t)}" x2="${X(t)}"/><text x="${X(t)}" y="${H - m.b + 15}" text-anchor="middle">${f(t, 1)}</text>`; });
    b += `<line class="axis" x1="${m.l}" x2="${W - m.r}" y1="${H - m.b}" y2="${H - m.b}"/><line class="axis" x1="${m.l}" x2="${m.l}" y1="${m.t}" y2="${H - m.b}"/>`;
    b += `<text x="${(m.l + W - m.r) / 2}" y="${H - 6}" text-anchor="middle">peak demand (kW)</text><text transform="translate(13 ${(m.t + H - m.b) / 2}) rotate(-90)" text-anchor="middle">daily cost</text>`;
    pts.forEach((p) => { b += `<circle class="${p.best ? 'pt-best' : p.feasible ? 'pt-ok' : 'pt-bad'}" cx="${X(p.x)}" cy="${Y(p.y)}" r="${p.best ? 6 : 4.5}"><title>${esc(p.title || '')}</title></circle>`; });
    return wrap(W, H, b, 'daily cost against peak demand');
  }

  /** Factor effects centred on zero; negative (cheaper) is good. items:[{label,value,lo,hi,sig,p}] */
  function effects(o) {
    const items = o.items || [];
    if (!items.length) return '<div class="empty">No effects available.</div>';
    const W = o.width || 520, rowH = 36, H = items.length * rowH + 44, m = { l: 150, r: 16, t: 8, b: 34 };
    const ext = Math.max(...items.flatMap((i) => [Math.abs(i.value), Math.abs(i.lo ?? 0), Math.abs(i.hi ?? 0)])) * 1.1 || 1;
    const X = scale(-ext, ext, m.l, W - m.r);
    let b = '';
    niceTicks(-ext, ext, 6).forEach((t) => { b += `<line class="grid v" x1="${X(t)}" x2="${X(t)}" y1="${m.t}" y2="${H - m.b}"/><text x="${X(t)}" y="${H - m.b + 15}" text-anchor="middle">${f(t, 2)}</text>`; });
    b += `<line class="axis" x1="${X(0)}" x2="${X(0)}" y1="${m.t}" y2="${H - m.b}"/>`;
    items.forEach((it, i) => {
      const y = m.t + i * rowH + 6, h = rowH - 14, cheaper = it.value < 0;
      b += `<text class="lbl" x="${m.l - 10}" y="${y + h / 2 + 4}" text-anchor="end">${esc(it.label)}${it.sig ? ' *' : ''}</text>`;
      b += `<rect class="${it.sig ? (cheaper ? 'eff-good' : 'eff-bad') : 'eff-ns'}" x="${Math.min(X(0), X(it.value))}" y="${y}" width="${Math.abs(X(it.value) - X(0))}" height="${h}"><title>${esc(it.label)}: ${f(it.value, 3)}${it.p !== undefined && it.p !== null ? ` (p=${Number(it.p).toPrecision(3)})` : ''}</title></rect>`;
      if (it.lo !== null && it.lo !== undefined) b += `<g class="ci"><line x1="${X(it.lo)}" x2="${X(it.hi)}" y1="${y + h / 2}" y2="${y + h / 2}"/><line x1="${X(it.lo)}" x2="${X(it.lo)}" y1="${y + 3}" y2="${y + h - 3}"/><line x1="${X(it.hi)}" x2="${X(it.hi)}" y1="${y + 3}" y2="${y + h - 3}"/></g>`;
    });
    b += `<text x="${(m.l + W - m.r) / 2}" y="${H - 2}" text-anchor="middle">change in daily cost, low to high end of range</text>`;
    return wrap(W, H, b, 'factor effects on daily cost');
  }

  /** Average load per hour of day from a meter file. profile:[{hour,kw}] tariff optional (colours bars by price). */
  function hourly(o) {
    const pr = o.profile || [];
    if (!pr.length) return '<div class="empty">No readings.</div>';
    const W = o.width || 560, H = o.height || 240, m = { l: 46, r: 12, t: 12, b: 32 };
    const ymax = niceMax(Math.max(...pr.map((p) => p.kw)) * 1.08, 4);
    const Y = scale(0, ymax, H - m.b, m.t), bw = (W - m.l - m.r) / 24 - 3;
    const X = (h) => m.l + ((h + 0.5) * (W - m.l - m.r)) / 24;
    const price = (h) => (o.tariff ? (periodAt(o.tariff, h) || {}).price : undefined);
    const ps = o.tariff ? o.tariff.periods.map((p) => p.price) : [0, 1], lo = Math.min(...ps), hi = Math.max(...ps);
    let b = '';
    niceTicks(0, ymax, 4).forEach((t) => { b += `<line class="grid" x1="${m.l}" x2="${W - m.r}" y1="${Y(t)}" y2="${Y(t)}"/><text x="${m.l - 6}" y="${Y(t) + 4}" text-anchor="end">${f(t, 1)}</text>`; });
    pr.forEach((p) => { const pc = price(p.hour); b += `<rect x="${X(p.hour) - bw / 2}" y="${Y(p.kw)}" width="${bw}" height="${Y(0) - Y(p.kw)}" fill="${pc === undefined ? '#0f766e' : priceColour(pc, lo, hi)}" opacity=".85"><title>${String(p.hour).padStart(2, '0')}:00 average ${f(p.kw, 2)} kW</title></rect>`; });
    for (let h = 0; h < 24; h += 3) b += `<text x="${X(h)}" y="${H - m.b + 15}" text-anchor="middle">${String(h).padStart(2, '0')}</text>`;
    b += `<line class="axis" x1="${m.l}" x2="${W - m.r}" y1="${H - m.b}" y2="${H - m.b}"/><text x="${(m.l + W - m.r) / 2}" y="${H - 4}" text-anchor="middle">hour of day (average kW)</text>`;
    return wrap(W, H, b, 'average load by hour of day');
  }

  /** Best cost found so far as runs complete. pts:[{x,y}] */
  function progressLine(o) {
    const pts = o.pts || [];
    if (pts.length < 2) return '<div class="empty">Needs at least two completed schedules.</div>';
    const W = o.width || 520, H = o.height || 260, m = { l: 52, r: 14, t: 14, b: 34 };
    const y0 = Math.min(...pts.map((p) => p.y)) * 0.95, y1 = Math.max(...pts.map((p) => p.y)) * 1.03;
    const X = scale(1, pts.length, m.l, W - m.r), Y = scale(y0, y1, H - m.b, m.t);
    let b = '';
    niceTicks(y0, y1, 4).forEach((t) => { b += `<line class="grid" x1="${m.l}" x2="${W - m.r}" y1="${Y(t)}" y2="${Y(t)}"/><text x="${m.l - 7}" y="${Y(t) + 4}" text-anchor="end">${f(t, 2)}</text>`; });
    b += `<polyline class="prog" fill="none" points="${pts.map((p) => `${X(p.x)},${Y(p.y)}`).join(' ')}"/>`;
    pts.forEach((p) => { b += `<circle class="${p.opt ? 'pt-best' : 'pt-ok'}" cx="${X(p.x)}" cy="${Y(p.y)}" r="${p.opt ? 5 : 3}"><title>after schedule ${p.x}: best cost ${f(p.y, 3)}${p.opt ? ' (optimiser-proposed)' : ''}</title></circle>`; });
    b += `<line class="axis" x1="${m.l}" x2="${W - m.r}" y1="${H - m.b}" y2="${H - m.b}"/><text x="${(m.l + W - m.r) / 2}" y="${H - 6}" text-anchor="middle">schedules completed</text>`;
    return wrap(W, H, b, 'best feasible cost so far');
  }

  /** Semi-circular cost gauge. o: { value, max, valueText, unit, rows:[{label,value}], width, height, label } */
  function gauge(o) {
    const W = o.width || 280, H = o.height || 178, cx = W / 2, cy = H - 28, r = Math.min(W / 2 - 16, H - 52);
    const value = num(o.value), max = num(o.max);
    const ratio = max > 0 ? Math.max(0, Math.min(1, value / max)) : 0;
    const polar = (a) => [cx + r * Math.cos(a), cy - r * Math.sin(a)];
    const arc = (a0, a1) => { const p0 = polar(a0), p1 = polar(a1); return `M ${f(p0[0], 2)} ${f(p0[1], 2)} A ${r} ${r} 0 0 1 ${f(p1[0], 2)} ${f(p1[1], 2)}`; };
    const p0 = polar(Math.PI), p1 = polar(0);
    const colour = o.color || (ratio >= 1 ? 'var(--peak)' : ratio >= 0.8 ? 'var(--amber)' : 'var(--accent)');
    let b = `<path d="${arc(Math.PI, 0)}" fill="none" stroke="#dbe6e9" stroke-width="18" stroke-linecap="round"/>`;
    if (ratio > 0) b += `<path d="${arc(Math.PI, Math.PI * (1 - ratio))}" fill="none" stroke="${colour}" stroke-width="18" stroke-linecap="round"/>`;
    b += `<text x="${cx}" y="${cy - r * 0.48}" text-anchor="middle" class="gauge-value">${esc(o.valueText ?? `${f(value, o.digits ?? 2)}${o.unit ? ' ' + o.unit : ''}`)}</text>`;
    b += `<text x="${cx}" y="${cy - r * 0.48 + 18}" text-anchor="middle">${esc(o.caption || '')}</text>`;
    const rows = o.rows || [
      { label: 'Budget', value: o.budgetText ?? (o.budget === null || o.budget === undefined ? 'not set' : `${f(o.budget, 2)}${o.unit ? ' ' + o.unit : ''}`) },
      { label: 'Usage', value: o.usageText ?? `${f(value, o.digits ?? 2)}${o.unit ? ' ' + o.unit : ''}` },
    ];
    const foot = `<div class="gauge-foot">${rows.map((r) => `<div><span>${esc(r.label)}</span><b>${esc(r.value)}</b></div>`).join('')}</div>`;
    return `<div class="gauge">${wrap(W, H, b, o.label || 'cost gauge')}${foot}</div>`;
  }

  /** Stacked daily/period bars with one selectable bar. o: { bars:[{label,total,segments:[{label,value,color}],selected,note,title}], selected, width, height, unit, legend } */
  function stackedBars(o) {
    const bars = o.bars || [];
    if (!bars.length) return '<div class="empty"><h2>No measured days yet</h2><p>Import a meter export to compare daily usage.</p><a class="btn" href="#/usage">Open Meter data</a></div>';
    const W = o.width || 560, H = o.height || 224, m = { l: 42, r: 10, t: 14, b: 48 };
    const maxTotal = Math.max(...bars.map((b) => num(b.total)), 1);
    const ymax = niceMax(maxTotal * 1.08);
    const X = scale(0, bars.length, m.l, W - m.r), Y = scale(0, ymax, H - m.b, m.t);
    const bw = Math.max(8, Math.min(38, (W - m.l - m.r) / bars.length - Math.max(3, (W - m.l - m.r) / bars.length * 0.28)));
    let b = '';
    niceTicks(0, ymax, 4).forEach((t) => { b += `<line class="grid" x1="${m.l}" x2="${W - m.r}" y1="${Y(t)}" y2="${Y(t)}"/><text x="${m.l - 7}" y="${Y(t) + 4}" text-anchor="end">${f(t, t % 1 ? 1 : 0)}</text>`; });
    bars.forEach((bar, i) => {
      const cx = X(i) + (X(i + 1) - X(i)) / 2, x = cx - bw / 2;
      let acc = 0;
      const segs = (bar.segments && bar.segments.length ? bar.segments : [{ label: bar.label || 'value', value: bar.total, color: 'var(--accent)' }]);
      const title = esc(bar.title || `${bar.label}: ${f(num(bar.total), 2)} ${o.unit || ''}`);
      b += `<g class="stack-bar${bar.selected || i === o.selected ? ' selected' : ''}" data-stack-index="${i}" style="cursor:pointer">`;
      segs.forEach((s, j) => {
        const v = num(s.value); if (v <= 0) return;
        b += `<rect x="${f(x, 2)}" y="${f(Y(acc + v), 2)}" width="${f(bw, 2)}" height="${f(Math.max(0, Y(acc) - Y(acc + v)), 2)}" style="fill:${esc(s.color || s.colour || palette(j))}" opacity="${j ? 0.88 : 0.95}"><title>${title} · ${esc(s.label)} ${f(v, 2)} ${esc(o.unit || '')}</title></rect>`;
        acc += v;
      });
      if (bar.selected || i === o.selected) b += `<line class="stack-marker" x1="${f(cx, 2)}" x2="${f(cx, 2)}" y1="${m.t - 5}" y2="${H - m.b}"/>`;
      b += `<rect class="hit" x="${f(X(i), 2)}" y="${m.t}" width="${f(X(i + 1) - X(i), 2)}" height="${H - m.b - m.t}" fill="transparent"/></g>`;
      if (bars.length <= 12 || i % Math.ceil(bars.length / 8) === 0 || i === bars.length - 1) b += `<text x="${f(cx, 2)}" y="${H - m.b + 15}" text-anchor="middle">${esc(bar.tick || bar.label || '')}</text>`;
    });
    b += `<line class="axis" x1="${m.l}" x2="${W - m.r}" y1="${H - m.b}" y2="${H - m.b}"/><text x="${(m.l + W - m.r) / 2}" y="${H - 5}" text-anchor="middle">${esc(o.xLabel || '')}</text>`;
    const legend = o.legend && o.legend.length ? `<div class="legend">${o.legend.map((l, i) => `<span><i style="background:${esc(l.color || l.colour || palette(i))}"></i>${esc(l.label)}</span>`).join('')}</div>` : '';
    return `<div class="stacked-wrap">${wrap(W, H, b, o.label || 'stacked bars')}${legend}</div>`;
  }

  /** Donut with a centre total. o: { segments:[{label,value,color}], totalText, caption, unit, width, height, label } */
  function donut(o) {
    const segs = (o.segments || []).map((s) => ({ ...s, value: num(s.value) })).filter((s) => s.value > 0);
    const total = num(o.total ?? segs.reduce((a, s) => a + s.value, 0));
    if (!segs.length || total <= 0) return '<div class="empty"><h2>No energy to show</h2><p>Configure the household to project one day.</p></div>';
    const W = o.width || 230, H = o.height || 230, cx = W / 2, cy = H / 2, r1 = Math.min(W, H) / 2 - 16, r0 = r1 * 0.62;
    const pt = (r, a) => [cx + r * Math.sin(a), cy - r * Math.cos(a)];
    const arc = (r, a0, a1) => { const p0 = pt(r, a0), p1 = pt(r, a1); return `A ${r} ${r} 0 ${a1 - a0 > Math.PI ? 1 : 0} 1 ${f(p1[0], 2)} ${f(p1[1], 2)}`; };
    const piece = (rOut, rIn, a0, a1) => {
      const p0 = pt(rOut, a0), p1 = pt(rOut, a1), p2 = pt(rIn, a1), p3 = pt(rIn, a0);
      return `M ${f(p0[0], 2)} ${f(p0[1], 2)} ${arc(rOut, a0, a1)} L ${f(p2[0], 2)} ${f(p2[1], 2)} A ${rIn} ${rIn} 0 ${a1 - a0 > Math.PI ? 1 : 0} 0 ${f(p3[0], 2)} ${f(p3[1], 2)} Z`;
    };
    let body = '';
    let acc = 0;
    segs.forEach((s, i) => {
      const share = s.value / total, a0 = acc * Math.PI * 2, a1 = a0 + share * Math.PI * 2;
      body += `<path d="${share >= 0.9999 ? piece(r1, r0, 0, Math.PI) + piece(r1, r0, Math.PI, Math.PI * 2) : piece(r1, r0, a0, a1)}" style="fill:${esc(s.color || s.colour || palette(i))}"><title>${esc(s.label)}: ${f(s.value, 2)}${o.unit ? ' ' + esc(o.unit) : ''} (${f(100 * share, 1)}%)</title></path>`;
      acc += share;
    });
    body += `<text x="${cx}" y="${cy - 3}" text-anchor="middle" class="donut-total">${esc(o.totalText ?? `${f(total, o.digits ?? 1)}${o.unit ? ' ' + o.unit : ''}`)}</text><text x="${cx}" y="${cy + 17}" text-anchor="middle">${esc(o.caption || 'Total')}</text>`;
    const legend = `<div class="legend donut-legend">${segs.map((s, i) => `<span><i style="background:${esc(s.color || s.colour || palette(i))}"></i>${esc(s.label)} ${f(100 * s.value / total, 1)}%</span>`).join('')}</div>`;
    return `<div class="donut-wrap">${wrap(W, H, body, o.label || 'donut chart')}${legend}</div>`;
  }

  const smoothRows = (series, idx, scale = 1, unit = 'kWh') => series.map((s, i) => `<div class="line-row"><i style="background:${esc(s.color || palette(i))}"></i><span>${esc(s.label)}</span><b>${f(num(s.values?.[idx]) * scale, 2)} ${esc(unit)}</b></div>`).join('');
  function updateSmooth(wrapEl, idx) {
    if (!wrapEl) return;
    const n = num(wrapEl.dataset.count), x0 = num(wrapEl.dataset.x0), x1 = num(wrapEl.dataset.x1), scale = num(wrapEl.dataset.scale) || 1, unit = wrapEl.dataset.unit || 'kWh';
    const i = Math.max(0, Math.min(n - 1, Math.round(num(idx))));
    const x = x0 + ((x1 - x0) * i) / Math.max(1, n - 1);
    wrapEl.querySelectorAll('.scrub-line').forEach((el) => { el.setAttribute('x1', f(x, 2)); el.setAttribute('x2', f(x, 2)); });
    wrapEl.querySelectorAll('.scrub-dot').forEach((el) => el.setAttribute('cx', f(x, 2)));
    const inp = wrapEl.querySelector('[data-smooth-hour]'); if (inp) inp.value = i;
    const hourOut = wrapEl.querySelector('.smooth-controls output'); if (hourOut) { try { hourOut.textContent = (JSON.parse(wrapEl.dataset.labels || '[]'))[i] || ''; } catch (_) { hourOut.textContent = ''; } }
    const out = wrapEl.querySelector('[data-smooth-readout]'); if (out) {
      try { out.innerHTML = smoothRows(JSON.parse(wrapEl.dataset.series || '[]'), i, scale, unit); } catch (_) { /* malformed data */ }
    }
    wrapEl.dataset.selected = i;
  }
  document.addEventListener('input', (e) => {
    const inp = e.target.closest?.('[data-smooth-hour]'); if (!inp) return;
    updateSmooth(inp.closest('[data-smooth]'), inp.value);
  });
  document.addEventListener('click', (e) => {
    const chart = e.target.closest?.('[data-smooth] svg.chart'); if (!chart) return;
    const wrapEl = chart.closest('[data-smooth]'), n = num(wrapEl?.dataset.count); if (!wrapEl || n < 2) return;
    const rect = chart.getBoundingClientRect(), W = num(wrapEl.dataset.width), x0 = num(wrapEl.dataset.x0), x1 = num(wrapEl.dataset.x1);
    const vx = ((e.clientX - rect.left) / Math.max(1, rect.width)) * W;
    updateSmooth(wrapEl, Math.round(((vx - x0) / (x1 - x0)) * (n - 1)));
  });

  /** Smooth multi-series areas with an hourly scrubber. o: { series:[{label,values:[kW]}], labels, selected, width, height, yLabel, readoutUnit, readoutScale, label } */
  function smoothLines(o) {
    const series = (o.series || []).filter((s) => (s.values || []).some((v) => num(v) > 0));
    const labels = o.labels || [];
    if (!series.length || labels.length < 2) return '<div class="empty"><h2>No hourly profile yet</h2><p>The projected day has no item-level load to chart.</p></div>';
    const W = o.width || 720, H = o.height || 280, m = { l: 46, r: 14, t: 14, b: 34 };
    const n = Math.min(...series.map((s) => s.values.length), labels.length);
    const vals = series.flatMap((s) => s.values.slice(0, n));
    const ymax = niceMax(Math.max(...vals, 0.1) * 1.1);
    const X = scale(0, n - 1, m.l, W - m.r), Y = scale(0, ymax, H - m.b, m.t);
    let b = '';
    niceTicks(0, ymax, 4).forEach((t) => { b += `<line class="grid" x1="${m.l}" x2="${W - m.r}" y1="${Y(t)}" y2="${Y(t)}"/><text x="${m.l - 7}" y="${Y(t) + 4}" text-anchor="end">${f(t, 1)}</text>`; });
    for (let i = 0; i < n; i += Math.ceil(n / 8)) b += `<text x="${X(i)}" y="${H - m.b + 15}" text-anchor="middle">${esc(labels[i] || '')}</text>`;
    b += `<line class="axis" x1="${m.l}" x2="${W - m.r}" y1="${H - m.b}" y2="${H - m.b}"/><line class="axis" x1="${m.l}" x2="${m.l}" y1="${m.t}" y2="${H - m.b}"/><text x="${(m.l + W - m.r) / 2}" y="${H - 5}" text-anchor="middle">hour of projected day</text><text x="13 ${(m.t + H - m.b) / 2}" transform="translate(13 ${(m.t + H - m.b) / 2}) rotate(-90)" text-anchor="middle">${esc(o.yLabel || 'kW')}</text>`;
    series.forEach((s, si) => {
      const pts = points(s.values.slice(0, n), X, Y), line = smoothPath(pts), colour = s.color || s.colour || palette(si);
      if (pts.length > 1) b += `<path d="${line} L ${f(pts[pts.length - 1][0], 2)} ${f(Y(0), 2)} L ${f(pts[0][0], 2)} ${f(Y(0), 2)} Z" style="fill:${esc(colour)};fill-opacity:.11"/>`;
      if (pts.length > 1) b += `<path class="smooth-line" d="${line}" fill="none" style="stroke:${esc(colour)}" stroke-width="2" stroke-linejoin="round"/>`;
    });
    const sel = Math.max(0, Math.min(n - 1, num(o.selected)));
    const sx = X(sel);
    b += `<line class="scrub-line" x1="${f(sx, 2)}" x2="${f(sx, 2)}" y1="${m.t}" y2="${H - m.b}"/><circle class="scrub-dot" cx="${f(sx, 2)}" cy="${m.t}" r="4"/>`;
    const dataSeries = series.map((s, si) => ({ label: s.label, values: s.values.slice(0, n).map((v) => +num(v).toFixed(4)), color: s.color || s.colour || palette(si) }));
    return `<div class="smooth-lines" data-smooth data-series="${esc(JSON.stringify(dataSeries))}" data-labels="${esc(JSON.stringify(labels.slice(0, n)))}" data-count="${n}" data-x0="${m.l}" data-x1="${W - m.r}" data-width="${W}" data-scale="${o.readoutScale ?? 1}" data-unit="${esc(o.readoutUnit || 'kWh')}">
      ${wrap(W, H, b, o.label || 'smooth load lines')}
      <div class="smooth-controls"><label for="smooth-hour">Hour</label><input id="smooth-hour" type="range" min="0" max="${n - 1}" value="${sel}" data-smooth-hour><output>${esc(labels[sel] || '')}</output></div>
      <div class="line-readout" data-smooth-readout>${smoothRows(dataSeries, sel, o.readoutScale ?? 1, o.readoutUnit || 'kWh')}</div>
    </div>`;
  }

  /** Tiny trend line for stat cards. o: { values, width, height, color, fill, label } */
  function sparkline(o) {
    const vals = (o.values || []).map(num).filter((v) => Number.isFinite(v));
    if (vals.length < 2) return '<div class="empty" style="padding:18px">Not enough data</div>';
    const W = o.width || 132, H = o.height || 38, lo = Math.min(...vals), hi = Math.max(...vals), pad = Math.max(1, (hi - lo) * 0.12);
    const X = scale(0, vals.length - 1, 3, W - 3), Y = scale(lo - pad, hi + pad, H - 4, 4);
    const pts = vals.map((v, i) => `${f(X(i), 2)},${f(Y(v), 2)}`).join(' ');
    const last = vals[vals.length - 1], lastY = Y(last);
    return wrap(W, H, `<polyline points="${pts}" fill="none" style="stroke:${esc(o.color || 'var(--accent)')};stroke-width:2;stroke-linejoin:round"/><circle cx="${f(X(vals.length - 1), 2)}" cy="${f(lastY, 2)}" r="2.5" style="fill:${esc(o.color || 'var(--accent)')}"/>`, o.label || 'sparkline');
  }

  /** Small filled area trend. o: { values, labels, width, height, color, yLabel, label } */
  function areaMini(o) {
    const vals = (o.values || []).map(num);
    if (vals.length < 2) return '<div class="empty" style="padding:18px">Not enough data</div>';
    const W = o.width || 300, H = o.height || 92, m = { l: 30, r: 8, t: 8, b: 18 };
    const hi = niceMax(Math.max(...vals, 0.1) * 1.08), X = scale(0, vals.length - 1, m.l, W - m.r), Y = scale(0, hi, H - m.b, m.t);
    const pts = vals.map((v, i) => [X(i), Y(v)]), line = smoothPath(pts), colour = o.color || 'var(--accent)';
    let b = niceTicks(0, hi, 3).map((t) => `<line class="grid" x1="${m.l}" x2="${W - m.r}" y1="${Y(t)}" y2="${Y(t)}"/>`).join('');
    b += `<path d="${line} L ${f(pts[pts.length - 1][0], 2)} ${f(Y(0), 2)} L ${f(pts[0][0], 2)} ${f(Y(0), 2)} Z" style="fill:${esc(colour)};fill-opacity:.16"/><path d="${line}" fill="none" style="stroke:${esc(colour)}" stroke-width="2"/>`;
    (o.labels || []).forEach((lab, i) => { if (i % Math.ceil(vals.length / 5) === 0 || i === vals.length - 1) b += `<text x="${X(i)}" y="${H - 4}" text-anchor="middle">${esc(lab)}</text>`; });
    return wrap(W, H, b, o.label || 'area trend');
  }

  return { niceMax, dayProfile, runCosts, costPeak, effects, hourly, progressLine, gauge, stackedBars, donut, smoothLines, sparkline, areaMini, esc, f, clock, periodAt };
})();
