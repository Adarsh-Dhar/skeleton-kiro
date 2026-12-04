# TRIALFORGE: the skeleton SDK

TRIALFORGE (`skeleton/packages/trialforge-core`, Python package `trialforge`) is a **domain-independent SDK for planned experiments**.
You describe factors, objectives and constraints. It designs the runs, executes them through a pluggable *adapter*, cleans the
measurements, analyses the effects, proposes better settings, stores everything and writes the report.

It is the **skeleton** of this project: two unrelated applications ([F1 SETUP LAB](../f1-setup-lab/README.md) and
[WATTWISE LAB](../wattwise-lab/README.md)) are built on it, and a third domain (coffee roasting) runs on it, with no
domain code in the SDK.

> All example data is synthetic or simulated. There is no connection to any Formula 1 team, live telemetry or physical meter.

<!-- SCREENSHOT 1: docs/screenshots/sdk-architecture-diagram.png
     WHAT: the ASCII pipeline diagram below rendered as an image, OR a screenshot of this README section on GitHub.
     Optional if the text diagram renders fine on GitHub. -->

```text
ExperimentSpec ─► ExperimentDesigner ─► ExperimentService ─► MeasurementEngine ─► Analyzer ─► Optimizer ─► ReportEngine
 (factors,         (factorial, OFAT,     (lifecycle,         (units, quality,     (effects,    (GP/EI,       (JSON / CSV,
  objectives,       fractional, blocked,   adapters,           time series,         ANOVA,       Optuna,       versioned,
  constraints)      CCD, Box-Behnken)      retries, recovery)  provenance)          regression)  stopping)     reproducible)
                                                  └──────── SQLite / SQLAlchemy persistence (restart-safe) ────────┘
```

## How the SDK is made

### 1. Layers that only depend downward

The core is a layered library. A layer may import only the layers below it. `tests/test_architecture.py` holds the allowed-import
table (`LAYERS`) and fails the build if any file breaks it.

| Layer | Package | Responsibility |
|---|---|---|
| Foundation | `errors`, `utilities`, `definitions`, `events` | exception hierarchy, restricted expression evaluator, plug-in registry, event bus |
| Types | `models` | validated pydantic types (`ExperimentSpec`, `Factor`, `Objective`, `Constraint`, `Run`, results) and lifecycle tables |
| Data | `measurements`, `evaluation` | validation, unit conversion, quality flags, provenance, time series; one shared definition of *outcome / feasible / Pareto* |
| Engines | `designer`, `analysis`, `optimization`, `reporting` | design matrices, effects and ANOVA, Bayesian optimisation, report assembly |
| Contracts | `adapters` | adapter protocol, metadata, capabilities, `AdapterRegistry` |
| Storage | `persistence`, `history` | SQLAlchemy repository, migrations, job queue, read-only history |
| Orchestration | `execution` | `ExperimentService` (lifecycle, retries, recovery), `LocalBackgroundRunner` |

Full diagram and the data flow of one run: [docs/architecture/overview.md](docs/architecture/overview.md).

### 2. One public API, one adapter contract

* Everything an application may use is in `trialforge.__all__` (69 names). `tests/public_api_snapshot.txt` lists the names that
  must never disappear; additions are allowed.
* A domain plugs in by implementing one `ExperimentAdapter` and registering it in an `AdapterRegistry`. The spec selects it by name
  (`ExperimentSpec.adapter_name`). The adapter declares what it can do through `AdapterCapabilities`, and recovery after a crash is driven by those capabilities.
* **The core never imports an example or an application**, and never mentions a domain by name. Both are tested.
* Extension points (metric, transformation, objective, constraint, optimiser, report) are explicit registrations in `PluginRegistry`.
  There is no dynamic import, `eval`, `exec` or `pickle` in the source (tested).

### 3. Safe by construction

