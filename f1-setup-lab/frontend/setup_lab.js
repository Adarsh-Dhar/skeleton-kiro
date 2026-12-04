/* F1 SETUP LAB: Setup Lab views (dashboard, new experiment, experiment tabs).
   Classic script: shares one global scope with app.js, which defines esc, fmt, $, view, META, ApiError, api, toast,
   errorsBox, setNav, setLed, downsample and the router. Loaded before app.js. */
let pollTimer = null;
const poll = (fn, ms = 1000) => { clearInterval(pollTimer); pollTimer = setInterval(fn, ms); };
const statusChip = (s) => `<span class="chip ${esc(s)}">${esc(s.replaceAll('_', ' '))}</span>`;
const progress = (c, t, cls = '') => `<div class="progress ${cls}"><i style="width:${t ? (100 * c) / t : 0}%"></i></div>`;
const label = (n) => (META?.factor_labels?.[n]) || n;
const flabel = (d, n) => d.factors.find((f) => f.name === n)?.label || label(n);
const MODE_LABELS = { synthetic: 'SYNTHETIC', speed_dreams: 'SIMULATION' };
/* Fixed-header provenance of the selected experiment: a label chip, cleared before an experiment loads so the previous
   experiment's label never remains visible. */
function clearProvenance() {
  const h = $('#header-label');
  if (h) { h.hidden = true; h.textContent = ''; h.className = 'chip'; }
}
function setProvenance(d) {
  const h = $('#header-label');
  if (!h) return;
  h.textContent = d.source_label || MODE_LABELS[d.mode] || '';
  h.className = `chip ${d.mode === 'speed_dreams' ? 'speed_dreams' : 'synthetic'}`;
  h.hidden = !h.textContent;
}
const unit = (n) => (META?.factors?.[n]?.unit) || '';
const isActive = (d) => ['running', 'queued'].includes(d.status) || d.counts.running > 0 || d.counts.queued > 0 && d.status === 'running';



const TABS = [['design', 'Setup design'], ['runs', 'Run monitor'], ['analysis', 'Analysis'], ['optimise', 'Optimisation'], ['report', 'Report']];

function expHeader(d, tab) {
  setProvenance(d);
  return `<div class="row"><div><h1>${esc(d.name)}</h1><p class="sub">${esc(d.hypothesis || 'No hypothesis stated')}</p></div><div class="spacer"></div>
    <div>${statusChip(d.status)}</div></div>
    <div class="row"><div style="flex:1">${progress(d.counts.completed, d.runs_total)}</div><span class="mono dim">${d.counts.completed}/${d.runs_total} runs complete &middot; budget ${d.runs_total}/${d.run_budget}</span></div>
    <div class="tabs">${TABS.map(([k, n]) => `<a href="#/e/${esc(d.id)}/${k}" class="${k === tab ? 'on' : ''}">${n}</a>`).join('')}</div>`;
}

