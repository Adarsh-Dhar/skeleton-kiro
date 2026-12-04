/* Minimal dependency-free SVG charts. Every function returns an SVG string (all text is escaped). */
const Charts = (() => {
  const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const f = (v, d = 2) => (v === null || v === undefined || Number.isNaN(v) ? 'n/a' : Number(v).toFixed(d));

  function niceTicks(min, max, n = 5) {
    if (!(max > min)) { max = min + 1; }
    const raw = (max - min) / n, mag = 10 ** Math.floor(Math.log10(raw));
    const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= raw) || raw;
    const out = [];
    for (let v = Math.ceil(min / step) * step; v <= max + step * 1e-9; v += step) out.push(+v.toPrecision(12));
    return out;
  }
  const scale = (d0, d1, r0, r1) => (v) => r0 + ((v - d0) / (d1 - d0 || 1)) * (r1 - r0);

  function frame(o, xs, ys) {
    const W = o.width || 640, H = o.height || 320, m = { l: 62, r: 18, t: 14, b: 44, ...(o.margin || {}) };
    const xd = [Math.min(...xs), Math.max(...xs)], yd = [Math.min(...ys), Math.max(...ys)];
    const px = (xd[1] - xd[0]) * 0.06 || 1, py = (yd[1] - yd[0]) * 0.08 || 1;
    const x0 = o.xmin ?? xd[0] - px, x1 = o.xmax ?? xd[1] + px, y0 = o.ymin ?? yd[0] - py, y1 = o.ymax ?? yd[1] + py;
    const X = scale(x0, x1, m.l, W - m.r), Y = o.reverseY ? scale(y0, y1, m.t, H - m.b) : scale(y0, y1, H - m.b, m.t);  // reverseY: small values on top (running order)
    let g = '';
    niceTicks(y0, y1, 5).forEach((t) => { g += `<line class="grid" x1="${m.l}" x2="${W - m.r}" y1="${Y(t)}" y2="${Y(t)}"/><text x="${m.l - 8}" y="${Y(t) + 4}" text-anchor="end">${f(t, Math.abs(t) < 10 ? 2 : 1)}</text>`; });
    niceTicks(x0, x1, 7).forEach((t) => { g += `<line class="grid" y1="${m.t}" y2="${H - m.b}" x1="${X(t)}" x2="${X(t)}"/><text x="${X(t)}" y="${H - m.b + 16}" text-anchor="middle">${f(t, Number.isInteger(t) ? 0 : 1)}</text>`; });
    g += `<line class="axis" x1="${m.l}" x2="${W - m.r}" y1="${H - m.b}" y2="${H - m.b}"/><line class="axis" x1="${m.l}" x2="${m.l}" y1="${m.t}" y2="${H - m.b}"/>`;
    if (o.xLabel) g += `<text x="${(m.l + W - m.r) / 2}" y="${H - 6}" text-anchor="middle">${esc(o.xLabel)}</text>`;
    if (o.yLabel) g += `<text transform="translate(14 ${(m.t + H - m.b) / 2}) rotate(-90)" text-anchor="middle">${esc(o.yLabel)}</text>`;
    return { W, H, m, X, Y, g, x0, x1, y0, y1 };
  }
  const wrap = (W, H, body, label) => `<svg class="chart" viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(label || 'chart')}">${body}</svg>`;

  /** points:[{x,y,cls,title}], step:[{x,y}], lines:[{h|v,label}], shade:{x0,x1,y0,y1,cls} */
  function scatter(o) {
    const pts = o.points || [];
    if (!pts.length) return '<div class="empty">No data yet.</div>';
    const xs = pts.map((p) => p.x).concat((o.lines || []).filter((l) => l.v !== undefined).map((l) => l.v)),
      ys = pts.map((p) => p.y).concat((o.lines || []).filter((l) => l.h !== undefined).map((l) => l.h));
    const fr = frame(o, xs, ys), { X, Y, W, H, m } = fr;
    let b = fr.g;
    if (o.shade) {
      const s = o.shade, sx0 = X(s.x0 ?? fr.x0), sx1 = X(s.x1 ?? fr.x1), sy0 = Y(s.y1 ?? fr.y1), sy1 = Y(s.y0 ?? fr.y0);
      b += `<rect x="${Math.min(sx0, sx1)}" y="${Math.min(sy0, sy1)}" width="${Math.abs(sx1 - sx0)}" height="${Math.abs(sy1 - sy0)}" fill="#ff4d4d" opacity=".10"/>`;
    }
    (o.lines || []).forEach((l) => {
      if (l.h !== undefined) b += `<line x1="${m.l}" x2="${W - m.r}" y1="${Y(l.h)}" y2="${Y(l.h)}" stroke="#ffb400" stroke-dasharray="5 4"/><text x="${W - m.r - 4}" y="${Y(l.h) - 5}" text-anchor="end" style="fill:#ffb400">${esc(l.label || '')}</text>`;
      if (l.v !== undefined) b += `<line y1="${m.t}" y2="${H - m.b}" x1="${X(l.v)}" x2="${X(l.v)}" stroke="#ffb400" stroke-dasharray="5 4"/><text x="${X(l.v) + 4}" y="${m.t + 10}" style="fill:#ffb400">${esc(l.label || '')}</text>`;
    });
    if (o.step && o.step.length) b += `<polyline fill="none" stroke="#ffb400" stroke-width="2" points="${o.step.map((p) => `${X(p.x)},${Y(p.y)}`).join(' ')}"/>`;
    pts.forEach((p) => { b += `<circle class="${p.cls || 'pt-other'}" cx="${X(p.x)}" cy="${Y(p.y)}" r="${p.r || 4.5}" opacity=".9"><title>${esc(p.title || '')}</title></circle>`; });
    return wrap(W, H, b, o.label);
  }

  /** items:[{label,value,lo,hi,sig}] centred on zero; negative (faster) = green when goodNegative */
  function bars(o) {
    const items = o.items || [];
    if (!items.length) return '<div class="empty">No effects available.</div>';
    const W = o.width || 640, rowH = 34, H = items.length * rowH + 46, m = { l: 150, r: 20, t: 8, b: 34 };
    const ext = Math.max(...items.flatMap((i) => [Math.abs(i.value), Math.abs(i.lo ?? 0), Math.abs(i.hi ?? 0)])) * 1.1 || 1;
    const X = scale(-ext, ext, m.l, W - m.r);
    let b = '';
    niceTicks(-ext, ext, 6).forEach((t) => { b += `<line class="grid" x1="${X(t)}" x2="${X(t)}" y1="${m.t}" y2="${H - m.b}"/><text x="${X(t)}" y="${H - m.b + 15}" text-anchor="middle">${f(t, 2)}</text>`; });
    b += `<line class="axis" x1="${X(0)}" x2="${X(0)}" y1="${m.t}" y2="${H - m.b}"/>`;
    items.forEach((it, i) => {
      const y = m.t + i * rowH + 6, h = rowH - 14;
      const good = o.goodNegative ? it.value < 0 : it.value > 0, col = it.sig ? (good ? '#2ecc71' : '#ff4d4d') : '#5b6572';
      b += `<text x="${m.l - 10}" y="${y + h / 2 + 4}" text-anchor="end" style="fill:#e6e9ee">${esc(it.label)}${it.sig ? ' *' : ''}</text>`;
      b += `<rect x="${Math.min(X(0), X(it.value))}" y="${y}" width="${Math.abs(X(it.value) - X(0))}" height="${h}" fill="${col}" opacity="${it.sig ? 0.9 : 0.55}"><title>${esc(it.label)}: ${f(it.value, 3)}${it.p !== undefined && it.p !== null ? ` (p=${Number(it.p).toPrecision(3)})` : ''}</title></rect>`;
      if (it.lo !== null && it.lo !== undefined) b += `<line x1="${X(it.lo)}" x2="${X(it.hi)}" y1="${y + h / 2}" y2="${y + h / 2}" stroke="#e6e9ee" stroke-width="1.5"/><line x1="${X(it.lo)}" x2="${X(it.lo)}" y1="${y + 3}" y2="${y + h - 3}" stroke="#e6e9ee"/><line x1="${X(it.hi)}" x2="${X(it.hi)}" y1="${y + 3}" y2="${y + h - 3}" stroke="#e6e9ee"/>`;
    });
    if (o.xLabel) b += `<text x="${(m.l + W - m.r) / 2}" y="${H - 2}" text-anchor="middle">${esc(o.xLabel)}</text>`;
    return wrap(W, H, b, o.label);
  }
  /** series:[{name,color,pts:[{x,y}]}] */
  function lines(o) {
    const all = (o.series || []).flatMap((s) => s.pts);
    if (!all.length) return '<div class="empty">No data.</div>';
    const fr = frame(o, all.map((p) => p.x), all.map((p) => p.y)), { X, Y } = fr;
    let b = fr.g;
    o.series.forEach((s) => {
      const path = o.stepped ? s.pts.flatMap((p, i) => (i ? [`${X(p.x)},${Y(s.pts[i - 1].y)}`, `${X(p.x)},${Y(p.y)}`] : [`${X(p.x)},${Y(p.y)}`])) : s.pts.map((p) => `${X(p.x)},${Y(p.y)}`);
      b += `<polyline fill="none" stroke="${s.color}" stroke-width="2"${s.dash && s.dash !== '0' ? ` stroke-dasharray="${esc(s.dash)}"` : ''} points="${path.join(' ')}"/>`;
      if (!o.noDots) s.pts.forEach((p) => { b += `<circle cx="${X(p.x)}" cy="${Y(p.y)}" r="${p.flag ? 6 : 3.5}" fill="${p.flag ? '#ff4d4d' : s.color}"><title>${esc(s.name)} ${f(p.x, 2)}: ${f(p.y, 3)}${p.flag ? ' (flagged)' : ''}</title></circle>`; });
    });
    return wrap(fr.W, fr.H, b, o.label) + `<div class="legend">${o.series.map((s) => `<span><i style="background:${s.color}"></i>${esc(s.name)}</span>`).join('')}</div>`;
  }

  /** Filled-grid response surface: o.matrix = rows of values, o.xLabel/o.yLabel, o.minor = 'lighter is better' flag */
  function contour(o) {
    const M = o.matrix || [], nr = M.length, nc = M[0] ? M[0].length : 0;
    if (!nr || !nc) return '<div class="empty">No surface data.</div>';
    const W = o.width || 360, H = o.height || 300, m = { l: 46, r: 14, t: 10, b: 40 };
    const flat = M.flat(), lo = Math.min(...flat), hi = Math.max(...flat);
    const span = hi - lo || 1;
    // blue (fast/good) -> amber -> red (slow) is avoided: use a single-hue ramp, light = low value
    const col = (v) => {
      const t = (v - lo) / span;
      const r = Math.round(30 + t * 200), g = Math.round(60 + t * 120), b = Math.round(90 - t * 40);
      return `rgb(${r},${g},${b})`;
    };
    const X = scale(0, nc - 1, m.l, W - m.r), Y = scale(0, nr - 1, m.t, H - m.b);
    let b = '';
    for (let i = 0; i < nr; i++) for (let j = 0; j < nc; j++) {
      const x0 = X(j) - (X(1) - X(0)) / 2, y0 = Y(i) - (Y(1) - Y(0)) / 2;
      b += `<rect x="${x0}" y="${y0}" width="${X(1) - X(0) + 0.6}" height="${Math.abs(Y(1) - Y(0)) + 0.6}" fill="${col(M[i][j])}"><title>${f(M[i][j], 3)}</title></rect>`;
    }
    // measured runs overlay
    (o.points || []).forEach((p) => { b += `<circle cx="${p.fx}" cy="${p.fy}" r="4" fill="#fff" stroke="#111" stroke-width="1.4"><title>${esc(p.title || '')}</title></circle>`; });
    niceTicks(lo, hi, 5).forEach((t) => { b += `<text x="${m.l - 6}" y="${Y(nr - 1 - ((t - lo) / span) * (nr - 1)) + 4}" text-anchor="end" style="fill:#e6e9ee;font-size:10px">${f(t, 2)}</text>`; });
    if (o.xTicks) o.xTicks.forEach((t, i) => { b += `<text x="${X(i / (o.xTicks.length - 1) * (nc - 1))}" y="${H - m.b + 15}" text-anchor="middle" style="fill:#e6e9ee;font-size:10px">${esc(t)}</text>`; });
    if (o.yLabel) b += `<text x="14" y="${(m.t + H - m.b) / 2}" transform="rotate(-90 14 ${(m.t + H - m.b) / 2})" text-anchor="middle" style="fill:#e6e9ee;font-size:11px">${esc(o.yLabel)}</text>`;
    if (o.xLabel) b += `<text x="${(m.l + W - m.r) / 2}" y="${H - 4}" text-anchor="middle" style="fill:#e6e9ee;font-size:11px">${esc(o.xLabel)}</text>`;
    return wrap(W, H, b, o.label) + `<div class="legend"><span>predicted ${esc(o.metric || 'value')} (s); lighter = lower</span>${o.points && o.points.length ? `<span>${o.points.length} measured run(s) marked</span>` : ''}</div>`;
  }

  return { scatter, bars, lines, contour, esc, f };
})();
