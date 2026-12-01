## Third-domain demo — coffee roasting (2026-12-02)

Executed on macOS (Darwin 27.0.0, Apple Silicon) via `bash scripts/demo-coffee-integration.sh | tee /tmp/coffee-demo.txt`.
All measurements are SYNTHETIC (invented response surface, not real roasting data).

```
Coffee-roasting integration demo (synthetic data) using trialforge from:
  .run/demo-venv/lib/python3.13/site-packages/trialforge/__init__.py
NOTE: every coffee-roasting measurement below is SYNTHETIC.
registered adapters: ['coffee-roast']
design: factorial, 36 runs
adapters used: ['coffee-roast']
36 runs; 32 feasible
best feasible setup: {'temperature': 215.0, 'duration': 10.0, 'airflow': 30}
largest marginal effect: airflow 30→50: -2.29 (evidence=sufficient)
interaction temperature×duration: -68.39
recommendation 1: {'temperature': 206.32, 'duration': 11.13, 'airflow': 30}
  (Maximises Expected Improvement under a Matern-5/2 GP surrogate fitted to 36 runs)
recommendation 2: {'temperature': 212.09, 'duration': 9.68, 'airflow': 30}
  (Maximises Expected Improvement under a Matern-5/2 GP surrogate fitted to 36 runs)
report built: ExperimentReport
```

Exit status: 0. The SDK has no coffee-specific code; the demo adapter is in
`skeleton/examples/third_domain_adapter/` and is registered at runtime — no core changes required.
This is the third-domain proof that the TRIALFORGE skeleton is genuinely domain-independent.

---

# Proof of run — TRIALFORGE workspace release check

Generated 2026-12-01 on macOS (Darwin 27.0.0, Apple Silicon) from the final tree via `scripts/check-release.sh --reuse`.
This file records what was actually executed and what remains unproven. Skipped and unavailable checks are never
counted as passes.

## Release check result: 26 PASSED, 0 FAILED, 8 SKIPPED, 0 UNAVAILABLE

| Area | Result |
|---|---|
| SDK wheel build + install (trialforge-core 0.2.2, test extras) | PASSED |
| Root database package (trialforge-db), both apps + test deps | PASSED |
| All package wheels build; both apps import; SDK used from site-packages; no FastF1 | PASSED |
| Lint (root, f1-setup-lab, wattwise-lab, SDK) | PASSED |
| Compile all Python; JS syntax; bash syntax | PASSED |
| SDK tests | 263 passed |
| SDK workspace tests | 54 passed |
| Root tests (db, scoping, start scripts, migration) | 143 passed, 1 skipped (opt-in smoke) |
| F1 SETUP LAB backend tests | 377 passed, 4 skipped (no Speed Dreams installed), 25 deselected (browser) |
| F1 SETUP LAB browser tests (Chromium) | 25 passed |
| WATTWISE LAB backend tests | 322 passed, 1 xfailed |
| WATTWISE LAB browser tests (Chromium) | 12 passed |
| Completion audit (removed-feature term search) | PASSED — 0 findings |

## Hosting images (built and run locally, 2026-12-01)

- `deploy/Dockerfile.wattwise` → `docker build` PASSED; container ran `db.migrate` to schema 16, `/api/health` returned
  `{"status":"ok","app":"wattwise-lab","trialforge":"0.2.2"}`, the frontend served HTTP 200, and
  `scripts/seed-wattwise-meter.py` imported 1488 demo meter readings through `POST /api/meter/import`.
- `deploy/Dockerfile.f1` → `docker build` PASSED; container migrated to schema 16, `/api/health` returned
  `{"status":"ok","app":"f1-setup-lab","version":"3.0.0"}`, frontend served HTTP 200. Synthetic mode only — no Speed Dreams.

## Public deployment — Hugging Face Spaces (2026-12-01)

Both apps deployed as Gradio-SDK Spaces on the free ZeroGPU tier (`zero-a10g` hardware). Each Space's
`app.py` migrates the DB, launches the FastAPI app on port 7860 and registers a no-op `@spaces.GPU`
function to satisfy the ZeroGPU startup check (free accounts can no longer select CPU-basic for compute
SDKs). Bundles built with `deploy/hf/make-bundle.sh <app> <outdir> gradio` and pushed to
`https://huggingface.co/spaces/Adarsh2306/<space>`.

| Space | URL | Stage | Commit |
|---|---|---|---|
| wattwise-lab | https://adarsh2306-wattwise-lab.hf.space | RUNNING | 4386f8e |
| f1-setup-lab | https://adarsh2306-f1-setup-lab.hf.space | RUNNING | a8d39c3 |

Verified live on 2026-12-01:

- `GET /api/health` → wattwise `{"status":"ok","app":"wattwise-lab","version":"1.0.0","trialforge":"0.2.2"}`;
  f1 `{"status":"ok","app":"f1-setup-lab","version":"3.0.0","trialforge":"0.2.2"}`.
- `GET /api/meter/imports` → 1 import, `02_demo_meter_readings_30min.csv`, 1488 rows used,
  provenance `unknown` (UNVERIFIED SOURCE badge).
- `GET /` → HTTP 200 `text/html` on both Spaces.
- Runtime logs (`GET /api/spaces/<id>/logs/run`): `schema version: 16`,
  `WATTWISE LAB on http://0.0.0.0:7860`, `imported 1488 readings`.

Not proven here: interactive browser workflows on the hosted URLs and the mobile-network check are
manual gates; state resets on Space restart (WattWise re-seeds on every boot).

