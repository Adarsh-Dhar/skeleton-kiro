/* F1 SETUP LAB: Setup Lab views (dashboard, new experiment, experiment tabs).
   Classic script: shares one global scope with app.js, which defines esc, fmt, $, view, META, ApiError, api, toast,
   errorsBox, setNav, setLed, downsample and the router. Loaded before app.js. */
let pollTimer = null;
const poll = (fn, ms = 1000) => { clearInterval(pollTimer); pollTimer = setInterval(fn, ms); };
const statusChip = (s) => `<span class="chip ${esc(s)}">${esc(s.replaceAll('_', ' '))}</span>`;
const progress = (c, t, cls = '') => `<div class="progress ${cls}"><i style="width:${t ? (100 * c) / t : 0}%"></i></div>`;
const label = (n) => (META?.factors[n]?.label) || n;
const flabel = (d, n) => d.factors.find((f) => f.name === n)?.label || label(n);
const MODE_LABELS = { synthetic: 'SYNTHETIC', speed_dreams: 'SPEED DREAMS SIMULATION' };
function setBanner(mode) {
  const b = $('#banner'); if (!b || !META?.notices) return;
  b.textContent = META.notices[mode] || META.notices.synthetic;
}
/* Fixed-header provenance of the selected experiment: label chip plus its notice in the banner. Both are cleared before an
   experiment loads, so the previous experiment's label and notice never remain visible. */
function clearProvenance() {
  const h = $('#header-label'), b = $('#banner');
  if (h) { h.hidden = true; h.textContent = ''; h.className = 'chip'; }
  if (b) b.textContent = '';
}
function setProvenance(d) {
  const h = $('#header-label'), b = $('#banner');
  if (!h || !b || !META?.notices) return;
  h.textContent = d.source_label || MODE_LABELS[d.mode] || '';
  h.className = `chip ${d.mode === 'speed_dreams' ? 'speed_dreams' : 'synthetic'}`;
  h.hidden = !h.textContent;
  b.textContent = d.notice || META.notices[d.mode] || '';
}
const unit = (n) => (META?.factors[n]?.unit) || '';
const isActive = (d) => ['running', 'queued'].includes(d.status) || d.counts.running > 0 || d.counts.queued > 0 && d.status === 'running';



const TABS = [['design', 'Setup design'], ['runs', 'Run monitor'], ['analysis', 'Analysis'], ['optimise', 'Optimisation'], ['report', 'Report']];

/* Where the completed runs of this experiment came from: the backend's source_label and source_counts (never assumed synthetic). */
function sourceBadge(d) {
  const label = d.source_label || MODE_LABELS[d.mode] || '';
  const cls = d.mode === 'speed_dreams' ? 'speed_dreams' : 'synthetic';
  const n = (d.source_counts || {})[d.mode] || 0;
  return `<span class="chip ${cls}" id="source-label" title="provenance of the completed runs">${esc(label)}</span>
    <span class="mono dim" id="source-counts">${n} ${esc(label.toLowerCase())} (completed runs)</span>`;
}
function expHeader(d, tab) {
  setProvenance(d);
  return `<div class="row"><div><h1>${esc(d.name)}</h1><p class="sub">${esc(d.hypothesis || 'No hypothesis stated')}</p></div><div class="spacer"></div>
    <div>${sourceBadge(d)} ${statusChip(d.status)}</div></div>
    <div class="row"><div style="flex:1">${progress(d.counts.completed, d.runs_total)}</div><span class="mono dim">${d.counts.completed}/${d.runs_total} runs complete &middot; budget ${d.runs_total}/${d.run_budget}</span></div>
    <div class="tabs">${TABS.map(([k, n]) => `<a href="#/e/${esc(d.id)}/${k}" class="${k === tab ? 'on' : ''}">${n}</a>`).join('')}</div>`;
}

/* --------------------------------------------------------------- dashboard */
async function viewDashboard() {
  const draw = async () => {
    const list = await api('GET', '/api/experiments');
    if (!$('#dash')) return;
    $('#dash').innerHTML = list.length ? `<table><thead><tr><th>Experiment</th><th>Source</th><th>Status</th><th>Progress</th><th>Design</th><th class="num">Best feasible lap</th><th class="num">Stability</th><th>Created</th><th></th></tr></thead><tbody>
      ${list.map((e) => `<tr class="clickable" data-id="${esc(e.id)}"><td><b>${esc(e.name)}</b><div class="dim mono">${esc(e.id)}</div></td><td><span class="chip ${e.mode === 'speed_dreams' ? 'speed_dreams' : 'synthetic'}">${esc((MODE_LABELS[e.mode] || e.mode || '').toLowerCase())}</span></td><td>${statusChip(e.status)}</td>
      <td style="min-width:150px">${progress(e.counts.completed, e.runs_total, 'sm')}<span class="dim mono">${e.counts.completed}/${e.runs_total}${e.counts.failed ? ` &middot; <span class="badc">${e.counts.failed} failed</span>` : ''}</span></td>
      <td>${esc(e.design_method.replaceAll('_', ' '))}</td><td class="num">${e.best ? fmt(e.best.lap_time, 3) + ' s' : '&mdash;'}</td><td class="num">${e.best && e.best.stability != null ? fmt(e.best.stability, 1) : '&mdash;'}</td>
      <td class="dim mono">${esc(e.created_at.slice(0, 16).replace('T', ' '))}</td><td><a class="btn small" href="#/e/${esc(e.id)}/design">Open</a></td></tr>`).join('')}</tbody></table>`
      : `<div class="empty"><h2>No experiments yet</h2><p>Design a screening experiment on the synthetic model or the Speed Dreams simulator, find the setup factors that matter and let the optimiser refine them.</p>
      <p><button class="btn primary" id="demo">Create demo experiment</button> &nbsp; <a class="btn" href="#/new">Configure my own</a></p></div>`;
    document.querySelectorAll('tr[data-id]').forEach((tr) => tr.addEventListener('click', (ev) => { if (!ev.target.closest('a')) location.hash = `#/e/${tr.dataset.id}/design`; }));
    $('#demo')?.addEventListener('click', async () => {
      try { const d = await api('POST', '/api/experiments', { name: 'Wing screening (demo)', hypothesis: 'A rearward aero balance improves lap time while keeping the car stable.' }); location.hash = `#/e/${d.id}/design`; } catch (e) { toast(e.message); }
    });
    return list;
  };
  view().innerHTML = `<div class="row"><div><h1>Dashboard</h1><p class="sub">Experiments on the synthetic model and the Speed Dreams simulator</p></div><div class="spacer"></div><a class="btn primary" href="#/new">Create new experiment</a></div><div class="panel" id="dash">Loading&hellip;</div>${simStatusPanel()}`;
  bindSimStatus();
  const first = await draw();
  poll(async () => { try { const l = await draw(); if (!l.some((e) => ['running', 'queued'].includes(e.status))) clearInterval(pollTimer); } catch (_) {} }, 2000);
  return first;
}