/* -------------------------------------------------------------- experiments */
/* Engine status panel: on the experiments list (0 clicks to see, 1 to re-check). */
function simStatusPanel() {
  const s = META?.simulator_status || {};
  const ok = s.installed;
  return `<div class="panel" id="sim-status"><div class="row"><h2 style="margin:0">Engine status</h2><div class="spacer"></div>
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
      toast('Status refreshed', true);
    } catch (e) { toast(e.message); }
    const p = $('#sim-status'); if (p) { const tmp = document.createElement('div'); tmp.innerHTML = simStatusPanel(); p.replaceWith(tmp.firstElementChild); bindSimStatus(); }
  });
}
/* ---------------------------------------------------------- setup tools */
/* Calibration, repeatability, safe-range profiles and their approval workflow (dashboard panel). */
function setupToolsPanel() {
  const cars = META?.session_options?.cars || [];
  return `<div class="panel" id="setup-tools"><div class="row"><h2 style="margin:0">Setup tools</h2><div class="spacer"></div>
    <select id="st-car" style="width:auto">${cars.map((c) => `<option>${esc(c)}</option>`).join('')}</select></div>
    <div class="row" style="margin-top:8px">
      <button class="btn small" id="st-calib">Calibrate parameters</button>
      <button class="btn small" id="st-rep">Repeatability &times;5</button>
      <button class="btn small" id="st-profile-reload">Reload safe ranges</button>
      <span class="dim" id="st-status"></span></div>
    <div id="st-out"></div>
    <div id="st-profile"></div></div>`;
}
function calibrationStepsTable(s) {
  const rows = (s.steps || []).map((st) => {
    const what = st.kind === 'baseline' ? 'stock baseline'
      : st.kind === 'repeat' ? 'repeat'
      : `${esc(label(st.parameter || ''))} ${st.bound === 'low' ? 'low' : 'high'}`;
    const val = st.parameter && st.configuration ? fmt(st.configuration[st.parameter], 3) : '';
    return `<tr><td class="mono dim">${esc(st.run_id)}</td><td>${what}</td><td class="num">${val}</td>
      <td>${statusChip(st.status || 'queued')}</td>
      <td class="num">${st.best_lap_time != null ? fmt(st.best_lap_time, 3) + ' s' : ''}</td>
      <td class="num">${(st.lap_times || []).length ? st.lap_times.length + ' lap(s)' : ''}</td>
      <td class="dim">${st.error ? esc(String(st.error).slice(0, 80)) : ''}</td></tr>`;
  }).join('');
  return `<div style="overflow:auto;max-height:320px"><table><thead><tr><th>Run</th><th>Step</th><th class="num">Value</th><th>Status</th><th class="num">Best lap</th><th class="num">Laps</th><th>Error</th></tr></thead><tbody>${rows}</tbody></table></div>`;
}
function proposalTable(p) {
  const params = Object.entries(p.parameters || {});
  if (!params.length) return '<p class="hint">No calibrated parameters to propose.</p>';
  return `<h3 style="margin:14px 0 4px">Proposed safe ranges <span class="dim">— review each bound, then save as the car's profile</span></h3>
  <div style="overflow:auto"><table><thead><tr><th>Parameter</th><th class="num">Tested low &rarr; high</th><th class="num">Low &Delta;</th><th class="num">High &Delta;</th><th class="num">Safe min</th><th class="num">Safe max</th><th>Unit</th><th>Use</th></tr></thead><tbody>
  ${params.map(([name, v]) => `<tr>
    <td>${esc(label(name))}<div class="dim mono">${esc(name)}</div></td>
    <td class="num">${v.tested_low != null ? fmt(v.tested_low, 3) : '&mdash;'} &rarr; ${v.tested_high != null ? fmt(v.tested_high, 3) : '&mdash;'}</td>
    <td class="num ${v.low_delta != null && v.low_delta > 0.5 ? 'badc' : ''}">${v.low_delta != null ? (v.low_delta > 0 ? '+' : '') + fmt(v.low_delta, 3) + ' s' : '&mdash;'}</td>
    <td class="num ${v.high_delta != null && v.high_delta > 0.5 ? 'badc' : ''}">${v.high_delta != null ? (v.high_delta > 0 ? '+' : '') + fmt(v.high_delta, 3) + ' s' : '&mdash;'}</td>
    <td class="num"><input type="number" step="any" class="st-bound" data-p="${esc(name)}" data-k="safe_min" value="${v.safe_min ?? ''}" ${v.safe_min == null ? 'disabled' : ''} style="width:90px"></td>
    <td class="num"><input type="number" step="any" class="st-bound" data-p="${esc(name)}" data-k="safe_max" value="${v.safe_max ?? ''}" ${v.safe_max == null ? 'disabled' : ''} style="width:90px"></td>
    <td class="mono dim">${esc(v.unit || '')}</td>
    <td><input type="checkbox" class="st-use" data-p="${esc(name)}" ${v.proposed ? 'checked' : 'disabled'}></td></tr>`).join('')}
  </tbody></table></div>
  <div class="row" style="margin-top:8px"><button class="btn small primary" id="st-save-profile">Save safe ranges</button>
  <span class="dim">&Delta; = best lap at that bound minus the stock baseline${p.baseline_lap_time != null ? ` (${fmt(p.baseline_lap_time, 3)} s)` : ''}. Only parameters with two completed bounds (or one bound plus stock) get a proposal.</span></div>`;
}
function profileTable(view) {
  const params = Object.entries(view.parameters || {});
  if (!params.length) return '<p class="hint">This car has no adjustable setup parameters.</p>';
  const profiled = params.filter(([, v]) => v.profiled).length;
  return `<h3 style="margin:14px 0 4px">Safe ranges for ${esc(view.car_id)} <span class="dim">— ${profiled}/${params.length} parameter(s) profiled${view.profile_exists ? '' : '; no profile saved yet, experiments use the full simulator ranges'}</span></h3>
  <div style="overflow:auto;max-height:280px"><table><thead><tr><th>Parameter</th><th class="num">Simulator range</th><th class="num">Safe range</th><th>Unit</th><th>Status</th></tr></thead><tbody>
  ${params.map(([name, v]) => `<tr><td>${esc(v.label || label(name))}<div class="dim mono">${esc(name)}</div></td>
    <td class="num">${fmt(v.sim_low, 3)} &ndash; ${fmt(v.sim_high, 3)}</td>
    <td class="num">${v.profiled ? `${fmt(v.safe_low, 3)} &ndash; ${fmt(v.safe_max, 3)}` : '<span class="dim">full range</span>'}</td>
    <td class="mono dim">${esc(v.unit || '')}</td>
    <td>${v.profiled ? '<span class="chip completed">profiled</span>' : '<span class="chip cancelled">unprofiled</span>'}</td></tr>`).join('')}
  </tbody></table></div>`;
}
async function loadStProfile() {
  const car = $('#st-car')?.value, el = $('#st-profile');
  if (!car || !el) return;
  try { el.innerHTML = profileTable(await api('GET', `/api/meta/setup-profiles/${encodeURIComponent(car)}`)); }
  catch (e) { el.innerHTML = `<p class="hint">Could not load safe ranges: ${esc(e.message)}</p>`; }
}
function bindSetupTools() {
  const car = () => $('#st-car')?.value;
  let stPoll = null;
  const stopPoll = () => { if (stPoll) { clearInterval(stPoll); stPoll = null; } };
  const showJob = async (path, kind) => {
    try {
      const s = await api('GET', path);
      const st = $('#st-status'); if (st) st.textContent = `${s.status}${s.current ? ` (${s.current})` : ''}`;
      const done = s.status !== 'running';
      let html = '';
      if (s.steps && s.steps.length) html += calibrationStepsTable(s);
      if (done && s.stats) {
        const t = s.stats;
        html += `<p class="hint">${esc(s.kind || kind || 'job')}: mean ${fmt(t.mean_lap_time, 3)} s, std ${fmt(t.std_lap_time, 3)} s, CV ${t.cv != null ? (100 * t.cv).toFixed(2) + '%' : '—'}, range ${fmt(t.min_lap_time, 3)}–${fmt(t.max_lap_time, 3)} s over ${t.runs} runs</p>`;
      }
      if (done && kind === 'calibration' && s.status === 'done') {
        try { html += proposalTable(await api('GET', `${path}/proposal`)); bindProposalSave(); }
        catch (e) { html += `<p class="hint">No proposal: ${esc(e.message)}</p>`; }
      }
      const out = $('#st-out'); if (out) out.innerHTML = html;
      if (done) { stopPoll(); if (kind === 'calibration') loadStProfile(); }
      else stPoll = setInterval(() => showJob(path, kind).catch(() => {}), 2000);
    } catch (e) { stopPoll(); const st = $('#st-status'); if (st) st.textContent = e.message; }
  };
  const startJob = async (path, body, kind) => {
    stopPoll();
    try {
      const r = await api('POST', path, body);
      toast(kind === 'calibration' ? 'Calibration started' : 'Repeatability check started', true);
      showJob(`${path}/${r.job_id}`, kind);
    } catch (e) { toast(e.message); }
  };
  const bindProposalSave = () => {
    $('#st-save-profile')?.addEventListener('click', async () => {
      const parameters = {};
      document.querySelectorAll('#st-out .st-use:checked').forEach((cb) => {
        const p = cb.dataset.p;
        const lo = document.querySelector(`.st-bound[data-p="${CSS.escape(p)}"][data-k="safe_min"]`)?.value;
        const hi = document.querySelector(`.st-bound[data-p="${CSS.escape(p)}"][data-k="safe_max"]`)?.value;
        if (lo !== '' && hi !== '') parameters[p] = { safe_min: parseFloat(lo), safe_max: parseFloat(hi) };
      });
      const names = Object.keys(parameters);
      if (!names.length) { toast('Tick at least one parameter with both bounds filled'); return; }
      try {
        await api('PUT', `/api/meta/setup-profiles/${encodeURIComponent(car())}`, { parameters });
        toast(`Safe ranges saved for ${names.length} parameter(s)`, true);
        loadStProfile();
      } catch (e) { toast(e.message); }
    });
  };
  $('#st-car')?.addEventListener('change', () => { stopPoll(); $('#st-out').innerHTML = ''; loadStProfile(); });
  $('#st-profile-reload')?.addEventListener('click', loadStProfile);
  $('#st-calib')?.addEventListener('click', async () => {
    const so = META.session_options || {};
    await startJob('/api/meta/setup-calibration',
      { car: car(), track: (so.tracks || [])[0], ai_driver: (so.ai_drivers || [])[0], session_type: 'practice', laps: 3 }, 'calibration');
  });
  $('#st-rep')?.addEventListener('click', async () => {
    const so = META.session_options || {};
    await startJob('/api/meta/repeatability',
      { car: car(), track: (so.tracks || [])[0], ai_driver: (so.ai_drivers || [])[0], session_type: 'practice', laps: 3, runs: 5 }, 'repeatability');
  });
  loadStProfile();
}
/* --------------------------------------------------------------- dashboard */
async function deleteExperiment(id, name, refresh) {
  if (!confirm(`Delete "${name}" and all of its runs? This cannot be undone.`)) return;
  try { await api('DELETE', `/api/experiments/${id}`); toast('Experiment deleted', true); await refresh(); }
  catch (e) { toast(e.message); }
}
async function viewDashboard() {
  const draw = async () => {
    const list = await api('GET', '/api/experiments');
    if (!$('#dash')) return;
    setLedForList(list);
    $('#dash').innerHTML = list.length ? `<table><thead><tr><th>Experiment</th><th>Status</th><th>Progress</th><th>Design</th><th class="num">Best feasible lap</th><th class="num">Stability</th><th>Created</th><th></th></tr></thead><tbody>
      ${list.map((e) => `<tr class="clickable" data-id="${esc(e.id)}"><td><b>${esc(e.name)}</b><div class="dim mono">${esc(e.id)}</div></td><td>${statusChip(e.status)}</td>
      <td style="min-width:150px">${progress(e.counts.completed, e.runs_total, 'sm')}<span class="dim mono">${e.counts.completed}/${e.runs_total}${e.counts.failed ? ` &middot; <span class="badc">${e.counts.failed} failed</span>` : ''}</span></td>
      <td>${esc(e.design_method.replaceAll('_', ' '))}</td><td class="num">${e.best ? fmt(e.best.lap_time, 3) + ' s' : '&mdash;'}</td><td class="num">${e.best && e.best.stability != null ? fmt(e.best.stability, 1) : '&mdash;'}</td>
      <td class="dim mono">${esc(e.created_at.slice(0, 16).replace('T', ' '))}</td>
      <td class="row" style="gap:6px"><a class="btn small" href="#/e/${esc(e.id)}/design">Open</a><button class="btn small btn-del" data-del="${esc(e.id)}" data-name="${esc(e.name)}" title="Delete experiment" aria-label="Delete ${esc(e.name)}">&#10005;</button></td></tr>`).join('')}</tbody></table>`
      : `<div class="empty"><h2>No experiments yet</h2><p>Design a screening experiment in the setup lab, find the setup factors that matter and let the optimiser refine them.</p>
      <p><button class="btn primary" id="demo">Create demo experiment</button> &nbsp; <a class="btn" href="#/new">Configure my own</a></p></div>`;
    document.querySelectorAll('#dash tr[data-id]').forEach((tr) => tr.addEventListener('click', (ev) => { if (!ev.target.closest('a,button')) location.hash = `#/e/${tr.dataset.id}/design`; }));
    document.querySelectorAll('#dash [data-del]').forEach((b) => b.addEventListener('click', (ev) => { ev.stopPropagation(); deleteExperiment(b.dataset.del, b.dataset.name, draw); }));
    $('#demo')?.addEventListener('click', async () => {
      try {
        const so = META.session_options || {};
        const body = { name: 'Setup screening (demo)', hypothesis: 'Find the car setup parameters that matter most for lap time.', mode: 'speed_dreams',
          car: (so.cars || [])[0], track: (so.tracks || [])[0], ai_driver: (so.ai_drivers || [])[0], session_type: (so.session_types || [])[0] || 'practice', laps: 3,
          design: { method: 'full_factorial', replicates: 2, run_budget: 40, seed: 1 } };
        const d = await api('POST', '/api/experiments', body); location.hash = `#/e/${d.id}/design`;
      } catch (e) { toast(e.message); }
    });
    return list;
  };
  view().innerHTML = `<div class="row"><div><h1>Dashboard</h1><p class="sub">Setup experiments</p></div><div class="spacer"></div><a class="btn primary" href="#/new">Create new experiment</a></div><div class="panel" id="dash">Loading&hellip;</div>${simStatusPanel()}${setupToolsPanel()}`;
  bindSimStatus(); bindSetupTools();
  const first = await draw();
  poll(async () => { try { const l = await draw(); if (!l.some((e) => ['running', 'queued'].includes(e.status))) clearInterval(pollTimer); } catch (_) {} }, 2000);
  return first;
}
/* ----------------------------------------------------------- new experiment */
const SD_UNIT_LABELS = { PSI: 'psi', 'kN/m': 'kN/m', deg: 'deg', kg: 'kg', mm: 'mm', m: 'm', m2: 'm²', none: '' };
function sdUnit(u) { return SD_UNIT_LABELS[u] ?? u; }
async function viewNew() {
  setLed('ok', 'online');
  const fdef = META.default_factors || {};
  const modes = META.modes || [{ id: 'speed_dreams', label: 'Engine', available: false, reason: 'not checked yet' }];
  const sdMode = modes.find((m) => m.id === 'speed_dreams');
  const sdAvailable = !!(sdMode && sdMode.available);
  const so = META.session_options || { cars: [], tracks: [], ai_drivers: [], session_types: [] };
  const sim = META.simulator_status || {};
  const defaultMode = 'speed_dreams';
  const optList = (id, items, label0) => `<select id="${id}">${label0 ? `<option value="">${esc(label0)}</option>` : ''}${items.map((x) => `<option value="${esc(x)}">${esc(x)}</option>`).join('')}</select>`;
  view().innerHTML = `<div class="page-head"><div><h1>Create experiment</h1></div><a class="btn" href="#/">Back to experiments</a></div>
  <p class="sub">Define the setup variables, the objective and the design, then generate it.</p><div id="err"></div>
  <form id="f" class="grid g21"><div>
    <div class="panel"><h2>1 &middot; Experiment</h2><div class="field"><label for="name">Name</label><input id="name" value="Wing & suspension screening" maxlength="80"></div>
      <div class="field"><label for="hyp">Hypothesis</label><textarea id="hyp" style="min-height:60px">A rearward aero balance improves lap time while keeping the car stable.</textarea></div>
      <div id="sd-status" class="hint"></div></div>
    <div class="panel" id="sd-session" hidden><h2>2 &middot; Session</h2>
      <div class="grid g2">
        <div class="field"><label for="car">Car</label>${optList('car', so.cars, 'Select a car')}</div>
        <div class="field"><label for="track">Track</label>${optList('track', so.tracks, 'Select a track')}</div>
        <div class="field"><label for="aidriver">AI driver</label>${optList('aidriver', so.ai_drivers, 'Select an AI driver')}</div>
        <div class="field"><label for="slaps">Laps</label><input id="slaps" type="number" min="1" max="100" value="5"></div></div>
      <p class="hint">Practice sessions only. Lists come from the installation ${esc(sim.version || '')} at <span class="mono">${esc(sim.executable_path || '')}</span>.</p></div>
    <div class="panel" id="sd-factors" hidden><h2>3 &middot; Car setup parameters</h2><div id="sd-carinfo" class="dim">Select a car to list its adjustable parameters.</div>
      <table id="sd-mapped" hidden><thead><tr><th>Factor</th><th>Setup parameter</th><th class="num">Minimum</th><th class="num">Maximum</th><th>Unit</th></tr></thead><tbody></tbody></table>
      <div id="sd-extra-wrap" hidden><div class="row"><h3 style="margin:14px 0 0">Optional discovered parameters</h3><label class="check" style="margin:0"><input type="checkbox" id="sd-extra-all"> Select all</label></div><p class="hint">Tick to add a parameter as an extra experiment factor (its full car range is used).</p><div id="sd-extra"></div></div></div>
    <div class="panel" id="sd-objective" hidden><h2>4 &middot; Objective</h2><div class="field"><label>Objective</label><input value="Minimise lap time" disabled></div>
      <p class="hint">Runs report lap time and top speed only; there is no stability score or tyre-degradation measurement, so no constraint is applied.</p></div>
  </div><div>
    <div class="panel"><h2>5 &middot; Design</h2><div class="field"><label for="method">Method</label><select id="method">${META.methods.map((m) => `<option value="${m.id}">${esc(m.id.replaceAll('_', ' '))}</option>`).join('')}</select><div class="hint" id="mdesc"></div></div>
      <div class="grid g2"><div class="field"><label for="reps">Replicates</label><input id="reps" type="number" min="1" max="10" value="2"></div><div class="field"><label for="cp">Centre points</label><input id="cp" type="number" min="0" max="10" value="2"></div>
      <div class="field"><label for="nruns">Runs (random design only)</label><input id="nruns" type="number" min="3" max="200" value="16"></div><div class="field"><label for="budget">Run budget</label><input id="budget" type="number" min="1" value="40"></div>
      <div class="field"><label for="seed">Random seed</label><input id="seed" type="number" min="0" value="1"></div></div><p class="hint" id="duse"></p><p class="hint" id="sd-estimate" hidden></p></div>
    <div class="panel" id="sd-sim" hidden><h2>6 &middot; Execution</h2><div class="field"><label for="retries2">Retries on failure</label><input id="retries2" type="number" min="0" max="5" value="1"></div>
      <p class="hint">Each run launches one session; runs execute at most 2 at a time. The per-run and total time limits come from the measured session duration.</p></div>
    <div class="row"><button class="btn" type="button" id="audit-btn">Validate</button>
    <button class="btn primary" type="submit" style="flex:1;padding:12px">Generate design</button></div>
    <div class="panel" id="audit-panel" hidden></div></div></form>`;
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
  const statusLine = $('#sd-status');
  const carCache = {};
  const syncExtraAll = () => {
    const boxes = [...document.querySelectorAll('#sd-extra [data-extra]')];
    const checked = boxes.filter((box) => box.checked).length;
    const all = $('#sd-extra-all');
    all.checked = boxes.length > 0 && checked === boxes.length;
    all.indeterminate = checked > 0 && checked < boxes.length;
  };
  $('#sd-extra').addEventListener('change', (ev) => { if (ev.target.matches('[data-extra]')) syncExtraAll(); });
  $('#sd-extra-all').addEventListener('change', () => {
    document.querySelectorAll('#sd-extra [data-extra]').forEach((box) => { box.checked = $('#sd-extra-all').checked; });
    $('#sd-extra-all').indeterminate = false;
  });
  const clearExtraParameters = () => { $('#sd-extra').innerHTML = ''; syncExtraAll(); };
  const paintEstimate = async () => {
    const el = $('#sd-estimate'); if (!el) return;
    const laps = Math.max(1, Math.min(100, parseInt($('#slaps').value, 10) || 1));
    const budget = Math.max(1, parseInt($('#budget').value, 10) || 1);
    try {
      const est = await api('GET', `/api/meta/run-estimate?laps=${laps}&run_budget=${budget}`);
      $('#budget').max = est.run_budget_max;
      el.hidden = false;
      el.textContent = `At most ${est.run_budget_max} runs fit the ${Math.round(est.max_experiment_seconds / 60)}-minute experiment limit (${est.per_run_seconds} s per run of ${laps} lap(s)); this design estimates ${est.estimated_minutes} minute(s) of run time.`;
      if (budget > est.run_budget_max) $('#budget').setCustomValidity(`run budget above the maximum of ${est.run_budget_max}`);
      else $('#budget').setCustomValidity('');
    } catch (_) { el.hidden = true; }
  };
  const paintCarFactors = async () => {
    const car = $('#car').value, info = $('#sd-carinfo'), tbl = $('#sd-mapped tbody'), wrap = $('#sd-extra-wrap');
    if (!car) { info.textContent = 'Select a car to list its adjustable parameters.'; tbl.parentElement.hidden = true; wrap.hidden = true; clearExtraParameters(); return; }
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
      syncExtraAll();
    } catch (e) { info.textContent = `Could not read the car's setup file: ${e.message}`; tbl.parentElement.hidden = true; wrap.hidden = true; clearExtraParameters(); }
  };
  const applyMode = () => {
    // The engine is the only simulation source: its panels are always the ones shown.
    $('#sd-session').hidden = false; $('#sd-factors').hidden = false; $('#sd-objective').hidden = false;
    $('#sd-sim').hidden = false;
    paintCarFactors(); paintEstimate();
    if (sdMode && !sdMode.available) {
      const reason = (sdMode.reason || 'unavailable').slice(0, 200);
      statusLine.innerHTML = `<span class="badc">Engine is unavailable: ${esc(reason)}.</span> See <span class="mono">${esc(sim.install_instructions || 'f1-setup-lab/README.md')}</span> for installation.`;
    } else {
      statusLine.textContent = '';
    }
  };
  $('#car').addEventListener('change', paintCarFactors);
  ['slaps', 'budget'].forEach((id) => $(`#${id}`).addEventListener('input', paintEstimate));
  applyMode();
  /* Pre-creation audit: POST /api/experiments/validate reports every issue without creating anything.
     Generate design runs the same audit first and refuses to create when it fails (the server enforces
     the same gate on POST /api/experiments). */
  const auditReportHtml = (r) => {
    const lvlChip = { error: 'failed', warning: 'queued', info: '' };
    const rows = (r.checks || []).map((c) => `<tr><td><span class="chip ${lvlChip[c.level] || ''}">${esc(c.level)}</span></td>
      <td class="mono dim">${esc(c.field || '')}</td>
      <td>${esc(c.message)}${c.suggestion ? `<div class="hint">${esc(c.suggestion)}</div>` : ''}</td></tr>`).join('');
    const smoke = r.smoke_test ? `<p class="hint">Smoke test: ${r.smoke_test.ran
      ? (r.smoke_test.completed_lap ? `completed ${r.smoke_test.laps} lap(s) with the stock setup` : `failed — ${esc(String(r.smoke_test.error || '').slice(0, 200))}`)
      : `skipped — ${esc(r.smoke_test.reason || '')}`}</p>` : '';
    return `<div class="row"><h2 style="margin:0">Pre-experiment audit</h2><div class="spacer"></div>
      <span class="chip ${r.status === 'fail' ? 'failed' : r.status === 'warn' ? 'queued' : 'completed'}">${esc(r.status)}</span></div>
      ${r.design ? `<p class="hint">Design: ${esc(r.design.method)} &middot; ${r.design.runs_planned} planned run(s) &middot; about ${r.design.estimated_minutes} minute(s)</p>` : ''}
      <div style="overflow:auto;max-height:280px"><table><tbody>${rows}</tbody></table></div>${smoke}
      <p class="hint">${r.summary.errors} error(s), ${r.summary.warnings} warning(s), ${r.summary.infos} note(s). The audit creates nothing and consumes no run budget.</p>`;
  };
  const showAudit = (r) => {
    const p = $('#audit-panel'); if (!p) return;
    p.hidden = false; p.innerHTML = auditReportHtml(r);
    p.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  };
  const collectBody = () => {
    const body = { name: $('#name').value, hypothesis: $('#hyp').value, mode: 'speed_dreams',
      design: { method: $('#method').value, replicates: +$('#reps').value, center_points: +$('#cp').value, n_runs: +$('#nruns').value, run_budget: +$('#budget').value, seed: +$('#seed').value },
      simulator: { max_retries: +$('#retries2').value },
      car: $('#car').value, track: $('#track').value, ai_driver: $('#aidriver').value,
      session_type: 'practice', laps: +$('#slaps').value,
      extra_parameters: [...document.querySelectorAll('[data-extra]:checked')].map((c) => c.dataset.extra) };
    const sessionKey = { car: 'car', track: 'track', aidriver: 'ai_driver' };
    const missing = [['car', 'a car'], ['track', 'a track'], ['aidriver', 'an AI driver']]
      .filter(([id]) => !body[sessionKey[id]]);
    if (missing.length) { $('#err').innerHTML = errorsBox(new ApiError(422, missing.map(([id, what]) => ({ field: id, message: `select ${what} from the installation` })))); window.scrollTo(0, 0); return null; }
    const emptyLists = [['cars', 'cars'], ['tracks', 'tracks'], ['ai_drivers', 'AI drivers']].filter(([k]) => !(META.session_options?.[k] || []).length);
    if (emptyLists.length) { $('#err').innerHTML = errorsBox(new ApiError(422, [{ field: 'session', message: `the installation lists no ${emptyLists.map(([, l]) => l).join(', ')}; check the installation` }])); window.scrollTo(0, 0); return null; }
    if (!(META.session_options?.session_types || []).includes('practice')) {
      $('#err').innerHTML = errorsBox(new ApiError(422, [{ field: 'session', message: 'the installation has no practice session template; check the installation' }])); window.scrollTo(0, 0); return null;
    }
    return body;
  };
  $('#audit-btn').addEventListener('click', async () => {
    const body = collectBody(); if (!body) return;
    try { showAudit(await api('POST', '/api/experiments/validate', body)); }
    catch (e) { $('#err').innerHTML = errorsBox(e); window.scrollTo(0, 0); }
  });
  $('#f').addEventListener('submit', async (ev) => {
    ev.preventDefault();
    if (!sdAvailable) {
      $('#err').innerHTML = errorsBox(new ApiError(422, [{ field: 'simulator', message: `Engine is unavailable: ${(sdMode && sdMode.reason) || 'not installed'}. See ${sim.install_instructions || 'f1-setup-lab/README.md'} for installation instructions.` }]));
      window.scrollTo(0, 0); return;
    }
    const body = collectBody(); if (!body) return;
    try {
      const audit = await api('POST', '/api/experiments/validate', body);
      showAudit(audit);
      if (audit.status === 'fail') { window.scrollTo(0, 0); return; }
      const d = await api('POST', '/api/experiments', body); toast('Design generated', true); location.hash = `#/e/${d.id}/design`;
    } catch (e) { $('#err').innerHTML = errorsBox(e); window.scrollTo(0, 0); }
  });
}