* The run is persisted as `RUNNING` **before** the adapter is called, so a crash is visible and never silently completed or repeated.
* A run, its raw and processed measurements and the experiment status are committed in **one transaction**.
* Raw measurements are never changed or deleted. Unit conversion keeps `raw_value` and `raw_unit`; outliers are flagged, not removed.
* Everything is seeded from `ExperimentSpec.random_seed`; no global random state.
* Statistics rules (steering): the run is the unit of analysis, treatments are never pooled, and an interval the data cannot support is
  reported as `evidence="insufficient"`. A heuristic is never presented as a calibrated prediction.

### 4. Built spec-first with Kiro

The SDK was built with Kiro in the structure below. Everything is committed in [`.kiro/`](.kiro/).

| Kiro feature | What is in the repo | Why it mattered |
|---|---|---|
| **Specs** | [`.kiro/specs/completion/`](.kiro/specs/completion/): `requirements.md` (R1 to R15), `design.md`, `tasks.md` | Every requirement has an ID that tasks and tests refer to; work resumed cleanly after interruptions |
| **Steering** | 6 files in [`.kiro/steering/`](.kiro/steering/): domain independence, architecture boundaries, testing requirements, public-API stability, coding conventions, statistical correctness | Stops "helpful" shortcuts that would leak a domain into the core or weaken a test |
| **Hooks** | 5 `PostFileSave` hooks in [`.kiro/hooks/`](.kiro/hooks/): affected tests, lint, architecture boundaries, package imports, integration tests | A regression shows up on the save that caused it |
| **Custom agents** | 6 agents in [`.kiro/agents/`](.kiro/agents/) generated from [`ownership.json`](.kiro/ownership.json): `contracts-owner`, `statistics-owner`, `execution-owner`, `designer-measurements-owner`, `optimisation-owner`, `examples-docs-owner` | Parallel agents with **disjoint file ownership**: each agent may write only its own paths (deny rule for everything else); shared types change only through `contracts-owner` |

<!-- SCREENSHOT 2: docs/screenshots/sdk-kiro-config.png
     WHAT: Kiro IDE with the file explorer open on skeleton/.kiro showing agents/, hooks/, specs/completion/, steering/ expanded,
     and the editor showing skeleton/.kiro/ownership.json. One window, both visible. -->

## Install

```bash
pip install -e ./packages/trialforge-core            # core (Python 3.11+)
pip install -e "./packages/trialforge-core[optuna]"  # + Optuna optimisation strategy
pip install -e "./packages/trialforge-core[dev]"     # + tests, reference implementations, ruff
```

## Thirty-second tour

```python
# docs-test
import asyncio
from trialforge import (
    AdapterRegistry,
    Analyzer,
    ExperimentService,
    ExperimentSpec,
    Factor,
    MeasurementDefinition,
    Objective,
    Optimizer,
)
from examples.third_domain_adapter.adapter import CoffeeRoastAdapter

spec = ExperimentSpec(
    experiment_id="readme-roast",
    name="Roast study",
    factors=[
        Factor(name="temperature", factor_type="continuous", lower=195, upper=215, unit="degC"),
        Factor(name="duration", factor_type="continuous", lower=6, upper=14, unit="min"),
        Factor(name="airflow", factor_type="continuous", lower=0, upper=100, unit="percent"),
    ],
    objectives=[Objective(metric="quality", direction="maximize")],
    measurement_definitions=[
        MeasurementDefinition(metric="quality", unit="score"),
        MeasurementDefinition(metric="moisture", unit="percent"),
        MeasurementDefinition(metric="colour", unit="index"),
    ],
    design_method="central_composite",
    run_budget=40,
    random_seed=7,
)


async def main():
    registry = AdapterRegistry()
    registry.register(CoffeeRoastAdapter())
    service = ExperimentService(registry=registry)
    result = await service.run(spec)  # design + execute, persisted automatically
    analysis = Analyzer().analyse(result)
    print(len(result.runs), "runs; best run:", analysis.best_run_id)
    print(Optimizer().suggest(spec, result, count=1)[0].rationale)


asyncio.run(main())
```

