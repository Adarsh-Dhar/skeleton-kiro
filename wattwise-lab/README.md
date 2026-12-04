# WATTWISE LAB

**Application 2 of 2 built on the [TRIALFORGE SDK](../skeleton/README.md).** A browser workstation for **household electricity**: describe your tariff, your
electric car and the appliances you can move, and WATTWISE finds the cheapest evening schedule that **still leaves the car charged by the time it leaves**.

It is a completely different domain from [F1 SETUP LAB](../f1-setup-lab/README.md), on the same SDK, with no electricity code inside the SDK.

> **Zero fabricated input data.** A fresh install is empty: no example tariff, household, appliance, EV or meter file. Every input is yours (bill, meter export,
> appliance labels, vehicle documents) or cites a real source, and carries a source record. Missing data stays missing: projections are refused until it is entered.
> Schedule costs are **projections** from those inputs, never measurements. See [docs/DATA_SOURCES.md](docs/DATA_SOURCES.md).

<!-- SCREENSHOT 1: docs/images/01-overview.png
     WHAT: http://127.0.0.1:8002/#/ (Overview) with a household configured and at least one finished experiment: the cost gauge, the typical-day
     chart (load stacked over price bands), and the experiments list showing the saving found. Browser ~1280 px wide.
     Why: the landing page; shows the product in one image. -->

## What this app contains (and what the SDK provides)

The app owns **only electricity knowledge**: the household model, tariff library, the simulator adapter, meter-file import, and the screens.
All experiment machinery comes from `trialforge`, through its **public top-level API only** (checked by `tests/test_persistence_and_sdk.py`, which also
checks that the SDK source contains no electricity or F1 terms).

| App feature | TRIALFORGE SDK piece used |
|---|---|
| Experiment definition: variables (EV charge start, charger power, flexible-appliance start), cost objective, **departure-charge constraint** | `ExperimentSpec`, `Factor`, `Objective`, `Constraint`, `MeasurementDefinition`, `ExecutionPolicy` |
| Design: full / fractional factorial, one-factor-at-a-time, central composite, Box-Behnken, random | `ExperimentService.design` |
| Projecting a day's cost for a schedule | an **app-owned adapter** (`adapters/meter_adapter.py`) registered in an `AdapterRegistry` |
| Run, progress, cancel, retry failed runs, restart recovery | `LocalBackgroundRunner`, `ExperimentService.execute / cancel / retry_run / recover` |
| Attaching a meter CSV to a run: unit conversion, duplicate and out-of-order flags | `MeasurementEngine`, `ExperimentService.ingest_measurements` |
| Which choices move the bill: effects with 95% intervals, interactions, Type II ANOVA, best **feasible** schedule | `ExperimentService.analyse` |
| Cheapest schedule suggestions: Bayesian, Optuna, random, grid | `ExperimentService.optimise / add_runs` |
| HTML / JSON / CSV reports | `ReportEngine`, `ExperimentService.report` |
| Storage in the single root database `data/trialforge.db`, scoped to this app | `SQLiteExperimentRepository` (app-scoped subclass in `../db/scoped.py`) |

App-only tables in the same database: `ww_household`, `ww_tariff`, `ww_meter_import`, `ww_meter_reading`.

<!-- SCREENSHOT 2: docs/images/02-code-map.png
     WHAT: VS Code / Kiro explorer with wattwise-lab/backend/wattwise expanded: adapters/ (meter_adapter.py, household_model.py, meter_import.py),
     services/ (lab.py, tariffs.py, baseline.py, comparison.py), api/app.py. Editor open on adapters/meter_adapter.py at the adapter class
     (AdapterCapabilities / AdapterMetadata visible).
     Why: same framing as the F1 app, so a judge can compare both and see one SDK under two domains. -->

## The workflow