/* ------------------------------------------------------------------ design */
let srcFilter = 'all';  // shared run-source filter for the design setups table and the run monitor
const isExtRun = (r) => r.is_extension || r.source === 'run_extra' || r.source === 'response_surface_augmentation';
const codedChip = (v) => (v === undefined || v === null ? '' : `<span class="coded ${v < -0.01 ? 'm1' : v > 0.01 ? 'p1' : 'z'}">${v > 0 ? '+' : ''}${fmt(v, Math.abs(v) % 1 ? 2 : 0)}</span>`);
async function viewDesign(id) {
  const d = await api('GET', `/api/experiments/${id}`);
  setLedFor(d);
  const g = d.design, names = d.factors.map((f) => f.name);
  const letters = g.factor_letters || {}, byLetter = Object.fromEntries(Object.entries(letters).map(([n, l]) => [l, n]));
  const alias = g.alias_structure ? Object.entries(g.alias_structure).map(([e, al]) => `<tr><td class="mono">${[...e].map((c) => esc(byLetter[c] || c)).join(' &times; ')}</td><td class="mono dim">${al.map((a) => [...a].map((c) => esc(byLetter[c] || c)).join(' &times; ')).join(' &nbsp;=&nbsp; ')}</td></tr>`).join('') : '';
  view().innerHTML = expHeader(d, 'design') + `<div class="kpis">
    <div class="kpi"><b>${esc(g.method.replaceAll('_', ' '))}</b><span>design</span></div>
    <div class="kpi"><b>${g.k !== undefined && g.p !== undefined ? `2<sup>${g.k}${g.p ? '-' + g.p : ''}</sup>` : g.runs_planned}</b><span>${g.p ? 'fractional design' : 'design size'}</span></div>
    <div class="kpi"><b>${g.runs_planned}</b><span>planned runs</span></div><div class="kpi"><b>${g.resolution ? 'Res ' + ['', '', '', 'III', 'IV', 'V', 'VI'][g.resolution] : 'full'}</b><span>resolution</span></div>
    <div class="kpi"><b>${esc(g.seed)}</b><span>seed (reproducible)</span></div></div>
    ${g.defining_relation?.length ? `<div class="note info">Main effects are aliased with higher-order interactions; two-factor interactions are aliased in pairs (see the alias table).</div>` : ''}
    ${(g.limitations || []).map((l) => `<div class="note">${esc(l.replace('see alias_structure', 'see the alias table'))}</div>`).join('')}
    <div class="grid g21"><div class="panel"><h2>Generated setups (run order is randomised)</h2><div id="setups-scroll" style="overflow:auto"><table><thead><tr><th>#</th>${names.map((n) => `<th>${esc(flabel(d, n))}</th>`).join('')}<th>Replicate</th><th>Point</th></tr></thead><tbody>
      ${d.runs.filter((r) => srcFilter === 'all' || (srcFilter === 'extra' ? isExtRun(r) : !isExtRun(r))).map((r) => `<tr><td class="mono">${r.order + 1}</td>${names.map((n) => `<td class="num">${fmt(r.configuration[n], 2)} ${codedChip(r.coded[n])}</td>`).join('')}<td class="mono">${r.replicate + 1}</td><td class="dim">${esc(r.point_kind || (r.iteration ? 'optimiser ' + r.iteration : 'design'))}</td></tr>`).join('')}</tbody></table></div></div>
    <div id="design-side"><div class="panel"><h2>Design details</h2><table><tbody><tr><td class="dim">Randomisation</td><td>${esc(g.randomization || '')}</td></tr><tr><td class="dim">Control setup</td><td class="mono">${names.map((n) => esc(n) + '=' + fmt(g.control[n], 2)).join('<br>')}</td></tr>
      <tr><td class="dim">Constraint</td><td>${d.min_stability != null ? `stability &ge; ${esc(d.min_stability)}` : 'none (runs report lap time and top speed only)'}</td></tr><tr><td class="dim">Budget</td><td>${d.run_budget} runs</td></tr></tbody></table>
      <p class="hint">Coded levels: <span class="coded m1">-1</span> low end of range, <span class="coded p1">+1</span> high end, <span class="coded z">0</span> centre.</p></div>
      ${alias ? `<div class="panel"><h2>Alias structure</h2><table><tbody>${alias}</tbody></table></div>` : ''}</div></div>
    <div class="row"><button class="btn primary" id="go" ${d.counts.queued ? '' : 'disabled'}>Run ${d.counts.queued} queued setups</button><span class="dim">Runs execute as sessions.</span></div>`;
  $('#go').addEventListener('click', async () => {
    setLed('run', 'starting');
    try { await api('POST', `/api/experiments/${id}/execute`); location.hash = `#/e/${id}/runs`; }
    catch (e) { toast(e.message); setLedFor(d); }
  });
  /* Match the setups table's height to the right column (Design details + Alias structure): the scroll area gets
     exactly the side column's content height minus the panel chrome, so both grid columns end up the same height. */
  const side = $('#design-side');
  const fitSetups = () => {
    const wrap = $('#setups-scroll');
    if (!wrap || !side.isConnected) { fitObs.disconnect(); return; }
    const chrome = wrap.closest('.panel').offsetHeight - wrap.offsetHeight;
    const sideH = [...side.children].reduce((h, c) => h + c.offsetHeight + parseFloat(getComputedStyle(c).marginBottom || 0), 0);
    wrap.style.height = `${Math.max(96, sideH - chrome)}px`;
  };
  const fitObs = new ResizeObserver(fitSetups);
  if (side) [...side.children, side].forEach((el) => fitObs.observe(el));
  fitSetups();
}