/* -------------------------------------------------------------- experiments */
/* Simulator_Status panel: reachable from the Dashboard (0 clicks to see, 1 to re-check). */
function simStatusPanel() {
  const s = META?.simulator_status || {};
  const ok = s.installed;
  return `<div class="panel" id="sim-status"><div class="row"><h2 style="margin:0">Speed Dreams simulator</h2><div class="spacer"></div>
    <span class="chip ${ok ? 'completed' : 'failed'}">${ok ? 'installed' : 'not available'}</span>
    <button class="btn small" id="sim-recheck">Check again</button></div>
    <table><tbody>
    <tr><td class="dim">Version</td><td class="mono">${esc(s.version || '—')}</td></tr>
    <tr><td class="dim">Executable</td><td class="mono" style="word-break:break-all">${esc(s.executable_path || '—')}</td></tr>
    <tr><td class="dim">Last check</td><td class="mono">${esc(s.checked_at || 'not checked yet')}</td></tr>
    ${ok ? `<tr><td class="dim">Cars / tracks / AI drivers</td><td class="mono">${(s.cars || []).length} / ${(s.tracks || []).length} / ${(s.ai_drivers || []).length}</td></tr>` : ''}
    ${!ok && s.reason ? `<tr><td class="dim">Reason</td><td>${esc(s.reason)} — see <span class="mono">${esc(s.install_instructions || 'f1-setup-lab/README.md')}</span></td></tr>` : ''}
    </tbody></table></div>`;
}
function bindSimStatus() {
  $('#sim-recheck')?.addEventListener('click', async () => {
    try {
      META.simulator_status = await api('POST', '/api/meta/simulator-status/check');
      META.session_options = { cars: META.simulator_status.cars || [], tracks: META.simulator_status.tracks || [], ai_drivers: META.simulator_status.ai_drivers || [], session_types: META.simulator_status.session_types || [] };
      const modes = META.modes || []; const sd = modes.find((m) => m.id === 'speed_dreams');
      if (sd) { sd.available = META.simulator_status.installed; sd.reason = META.simulator_status.reason; }
      toast('Simulator status refreshed', true);
    } catch (e) { toast(e.message); }
    const p = $('#sim-status'); if (p) { const tmp = document.createElement('div'); tmp.innerHTML = simStatusPanel(); p.replaceWith(tmp.firstElementChild); bindSimStatus(); }
  });
}
async function viewExperiments() {
  let all = [];
  const paint = () => {
    const q = ($('#xq')?.value || '').trim().toLowerCase(), st = $('#xst')?.value || '';
    const list = all.filter((e) => (!st || e.status === st) && (!q || e.name.toLowerCase().includes(q) || e.id.toLowerCase().includes(q)));
    $('#xlist').innerHTML = !all.length ? `<div class="empty"><h2>No experiments yet</h2><p>Create an experiment to design a screening run on the synthetic model or the Speed Dreams simulator.</p><p><a class="btn primary" href="#/new">Create new experiment</a></p></div>`
      : !list.length ? `<div class="empty"><p>No experiments match the filter.</p></div>`
      : `<table><thead><tr><th>Experiment</th><th>Source</th><th>Status</th><th>Progress</th><th>Design</th><th class="num">Best feasible lap</th><th>Created</th></tr></thead><tbody>
      ${list.map((e) => `<tr class="clickable" data-id="${esc(e.id)}"><td><b>${esc(e.name)}</b><div class="dim mono">${esc(e.id)}</div></td><td><span class="chip ${e.mode === 'speed_dreams' ? 'speed_dreams' : 'synthetic'}">${esc((MODE_LABELS[e.mode] || e.mode || '').toLowerCase())}</span></td><td>${statusChip(e.status)}</td>
      <td style="min-width:150px">${progress(e.counts.completed, e.runs_total, 'sm')}<span class="dim mono">${e.counts.completed}/${e.runs_total}${e.counts.failed ? ` &middot; <span class="badc">${e.counts.failed} failed</span>` : ''}</span></td>
      <td>${esc(e.design_method.replaceAll('_', ' '))}</td><td class="num">${e.best ? fmt(e.best.lap_time, 3) + ' s' : '&mdash;'}</td>
      <td class="dim mono">${esc(e.created_at.slice(0, 16).replace('T', ' '))}</td></tr>`).join('')}</tbody></table>`;
    document.querySelectorAll('#xlist tr[data-id]').forEach((tr) => tr.addEventListener('click', () => { location.hash = `#/e/${tr.dataset.id}/design`; }));
  };
  const draw = async () => {
    all = await api('GET', '/api/experiments');
    if (!$('#xlist')) return all;
    $('#xtools').hidden = !all.length;
    const sel = $('#xst'), cur = sel.value, seen = [...new Set(all.map((e) => e.status))].sort();
    sel.innerHTML = '<option value="">All statuses</option>' + seen.map((x) => `<option value="${esc(x)}">${esc(x.replaceAll('_', ' '))}</option>`).join('');
    sel.value = seen.includes(cur) ? cur : '';
    paint();
    return all;
  };
  view().innerHTML = `<div class="page-head"><div><h1>Experiments</h1><p class="sub">All experiments on the synthetic model and the Speed Dreams simulator</p></div><a class="btn primary" id="xnew" href="#/new">Create new experiment</a></div>
    <div class="row filters" id="xtools" hidden><input id="xq" type="search" placeholder="Search by name or id" aria-label="Search experiments"><select id="xst" aria-label="Filter by status"><option value="">All statuses</option></select></div>
    <div class="panel" id="xlist">Loading&hellip;</div>`;
  $('#xq').addEventListener('input', paint); $('#xst').addEventListener('change', paint);
  const first = await draw();
  poll(async () => { try { const l = await draw(); if (!l.some((e) => ['running', 'queued'].includes(e.status))) clearInterval(pollTimer); } catch (_) {} }, 2000);
  return first;
}
/* ----------------------------------------------------------- new experiment */
const SD_UNIT_LABELS = { PSI: 'psi', 'kN/m': 'kN/m', deg: 'deg', kg: 'kg', mm: 'mm', m: 'm', m2: 'm²', none: '' };
function sdUnit(u) { return SD_UNIT_LABELS[u] ?? u; }
async function viewNew() {
  const fdef = META.default_factors;
  const modes = META.modes || [{ id: 'synthetic', label: 'Synthetic model', available: true, reason: null }];
  const sdMode = modes.find((m) => m.id === 'speed_dreams');
  const sdAvailable = !!(sdMode && sdMode.available);
  const so = META.session_options || { cars: [], tracks: [], ai_drivers: [], session_types: [] };
  const sim = META.simulator_status || {};
  const defaultMode = sdAvailable ? 'speed_dreams' : 'synthetic';
  const optList = (id, items, label0) => `<select id="${id}">${label0 ? `<option value="">${esc(label0)}</option>` : ''}${items.map((x) => `<option value="${esc(x)}">${esc(x)}</option>`).join('')}</select>`;
  view().innerHTML = `<div class="page-head"><div><h1>Create experiment</h1></div><a class="btn" href="#/experiments">Back to experiments</a></div>
  <p class="sub">Define the simulation source, the setup variables, the objective and the design, then generate it.</p><div id="err"></div>
  <form id="f" class="grid g21"><div>
    <div class="panel"><h2>1 &middot; Experiment</h2><div class="field"><label for="name">Name</label><input id="name" value="Wing & suspension screening" maxlength="80"></div>
      <div class="field"><label for="hyp">Hypothesis</label><textarea id="hyp" style="min-height:60px">A rearward aero balance improves lap time while keeping the car stable.</textarea></div>
      <div class="field"><label for="mode">Simulation source</label><select id="mode">
        ${modes.map((m) => `<option value="${esc(m.id)}" ${m.available ? '' : 'disabled'}>${esc(m.label)}${m.available ? '' : ' (unavailable)'}</option>`).join('')}
      </select><div class="hint" id="mode-hint"></div></div>
      <div id="sd-status" class="hint"></div></div>
    <div class="panel" id="sd-session" hidden><h2>3 &middot; Speed Dreams session</h2>
      <div class="grid g2">
        <div class="field"><label for="car">Car</label>${optList('car', so.cars, 'Select a car')}</div>
        <div class="field"><label for="track">Track</label>${optList('track', so.tracks, 'Select a track')}</div>
        <div class="field"><label for="aidriver">AI driver</label>${optList('aidriver', so.ai_drivers, 'Select an AI driver')}</div>
        <div class="field"><label for="stype">Session type</label>${optList('stype', so.session_types, 'Select a session type')}</div>
        <div class="field"><label for="slaps">Laps</label><input id="slaps" type="number" min="1" max="100" value="5"></div></div>
      <p class="hint">Lists come from the installed Speed Dreams ${esc(sim.version || '')} at <span class="mono">${esc(sim.executable_path || '')}</span>. Speed Dreams is an open-source simulator, not Formula 1.</p></div>
    <div class="panel" id="syn-factors"><h2>4 &middot; Setup variables (factors)</h2><table><thead><tr><th>Use</th><th>Factor</th><th>Low</th><th>High</th><th>Unit</th><th>Simulator limits</th></tr></thead><tbody>
      ${Object.entries(META.factors).map(([k, v]) => `<tr><td><input type="checkbox" data-en="${k}" checked></td><td>${esc(v.label)}<div class="dim mono">${k}</div></td>
      <td><input type="number" step="any" data-lo="${k}" value="${fdef[k].low}"></td><td><input type="number" step="any" data-hi="${k}" value="${fdef[k].high}"></td><td class="mono">${esc(v.unit)}</td><td class="mono dim">${v.low} &ndash; ${v.high}</td></tr>`).join('')}
      </tbody></table><p class="hint">Unchecked factors stay at the baseline setup. Two factors or more are required.</p></div>
    <div class="panel" id="sd-factors" hidden><h2>4 &middot; Car setup parameters</h2><div id="sd-carinfo" class="dim">Select a car to list its adjustable parameters.</div>
      <table id="sd-mapped" hidden><thead><tr><th>Factor</th><th>Setup parameter</th><th class="num">Minimum</th><th class="num">Maximum</th><th>Unit</th></tr></thead><tbody></tbody></table>
      <div id="sd-extra-wrap" hidden><h3 style="margin-top:14px">Optional discovered parameters</h3><p class="hint">Tick to add a parameter as an extra experiment factor (its full car range is used).</p><div id="sd-extra"></div></div></div>
    <div class="panel" id="syn-objective"><h2>5 &middot; Objective &amp; constraint</h2><div class="grid g2"><div class="field"><label>Objective</label><input value="Minimise lap time" disabled></div>
      <div class="field"><label for="minstab">Minimum stability score (constraint)</label><input id="minstab" type="number" step="any" min="0" max="100" value="85"><div class="hint">Setups below this are infeasible and are never recommended.</div></div></div>
      <label><input type="checkbox" id="tyre"> also minimise tyre degradation (multi-objective; adds a Pareto view)</label></div>
    <div class="panel" id="sd-objective" hidden><h2>5 &middot; Objective</h2><div class="field"><label>Objective</label><input value="Minimise lap time" disabled></div>
      <p class="hint">Speed Dreams runs report lap time and top speed only; there is no stability score or tyre-degradation measurement, so no constraint is applied.</p></div>
  </div><div>
    <div class="panel"><h2>6 &middot; Design</h2><div class="field"><label for="method">Method</label><select id="method">${META.methods.map((m) => `<option value="${m.id}">${esc(m.id.replaceAll('_', ' '))}</option>`).join('')}</select><div class="hint" id="mdesc"></div></div>
      <div class="grid g2"><div class="field"><label for="reps">Replicates</label><input id="reps" type="number" min="1" max="10" value="2"></div><div class="field"><label for="cp">Centre points</label><input id="cp" type="number" min="0" max="10" value="2"></div>
      <div class="field"><label for="nruns">Runs (random design only)</label><input id="nruns" type="number" min="3" max="200" value="16"></div><div class="field"><label for="budget">Run budget</label><input id="budget" type="number" min="1" value="40"></div>
      <div class="field"><label for="seed">Random seed</label><input id="seed" type="number" min="0" value="1"></div></div><p class="hint" id="duse"></p><p class="hint" id="sd-estimate" hidden></p></div>
    <div class="panel" id="syn-sim"><h2>7 &middot; Simulator</h2><div class="grid g2"><div class="field"><label for="lat">Seconds per run</label><input id="lat" type="number" step="any" min="0" max="5" value="0.4"></div>
      <div class="field"><label for="stint">Laps per stint</label><input id="stint" type="number" min="3" max="20" value="5"></div><div class="field"><label for="retries">Retries on failure</label><input id="retries" type="number" min="0" max="5" value="1"></div>
      <div class="field"><label for="fault">Demo fault rate (0-1)</label><input id="fault" type="number" step="any" min="0" max="1" value="0"></div></div><p class="hint">Fault injection makes the first attempt of some runs fail, to demonstrate retries and failure handling.</p></div>
    <div class="panel" id="sd-sim" hidden><h2>7 &middot; Execution</h2><div class="field"><label for="retries2">Retries on failure</label><input id="retries2" type="number" min="0" max="5" value="1"></div>
      <p class="hint">Each run launches one Speed Dreams session; runs execute at most 2 at a time. The per-run and total time limits come from the measured session duration.</p></div>
    <button class="btn primary" type="submit" style="width:100%;padding:12px">Generate design</button></div></form>`;
  const md = () => { $('#mdesc').textContent = META.methods.find((m) => m.id === $('#method').value).description; };
  const applyControls = () => {
    const uses = META.methods.find((m) => m.id === $('#method').value).uses || [];
    [['reps', 'replicates'], ['cp', 'center_points'], ['nruns', 'n_runs']].forEach(([el, key]) => {
      $(`#${el}`).disabled = !uses.includes(key);
      $(`#${el}`).closest('.field').classList.toggle('dim', !uses.includes(key));
    });
    const names = { replicates: 'replicates', center_points: 'centre points', n_runs: 'run count' };
    $('#duse').textContent = `This method uses: ${uses.map((k) => names[k]).join(', ') || 'no extra settings'}. Greyed-out settings are not used and are ignored.${$('#method').value === 'random' ? ' A random design has no replicated runs and no centre points, so pure error cannot be estimated from it.' : ''}`;
  };
  $('#method').addEventListener('change', () => { md(); applyControls(); }); md(); applyControls();

  /* ---- simulation source switching ---- */
  const modeHint = $('#mode-hint'), statusLine = $('#sd-status');
  const carCache = {};
  const paintEstimate = async () => {
    const el = $('#sd-estimate'); if (!el || $('#mode').value !== 'speed_dreams') { if (el) el.hidden = true; return; }
    const laps = Math.max(1, Math.min(100, parseInt($('#slaps').value, 10) || 1));
    const budget = Math.max(1, parseInt($('#budget').value, 10) || 1);
    try {
      const est = await api('GET', `/api/meta/run-estimate?laps=${laps}&run_budget=${budget}`);
      $('#budget').max = est.run_budget_max;
      el.hidden = false;
      el.textContent = `Speed Dreams: at most ${est.run_budget_max} runs fit the ${Math.round(est.max_experiment_seconds / 60)}-minute experiment limit (${est.per_run_seconds} s per run of ${laps} lap(s)); this design estimates ${est.estimated_minutes} minute(s) of run time.`;
      if (budget > est.run_budget_max) $('#budget').setCustomValidity(`run budget above the maximum of ${est.run_budget_max}`);
      else $('#budget').setCustomValidity('');
    } catch (_) { el.hidden = true; }
  };
  const paintCarFactors = async () => {
    const car = $('#car').value, info = $('#sd-carinfo'), tbl = $('#sd-mapped tbody'), wrap = $('#sd-extra-wrap');
    if (!car) { info.textContent = 'Select a car to list its adjustable parameters.'; tbl.parentElement.hidden = true; wrap.hidden = true; return; }
    info.textContent = 'Loading car parameters…';
    try {
      const cf = carCache[car] || (carCache[car] = await api('GET', `/api/meta/car-factors?car=${encodeURIComponent(car)}`));
      const mapped = Object.entries(cf.mapped || {});
      info.textContent = mapped.length ? '' : 'This car has fewer than two adjustable parameters; choose another car.';
      tbl.parentElement.hidden = !mapped.length;
      tbl.innerHTML = mapped.map(([k, v]) => `<tr><td>${esc(v.label)}<div class="dim mono">${esc(k)}</div></td><td class="mono dim">${esc(v.parameter)}</td>
        <td class="num">${fmt(v.low, 3)}</td><td class="num">${fmt(v.high, 3)}</td><td class="mono">${esc(sdUnit(v.unit))}</td></tr>`).join('');
      const disc = Object.entries(cf.discovered || {});
      wrap.hidden = !disc.length;
      $('#sd-extra').innerHTML = disc.map(([k, v]) => `<label class="check"><input type="checkbox" data-extra="${esc(k)}"> ${esc(v.label)} <span class="dim mono">${esc(k)} · ${fmt(v.low, 3)}–${fmt(v.high, 3)} ${esc(sdUnit(v.unit))}</span></label>`).join('');
    } catch (e) { info.textContent = `Could not read the car's setup file: ${e.message}`; tbl.parentElement.hidden = true; wrap.hidden = true; }
  };
  const applyMode = () => {
    const sd = $('#mode').value === 'speed_dreams';
    $('#sd-session').hidden = !sd; $('#sd-factors').hidden = !sd; $('#sd-objective').hidden = !sd;
    $('#syn-factors').hidden = sd; $('#syn-objective').hidden = sd; $('#syn-sim').hidden = sd; $('#sd-sim').hidden = !sd;
    $('#sd-estimate').hidden = !sd;
    modeHint.textContent = sd ? '' : 'The synthetic model is an invented response surface for fast screening; it is not a racing simulator.';
    if (sd) { paintCarFactors(); paintEstimate(); } else { const el = $('#sd-estimate'); el.hidden = true; }
    // show why speed_dreams is unavailable, with the install pointer (re-applied on every mode switch)
    if (!sd || (sdMode && !sdMode.available)) statusLine.innerHTML = '';
    else statusLine.textContent = '';
    if (sdMode && !sdMode.available && $('#mode').value !== 'speed_dreams') {
      const reason = (sdMode.reason || 'unavailable').slice(0, 200);
      statusLine.innerHTML = `<span class="badc">Speed Dreams is unavailable: ${esc(reason)}.</span> See <span class="mono">${esc(sim.install_instructions || 'f1-setup-lab/README.md')}</span> for installation.`;
    }
  };
  $('#mode').addEventListener('change', applyMode);
  $('#car').addEventListener('change', paintCarFactors);
  ['slaps', 'budget'].forEach((id) => $(`#${id}`).addEventListener('input', paintEstimate));
  $('#mode').value = modes.some((m) => m.id === defaultMode && m.available) ? defaultMode : 'synthetic';
  applyMode();
  $('#f').addEventListener('submit', async (ev) => {
    ev.preventDefault();
    const sd = $('#mode').value === 'speed_dreams';
    const factors = {};
    if (!sd) Object.keys(META.factors).forEach((k) => { factors[k] = { enabled: $(`[data-en="${k}"]`).checked, low: parseFloat($(`[data-lo="${k}"]`).value), high: parseFloat($(`[data-hi="${k}"]`).value) }; });
    else Object.keys(META.default_factors).forEach((k) => { factors[k] = META.default_factors[k]; });  // ignored by the backend for speed_dreams
    const body = { name: $('#name').value, hypothesis: $('#hyp').value, mode: $('#mode').value, factors,
      design: { method: $('#method').value, replicates: +$('#reps').value, center_points: +$('#cp').value, n_runs: +$('#nruns').value, run_budget: +$('#budget').value, seed: +$('#seed').value },
      simulator: { latency_seconds: parseFloat($('#lat')?.value ?? 0.4), stint_laps: +$('#stint')?.value ?? 5, max_retries: +(sd ? $('#retries2').value : $('#retries').value), fault_rate: parseFloat($('#fault')?.value ?? 0) } };
    if (sd) {
      body.car = $('#car').value; body.track = $('#track').value; body.ai_driver = $('#aidriver').value;
      body.session_type = $('#stype').value; body.laps = +$('#slaps').value;
      body.extra_parameters = [...document.querySelectorAll('[data-extra]:checked')].map((c) => c.dataset.extra);
      const sessionKey = { car: 'car', track: 'track', aidriver: 'ai_driver', stype: 'session_type' };
      const missing = [['car', 'a car'], ['track', 'a track'], ['aidriver', 'an AI driver'], ['stype', 'a session type']]
        .filter(([id]) => !body[sessionKey[id]]);
      if (missing.length) { $('#err').innerHTML = errorsBox(new ApiError(422, missing.map(([id, what]) => ({ field: id, message: `select ${what} from the Speed Dreams installation` })))); window.scrollTo(0, 0); return; }
      const emptyLists = [['cars', 'cars'], ['tracks', 'tracks'], ['ai_drivers', 'AI drivers'], ['session_types', 'session types']].filter(([k]) => !(META.session_options?.[k] || []).length);
      if (emptyLists.length) { $('#err').innerHTML = errorsBox(new ApiError(422, [{ field: 'session', message: `the Speed Dreams installation lists no ${emptyLists.map(([, l]) => l).join(', ')}; check the installation` }])); window.scrollTo(0, 0); return; }
    } else {
      body.min_stability = parseFloat($('#minstab').value); body.also_minimise_tyre_wear = $('#tyre').checked;
    }
    try { const d = await api('POST', '/api/experiments', body); toast('Design generated', true); location.hash = `#/e/${d.id}/design`; }
    catch (e) { $('#err').innerHTML = errorsBox(e); window.scrollTo(0, 0); }
  });
}