| Screen (route) | What you do |
|---|---|
| **Overview** (`#/`) | See a typical day against your tariff, the cost gauge, every experiment with its progress and the saving found |
| **Household** (`#/household`) | Edit tariffs (periods that wrap midnight, demand charge, tiered prices, tax; overlaps are explained as you type), the EV (battery, charge needed, departure time, charger capacity) and appliances. Every input carries a source |
| **New experiment** (`#/new`) | Pick the variables and ranges, the design method and a run budget |
| **Try a schedule** (`#/simulator`) | Move three sliders (charge start, charge rate, appliance start) and watch one day re-priced against today's schedule: cost, kWh, peak kW, charge at departure, cost by price period |
| **Setup / Runs** (`#/e/<id>/design`, `/runs`) | Run the design, watch progress, cancel, retry failed runs, open any run's day, attach a smart-meter CSV to a run |
| **Insights** (`#/e/<id>/analysis`) | Cost of every schedule, cost against peak demand, factor effects with 95% intervals, interactions, ANOVA, and which schedules failed the departure-charge constraint |
| **Improve** (`#/e/<id>/optimise`) | Compare the best schedule with today's day, ask for suggestions, run them, follow the history |
| **Export** (`#/e/<id>/report`) | Printable HTML report, JSON, CSV of schedules, measurements and effects |
| **Meter data** (`#/usage`) | Import your real meter export, see exactly how every row was read, get your measured baseline, compare actual usage with the optimised schedule |

<!-- SCREENSHOT 3: docs/images/03-household.png
     WHAT: http://127.0.0.1:8002/#/household : the tariff editor with at least two periods, plus the EV panel and the appliances table.
     Make sure a "source" field (type, name, document) is visible on at least one input.
     Why: shows "zero fabricated data": every input has a source. -->

<!-- SCREENSHOT 4: docs/images/04-try-a-schedule.png
     WHAT: http://127.0.0.1:8002/#/simulator : after moving the three sliders away from today's schedule. Show the KPI cards (cost per day,
     energy, peak, charge at departure) and the hourly load chart.
     Why: the most intuitive screen; makes the product understandable in five seconds. -->

<!-- SCREENSHOT 5: docs/images/05-new-experiment.png
     WHAT: http://127.0.0.1:8002/#/new : variables ticked (EV charging start, charger power, appliance start) with ranges, design method
     selected, charger-capacity field showing the value from the household, and the constraint sentence
     ("the car must reach at least X% by HH:MM") visible. -->

<!-- SCREENSHOT 6: docs/images/06-runs.png
     WHAT: http://127.0.0.1:8002/#/e/<experiment-id>/runs : all schedules projected (completed), progress bar full, run table visible.
     If you have a run with the meter-CSV attach panel, show it open in a second shot (06b). -->

<!-- SCREENSHOT 7: docs/images/07-insights.png
     WHAT: http://127.0.0.1:8002/#/e/<experiment-id>/analysis : the cost-of-every-schedule chart, the factor-effects chart with intervals,
     and the infeasible-schedules note (schedules that leave the car under-charged). Two shots if too tall (07a, 07b). -->

<!-- SCREENSHOT 8: docs/images/08-improve.png
     WHAT: http://127.0.0.1:8002/#/e/<experiment-id>/optimise : the best-schedule card ("X% below today", cost per day) and the
     suggestions list for one method. -->

<!-- SCREENSHOT 9: docs/images/09-report.png
     WHAT: http://127.0.0.1:8002/#/e/<experiment-id>/report : export buttons and the printable report preview (open
     /api/experiments/<id>/report.html in a new tab if the preview is not on the page, and screenshot that). -->

## Your real data