/* ------------------------------------------------------------- run monitor */
/* Runs report lap time and top speed only; their result files contain no stability measurement. */
const secondMetric = () => 'top_speed';
const secondLabel = () => 'top speed (km/h)';
const secondShort = () => 'Top speed';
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
    <div class="legend"><span>${d.mode === 'speed_dreams' ? 'Top speed is reported, not a stability score' : 'shaded area = infeasible region'}</span></div></div></div>`;
}
const sourceChip = (r) => r.source === 'response_surface_augmentation' ? `<span class="chip heur" title="curvature augmentation, extension ${esc(r.extension_id || '')}">curv ${r.iteration || ''}</span>`
  : r.source === 'run_extra' ? `<span class="chip model" title="random augmentation, extension ${esc(r.extension_id || '')}">extra ${r.iteration || ''}</span>`
  : r.iteration ? `<span class="chip model">opt ${r.iteration}</span>` : '<span class="dim">original</span>';
async function viewRuns(id) {
  view().innerHTML = '<div id="runs-root"></div>';
  let open = null;
  let recRunning = false;
  let recMissing = false;
  let pendingAction = null;
  let statusFilter = 'all';
  srcFilter = 'all';
  const REC_LABEL = { completed: 'recovered', completed_with_infeasible_runs: 'recovered (infeasible runs kept)', partial: 'partially recovered', paused: 'paused', budget_exhausted: 'budget exhausted', cancelled: 'cancelled', failed: 'failed', interrupted: 'interrupted', running: 'recovering' };
  const recoveryCard = (rs) => {
    if (!rs) return '';
    const acts = (rs.actions || []).slice(-8).reverse().map((a) =>
      `<tr><td class="mono dim">${esc(a.run_id)}</td><td>${esc((a.failure_class || '').replaceAll('_', ' '))}</td><td>${esc(a.action.replaceAll('_', ' '))}</td><td class="dim">${a.attempts != null ? 'tries ' + a.attempts : ''}</td></tr>`).join('');
    const sum = rs.summary ? Object.entries(rs.summary).filter(([, v]) => v > 0).map(([k, v]) => `${v} ${k}`).join(' · ') : '';
    return `<div class="panel" id="rec-card"><div class="row"><div><span class="dim">Auto-recovery</span>
      <h2 style="margin:2px 0">${esc(REC_LABEL[rs.status] || rs.status)}</h2></div><span class="spacer"></span>
      ${rs.status === 'running' ? '<button class="btn small" id="rec-cancel">Cancel recovery</button>' : ''}</div>
      ${rs.error ? `<div class="note">${esc(rs.error)}</div>` : ''}
      ${sum ? `<p class="hint">Runs now: ${esc(sum)}</p>` : ''}
      ${rs.recovery_budget ? `<p class="hint">Approved recovery budget: ${rs.recovery_budget} extra run slot(s)${rs.recovery_replacements ? ` · ${rs.recovery_replacements} used` : ''}</p>` : ''}
      ${acts ? `<details><summary class="dim">Last actions</summary><table><thead><tr><th>Run</th><th>Failure</th><th>Action</th><th></th></tr></thead><tbody>${acts}</tbody></table></details>` : ''}
      ${['partial', 'paused', 'budget_exhausted', 'failed', 'interrupted'].includes(rs.status) ? '<p class="hint">Unresolved failures remain — inspect run diagnostics before restarting recovery.</p>' : ''}
      ${rs.finished_at ? `<p class="hint dim">Finished ${esc(rs.finished_at.slice(0, 19).replace('T', ' '))}</p>` : ''}</div>`;
  };
  const draw = async () => {
    let d;
    try { d = await api('GET', `/api/experiments/${id}`); }
    catch (e) {
      if (e instanceof ApiError && e.status === 404) {
        clearInterval(pollTimer);
        toast(`Experiment ${id} not found`);
        location.replace('#/');
        return null;
      }
      throw e;
    }
    setLedFor(d, { recovery: recRunning, action: pendingAction });
    const root = $('#runs-root'); if (!root) return d;
    const names = d.factors.map((f) => f.name), c = d.counts, active = c.running + c.queued > 0 && d.status !== 'created';
    const visibleRuns = d.runs.filter((r) => (statusFilter === 'all' || r.status === statusFilter)
      && (srcFilter === 'all' || (srcFilter === 'extra' ? isExtRun(r) : !isExtRun(r))));
    root.innerHTML = expHeader(d, 'runs') + `<div class="kpis"><div class="kpi"><b>${c.completed}</b><span>completed</span></div><div class="kpi"><b>${c.running}</b><span>running</span></div><div class="kpi"><b>${c.queued}</b><span>queued</span></div>
      <div class="kpi ${c.failed ? 'bad' : ''}"><b>${c.failed}</b><span>failed</span></div><div class="kpi good"><b>${d.best ? fmt(d.best.lap_time, 3) : '&mdash;'}</b><span>best feasible lap (s)</span></div></div>
      <div class="row" style="margin-bottom:12px"><button class="btn primary" id="run" ${pendingAction || !(c.queued && !c.running) ? 'disabled' : ''}>${pendingAction === 'run' ? 'Starting…' : 'Run queued'}</button><button class="btn" id="cancel" ${c.queued || c.running ? '' : 'disabled'} title="Cancel all queued and running runs">Cancel</button>
      <button class="btn" id="retry" ${pendingAction || c.running || !c.failed ? 'disabled' : ''}>${pendingAction === 'retry' ? 'Retrying…' : 'Retry ' + c.failed + ' failed'}</button><button class="btn" id="recover" ${pendingAction || !(c.failed && !recRunning) ? 'disabled' : ''} title="Retry transient failures, replace infeasible setups, pause on unexplained faults">Auto-recover</button>
      <label class="dim" for="rec-budget" title="Extra run slots approved for replacements, on top of the experiment budget">+recovery runs</label> <input id="rec-budget" type="number" min="0" max="100" value="0" style="width:64px" ${pendingAction || !(c.failed && !recRunning) ? 'disabled' : ''}>
      <span class="spacer"></span><label class="dim" for="srcf">Show</label> <select id="srcf" style="width:auto"><option value="all" ${srcFilter === 'all' ? 'selected' : ''}>all runs</option><option value="original" ${srcFilter === 'original' ? 'selected' : ''}>original design + optimiser</option><option value="extra" ${srcFilter === 'extra' ? 'selected' : ''}>Augmentation runs only (${d.extra_runs || 0})</option></select>
      <label class="dim" for="stf">Status</label> <select id="stf" style="width:auto"><option value="all" ${statusFilter === 'all' ? 'selected' : ''}>all</option>${['completed', 'running', 'queued', 'failed', 'cancelled'].map((s) => `<option value="${s}" ${statusFilter === s ? 'selected' : ''}>${s}</option>`).join('')}</select> <a class="btn" href="/api/experiments/${esc(id)}/export/runs.csv">Export runs CSV</a></div>
      <div id="rec-slot"></div>
      ${runCharts(d)}<div class="panel"><h2>Runs</h2><div style="overflow:auto;max-height:560px"><table><thead><tr><th>#</th><th>Status</th>${names.map((n) => `<th class="num">${esc(flabel(d, n))}</th>`).join('')}<th class="num">Lap (s)</th><th class="num">${esc(secondShort(d))}</th><th>Feasible</th><th class="num">Tries</th><th></th></tr></thead><tbody>
      ${visibleRuns.length ? visibleRuns.map((r) => `<tr><td class="mono">${r.order + 1}</td><td>${statusChip(r.status)}${r.status === 'running' ? ' <i class="led run"></i>' : ''}</td>${names.map((n) => `<td class="num">${fmt(r.configuration[n], 2)}</td>`).join('')}
      <td class="num">${r.outcomes.lap_time !== undefined ? fmt(r.outcomes.lap_time, 3) : ''}</td><td class="num">${r.outcomes[secondMetric(d)] !== undefined ? fmt(r.outcomes[secondMetric(d)], 1) : ''}</td>
      <td>${r.feasible === true ? '<span class="good">yes</span>' : r.feasible === false ? '<span class="badc">NO</span>' : ''}</td><td class="num">${r.attempts}</td>
      <td>${sourceChip(r)}</td>
      <td>${r.error ? `${r.failure_class ? `<span class="chip" title="failure class">${esc(r.failure_class.replaceAll('_', ' '))}</span> ` : ''}<span class="badc" title="${esc(r.error)}">${esc(r.error.slice(0, 60))}</span>` : ''}${r.diagnostics_url ? ` <a class="dim" href="${esc(r.diagnostics_url)}" target="_blank" title="run diagnostics">diag</a>` : ''}</td></tr>`).join('') : `<tr><td colspan="${names.length + 8}" class="dim">No runs match the selected filters.</td></tr>`}</tbody></table></div></div>`;
    $('#srcf')?.addEventListener('change', (e) => { srcFilter = e.target.value; draw(); });
    $('#stf')?.addEventListener('change', (e) => { statusFilter = e.target.value; draw(); });
    const startAction = async (kind, path, done) => {
      if (pendingAction) return;
      pendingAction = kind;
      draw();
      try { await api('POST', path); toast(done, true); poll(draw, 700); }
      catch (e) { toast(e.message); }
      finally { pendingAction = null; draw(); }
    };
    $('#run')?.addEventListener('click', () => startAction('run', `/api/experiments/${id}/execute`, 'Queued runs started'));
    $('#cancel')?.addEventListener('click', async () => { await api('POST', `/api/experiments/${id}/cancel`); draw(); });
    $('#recover')?.addEventListener('click', async () => {
      const budget = Math.max(0, Math.min(100, parseInt($('#rec-budget')?.value, 10) || 0));
      try { await api('POST', `/api/experiments/${id}/recover`, { recovery_budget: budget }); toast('Auto-recovery started', true); recMissing = false; recRunning = true; poll(draw, 1200); draw(); }
      catch (e) { toast(e.message); }
    });
    $('#rec-budget')?.addEventListener('input', (e) => { e.target.value = Math.max(0, Math.min(100, parseInt(e.target.value, 10) || 0)); });
    if (!recMissing) {
      try {
        const rs = await api('GET', `/api/experiments/${id}/recover/status`);
        recRunning = rs.status === 'running';
        const slot = $('#rec-slot'); if (slot) { slot.innerHTML = recoveryCard(rs); bindRecCancel(id); }
        const rb = $('#rec-budget'); if (rb && !recRunning) rb.disabled = !!pendingAction || !(c.failed && !recRunning);
      } catch (e) { recRunning = false; recMissing = e?.status === 404; const slot = $('#rec-slot'); if (slot) slot.innerHTML = ''; }
    } else {
      recRunning = false;
      const slot = $('#rec-slot'); if (slot) slot.innerHTML = '';
    }
    $('#retry')?.addEventListener('click', () => startAction('retry', `/api/experiments/${id}/retry`, 'Failed runs queued'));
    setLedFor(d, { recovery: recRunning, action: pendingAction });
    return d;
  };
  const bindRecCancel = (expId) => {
    $('#rec-cancel')?.addEventListener('click', async () => {
      try { await api('POST', `/api/experiments/${expId}/recover/cancel`); toast('Recovery cancellation requested', true); }
      catch (e) { toast(e.message); }
      draw();
    });
  };
  const d = await draw();
  if (!d) return d;
  poll(async () => { try { const x = await draw(); if (x && x.counts.running + x.counts.queued === 0 && !recRunning) { clearInterval(pollTimer); setLed('ok', 'idle'); } } catch (_) {} }, 700);
  return d;
}
function setLedFor(d, { recovery = false, action = null } = {}) {
  const c = d.counts || {};
  if (c.running > 0) setLed('run', `running ${c.running}`);
  else if (recovery) setLed('run', 'recovering');
  else if (action === 'run' || action === 'retry') setLed('run', action === 'run' ? 'starting' : 'retrying');
  else if (c.queued > 0) setLed('ok', `queued ${c.queued}`);
  else setLed('ok', 'idle');
}
function setLedForList(list) {
  const running = list.reduce((n, e) => n + (e.counts?.running || 0), 0);
  const queued = list.reduce((n, e) => n + (e.counts?.queued || 0), 0);
  if (running > 0) setLed('run', `running ${running}`);
  else if (queued > 0) setLed('ok', `queued ${queued}`);
  else setLed('ok', 'idle');
}

/* ---------------------------------------------------------------- analysis */
/** Collapse the many 'term X is aliased ...' warnings into one readable note. */
function warnBlock(ws) {
  const al = ws.filter((w) => w.includes('is aliased with other terms')), rest = ws.filter((w) => !w.includes('is aliased with other terms'));
  const terms = al.map((w) => (w.match(/term '([^']+)'/) || [])[1]).filter(Boolean).map((t) => t.split(':').map(label).join(' × '));
  return rest.map((w) => `<div class="note">${esc(w)}</div>`).join('') + (terms.length ? `<div class="note info"><b>${terms.length} interaction term(s) are aliased</b> (confounded with other terms) in this fractional design, so they cannot be tested separately: <span class="mono">${terms.map(esc).join('; ')}</span>.</div>` : '');
}
const pfmt = (p) => (p === null || p === undefined ? 'n/a' : p < 0.001 ? '<0.001' : p.toFixed(3));
function recoCard(r, d) {
  if (!r) return '';
  const ok = r.status === 'recommended';
  const funit = (k) => sdUnit(d?.factors?.find((f) => f.name === k)?.unit || '');
  return `<div class="reco ${ok ? '' : 'bad'}"><h3>${esc(r.headline)}</h3>${ok ? `<div class="setup">${Object.entries(r.setup).map(([k, v]) => { const u = funit(k); return `<div><b>${fmt(v, 2)}</b><span>${esc(flabel(d, k))}${u ? ` (${esc(u)})` : ''}</span></div>`; }).join('')}</div>` : ''}
    <ul>${(r.reasons || []).map((x) => `<li>${esc(x)}</li>`).join('')}</ul></div>`;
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

/* Run extra: sufficiency card (insufficient / running / sufficient). Append-only: only new runs are added. */
function extraCard(s) {
  const run = s.status === 'running', n = s.valid_observations, t = s.target_observations;
  const why = { budget_exhausted: 'The run budget is used up before the model became estimable. Run extra never raises the budget.', cancelled: 'Stopped. Completed runs were kept; you can run extra again.',
    failed: `Stopped: ${esc(s.error || 'unknown error')}`, integrity_error: `Stopped: ${esc(s.error || 'original data changed')}. The result is not trusted.` }[s.status];
  const head = s.sufficient ? ['Sufficient', 'good'] : run ? ['Generating additional setups', ''] : ['Insufficient', 'bad'];
  const body = s.sufficient
    ? `All pairwise interactions are estimable: full-rank model, ${s.residual_df} residual degrees of freedom.`
    : run ? `Batch ${s.batch} · ${s.completed_extra_runs} extra run(s) done${s.failed_extra_runs ? `, ${s.failed_extra_runs} failed (not counted)` : ''}, ${s.queued_runs} queued · budget left ${s.remaining_budget}`
    : (why ? `<span class="badc">${why}</span><br>` : '') + (s.missing || []).map(esc).join('<br>');
  return `<div class="panel" id="extra-card"><div class="row"><div><span class="dim">Analysis quality</span><h2 style="margin:2px 0" class="${head[1]}">${head[0]}</h2></div><span class="spacer"></span>
    <div style="text-align:right"><b style="font-size:1.6em">${n} / ${t}</b><br><span class="dim">valid observations for the pairwise model</span></div></div>
    ${progress(Math.min(n, t), t)}<p class="hint">${body}</p>
    <div class="row">${run ? '<button class="btn" id="stop-extra">Stop</button>' : s.sufficient ? '' : `<button class="btn primary" id="run-extra" ${s.can_run_extra ? '' : 'disabled'}>Run extra</button>`}
    <span class="dim">${s.sufficient ? '' : `Adds random, previously untested setups in batches of ${s.batch_size} until the model is estimable; existing runs are never changed. ${s.remaining_budget} run slot(s) left.`}</span></div></div>`;
}

/* Curvature analysis: quadratic response-surface augmentation until the full quadratic model is estimable. */
function curvatureCard(s) {
  const run = s.status === 'running';
  const why = { budget_exhausted: 'The run budget is used up before the quadratic model became estimable.', cancelled: 'Stopped. Completed runs were kept; you can run curvature analysis again.',
    failed: `Stopped: ${esc(s.error || 'unknown error')}`, integrity_error: `Stopped: ${esc(s.error || 'original data changed')}. The result is not trusted.`,
    environment_changed: `Stopped: ${esc(s.error || 'simulator or session settings changed')}.` }[s.status];
  const head = s.sufficient ? ['Sufficient', 'good'] : run ? ['Augmenting for curvature', ''] : ['Insufficient', 'bad'];
  const rankTxt = s.rank != null && s.n_parameters ? `rank ${s.rank}/${s.n_parameters}` : '';
  const body = s.sufficient
    ? `The full quadratic model is estimable${rankTxt ? ` (${rankTxt})` : ''}: squares, interactions, ${s.residual_df ?? ''} residual df.`
    : run ? `D-optimal/axial points in batches · ${s.completed_extra_runs} added${s.failed_extra_runs ? `, ${s.failed_extra_runs} failed (not counted)` : ''} · budget left ${s.remaining_budget}`
    : (why ? `<span class="badc">${why}</span><br>` : '') + (s.missing || []).map(esc).join('<br>');
  return `<div class="panel" id="curv-card"><div class="row"><div><span class="dim">Curvature analysis</span><h2 style="margin:2px 0" class="${head[1]}">${head[0]}</h2></div><span class="spacer"></span>
    <div style="text-align:right"><b style="font-size:1.6em">${s.valid_observations ?? 0} / ${s.target_observations ?? '?'}</b><br><span class="dim">valid observations for the quadratic model</span></div></div>
    ${progress(Math.min(s.valid_observations ?? 0, s.target_observations ?? 1), s.target_observations ?? 1)}<p class="hint">${body}</p>
    <div class="row">${run ? '<button class="btn" id="stop-curv">Stop</button>' : s.sufficient ? '' : `<button class="btn primary" id="run-curv" ${s.can_run_extra ? '' : 'disabled'}>Run curvature analysis</button>`}
    <span class="dim">Adds axial/centre/D-optimal setups until squares and interactions are estimable; existing runs are never changed. ${s.remaining_budget ?? ''} run slot(s) left.</span></div></div>`;
}

async function viewAnalysis(id) {
  const d = await api('GET', `/api/experiments/${id}`);
  setLedFor(d);
  view().innerHTML = expHeader(d, 'analysis') + `<div class="panel"><div class="row"><div><label for="alpha">Significance level</label><select id="alpha" style="width:auto"><option>0.01</option><option selected>0.05</option><option>0.10</option></select></div>
    <label style="margin:18px 0 0"><input type="checkbox" id="boot"> bootstrap intervals</label><button class="btn primary" id="rerun" style="margin-top:14px">Run analysis</button><span class="dim" id="busy"></span></div></div><div id="extra"></div><div id="curv"></div><div id="res"></div>`;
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
      const sqFactors = fx.coefficients ? Object.keys(fx.coefficients).filter((t) => t.endsWith('^2')).map((t) => t.slice(0, -2)) : [];
      const surfHtml = sqFactors.length >= 2 ? `<div class="panel"><h2>Response surface (predicted lap time)</h2>
        <div class="row"><label for="sx">X factor</label><select id="sx" style="width:auto">${sqFactors.map((n) => `<option value="${esc(n)}">${esc(label(n))}</option>`).join('')}</select>
        <label for="sy" style="margin-left:14px">Y factor</label><select id="sy" style="width:auto">${sqFactors.map((n) => `<option value="${esc(n)}">${esc(label(n))}</option>`).join('')}</select></div>
        <div id="surf" style="margin-top:8px"></div>
        <p class="hint">Slice of the fitted quadratic model with the other factors at the centre of their range; lighter = faster (lower predicted lap).</p></div>` : '';
      $('#res').innerHTML = recoCard(a.recommendation, d) + `<div class="grid g2"><div class="panel"><h2>Factor effects on lap time (low &rarr; high of tested range)</h2>${Charts.bars({ items: eff, goodNegative: true, xLabel: 'seconds (negative = faster); whiskers = 95% CI; * significant' })}
      <p class="hint">R&sup2; ${fmt(fx.r_squared, 3)} &middot; adj. ${fmt(fx.adjusted_r_squared, 3)} &middot; residual df ${fx.residual_df ?? 'n/a'}. Bars show the <em>linear</em> effect of moving a factor from the low to the high end (regression on coded factors, each continuous factor as a number, not as categories).${fx.quadratic && fx.quadratic.length ? ' Squared terms (curvature) are listed under the model summary.' : ' This model has no squared terms, so curvature is not modelled.'}</p>${modelSummary(fx)}</div>
      <div class="panel"><h2>Feasibility: ${esc(secondShort(d))} vs lap time</h2>${Charts.scatter({ points: sc, lines: d.min_stability != null ? [{ h: d.min_stability, label: `min ${d.min_stability}` }] : [], shade: d.min_stability != null ? { y0: 0, y1: d.min_stability } : null, ymin: sc.length && d.mode !== 'speed_dreams' ? Math.min(...sc.map((p) => p.y), d.min_stability - 3) : undefined, xLabel: 'mean lap (s)', yLabel: secondShort(d).toLowerCase() })}
      <div class="legend"><span>${a.feasible_run_ids.length} feasible &middot; ${a.infeasible.length} infeasible</span><span>Pareto-optimal runs: ${a.pareto_run_ids.length}</span>${d.mode === 'speed_dreams' ? '<span>No stability score is reported; all runs are feasible</span>' : ''}</div></div></div>
      <div class="grid g2"><div class="panel"><h2>ANOVA (Type II) &mdash; lap time</h2>${fx.anova && fx.anova.rows.length ? `<table><thead><tr><th>Term</th><th class="num">SS</th><th class="num">df</th><th class="num">F</th><th class="num">p</th></tr></thead><tbody>${fx.anova.rows.map((r) => `<tr><td>${esc(label(r.term))}</td><td class="num">${fmt(r.sum_squares, 4)}</td><td class="num">${r.df}</td><td class="num">${r.f_statistic == null ? '' : fmt(r.f_statistic, 2)}</td><td class="num ${r.p_value != null && r.p_value < a.alpha ? 'good' : ''}">${r.p_value == null ? '' : pfmt(r.p_value)}</td></tr>`).join('')}</tbody></table>${warnBlock(fx.anova.warnings || [])}` : `<div class="note">ANOVA not available: ${esc(((fx.anova && fx.anova.warnings) || []).find((w) => /saturated/.test(w)) || 'the model could not be fitted with the runs available.')}</div>`}</div>
      <div class="panel"><h2>Interactions</h2>${fx.interactions.length ? `<table><thead><tr><th>Term</th><th class="num">Coef.</th><th class="num">p</th></tr></thead><tbody>${fx.interactions.map((i) => `<tr><td>${esc(i.term.split(':').map(label).join(' × '))}</td><td class="num">${fmt(i.coefficient, 3)}</td><td class="num ${i.significant ? 'good' : ''}">${pfmt(i.p_value)}</td></tr>`).join('')}</tbody></table>` : '<div class="dim">No interaction terms estimable.</div>'}
      ${pair ? `<h3>Interaction plot: ${esc(label(pair[0]))} &times; ${esc(label(pair[1]))}</h3>${interactionPlot(a, pair[0], pair[1])}` : ''}</div></div>
      ${surfHtml}
      <div class="panel"><h2>Level comparisons (95% CI)</h2>${a.main_effects.length ? `<table><thead><tr><th>Factor</th><th>Level vs reference</th><th class="num">Diff (s)</th><th class="num">95% CI</th><th class="num">p</th><th>Evidence</th></tr></thead><tbody>
      ${a.main_effects.map((e) => `<tr><td>${esc(label(e.factor))}</td><td class="mono">${fmt(e.level, 2)} vs ${fmt(e.control_level, 2)}</td><td class="num">${fmt(e.mean_difference, 3)}</td><td class="num">${e.confidence_interval_95 ? `${fmt(e.confidence_interval_95[0], 3)} .. ${fmt(e.confidence_interval_95[1], 3)}` : 'withheld'}</td><td class="num">${pfmt(e.p_value)}</td><td><span class="chip ${e.evidence === 'sufficient' ? 'completed' : 'cancelled'}">${esc(e.evidence)}</span></td></tr>`).join('')}</tbody></table>
      <p class="hint">Marginal comparisons pool the other factors; the regression/ANOVA above are the adjusted results. Intervals are withheld when replication is insufficient.</p>` : ''}
      <p class="hint" id="level-note">Continuous factors are reported using regression-based low-to-high effects. Individual level comparisons are displayed only for discrete and categorical factors.</p></div>