/* ------------------------------------------------------------------ design */
const codedChip = (v) => (v === undefined || v === null ? '' : `<span class="coded ${v < -0.01 ? 'm1' : v > 0.01 ? 'p1' : 'z'}">${v > 0 ? '+' : ''}${fmt(v, Math.abs(v) % 1 ? 2 : 0)}</span>`);
async function viewDesign(id) {
  const d = await api('GET', `/api/experiments/${id}`);
  const g = d.design, names = d.factors.map((f) => f.name);
  const letters = g.factor_letters || {}, byLetter = Object.fromEntries(Object.entries(letters).map(([n, l]) => [l, n]));
  const alias = g.alias_structure ? Object.entries(g.alias_structure).map(([e, al]) => `<tr><td class="mono">${[...e].map((c) => esc(byLetter[c] || c)).join(' &times; ')}</td><td class="mono dim">${al.map((a) => [...a].map((c) => esc(byLetter[c] || c)).join(' &times; ')).join(' &nbsp;=&nbsp; ')}</td></tr>`).join('') : '';
  view().innerHTML = expHeader(d, 'design') + `<div class="kpis">
    <div class="kpi"><b>${esc(g.method.replaceAll('_', ' '))}</b><span>design</span></div>
    <div class="kpi"><b>${g.k !== undefined && g.p !== undefined ? `2<sup>${g.k}${g.p ? '-' + g.p : ''}</sup>` : g.runs_planned}</b><span>${g.p ? 'fractional design' : 'design size'}</span></div>
    <div class="kpi"><b>${g.runs_planned}</b><span>planned runs</span></div><div class="kpi"><b>${g.resolution ? 'Res ' + ['', '', '', 'III', 'IV', 'V', 'VI'][g.resolution] : 'full'}</b><span>resolution</span></div>
    <div class="kpi"><b>${esc(g.seed)}</b><span>seed (reproducible)</span></div></div>
    ${g.settings_summary ? `<div class="note info" id="design-settings">${esc(g.settings_summary)}</div>` : ''}
    ${g.defining_relation?.length ? `<div class="note info">Defining relation <code>${esc(g.defining_relation.join(', '))}</code> &mdash; main effects are aliased with higher-order interactions; two-factor interactions are aliased in pairs (see below).</div>` : ''}
    ${(g.limitations || []).map((l) => `<div class="note">${esc(l.replace('see alias_structure', 'see the alias table'))}</div>`).join('')}
    <div class="grid g21"><div class="panel"><h2>Generated setups (run order is randomised)</h2><div style="overflow:auto;max-height:520px"><table><thead><tr><th>#</th>${names.map((n) => `<th>${esc(flabel(d, n))}</th>`).join('')}<th>Replicate</th><th>Point</th></tr></thead><tbody>
      ${d.runs.map((r) => `<tr><td class="mono">${r.order + 1}</td>${names.map((n) => `<td class="num">${fmt(r.configuration[n], 2)} ${codedChip(r.coded[n])}</td>`).join('')}<td class="mono">${r.replicate + 1}</td><td class="dim">${esc(r.point_kind || (r.iteration ? 'optimiser ' + r.iteration : 'design'))}</td></tr>`).join('')}</tbody></table></div></div>
    <div><div class="panel"><h2>Design details</h2><table><tbody><tr><td class="dim">Randomisation</td><td>${esc(g.randomization || '')}</td></tr><tr><td class="dim">Control setup</td><td class="mono">${names.map((n) => esc(n) + '=' + fmt(g.control[n], 2)).join('<br>')}</td></tr>
      <tr><td class="dim">Constraint</td><td>${d.min_stability != null ? `stability &ge; ${esc(d.min_stability)}` : 'none (simulator runs report lap time and top speed only)'}</td></tr><tr><td class="dim">Budget</td><td>${d.run_budget} runs</td></tr></tbody></table>
      <p class="hint">Coded levels: <span class="coded m1">-1</span> low end of range, <span class="coded p1">+1</span> high end, <span class="coded z">0</span> centre.</p></div>
      ${alias ? `<div class="panel"><h2>Alias structure</h2><table><tbody>${alias}</tbody></table></div>` : ''}</div></div>
    <div class="row"><button class="btn primary" id="go" ${d.counts.queued ? '' : 'disabled'}>Run ${d.counts.queued} queued setups</button><span class="dim">${d.mode === 'speed_dreams' ? 'Runs execute as real Speed Dreams sessions.' : 'Runs execute on the synthetic simulator, 4 at a time.'}</span></div>`;
  $('#go').addEventListener('click', async () => { try { await api('POST', `/api/experiments/${id}/execute`); location.hash = `#/e/${id}/runs`; } catch (e) { toast(e.message); } });
}