**Household settings** are stored on the server (`GET/PUT /api/household`), each input with its source. `GET /api/household` also returns `readiness` (what is missing) and
`current_schedule` (today's schedule). `POST /api/household/reset` clears everything and keeps a backup; `POST /api/household/restore` brings it back.

**Meter library** (`POST /api/meter/import/preview`, `POST /api/meter/import`, `GET /api/meter/imports[/{id}[/readings|/summary|/calibration]]`). The importer
(`adapters/meter_import.py`) reads configurable columns and delimiters, ISO timestamps with offsets or naive local time in a chosen time zone, average power (kW/W),
interval energy (kWh/Wh) or a cumulative register. Register resets, duplicates, out-of-order rows and gaps are reported, never silently fixed. The preview shows every
skipped or transformed row with its line number.

**Baseline.** Only days covered at least 95% count. With fewer than 7 complete days a warning says the baseline is unreliable. "Use as my household baseline" makes new
experiments start from your measured profile instead of an entered always-on load.

**Tariffs.** Weekday / weekend / individual-weekday and seasonal periods, fixed daily and monthly charges, tiered pricing, surcharge, tax, export credit and a demand charge.
No tariff is bundled: enter your own from your bill, with its source.

<!-- SCREENSHOT 10: docs/images/10-meter-import-preview.png
     WHAT: http://127.0.0.1:8002/#/usage during an import PREVIEW of your own meter CSV :
     source columns, how they were interpreted, converted readings next to original timestamps, and the skipped-rows list if any.
     Use your own meter export (an anonymised copy is fine). Do not use the demo-sandbox CSV here: the library rejects synthetic files.
     -->

<!-- SCREENSHOT 11: docs/images/11-usage-vs-optimised.png
     WHAT: the "My actual electricity usage vs optimised schedule" comparison (from #/usage after choosing an import and an experiment):
     daily usage bars, cost by tariff period, current vs best projected schedule, and the assumptions text. -->

## Reading the results honestly

* The recommended schedule is always the cheapest **measured, feasible** run. A schedule that leaves the car below the required charge is never recommended, even when cheaper.
* Effects are the change in daily cost from the low to the high end of each tested range (negative is cheaper).
* Costs are for one projected day on the tariff you entered. A **projected** saving is a model estimate; only a **measured schedule** (readings imported after you actually ran it) is evidence.

| Label | Meaning |
|---|---|
| `historical_measured` | your imported meter readings |
| `historical_measured_priced` | those readings priced with the tariff you entered |
| `owner_entered_base_load` | the always-on load you entered (no meter baseline) |
| `projected` | a model estimate for a schedule |
| `measured_schedule` | readings imported to a run after you used that schedule |

<!-- SCREENSHOT 12: docs/images/12-provenance-badges.png
     WHAT: any screen that shows the provenance badges next to figures (PROJECTED / MEASURED) , for example the Insights or Improve screen
     with a badge visible beside the cost numbers, and the "Projected = model results ... Measured = readings you imported" banner at the top. -->

## Run it

Requires Python 3.11+. From the repository root:

```bash
pnpm run start-wattwise   # http://127.0.0.1:8002   (WATTWISE_PORT to change)
```

The script builds the SDK wheel if missing, creates `wattwise-lab/.venv`, installs everything, migrates the database and starts the server. Interactive API docs:
<http://127.0.0.1:8002/api/docs>. State is in `data/trialforge.db` (`TRIALFORGE_DB` to change); restarting loses nothing. Runs independently of F1 SETUP LAB.

A synthetic sandbox pack is in [`demo-sandbox/`](demo-sandbox/README.md). It runs against its own database and is never mixed with real inputs; the meter library itself rejects synthetic files.

## Time convention

Schedule times are hours on a 24-hour window that **starts at 16:00**: 19 is 19:00 the same evening, 31.5 is 07:30 the next morning. The screens show clock times; the API uses the numbers.

## Tests

```bash
cd wattwise-lab && pip install -e ".[test]" && playwright install chromium
pytest        # API, household model, tariffs, meter import, persistence, SDK independence, browser workflow
```

`tests/props/` holds property tests (hypothesis) for the household model, tariffs, meter import and provenance; examples include charger-capacity validation, over-capacity and no-EV cases,
post-midnight schedules, slab-price monotonicity, import overlap detection and canonical round trips. The browser test walks the whole workflow with the mouse only.

## Built with Kiro

Spec-driven: [`.kiro/specs/wattwise-household-model-improvements`](../.kiro/specs/wattwise-household-model-improvements/) (requirements, design, tasks, with property-test results recorded per task).
Steering, hooks and agents are in [`../.kiro`](../.kiro/). The full write-up is in [`../docs/KIRO-USAGE.md`](../docs/KIRO-USAGE.md).

## Limitations

Costs are projections for one day on the tariff you entered; your supplier's billing rules and real usage change the real bill. The recommended schedule is only as good as the inputs.
Single-process server, SQLite storage, no authentication. Your supplier's exact export format may need manual column settings in the importer.