`;
      if (sqFactors.length >= 2) {
        const coef = fx.coefficients || {};
        const fb = Object.fromEntries(d.factors.map((f) => [f.name, f]));
        const span = (f) => (f.high - f.low) || 1;
        const codedOf = (f, v) => 2 * (v - f.low) / span(f) - 1;
        const realOf = (f, x) => f.low + (x + 1) * span(f) / 2;
        const terms = Object.entries(coef);
        const surfVal = (fa, fb2, xa, xb) => {
          const xv = { [fa]: xa, [fb2]: xb };
          let y = coef['Intercept'] || 0;
          for (const [t, v] of terms) {
            if (t === 'Intercept' || v === 0) continue;
            if (t.endsWith('^2')) { const n = t.slice(0, -2); const x = xv[n] || 0; y += v * x * x; }
            else if (t.includes(':')) { const [p, q] = t.split(':'); y += v * (xv[p] || 0) * (xv[q] || 0); }
            else y += v * (xv[t] || 0);
          }
          return y;
        };
        const drawSurf = () => {
          const fa = $('#sx')?.value, fb2 = $('#sy')?.value;
          if (!fa || !fb2 || !fb[fa] || !fb[fb2]) return;
          const N = 25, M = [];
          for (let i = 0; i < N; i++) { const row = []; for (let j = 0; j < N; j++) row.push(surfVal(fa, fb2, -1 + 2 * j / (N - 1), -1 + 2 * i / (N - 1))); M.push(row); }
          const faF = fb[fa], fbF = fb[fb2];
          $('#surf').innerHTML = Charts.contour({ matrix: M, metric: 'lap (s)', xLabel: `${label(fa)} (${fmt(faF.low, 1)} .. ${fmt(faF.high, 1)})`,
            yLabel: `${label(fb2)} (${fmt(fbF.low, 1)} .. ${fmt(fbF.high, 1)})` });
        };
        $('#sx')?.addEventListener('change', drawSurf);
        $('#sy')?.addEventListener('change', drawSurf);
        drawSurf();
      }
    } catch (e) { $('#busy').textContent = ''; $('#res').innerHTML = errorsBox(e); }
  };
  const extraError = (e) => `<div class="panel" id="extra-card"><span class="dim">Analysis quality</span><h2 style="margin:2px 0">Unavailable</h2>${errorsBox(e)}
    <div class="row"><button class="btn" id="extra-retry">Retry</button><span class="dim">The analysis above is unaffected. If this persists, restart F1 SETUP LAB so the frontend and backend versions match.</span></div></div>`;
  let curvWasRunning = false;
  const drawExtra = async () => {
    const el = $('#extra'), cel = $('#curv'); if (!el && !cel) { clearInterval(pollTimer); return null; }
    let s = null;
    try {
      s = await api('GET', `/api/experiments/${id}/run-extra/status`);
      if (el) {
        el.innerHTML = extraCard(s);
        $('#run-extra')?.addEventListener('click', async (e) => {
          e.target.disabled = true;  // a double click must not start two jobs
          try { await api('POST', `/api/experiments/${id}/run-extra`, { batch_size: 4 }); toast('Additional random runs started', true); watchExtra(); } catch (err) { toast(err.message); }
          drawExtra();
        });
        $('#stop-extra')?.addEventListener('click', async (e) => { e.target.disabled = true; try { await api('POST', `/api/experiments/${id}/run-extra/cancel`); } catch (err) { toast(err.message); } });
      }
    } catch (e) {
      if (el) {
        el.innerHTML = extraError(e);
        $('#extra-retry')?.addEventListener('click', () => drawExtra());
      }
    }
    try {
      const rs = await api('GET', `/api/experiments/${id}/response-surface/status`);
      if (cel) {
        cel.innerHTML = curvatureCard(rs);
        $('#run-curv')?.addEventListener('click', async (e) => {
          e.target.disabled = true;
          try { await api('POST', `/api/experiments/${id}/response-surface`, { batch_size: 4 }); toast('Curvature analysis started', true); watchExtra(); } catch (err) { toast(err.message); }
          drawExtra();
        });
        $('#stop-curv')?.addEventListener('click', async (e) => { e.target.disabled = true; try { await api('POST', `/api/experiments/${id}/response-surface/cancel`); } catch (err) { toast(err.message); } });
      }
      if (curvWasRunning && rs.status !== 'running') {
        // augmentation finished: re-run the analysis with the quadratic model
        try { await api('POST', `/api/experiments/${id}/analysis`, { alpha: parseFloat($('#alpha')?.value || 0.05), bootstrap: $('#boot')?.checked || false, model: 'quadratic' }); } catch (_) {}
        run();
      }
      curvWasRunning = rs.status === 'running';
    } catch (e) {
      if (cel) cel.innerHTML = extraError(e).replace('id="extra-card"', 'id="curv-card"');
    }
    return s;
  };
  const watchExtra = () => poll(async () => {
    const s = await drawExtra();
    if (s && s.status !== 'running') { clearInterval(pollTimer); d.counts.completed = Math.max(d.counts.completed, s.valid_observations); run(); }
  }, 1500);
  $('#rerun').addEventListener('click', run);
  drawExtra().then((s) => { if (s && s.status === 'running') watchExtra(); });
  if (d.counts.completed) run(); else $('#res').innerHTML = '<div class="note">No completed runs yet. <a href="#/e/' + esc(id) + '/runs">Open the run monitor</a>.</div>';
}

/* ------------------------------------------------------------ optimisation */
async function viewOptimise(id) {
  view().innerHTML = '<div id="opt-root"></div>';
  let preview = null;
  const draw = async () => {
    const d = await api('GET', `/api/experiments/${id}`), hist = await api('GET', `/api/experiments/${id}/optimise/history`);
    const root = $('#opt-root'); if (!root) return d;
    setLedFor(d);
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
  setLedFor(d);
  view().innerHTML = expHeader(d, 'report') + '<div id="rep"><div class="dim">Generating report&hellip;</div></div>';
  if (!d.counts.completed) { $('#rep').innerHTML = '<div class="note">No completed runs yet.</div>'; return; }
  try {
    const r = await api('GET', `/api/experiments/${id}/report`), rep = r.report, rp = rep.reproducibility;
    $('#rep').innerHTML = recoCard(r.recommendation, d) + `<div class="grid g2"><div class="panel"><h2>Export</h2><div class="row"><a class="btn primary" target="_blank" href="/api/experiments/${esc(id)}/report.html">Printable report (HTML)</a><a class="btn" href="/api/experiments/${esc(id)}/report.json">Report JSON</a></div>
      <div class="row" style="margin-top:10px"><a class="btn" href="/api/experiments/${esc(id)}/export/runs.csv">Runs CSV</a><a class="btn" href="/api/experiments/${esc(id)}/export/measurements.csv">Measurements CSV</a><a class="btn" href="/api/experiments/${esc(id)}/export/effects.csv">Effects CSV</a></div>
      <p class="hint">The HTML report is self-contained: print it to PDF from your browser.</p></div>
      <div class="panel"><h2>Reproducibility</h2><table><tbody><tr><td class="dim">Report version</td><td class="mono">${esc(rep.report_version)}</td></tr><tr><td class="dim">TRIALFORGE</td><td class="mono">${esc(rp.trialforge_version)}</td></tr><tr><td class="dim">Specification hash</td><td class="mono">${esc(rp.specification_hash.slice(0, 20))}&hellip;</td></tr>
      <tr><td class="dim">Seed / design</td><td class="mono">${esc(rp.random_seed)} / ${esc(rp.design_method)}</td></tr><tr><td class="dim">Analysis</td><td class="mono">${esc(rp.analysis_algorithm)} v${esc(rp.analysis_version)}</td></tr></tbody></table></div></div>
      <div class="grid g3"><div class="kpi"><b>${rep.completed_runs}/${rep.planned_runs}</b><span>runs completed</span></div><div class="kpi ${rep.failed_runs ? 'bad' : ''}"><b>${rep.failed_runs}</b><span>failed runs</span></div><div class="kpi"><b>${rep.constraint_violations.length}</b><span>constraint violations</span></div></div>`;
  } catch (e) { $('#rep').innerHTML = errorsBox(e); }
}
