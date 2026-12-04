# F1 SETUP LAB

**Application 1 of 2 built on the [TRIALFORGE SDK](../skeleton/README.md).** A browser workspace for **car-setup experiments**: choose setup
factors, run measured sessions, analyse which factors move the lap time, and let an optimiser propose better setups.

Runs execute on the open-source **Speed Dreams** racing simulator. Speed Dreams is **not Formula 1**: its cars and tracks are not F1 cars,
and results describe the simulator's model only. Every experiment, run, report and CSV export is labelled `SPEED DREAMS SIMULATION`.

### Setup Engineering

This workspace covers car-setup experiments: choosing factors and levels, running measured sessions, analysing responses and optimising toward an objective.
It manages experiments only; it does not provide vehicle dynamics, telemetry prediction or any real-F1 data.

<!-- SCREENSHOT 1: docs/images/01-dashboard.png
     WHAT: http://127.0.0.1:8001/#/ (Dashboard). Show the Speed Dreams status panel (installed + version, cars/tracks discovered, the
     "Check again" button) and the experiments list with at least one finished experiment. Browser window ~1280 px wide.
     Why: first thing a judge sees; proves the app is real and shows the honest simulator status. -->

## What this app contains (and what the SDK provides)

The app owns **only motorsport-setup knowledge**: the Speed Dreams adapter, the mapping from setup factors to the simulator's files, and the screens.
All experiment machinery comes from `trialforge`.

| App feature | TRIALFORGE SDK piece used |
|---|---|
| An experiment: factors, objective (minimise lap time), measurements (lap time required, top speed optional), run budget, seed | `ExperimentSpec`, `Factor`, `Objective`, `MeasurementDefinition`, `ExecutionPolicy` (built in `services/lab.py::build_spec`) |
| Design: full / fractional factorial, OFAT, central composite, Box-Behnken, random | `ExperimentService.design` (the designer inside the SDK) |
| The simulator | an **app-owned adapter**, `SpeedDreamsAdapter`, implementing the SDK's `ExperimentAdapter` contract and registered in an `AdapterRegistry` |
| Running, progress, cancel, retry failed runs, restart recovery | `LocalBackgroundRunner`, `ExperimentService.execute / cancel / retry_run / recover` |
| Reading result files into clean measurements | `MeasurementEngine`, `ExperimentService.ingest_measurements` |
| Effects with confidence intervals, Type II ANOVA, interactions, feasible best run, Pareto runs | `ExperimentService.analyse` (returns `AnalysisResult`) |
| Better setups: Bayesian / Optuna / random / grid, plus a quadratic response-surface search | `ExperimentService.optimise`, `Optimizer` |
| JSON report, HTML report, CSV exports with reproducibility metadata | `ReportEngine`, `ExperimentService.report` |
| Storage in the single root database `data/trialforge.db`, scoped to this app | `SQLiteExperimentRepository` (app-scoped subclass in `../db/scoped.py`) |

<!-- SCREENSHOT 2: docs/images/02-code-map.png
     WHAT: VS Code / Kiro explorer with f1-setup-lab/backend/f1lab expanded: adapters/ (speed_dreams/, speed_dreams_adapter.py), services/ (lab.py,
     sufficiency.py, report_html.py), api/app.py. Editor open on adapters/speed_dreams_adapter.py at the class SpeedDreamsAdapter line
     (the AdapterCapabilities / AdapterMetadata part visible).
     Why: shows the "thin app on top of an SDK" structure in one picture. -->

## SDK dependency

F1 SETUP LAB is built on the TRIALFORGE SDK: design, execution, measurement ingest, analysis, optimisation and reports all come from the installed `trialforge-core` wheel, never the source tree.
It uses the public top-level API plus three deliberate deep imports for helpers outside `trialforge.__all__`: `trialforge.designer.classical`, `trialforge.persistence.repository` (`spec_hash`, `is_extension_run`) and `trialforge.analysis.design_matrix` (`quadratic_columns`).
The app owns only its adapter, services and screens.


## What you can do (the screens)

| Screen | What it does |
|---|---|
| **Dashboard** | Speed Dreams status (installed, version, discovered cars, tracks, AI drivers, session types), "Check again", list of experiments |
| **Create new experiment** | Pick car, track, AI driver, session type, laps. The form lists the car's **mapped factors** (real minimum, maximum and unit read from the car's own `Setup_File`, e.g. tyre pressure, spring stiffness) and lets you add **discovered parameters** as extra factors. Choose design method, replicates, run budget and seed. Shows the accepted budget and estimated run time |
| **Setup design** | The design matrix the SDK generated, factor settings per run, aliasing for fractional designs |
| **Run monitor** | Live progress per run, cancel, retry failed runs, per-run diagnostics (simulator log tails) |
| **Analysis** | Main effects with 95% intervals, interactions, Type II ANOVA, model summary (parameters, residual degrees of freedom, condition number), feasible vs infeasible runs, Pareto-optimal runs, response surface of predicted lap time |
| **Optimisation** | Ask for suggested setups (Bayesian, Optuna, random, grid), run them as a new iteration, follow the history |
| **Report** | Recommendation (always labelled measured vs predicted), printable HTML report, JSON, CSV exports, reproducibility table |