/* ------------------------------------------------------------- run monitor */
/* The second reported measurement depends on the simulation source: synthetic runs report a stability score,
   Speed Dreams runs report top speed (their result files contain no stability measurement). */
const secondMetric = (d) => (d.mode === 'speed_dreams' ? 'top_speed' : 'stability');
const secondLabel = (d) => (d.mode === 'speed_dreams' ? 'top speed (km/h)' : 'stability score');
const secondShort = (d) => (d.mode === 'speed_dreams' ? 'Top speed' : 'Stability');
function runCharts(d) {
  const sm = secondMetric(d);
  const done = d.runs.filter((r) => r.status === 'completed' && r.outcomes.lap_time !== undefined).sort((a, b) => a.order - b.order);
  let best = Infinity; const step = [];
  done.forEach((r) => { if (r.feasible && r.outcomes.lap_time < best) best = r.outcomes.lap_time; if (best < Infinity) step.push({ x: r.order + 1, y: best }); });
  const bestId = d.best?.run_id;
  const extra = (r) => (r.outcomes[sm] !== undefined ? `, ${secondShort(d).toLowerCase()} ${fmt(r.outcomes[sm], 1)}` : '');
  const pts = done.map((r) => ({ x: r.order + 1, y: r.outcomes.lap_time, cls: r.run_id === bestId ? 'pt-best' : r.feasible ? 'pt-ok' : 'pt-bad', r: r.run_id === bestId ? 7 : 4.5, title: `Run ${r.order + 1}: ${fmt(r.outcomes.lap_time, 3)} s${extra(r)}${r.feasible ? '' : ' (INFEASIBLE)'}` }));
  const sc = done.filter((r) => r.outcomes[sm] !== undefined).map((r) => ({ x: r.outcomes.lap_time, y: r.outcomes[sm], cls: r.run_id === bestId ? 'pt-best' : r.feasible ? 'pt-ok' : 'pt-bad', r: r.run_id === bestId ? 7 : 4.5, title: `Run ${r.order + 1}` }));
  const hasConstraint = d.min_stability != null;
  return `<div class="grid g2"><div class="panel"><h2>Lap time by run</h2>${Charts.scatter({ points: pts, step, xLabel: 'run', yLabel: 'mean lap (s)', label: 'lap time by run' })}
    <div class="legend"><span><i style="background:var(--green)"></i>feasible</span>${d.mode === 'speed_dreams' ? '' : '<span><i style="background:var(--bad)"></i>violates stability</span>'}<span><i style="background:var(--amber)"></i>best feasible</span><span>line = best feasible so far</span></div></div>
    <div class="panel"><h2>${esc(secondLabel(d))} vs lap time</h2>${Charts.scatter({ points: sc, lines: hasConstraint ? [{ h: d.min_stability, label: `min ${d.min_stability}` }] : [], shade: hasConstraint ? { y0: 0, y1: d.min_stability } : null, ymin: sc.length && d.mode !== 'speed_dreams' ? Math.min(...sc.map((p) => p.y), d.min_stability - 3) : undefined, xLabel: 'mean lap (s)', yLabel: secondShort(d).toLowerCase(), label: `${sm} vs lap time` })}
    <div class="legend"><span>${d.mode === 'speed_dreams' ? 'Speed Dreams reports top speed, not a stability score' : 'shaded area = infeasible region'}</span></div></div></div>`;
}
async function viewRuns(id) {
  view().innerHTML = '<div id="runs-root"></div>';
  let open = null;
  const draw = async () => {
    const d = await api('GET', `/api/experiments/${id}`);
    const root = $('#runs-root'); if (!root) return d;
    const names = d.factors.map((f) => f.name), c = d.counts, active = c.running + c.queued > 0 && d.status !== 'created';
    setLedFor(d);
    root.innerHTML = expHeader(d, 'runs') + `<div class="kpis"><div class="kpi"><b>${c.completed}</b><span>completed</span></div><div class="kpi"><b>${c.running}</b><span>running</span></div><div class="kpi"><b>${c.queued}</b><span>queued</span></div>
      <div class="kpi ${c.failed ? 'bad' : ''}"><b>${c.failed}</b><span>failed</span></div><div class="kpi good"><b>${d.best ? fmt(d.best.lap_time, 3) : '&mdash;'}</b><span>best feasible lap (s)</span></div></div>
      <div class="row" style="margin-bottom:12px"><button class="btn primary" id="run" ${c.queued && !c.running ? '' : 'disabled'}>Run queued</button><button class="btn" id="cancel" ${c.queued || c.running ? '' : 'disabled'}>Cancel</button>
      <button class="btn" id="retry" ${c.failed ? '' : 'disabled'}>Retry ${c.failed} failed</button><span class="spacer"></span><a class="btn" href="/api/experiments/${esc(id)}/export/runs.csv">Export runs CSV</a></div>
      ${runCharts(d)}<div class="panel"><h2>Runs</h2><div style="overflow:auto;max-height:560px"><table><thead><tr><th>#</th><th>Status</th>${names.map((n) => `<th class="num">${esc(flabel(d, n))}</th>`).join('')}<th class="num">Lap (s)</th><th class="num">${esc(secondShort(d))}</th><th>Feasible</th><th class="num">Tries</th><th>Source</th><th></th></tr></thead><tbody>
      ${d.runs.map((r) => `<tr><td class="mono">${r.order + 1}</td><td>${statusChip(r.status)}${r.status === 'running' ? ' <i class="led run"></i>' : ''}</td>${names.map((n) => `<td class="num">${fmt(r.configuration[n], 2)}</td>`).join('')}
      <td class="num">${r.outcomes.lap_time !== undefined ? fmt(r.outcomes.lap_time, 3) : ''}</td><td class="num">${r.outcomes[secondMetric(d)] !== undefined ? fmt(r.outcomes[secondMetric(d)], 1) : ''}</td>
      <td>${r.feasible === true ? '<span class="good">yes</span>' : r.feasible === false ? '<span class="badc">NO</span>' : ''}</td><td class="num">${r.attempts}</td>
      <td>${r.status === 'completed' ? `<span class="chip ${d.mode === 'speed_dreams' ? 'speed_dreams' : 'synthetic'}">${esc((r.source_label || '').toLowerCase())}</span>` : ''}${r.iteration ? ` <span class="chip model">opt ${r.iteration}</span>` : ''}</td>
      <td>${r.error ? `<span class="badc" title="${esc(r.error)}">${esc(r.error.slice(0, 60))}</span>` : ''}${r.diagnostics_url ? ` <a class="dim" href="${esc(r.diagnostics_url)}" target="_blank" title="run diagnostics">diag</a>` : ''}</td></tr>`).join('')}</tbody></table></div></div>`;
    $('#run')?.addEventListener('click', async () => { try { await api('POST', `/api/experiments/${id}/execute`); poll(draw, 700); draw(); } catch (e) { toast(e.message); } });
    $('#cancel')?.addEventListener('click', async () => { await api('POST', `/api/experiments/${id}/cancel`); draw(); });
    $('#retry')?.addEventListener('click', async () => { try { await api('POST', `/api/experiments/${id}/retry`); poll(draw, 700); draw(); } catch (e) { toast(e.message); } });
    return d;
  };
  const d = await draw();
  poll(async () => { try { const x = await draw(); if (x.counts.running + x.counts.queued === 0) { clearInterval(pollTimer); setLed('ok', 'idle'); } } catch (_) {} }, 700);
  return d;
}
function setLedFor(d) { setLed(d.counts.running > 0 ? 'run' : 'ok', d.counts.running > 0 ? `running ${d.counts.running}` : 'online'); }