## Skipped checks (opt-in or manual gates — never counted as passes)

- Speed Dreams real-simulator opt-in tests (`RUN_SPEEDDREAMS_TESTS=1`): no Speed Dreams installation on this machine.
- Startup smoke (`RUN_START_SMOKE=1`): not run in this session.
- Real household meter export / tariff / bill reconciliation: manual gate, needs the owner's real data.

## Not proven

- **Real Speed Dreams runs.** Speed Dreams is not installed on this Mac and is only verified on Linux
  (Speed Dreams v2.4.2 via Flathub, per the Discovery_Findings). The opt-in module covers the acceptance set —
  complete experiment through the API, five repeated runs, the directional Clift +0.10 check, SHA-256 of the user's
  Speed Dreams data directory before/after, process-cleanup verification, machine/simulator metadata — but it has
  **not been run** against a real installation. Task 17.5 (manual run and recording) remains open.
- **Fly.io deployment.** The Fly.io configs (`deploy/fly.wattwise.toml`, `deploy/fly.f1.toml`) are provided
  but no app was deployed to Fly.io from this session; public deployment was done on Hugging Face Spaces
  instead (see above).
- `pnpm run start-f1-docker` (the full Speed Dreams image) was not rebuilt in this session.

Speed Dreams is an open-source racing simulator, **not** Formula 1 and not a real F1 car; all Speed Dreams
results are labelled `SPEED DREAMS SIMULATION` and describe the simulator's model only.

**Decision (2026-12-01):** the real Speed Dreams run (task 17.5) stays under "Not proven" — it was not
executed in Docker in this session, and no video, README or doc may imply that it was.

---

## Previous run (2026-11-28, F1 SETUP LAB + Speed Dreams detail)

Generated 2026-11-28 on macOS (Darwin 27.0.0, Apple Silicon) from the final tree. This file records what was
actually executed and what remains unproven. Skipped and unavailable checks are never counted as passes.

## Executed in this run

| Suite | Command | Result |
|---|---|---|
| F1 SETUP LAB backend tests | `f1-setup-lab/.venv/bin/python -m pytest f1-setup-lab/tests -q -m "not browser" --ignore=tests/opt_in` | **373 passed**, 28 deselected (browser), opt-in skipped |
| F1 SETUP LAB browser tests (Chromium) | `f1-setup-lab/.venv/bin/python -m pytest f1-setup-lab/tests -q -m browser` | **28 passed** — includes the 7 new Speed Dreams workflow tests in `tests/test_frontend_speed_dreams.py` |
| Speed Dreams frontend workflow (subset of above) | `tests/test_frontend_speed_dreams.py` | 7 passed: mode switching, car-factor discovery, blocked invalid submissions, unavailable-state rejection, exact POST payload, SPEED DREAMS SIMULATION provenance, top-speed run monitor, zero JS errors at desktop/tablet/mobile widths |
| Speed Dreams report/export tests | `tests/test_speed_dreams_reports.py` | 5 passed: report JSON + HTML source/notice/prediction labels, mode-specific measurements (lap time + top speed, no stability/sectors/tyre degradation), CSV provenance with data rows and with zero data rows |
| Completion audit | `python3 scripts/completion_audit.py` | **0 findings** — now includes the dependency, empty-directory and frontend-reference audits (Requirements 19.7–19.9) plus `tests/test_completion_audit.py` (4 passed) |
| Opt-in real-simulator tests | `tests/opt_in/test_speed_dreams_real.py` | **4 skipped** — `RUN_SPEEDDREAMS_TESTS` unset and no Speed Dreams installation on this machine |

## Not executed here (explicit limitations)

- **Real Speed Dreams runs.** Speed Dreams is not installed on this Mac and is only verified on Linux
  (Speed Dreams v2.4.2 via Flathub, per the Discovery_Findings). The opt-in module now covers the full
  acceptance set — complete experiment through the API, five repeated runs of one configuration with the
  sample standard deviation recorded, the directional Clift +0.10 check (lap time down, top speed up, exact
  measured configuration only), a SHA-256 hash of the user's Speed Dreams data directory before and after,
  process-cleanup verification after shutdown, and machine/simulator metadata — but it has **not been run**
  against a real installation. Task 17.5 (manual run and recording) remains open.
- **Full `scripts/check-release.sh`.** Not run end-to-end in this session (it builds a fresh venv and needs
  PyPI access). The script was fixed so Chromium is checked/installed **before** any pytest run and the F1
  suite is split into backend (`-m "not browser"`) and browser (`-m browser`) steps, so a missing browser is
  reported UNAVAILABLE once instead of failing 21 tests.
- **SDK workspace, root database/migration, and WATTWISE suites** were not re-run in this session; they are
  unchanged by this work.
- `proof-of-run/` previously contained only two stale verbose logs; `hf3/` and `hf4/` empty directories were
  removed by the empty-directory audit.

## Known stale items corrected

- `design.md` overview no longer claims Speed Dreams was never installed (Discovery ran 2026-11-28).
- `f1-setup-lab/tests/test_backend_restoration.py` version assertions updated 2.1.0 → 3.0.0 (spec task 18.6).
- `.kiro/specs/f1-speed-dreams-simulation/tasks.md` checkboxes reconciled with the implementation; only the
  checkpoints, task 17 (awaiting the manual real-simulator run, 17.5) and task 20/21 remain open.

Speed Dreams is an open-source racing simulator, **not** Formula 1 and not a real F1 car; all Speed Dreams
results are labelled `SPEED DREAMS SIMULATION` and describe the simulator's model only.