Run it from the repository root (so that `examples` is importable): `python -m examples.quickstart` runs a longer version.

<!-- SCREENSHOT 3: docs/screenshots/sdk-quickstart-output.png
     WHAT: terminal after running `python -m examples.quickstart` from skeleton/ (venv active), showing the run count and the best-run line.
     Crop to the output only. -->

## Proof that it is a skeleton: three adapters, zero core changes

| Example | Domain | Data |
|---|---|---|
| [`f1_simulator_adapter`](examples/f1_simulator_adapter/adapter.py) | vehicle setup | **synthetic** vehicle model |
| [`wattwise_meter_adapter`](examples/wattwise_meter_adapter/adapter.py) | household electricity | **simulated** smart meter, tariff costing |
| [`third_domain_adapter`](examples/third_domain_adapter/adapter.py) | coffee roasting | **synthetic** deterministic roaster |

One contract suite (`tests/contracts/test_adapter_contract.py`) runs against **all** adapters. A new domain needs a new adapter and nothing else; if it needs a core change,
that is treated as a design bug in the core. The two real applications install the built wheel from `dist/` like any third-party package.

<!-- SCREENSHOT 4: docs/screenshots/sdk-tests-passing.png
     WHAT: terminal in skeleton/ after `python -m pytest -q`, last lines visible with the pass count (the run I made: 316 passed, 1 skipped).
     Re-run it yourself and screenshot your own result. Do not edit the numbers. -->

## What it does

* **Designs**: full factorial, OFAT, random, fractional factorial (defining relations, alias structure, resolution), blocked, central composite, Box-Behnken, sequential extension. Seeded and reproducible.
* **Execution**: lifecycle state machine, several adapters per experiment, retries, idempotency, cancellation, delayed measurements, concurrency limits, timeouts, restart recovery.
* **Measurements**: validation, unit conversion, quality flags (invalid / missing / outlier / sensor warning), time series, derived metrics, provenance.
* **Statistics**: per-treatment and per-level comparisons (no pooling), Welch / paired / bootstrap intervals, one-way and Type II factorial ANOVA, OLS with diagnostics, interactions, constraint-aware Pareto analysis.
* **Optimisation**: Gaussian-process Bayesian optimisation with Expected Improvement, constraint feasibility, multi-objective (ParEGO), Optuna, grid / random, quadratic response-surface search, stopping rules.
* **Persistence**: SQLAlchemy (SQLite default), transactional commits, durable job queue, migration from 0.1 databases, run-extra job records.
* **Reports**: versioned JSON and CSV with reproducibility metadata.

## Documentation

| | |
|---|---|
| Getting started | [Installation](docs/getting_started/installation.md) · [Quickstart](docs/getting_started/quickstart.md) |
| Concepts | [Architecture](docs/architecture/overview.md) · [Statistical methods](docs/architecture/statistics.md) · [Execution & recovery](docs/architecture/execution_and_recovery.md) |
| Building apps | [Adapter development guide](docs/adapter_development/guide.md) · [Tutorial: from design to report](docs/tutorials/first_experiment.md) · [Tutorial: optimisation loop](docs/tutorials/optimisation_loop.md) |
| Reference | [API reference](docs/api_reference/index.md) (generated) · [Limitations](docs/limitations.md) |
| Project | [Kiro spec, steering and hooks](.kiro/) |

## Tests

```bash
cd skeleton && python -m pytest -q       # unit, integration, contract, regression, architecture, docs
```

Layers of tests: `unit/`, `integration/` (including simulated process death against a file database), `contracts/`, `regression/` (one test per fixed defect),
and root `tests/` for architecture, public-API snapshot and docs (every `# docs-test` snippet is executed).

See [Limitations](docs/limitations.md) before relying on the SDK for anything important.