/* ---------------------------------------------------------------- analysis */
/** Collapse the many 'term X is aliased ...' warnings into one readable note. */
function warnBlock(ws) {
  const al = ws.filter((w) => w.includes('is aliased with other terms')), rest = ws.filter((w) => !w.includes('is aliased with other terms'));
  const terms = al.map((w) => (w.match(/term '([^']+)'/) || [])[1]).filter(Boolean).map((t) => t.split(':').map(label).join(' × '));
  return rest.map((w) => `<div class="note">${esc(w)}</div>`).join('') + (terms.length ? `<div class="note info"><b>${terms.length} interaction term(s) are aliased</b> (confounded with other terms) in this fractional design, so they cannot be tested separately: <span class="mono">${terms.map(esc).join('; ')}</span>.</div>` : '');
}
const pfmt = (p) => (p === null || p === undefined ? 'n/a' : p < 0.001 ? '<0.001' : p.toFixed(3));
function recoCard(r) {
  if (!r) return '';
  const ok = r.status === 'recommended';
  return `<div class="reco ${ok ? '' : 'bad'}"><h3>${esc(r.headline)}</h3>${ok ? `<div class="setup">${Object.entries(r.setup).map(([k, v]) => `<div><b>${fmt(v, 2)}</b><span>${esc(label(k))} (${esc(unit(k))})</span></div>`).join('')}</div>` : ''}
    <ul>${(r.reasons || []).map((x) => `<li>${esc(x)}</li>`).join('')}</ul><details><summary class="dim">Caveats (${(r.caveats || []).length})</summary><ul class="warnlist">${(r.caveats || []).map((x) => `<li>${esc(x)}</li>`).join('')}</ul></details></div>`;
}
function interactionPlot(d, a, b) {
  const rows = Object.values(d.runs).filter((r) => r.status === 'completed' && r.coded[a] !== undefined && r.coded[b] !== undefined && Math.abs(r.coded[a]) > 0.99 && Math.abs(r.coded[b]) > 0.99 && r.outcomes.lap_time !== undefined);
  if (rows.length < 4) return '<div class="empty">Needs design runs at the low/high levels of both factors.</div>';
  const mean = (xs) => xs.reduce((s, x) => s + x, 0) / xs.length;
  const series = [-1, 1].map((lb, i) => ({ name: `${label(b)} ${lb < 0 ? 'low' : 'high'}`, color: i ? '#e10600' : '#4aa8ff', pts: [-1, 1].map((la) => { const c = rows.filter((r) => Math.sign(r.coded[a]) === la && Math.sign(r.coded[b]) === lb); return c.length ? { x: la, y: mean(c.map((r) => r.outcomes.lap_time)) } : null; }).filter(Boolean) }));
  return Charts.lines({ series, xLabel: `${label(a)} (-1 low, +1 high)`, yLabel: 'mean lap (s)', xmin: -1.3, xmax: 1.3 });
}
/* What the fitted model can support: parameters, rank, residual df, unique settings, replication, curvature. */
function modelSummary(fx) {
  const mi = fx.model_info;
  if (!mi) return '';
  const uniq = Object.entries(mi.unique_values_per_factor || {}).map(([k, v]) => `${esc(label(k))}: ${v}`).join(' &middot; ');
  const quad = (fx.quadratic || []).map((q) => `<tr><td>${esc(label(q.term))}&sup2;</td><td class="num">${fmt(q.coefficient, 4)}</td><td class="num ${q.significant ? 'good' : ''}">${q.p_value == null ? '' : pfmt(q.p_value)}</td></tr>`).join('');
  return `<h3>Model summary</h3><table id="model-summary"><tbody>
    <tr><td>Observations</td><td class="num">${mi.n_observations}</td></tr><tr><td>Model parameters (incl. intercept)</td><td class="num">${mi.n_parameters}</td></tr>
    <tr><td>Model rank</td><td class="num">${mi.rank}</td></tr><tr><td>Residual degrees of freedom</td><td class="num">${mi.residual_df}</td></tr>
    <tr><td>Interaction terms</td><td class="num">${mi.interactions_included ? 'included' : 'omitted'}</td></tr>
    <tr><td>Squared (curvature) terms</td><td class="num">${mi.quadratic_terms_included ? 'included' : 'not in model'}</td></tr>
    <tr><td>Distinct settings per factor</td><td class="num">${uniq}</td></tr>
    <tr><td>Replicated configurations</td><td class="num">${mi.replicated_configurations}</td></tr>
    <tr><td>Pure error</td><td class="num">${mi.pure_error_estimable ? `estimable (${mi.pure_error_df} df)` : 'not estimable (no repeated configuration)'}</td></tr></tbody></table>
    ${mi.residual_df > 0 && mi.residual_df < 10 ? `<div class="note">Only ${mi.residual_df} residual degrees of freedom: treat p-values and intervals as rough guides.</div>` : ''}
    ${mi.saturated ? '<div class="note">The model is saturated: no F-tests or intervals are possible.</div>' : ''}
    ${quad ? `<h3>Squared terms</h3><table><thead><tr><th>Term</th><th class="num">Coef.</th><th class="num">p</th></tr></thead><tbody>${quad}</tbody></table>` : ''}`;
}

async function viewAnalysis(id) {
  const d = await api('GET', `/api/experiments/${id}`);
  view().innerHTML = expHeader(d, 'analysis') + `<div class="panel"><div class="row"><div><label for="alpha">Significance level</label><select id="alpha" style="width:auto"><option>0.01</option><option selected>0.05</option><option>0.10</option></select></div>
    <label style="margin:18px 0 0"><input type="checkbox" id="boot"> bootstrap intervals</label><button class="btn primary" id="rerun" style="margin-top:14px">Run analysis</button><span class="dim" id="busy"></span></div></div><div id="res"></div>`;
  const run = async () => {
    $('#busy').textContent = ' analysing…'; $('#res').innerHTML = '';
    try {
      const a = await api('POST', `/api/experiments/${id}/analysis`, { alpha: parseFloat($('#alpha').value), bootstrap: $('#boot').checked });
      $('#busy').textContent = '';
      const fx = a.effects, names = d.factors.map((f) => f.name);
      const eff = fx.effects.map((e) => ({ label: label(e.term), value: e.low_to_high, lo: e.ci_95?.[0], hi: e.ci_95?.[1], sig: e.significant, p: e.p_value }));
      const sm = secondMetric(d);
      const sc = Object.values(a.runs).filter((r) => r.status === 'completed' && r.outcomes[sm] !== undefined).map((r) => ({ x: r.outcomes.lap_time, y: r.outcomes[sm], cls: r.run_id === a.best_run_id ? 'pt-best' : r.feasible ? 'pt-ok' : 'pt-bad', r: r.run_id === a.best_run_id ? 7 : 4.5, title: `Run ${r.order + 1}` }));
      const pair = names.length >= 2 ? [names[0], names[1]] : null;
      $('#res').innerHTML = recoCard(a.recommendation) + `<div class="grid g2"><div class="panel"><h2>Factor effects on lap time (low &rarr; high of tested range)</h2>${Charts.bars({ items: eff, goodNegative: true, xLabel: 'seconds (negative = faster); whiskers = 95% CI; * significant' })}
      <p class="hint">R&sup2; ${fmt(fx.r_squared, 3)} &middot; adj. ${fmt(fx.adjusted_r_squared, 3)} &middot; residual df ${fx.residual_df ?? 'n/a'}. Bars show the <em>linear</em> effect of moving a factor from the low to the high end (regression on coded factors, each continuous factor as a number, not as categories).${fx.quadratic && fx.quadratic.length ? ' Squared terms (curvature) are listed under the model summary.' : ' This model has no squared terms, so curvature is not modelled.'}</p>${modelSummary(fx)}</div>
      <div class="panel"><h2>Feasibility: ${esc(secondShort(d))} vs lap time</h2>${Charts.scatter({ points: sc, lines: d.min_stability != null ? [{ h: d.min_stability, label: `min ${d.min_stability}` }] : [], shade: d.min_stability != null ? { y0: 0, y1: d.min_stability } : null, ymin: sc.length && d.mode !== 'speed_dreams' ? Math.min(...sc.map((p) => p.y), d.min_stability - 3) : undefined, xLabel: 'mean lap (s)', yLabel: secondShort(d).toLowerCase() })}
      <div class="legend"><span>${a.feasible_run_ids.length} feasible &middot; ${a.infeasible.length} infeasible</span><span>Pareto-optimal runs: ${a.pareto_run_ids.length}</span>${d.mode === 'speed_dreams' ? '<span>Speed Dreams reports no stability score; all runs are feasible</span>' : ''}</div></div></div>
      <div class="grid g2"><div class="panel"><h2>ANOVA (Type II) &mdash; lap time</h2>${fx.anova && fx.anova.rows.length ? `<table><thead><tr><th>Term</th><th class="num">SS</th><th class="num">df</th><th class="num">F</th><th class="num">p</th></tr></thead><tbody>${fx.anova.rows.map((r) => `<tr><td>${esc(label(r.term))}</td><td class="num">${fmt(r.sum_squares, 4)}</td><td class="num">${r.df}</td><td class="num">${r.f_statistic == null ? '' : fmt(r.f_statistic, 2)}</td><td class="num ${r.p_value != null && r.p_value < a.alpha ? 'good' : ''}">${r.p_value == null ? '' : pfmt(r.p_value)}</td></tr>`).join('')}</tbody></table>${warnBlock(fx.anova.warnings || [])}` : `<div class="note">ANOVA not available: ${esc(((fx.anova && fx.anova.warnings) || []).find((w) => /saturated/.test(w)) || 'the model could not be fitted with the runs available.')}</div>`}</div>
      <div class="panel"><h2>Interactions</h2>${fx.interactions.length ? `<table><thead><tr><th>Term</th><th class="num">Coef.</th><th class="num">p</th></tr></thead><tbody>${fx.interactions.map((i) => `<tr><td>${esc(i.term.split(':').map(label).join(' × '))}</td><td class="num">${fmt(i.coefficient, 3)}</td><td class="num ${i.significant ? 'good' : ''}">${pfmt(i.p_value)}</td></tr>`).join('')}</tbody></table>` : '<div class="dim">No interaction terms estimable.</div>'}
      ${pair ? `<h3>Interaction plot: ${esc(label(pair[0]))} &times; ${esc(label(pair[1]))}</h3>${interactionPlot(a, pair[0], pair[1])}` : ''}</div></div>
      <div class="panel"><h2>Level comparisons (95% CI)</h2>${a.main_effects.length ? `<table><thead><tr><th>Factor</th><th>Level vs reference</th><th class="num">Diff (s)</th><th class="num">95% CI</th><th class="num">p</th><th>Evidence</th></tr></thead><tbody>
      ${a.main_effects.map((e) => `<tr><td>${esc(label(e.factor))}</td><td class="mono">${fmt(e.level, 2)} vs ${fmt(e.control_level, 2)}</td><td class="num">${fmt(e.mean_difference, 3)}</td><td class="num">${e.confidence_interval_95 ? `${fmt(e.confidence_interval_95[0], 3)} .. ${fmt(e.confidence_interval_95[1], 3)}` : 'withheld'}</td><td class="num">${pfmt(e.p_value)}</td><td><span class="chip ${e.evidence === 'sufficient' ? 'completed' : 'cancelled'}">${esc(e.evidence)}</span></td></tr>`).join('')}</tbody></table>
      <p class="hint">Marginal comparisons pool the other factors; the regression/ANOVA above are the adjusted results. Intervals are withheld when replication is insufficient.</p>` : ''}
      <p class="hint" id="level-note">Continuous factors are reported using regression-based low-to-high effects. Individual level comparisons are displayed only for discrete and categorical factors.</p></div>
      ${a.warnings.length || fx.regression_warnings.length ? `<div class="panel"><h2>Warnings</h2><ul class="warnlist">${[...a.warnings, ...fx.regression_warnings].map((w) => `<li>${esc(w.replace(/^aliased\/dependent terms dropped \(earlier terms win\): (.*)$/, (_, t) => 'Terms that could not be estimated separately (aliased in the fractional design): ' + t))}</li>`).join('')}</ul></div>` : ''}
      <div class="panel"><h2>Assumptions &amp; limitations</h2><ul class="warnlist">${[...a.assumptions, ...a.limitations].map((w) => `<li>${esc(w)}</li>`).join('')}</ul></div>`;
    } catch (e) { $('#busy').textContent = ''; $('#res').innerHTML = errorsBox(e); }
  };
  $('#rerun').addEventListener('click', run);
  if (d.counts.completed) run(); else $('#res').innerHTML = '<div class="note">No completed runs yet. <a href="#/e/' + esc(id) + '/runs">Open the run monitor</a>.</div>';
}

/* ------------------------------------------------------------ optimisation */
async function viewOptimise(id) {
  view().innerHTML = '<div id="opt-root"></div>';
  let preview = null;
  const draw = async () => {
    const d = await api('GET', `/api/experiments/${id}`), hist = await api('GET', `/api/experiments/${id}/optimise/history`);
    const root = $('#opt-root'); if (!root) return d;
    const names = d.factors.map((f) => f.name), remaining = d.run_budget - d.runs_total, busy = d.counts.running + d.counts.queued > 0;
    const done = d.runs.filter((r) => r.status === 'completed').sort((a, b) => a.order - b.order);
    const pts = done.map((r) => ({ x: r.order + 1, y: r.outcomes.lap_time, cls: r.run_id === d.best?.run_id ? 'pt-best' : r.feasible ? 'pt-ok' : 'pt-bad', r: r.run_id === d.best?.run_id ? 7 : 4.5, title: `Run ${r.order + 1}${r.iteration ? ' (optimiser)' : ''}` }));
    let best = Infinity; const step = []; done.forEach((r) => { if (r.feasible && r.outcomes.lap_time < best) best = r.outcomes.lap_time; if (best < Infinity) step.push({ x: r.order + 1, y: best }); });
    const mine = d.runs.filter((r) => r.iteration);
    root.innerHTML = expHeader(d, 'optimise') + `<div class="kpis"><div class="kpi good"><b>${d.best ? fmt(d.best.lap_time, 3) : '&mdash;'}</b><span>best feasible lap (s)</span></div><div class="kpi"><b>${remaining}</b><span>runs left in budget</span></div><div class="kpi"><b>${mine.length}</b><span>optimiser runs</span></div></div>
    <div class="grid g21"><div class="panel"><h2>Convergence</h2>${Charts.scatter({ points: pts, step, xLabel: 'run', yLabel: 'mean lap (s)' })}<div class="legend"><span><i style="background:var(--green)"></i>feasible</span><span><i style="background:var(--bad)"></i>infeasible</span><span><i style="background:var(--amber)"></i>best</span></div></div>
    <div class="panel"><h2>Next setups</h2><div class="field"><label for="om">Method</label><select id="om">${META.optimisers.map((o) => `<option value="${o.id}">${esc(o.id)}</option>`).join('')}</select><div class="hint" id="omd"></div></div>
      <div class="field"><label for="oc">Setups to propose</label><input id="oc" type="number" min="1" max="10" value="2"></div><div id="oerr"></div>
      <div class="row"><button class="btn" id="oprev" ${d.counts.completed && remaining > 0 ? '' : 'disabled'}>Preview</button><button class="btn primary" id="oapply" ${d.counts.completed && remaining > 0 && !busy ? '' : 'disabled'}>Run recommended</button></div>
      ${busy ? '<div class="note info">Runs in progress&hellip;</div>' : ''}${remaining <= 0 ? '<div class="note">Run budget exhausted.</div>' : ''}</div></div>
    <div id="prev">${preview ? previewTable(preview, names) : ''}</div>
    ${mine.length ? `<div class="panel"><h2>Optimiser runs</h2><table><thead><tr><th>Iter</th><th>#</th>${names.map((n) => `<th class="num">${esc(label(n))}</th>`).join('')}<th class="num">Lap</th><th class="num">${esc(secondShort(d))}</th><th>Feasible</th><th>Status</th></tr></thead><tbody>${mine.map((r) => `<tr><td>${r.iteration}</td><td class="mono">${r.order + 1}</td>${names.map((n) => `<td class="num">${fmt(r.configuration[n], 2)}</td>`).join('')}<td class="num">${r.outcomes.lap_time !== undefined ? fmt(r.outcomes.lap_time, 3) : ''}</td><td class="num">${r.outcomes[secondMetric(d)] !== undefined ? fmt(r.outcomes[secondMetric(d)], 1) : ''}</td><td>${r.feasible === true ? '<span class="good">yes</span>' : r.feasible === false ? '<span class="badc">NO</span>' : ''}</td><td>${statusChip(r.status)}</td></tr>`).join('')}</tbody></table></div>` : ''}
    <div class="panel"><h2>What the labels mean</h2><p class="hint"><span class="chip model">model prediction</span> a Gaussian-process surrogate fitted to your runs predicts lap time &plusmn; uncertainty and an Expected Improvement; valid only under its smoothness assumptions.
      <span class="chip search">search</span> no prediction (grid/random/Optuna). The optimiser never proposes a setup outside your factor ranges, and the best setup always comes from <em>measured</em>, feasible runs. ${hist.length} recommendation(s) generated so far for this experiment (previews included).</p></div>`;
    const md = () => { $('#omd').textContent = META.optimisers.find((o) => o.id === $('#om').value).description; }; $('#om').addEventListener('change', md); md();
    const req = () => ({ count: +$('#oc').value, method: $('#om').value });
    $('#oprev')?.addEventListener('click', async () => { try { preview = (await api('POST', `/api/experiments/${id}/optimise/suggest`, req())).recommendations; $('#prev').innerHTML = previewTable(preview, names); $('#oerr').innerHTML = ''; } catch (e) { $('#oerr').innerHTML = errorsBox(e); } });
    $('#oapply')?.addEventListener('click', async () => { try { await api('POST', `/api/experiments/${id}/optimise/apply`, req()); preview = null; toast('Optimiser runs queued', true); poll(draw, 800); draw(); } catch (e) { $('#oerr').innerHTML = errorsBox(e); } });
    return d;
  };
  const d = await draw();
  if (d.counts.running + d.counts.queued > 0) poll(async () => { const x = await draw(); if (x.counts.running + x.counts.queued === 0) clearInterval(pollTimer); }, 800);
}
function previewTable(recs, names) {
  return `<div class="panel"><h2>Recommended setups (preview)</h2><table><thead><tr>${names.map((n) => `<th class="num">${esc(label(n))}</th>`).join('')}<th>Kind</th><th class="num">Predicted lap</th><th class="num">Exp. improvement</th><th class="num">P(feasible)</th><th>Rationale</th></tr></thead><tbody>
  ${recs.map((r) => `<tr>${names.map((n) => `<td class="num">${fmt(r.configuration[n], 2)}</td>`).join('')}<td><span class="chip ${r.prediction_kind === 'model_prediction' ? 'model' : r.prediction_kind === 'heuristic_score' ? 'heur' : 'search'}">${esc(r.prediction_kind.replace('_', ' '))}</span></td>
  <td class="num">${r.predicted_value != null ? `${fmt(r.predicted_value, 3)} &plusmn; ${fmt(r.prediction_std, 3)}` : '&mdash;'}</td><td class="num">${r.expected_improvement != null ? fmt(r.expected_improvement, 4) : '&mdash;'}</td>
  <td class="num">${r.predicted_feasibility_probability != null ? fmt(r.predicted_feasibility_probability, 2) : '&mdash;'}</td><td class="dim" style="max-width:380px">${esc(r.rationale)}</td></tr>`).join('')}</tbody></table></div>`;
}

/* ------------------------------------------------------------------ report */
async function viewReport(id) {
  const d = await api('GET', `/api/experiments/${id}`);
  view().innerHTML = expHeader(d, 'report') + '<div id="rep"><div class="dim">Generating report&hellip;</div></div>';
  if (!d.counts.completed) { $('#rep').innerHTML = '<div class="note">No completed runs yet.</div>'; return; }
  try {
    const r = await api('GET', `/api/experiments/${id}/report`), rep = r.report, rp = rep.reproducibility;
    $('#rep').innerHTML = recoCard(r.recommendation) + `<div class="grid g2"><div class="panel"><h2>Export</h2><div class="row"><a class="btn primary" target="_blank" href="/api/experiments/${esc(id)}/report.html">Printable report (HTML)</a><a class="btn" href="/api/experiments/${esc(id)}/report.json">Report JSON</a></div>
      <div class="row" style="margin-top:10px"><a class="btn" href="/api/experiments/${esc(id)}/export/runs.csv">Runs CSV</a><a class="btn" href="/api/experiments/${esc(id)}/export/measurements.csv">Measurements CSV</a><a class="btn" href="/api/experiments/${esc(id)}/export/effects.csv">Effects CSV</a></div>
      <p class="hint">The HTML report is self-contained: print it to PDF from your browser.</p></div>
      <div class="panel"><h2>Reproducibility</h2><table><tbody><tr><td class="dim">Report version</td><td class="mono">${esc(rep.report_version)}</td></tr><tr><td class="dim">TRIALFORGE</td><td class="mono">${esc(rp.trialforge_version)}</td></tr><tr><td class="dim">Specification hash</td><td class="mono">${esc(rp.specification_hash.slice(0, 20))}&hellip;</td></tr>
      <tr><td class="dim">Seed / design</td><td class="mono">${esc(rp.random_seed)} / ${esc(rp.design_method)}</td></tr><tr><td class="dim">Analysis</td><td class="mono">${esc(rp.analysis_algorithm)} v${esc(rp.analysis_version)}</td></tr></tbody></table></div></div>
      <div class="grid g3"><div class="kpi"><b>${rep.completed_runs}/${rep.planned_runs}</b><span>runs completed</span></div><div class="kpi ${rep.failed_runs ? 'bad' : ''}"><b>${rep.failed_runs}</b><span>failed runs</span></div><div class="kpi"><b>${rep.constraint_violations.length}</b><span>constraint violations</span></div></div>
      <div class="panel"><h2>Limitations</h2><ul class="warnlist">${rep.limitations.map((l) => `<li>${esc(l)}</li>`).join('')}</ul></div>`;
  } catch (e) { $('#rep').innerHTML = errorsBox(e); }
}