<!-- SCREENSHOT 3: docs/images/03-new-experiment.png
     WHAT: http://127.0.0.1:8001/#/new filled in: car selected, track selected, 3 to 4 mapped factors ticked (tyre pressure, suspension),
     design method "full factorial" or "central composite", run budget visible with the estimated run time line.
     Why: shows factors read from the car's real setup file, i.e. real data, not invented. -->

<!-- SCREENSHOT 4: docs/images/04-setup-design.png
     WHAT: http://127.0.0.1:8001/#/e/<experiment-id>/design : the design matrix table with run rows and factor columns, tab bar visible
     (Setup design | Run monitor | Analysis | Optimisation | Report) with "Setup design" active. -->

<!-- SCREENSHOT 5: docs/images/05-run-monitor.png
     WHAT: http://127.0.0.1:8001/#/e/<experiment-id>/runs : taken while runs are executing (some completed, some running, progress bar
     partly filled). If the experiment already finished, take it after, with all runs "completed".
     Why: shows the SDK lifecycle (queued, running, completed) and the SPEED DREAMS SIMULATION label. -->

### Analysis, and the "Run extra" button

The Analysis screen shows whether the data can support a **pairwise-interaction model** (intercept + main effects + two-way interactions).
Sufficiency is judged from the SDK's fitted-model diagnostics (residual degrees of freedom, default at least 10; condition number up to 30), never from the run count alone.

When the data is not yet sufficient, **Run extra** adds batches of random runs until it is, or until the run budget is used up:

* **Append-only**: the original runs and their measurements are never changed; new runs are marked as extension runs.
* It never raises the run budget. If the budget runs out first, the card says so.
* It can be stopped at any time, and an interrupted job is recovered after a server restart (job records are stored by the SDK repository).

A **response surface** (quadratic model of predicted lap time over two factors) is available once enough continuous factors exist. Predictions are labelled as model predictions, never as measurements.

<!-- SCREENSHOT 6: docs/images/06-analysis-effects.png
     WHAT: http://127.0.0.1:8001/#/e/<experiment-id>/analysis on a COMPLETED experiment: main-effects chart with confidence intervals,
     the ANOVA table, and the feasible / Pareto legend. Scroll so effects + ANOVA both show; if too tall, take two shots (06a effects, 06b ANOVA). -->

<!-- SCREENSHOT 7: docs/images/07-run-extra.png
     WHAT: the Run extra sufficiency card on the Analysis screen, in the state "insufficient" with the "Run extra" button visible
     (take it BEFORE clicking). Then 07b: the same card while running (progress), and 07c: the card after it reads "sufficient".
     Why: this is the feature you built during the hackathon; three states tell the story. -->

<!-- SCREENSHOT 8: docs/images/08-response-surface.png
     WHAT: the "Response surface (predicted lap time)" panel on the Analysis screen of an experiment with at least 2 continuous factors.
     Include the predicted-vs-measured label. -->

<!-- SCREENSHOT 9: docs/images/09-optimise.png
     WHAT: http://127.0.0.1:8001/#/e/<experiment-id>/optimise : suggestions list for one optimiser method, with the rationale text and the
     "predicted" label on each suggestion, plus the history table below if present. -->

<!-- SCREENSHOT 10: docs/images/10-report.png
     WHAT: http://127.0.0.1:8001/#/e/<experiment-id>/report : recommendation card at the top, Export buttons (HTML / JSON / CSV) and the
     Reproducibility panel (report version, spec hash). -->

## Speed Dreams

### What an experiment varies and measures

For the selected car the app lists that car's **mapped factors**: app factors that correspond to a real setup parameter in the car's `Setup_File`,
with the parameter's real range and unit. Only measured simulator output is reported: **lap time** (required) and **top speed** (optional).
There is no stability score, sector times or tyre-degradation measurement for Speed Dreams runs.

Each run writes an isolated copy of the car's setup file; your own Speed Dreams configuration is never modified. Runs are bounded by a maximum
experiment duration (default 3600 s, `SPEED_DREAMS_MAX_EXPERIMENT_SECONDS`).

### Install

Speed Dreams 2.x on Linux (verified with **v2.4.2**). On macOS or Windows use the provided Docker container, which installs it inside a Linux image and shares
the repository's `data/trialforge.db`:

```bash
pnpm run start-f1-docker   # first run installs Speed Dreams, several minutes
pnpm run logs-f1-docker
pnpm run stop-f1-docker
```

Native install: `export SPEED_DREAMS_BIN=/path/to/speed-dreams-2` (optionally `SPEED_DREAMS_DATADIR`). The status probe runs `<executable> --version` and reads
the data directory; it never starts a session. The base data ships one car (`sc-cavallo-360`) and one track (`jarama`); add the rest with
`scripts/install_speed_dreams_assets.py` (verifies each pack's sha256).

### Licence position

Speed Dreams is GPL-licensed. It is **not bundled, copied or modified**: the app launches the installed executable and reads its result files.

### What is verified, and what is not

* The adapter, parser, factor mapping, runner contract and failure handling are covered by tests that use a `FakeRunner` (no simulator needed).
* The opt-in real-simulator suite (`tests/opt_in/`, needs `RUN_SPEEDDREAMS_TESTS=1` and an installed Speed Dreams) has **not been run** on a real installation yet.
  Do not read any result here as a verified real-simulator run until it is.

<!-- SCREENSHOT 11: docs/images/11-simulator-unavailable.png
     WHAT: the Dashboard (or the New experiment form) on a machine WITHOUT Speed Dreams: the "Speed Dreams not installed" status and the blocked
     Create button with its explanation.
     Why: proves the app refuses to fabricate results when the simulator is missing. Take this one on the plain local start
     (pnpm run start-f1), not in Docker. -->

## Provenance labels

| Label | Meaning |
|---|---|
| `SPEED DREAMS SIMULATION` | Speed Dreams simulator output; not Formula 1 or real-car data |
| `SYNTHETIC` | label of the invented vehicle model; it is no longer a selectable source, and new experiments cannot use it |

Optimiser proposals are model predictions; only measured runs are evidence.

## Run it

Requires Python 3.11+. From the repository root:

```bash
pnpm run start-f1        # http://127.0.0.1:8001   (F1_PORT to change)
```

The script creates `f1-setup-lab/.venv`, installs the SDK wheel (building it if missing), the root database package and the app, migrates the database and starts the server.
Interactive API docs: <http://127.0.0.1:8001/api/docs>. All state is in `data/trialforge.db` (`TRIALFORGE_DB` to change), shared with WATTWISE LAB but scoped per app.

## API at a glance

| Route | Purpose |
|---|---|
| `GET /api/meta`, `/api/meta/simulator-status`, `POST /api/meta/simulator-status/check`, `GET /api/meta/car-factors`, `/api/meta/run-estimate` | simulator status, cars, mapped factors, run-time estimate |
| `GET/POST /api/experiments`, `GET/DELETE /api/experiments/{id}` | list, create, read, delete |
| `POST /api/experiments/validate` | pre-creation audit of a draft (read-only; `smoke_test: true` adds one disposable simulator session) |
| `POST .../execute`, `.../cancel`, `.../retry`; `GET .../runs`, `.../runs/{run}/diagnostics` | run lifecycle |
| `POST .../analysis`, `GET .../recommendation` | statistics and recommendation |
| `POST .../optimise/suggest`, `.../optimise/apply`; `GET .../optimise/history` | optimisation |
| `POST .../run-extra`, `GET .../run-extra/status`, `POST .../run-extra/cancel` | append-only extra runs |
| `POST .../response-surface`, `GET .../response-surface/status`, `POST .../response-surface/cancel` | response-surface runs |
| `GET .../report`, `.../report.json`, `.../report.html`, `.../export/{kind}.csv` | reports and exports |

## Tests

```bash
cd f1-setup-lab && ../.venv/bin/python -m pytest -q -m "not browser"   # backend, no simulator needed
../.venv/bin/python -m pytest -q -m browser                            # Chromium UI tests (needs Playwright)
```

Includes property tests for error mapping, experiment scoping, Speed Dreams unit conversion, setup-file round trips and failure handling.

## Built with Kiro

Spec-driven: [`.kiro/specs/f1-setup-lab-restoration`](../.kiro/specs/f1-setup-lab-restoration/) and [`f1-speed-dreams-simulation`](../.kiro/specs/f1-speed-dreams-simulation/)
(requirements, design, tasks). Steering, hooks and agents are in [`../.kiro`](../.kiro/). The full write-up is in [`../docs/KIRO-USAGE.md`](../docs/KIRO-USAGE.md).

## Limitations

Speed Dreams runs are verified only through the fake runner until the real-simulator suite is run; the simulator is verified on Linux with v2.4.2 only.
Single-process server, SQLite storage, no authentication. FastF1 and live F1 telemetry are not supported.