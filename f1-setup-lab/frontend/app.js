/* F1 SETUP LAB single-page app (no build step): setup engineering. All dynamic text is escaped with esc().
   Shared helpers and the router live here; the setup-engineering views are in setup_lab.js (loaded first). */
const esc = Charts.esc, fmt = Charts.f;
const $ = (s, r = document) => r.querySelector(s);
const view = () => $('#view-body');  // views render into this nested container; #view-error holds failures so earlier data stays
let META = null;
class ApiError extends Error { constructor(status, issues) { super(issues.map((i) => i.message).join('; ')); this.status = status; this.issues = issues; } }
async function api(method, path, body) {
  let res;
  try { res = await fetch(path, { method, headers: body ? { 'Content-Type': 'application/json' } : {}, body: body ? JSON.stringify(body) : undefined }); }
  catch (_) { throw new ApiError(0, [{ field: 'request', message: 'request failed' }]); }
  const ct = res.headers.get('content-type') || '';
  let data;
  try { data = ct.includes('json') ? await res.json() : await res.text(); } catch (_) { data = null; }
  if (!res.ok) {
    const d = data && typeof data === 'object' ? data.detail : null;
    throw new ApiError(res.status, Array.isArray(d) ? d : [{ field: 'request', message: String(d || 'request failed') }]);
  }
  if (data === null) throw new ApiError(res.status, [{ field: 'request', message: 'request failed' }]);
  return data;
}
function toast(msg, ok = false) {
  const t = $('#toast'); t.textContent = msg; t.className = 'toast' + (ok ? ' ok' : ''); t.hidden = false;
  clearTimeout(toast.t); toast.t = setTimeout(() => (t.hidden = true), 4500);
}
const errorsBox = (e) => e instanceof ApiError
  ? `<div class="errors" role="alert"><b>Request rejected</b><ul>${e.issues.map((i) => `<li><code>${esc(i.field)}</code> ${esc(i.message)}</li>`).join('')}</ul></div>`
  : `<div class="errors" role="alert">${esc(e.message || e)}</div>`;
function setNav(key) {
  document.querySelectorAll('#nav a').forEach((a) => a.classList.toggle('on', a.dataset.nav === key));
}
function setLed(state, text) { const a = $('#api-status'); a.innerHTML = `<i class="led ${state}"></i><span>${esc(text)}</span>`; }
/* ------------------------------------------------------------------ router */
/* An open tab keeps the JavaScript it loaded: switching pages only changes the #hash, which never reloads anything. After an
   update the server's frontend fingerprint changes, and the next page change reloads the tab so it runs the current code. */
let FRONTEND_BUILD = null;
async function reloadIfUpdated() {
  try {
    const { build } = await (await fetch('/api/frontend-build', { cache: 'no-store' })).json();
    if (FRONTEND_BUILD === null) FRONTEND_BUILD = build;
    else if (build && build !== FRONTEND_BUILD) { location.reload(); return true; }
  } catch (_) { /* offline backend: keep the current code */ }
  return false;
}
/* Banner: the notice for the current view. */
function showNotice(mode) { clearProvenance(); setBanner(mode); }  // no experiment selected: no label, the general notice
const EXP_TABS = { design: 'viewDesign', runs: 'viewRuns', analysis: 'viewAnalysis', optimise: 'viewOptimise', report: 'viewReport' };
async function route() {
  if (await reloadIfUpdated()) return;
  clearInterval(pollTimer);
  const parts = location.hash.replace(/^#\/?/, '').split('/').filter(Boolean);
  const err = $('#view-error'); err.innerHTML = '';
  try {
    if (!META) META = await api('GET', '/api/meta');
    if (!parts.length) { location.replace('#/dashboard'); return; }
    const head = parts[0];
    if (head === 'dashboard') { setNav('dashboard'); showNotice('synthetic'); return await viewDashboard(); }
    if (head === 'experiments') { setNav('experiments'); showNotice('synthetic'); return await viewExperiments(); }
    if (head === 'new') { setNav('experiments'); showNotice('synthetic'); return await viewNew(); }
    if (head === 'e' && parts[1]) {
      const fn = { viewDesign, viewRuns, viewAnalysis, viewOptimise, viewReport }[EXP_TABS[parts[2] || 'design']];
      if (fn) {
        setNav('experiments'); clearProvenance();
        try { return await fn(parts[1]); }  // label and notice come from the loaded experiment
        catch (e) {
          // A stale link (experiment deleted or the database replaced) goes back to the list instead of an error box.
          if (e instanceof ApiError && e.status === 404) { toast(`Experiment ${parts[1]} not found`); location.replace('#/experiments'); return; }
          throw e;
        }
      }
    }
    // Any other hash (including former routes and their sub-paths) shows the Dashboard.
    setNav('dashboard'); showNotice('synthetic'); return await viewDashboard();
  } catch (e) { if (!$('#header-label').textContent) setBanner('synthetic'); err.innerHTML = errorsBox(e) + '<p><a href="#/dashboard">Back to dashboard</a></p>'; }
}
window.addEventListener('hashchange', route);

/* -------------------------------------------------------------------- boot */
(async () => {
  try { await api('GET', '/api/health'); setLed('ok', 'online'); } catch (_) { setLed('bad', 'backend offline'); }
  route();
})();
