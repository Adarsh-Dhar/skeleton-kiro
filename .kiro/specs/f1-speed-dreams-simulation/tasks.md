# Implementation Plan: F1 SETUP LAB with Speed Dreams, Historical and Telemetry Removal (v3.0.0)

## Overview

The implementation language is Python (FastAPI, SQLAlchemy, SQLite) with a static JavaScript frontend and shell scripts, matching the existing code and `design.md`. Hypothesis is already in the test extras (added by `f1-setup-lab-restoration`).

The plan has one rule: **the test suite is green after every top-level task.** Task 1 freezes current behaviour. Tasks 2 and 3 are manual gates (user decisions, then a real Speed Dreams discovery spike) that must finish before any adapter code. Tasks 4 to 7 remove OpenF1, historical and telemetry features in a safe order (frontend, API and service, backend package, scripts and configuration, tests) and then handle the database. Tasks 8 to 14 build the Speed Dreams integration bottom-up (provenance, factor mapping, runner, adapter, API, UI). Task 16 updates report wording, task 17 adds the opt-in real-simulator validation, task 18 covers documentation, task 19 adds the completion audit and the final checks, and task 20 regenerates `proof-of-run/`.

Paths are relative to the workspace root. `f1-setup-lab/` is the app (`f1lab` package), `db/` is the Root_DB package, `scripts/` holds shell scripts. Property tests use Hypothesis, each tagged `# Feature: f1-speed-dreams-simulation, Property N: <text>`, with at least 100 examples.

Hard rules for every task:
- `skeleton/packages/trialforge-core/src` and `wattwise-lab/` are never edited. The Public_API_Snapshot file stays byte-identical.
- Migrations 1 to 15 are never renumbered and never change in effect.
- Speed Dreams files are never copied, vendored or hand-written into the repository. Tests that need a car setup XML generate one in a temporary directory following the structure recorded in the Discovery_Findings. Only real captured result and log files may be committed (Requirement 2.14, 2.15, 4.11).
- When a task deletes code, it deletes the tests that exercise only that code in the same task, so the suite stays green. Task 4.5 completes and verifies the test removal.
- Until task 8 moves them, `notice_for` and the label constants stay in `f1lab/__init__.py`, so that earlier tasks do not break.

## Tasks

- [x] 1. Baseline snapshot (before any change)
  - [x] 1.1 Record the route list
    - Write a generator script `f1-setup-lab/scripts/gen_baseline.py` that loads the unmodified app and writes every route (method, path, request and response schema names) to `f1-setup-lab/tests/fixtures/baseline_routes.json`
    - Record `/api/meta` top-level keys
    - The script and the fixture are deleted in task 4.4 or 4.5 once the removed routes are gone, except `baseline_routes.json`, which is kept as the reference for the retained routes
    - _Requirements: 12.7, 12.4_
  - [x] 1.2 Record the test results baseline
    - Run the root, `f1-setup-lab`, `wattwise-lab` and `skeleton` test suites on the unmodified tree
    - Save pass, fail, skip counts and the base git commit hash to `f1-setup-lab/tests/fixtures/baseline_results.json`
    - Save the full list of WATTWISE test identifiers and pass counts to `f1-setup-lab/tests/fixtures/baseline_wattwise_tests.json`
    - _Requirements: 10.2, 18.1, 18.2_
  - [x] 1.3 Record the retained-test name list per area
    - Write `f1-setup-lab/tests/fixtures/retained_tests.json` mapping each area (synthetic model, experiment design, run monitor, analysis, optimisation, experiment report) to the pre-removal test node ids that cover it and are not removed by Requirement 17.1
    - Add `f1-setup-lab/tests/test_retained_coverage.py`, which fails and lists every recorded name that is missing or no longer collected
    - _Requirements: 17.4, 10.2_
  - [x] 1.4 Record the schema 0 to 15 snapshot
    - Migrate a fresh file database from 0 to 15 with the current code
    - Save for every table the `sqlite_master` SQL, `PRAGMA table_info`, `index_list` and `foreign_key_list` (columns, types, nullability, defaults, indexes, constraints) to `db/tests/fixtures/schema_0_to_15.json` (use the directory the existing migration tests already use for fixtures)
    - Add a test that migrates 0 to 15 with the code under test and compares to the snapshot
    - _Requirements: 15.6, 15.4_
  - [x] 1.5 Record the imported-CSV provenance marker format
    - Inspect the current `lab.py` (`LABEL_IMPORTED`, `LABEL_MIXED`, `_with_source`) and the stored measurement `payload_json`
    - Write the exact marker keys and values, with one example row for each of imported and mixed, to `db/tests/fixtures/imported_provenance_markers.json`, so Migration_16 relabelling can be written after the code is deleted
    - Record the list of Historical_Tables found by searching `db/models/` and `db/migrations/` in the same file
    - _Requirements: 16.1, 16.9_

- [x] 2. Confirm pending design decisions (manual gate)
  - [x] 2.1 Ask the user to confirm and record the decisions
    - Use the user_input tool to confirm: (1) default Simulation_Source `speed_dreams` when detected, (2) imported-CSV runs keep and relabel versus delete, (3) the "telemetry report" interpretation, (4) whether the maximum experiment duration is fixed now or set after Discovery measures run time
    - Record each answer, with the date, in the "Decisions pending user review" table of `.kiro/specs/f1-speed-dreams-simulation/design.md` by changing the status column to "confirmed" with the chosen value
    - Tasks 3.3 (max duration), 6.5 and 6.6 (relabel or delete) and 14.2 (default source) must follow the recorded values
    - Do not change `requirements.md` or `.config.kiro`
    - _Requirements: 1.2, 1.3, 10.6, 16.9, 16.10_

- [x] 3. Speed Dreams discovery spike (manual gate, before any adapter code)
  - [x] 3.1 Install Speed Dreams and run the launch and setup experiments (manual)
    - Install through Flathub `org.speed_dreams.SpeedDreams` on Linux and record `flatpak info` output
    - Find and record the non-interactive command line, display need and exit code of a completed session
    - Record Windows and macOS capability as confirmed or not confirmed
    - Find the Setup_File and Session_Config paths and XML structure, and the min, max and unit of each candidate parameter
    - Find where results and logs are written, and classify lap time, sector time, speed, damage and tyre data
    - Record the decision on each community telemetry project
    - Writes only to `design.md` (Discovery Findings) and to local scratch outside the repository
    - _Requirements: 2.1, 2.2, 2.3, 2.4, 2.5, 2.6, 2.7_
  - [x] 3.2 Measure determinism, duration and parallel safety (manual)
    - Run one configuration at least 10 times for noise (standard deviation) and determinism, at least 3 timed runs for session duration with CPU model and core count, and a parallel test with at least 2 instances and the Run_Directory mechanism
    - For each capability not confirmed, record what was tried, the outcome and a fallback design
    - Name the default car and default track, each with at least one verified fact
    - _Requirements: 2.8, 2.9, 2.10, 2.11, 2.13_
  - [x] 3.3 Capture fixtures and update the design tables
    - Store a real result file and log under `f1-setup-lab/tests/fixtures/speed_dreams/`, with the Speed Dreams version written next to each file; if none can be captured, mark them "not captured" with the reason and create no file
    - Replace the provisional Factor Mapping table, the Metric Derivation table (Derivable_Metric per metric with source and formula), `max_concurrency`, the maximum experiment duration setting default, and the physical-sanity predictions (sign of top speed and lap time change for more downforce) in `design.md`
    - Replace each "not confirmed" row in Discovery Findings with the measured result or the fallback
    - _Requirements: 2.12, 2.14, 2.15, 3.5, 3.7, 6.3, 6.4, 10.6, 11.10_
  - [x] 3.4 Add the discovery completeness test
    - Add `f1-setup-lab/tests/test_discovery_findings.py`, which reads `design.md` and fails if any required Discovery_Findings subsection (launch, platforms, setup files, results, community projects, determinism, duration, parallel, derivable metrics, default car and track, fixtures) is missing, or marks an item "not confirmed" without a fallback
    - The test fails if `tests/fixtures/speed_dreams/` contains files while the findings say "not captured"
    - _Requirements: 2.1, 2.11, 2.15_

- [x] 4. Remove OpenF1, historical and telemetry features
  - [x] 4.1 Remove frontend code
    - Delete `frontend/hist_analysis.js`, `hist_picker.js`, `hist_race.js` and their script tags in `index.html`
    - Remove the "Historical F1" nav group and "Telemetry import" link so navigation lists exactly "Dashboard" and "Experiments"
    - In `app.js` remove the `#/hist`, `#/sessions`, `#/standings`, `#/season`, `#/telemetry` routes; any former hash route and its sub-paths show the Dashboard with only Dashboard active and 0 console errors
    - In `setup_lab.js` remove telemetry tabs, import panels, the Import telemetry run action and Setup_Link views
    - Remove every `charts.js` function and `style.css` rule that no remaining view references
    - Delete the frontend tests that exercise only the removed code (`test_frontend_csv_import.py`, `test_frontend_hist_analysis_node.py`, `test_frontend_setup_link_node.py`, `test_ui_openf1*.py`, `test_ui_csv_import.py`) and update the remaining frontend tests
    - Run `node --check` on every remaining JavaScript file
    - _Requirements: 13.1, 13.2, 13.3, 13.4, 13.5, 13.6, 13.7_
  - [x] 4.2 Remove API routes, schemas and service methods
    - In `f1lab/api/app.py` delete every `/api/historical/*`, `/api/telemetry/preview`, `/api/experiments/{id}/telemetry`, `/api/experiments/{id}/runs/{run_id}/telemetry` and `/api/demo/*.csv` route, the OpenF1 and CSV exception handlers, and the `HistoricalService` construction and lifespan calls
    - In `api/schemas.py` delete `SetupLinkRequest`, `TelemetryRequest` and every `Csv*` class
    - In `services/lab.py` delete `telemetry_preview`, `import_session`, `attach_telemetry`, `telemetry`, `session_lap_values`, `setup_link_options`, `setup_link`, `linked_experiments`, `source_facts`, `require_source_facts`, `MissingSourceField`, `SetupLinkError` and the imported-run logic; remove `telemetry_columns`, `modules`, `provider` and `first_year` from `/api/meta`
    - Add `f1-setup-lab/tests/test_removed_routes.py`: every HTTP method on every removed path answers 404 for existing and non-existing ids
    - Delete the tests that exercise only the removed routes
    - _Requirements: 12.3, 12.4, 12.5, 12.7_
  - [x] 4.3 Remove the backend package code
    - Delete `f1lab/integrations/` entirely and `f1lab/adapters/telemetry.py`
    - Remove every remaining import of them; keep `notice_for` and labels in `f1lab/__init__.py` for now but drop `HISTORICAL_NOTICE` and the historical entry of `NOTICES`
    - Delete tests that exercise only the deleted modules (`test_openf1*.py`, `openf1_fakes.py`, `test_historical_repository.py`, `test_csv_*.py`, `test_prop_csv_*.py`, `test_prop_historical_*.py`, `test_phase1_*.py`, `test_prop_phase1_*.py`, `test_job_row_progress.py`)
    - Add `f1-setup-lab/tests/test_import_clean.py`: importing `f1lab.api.app` in a fresh process leaves no module in `sys.modules` whose name contains `historical`, `openf1` or `csv_`
    - `db/frames.py` stays until task 6.4 because migrations still import models
    - _Requirements: 12.1, 12.2, 12.6, 12.8, 12.9_
  - [x] 4.4 Remove scripts, data files and configuration
    - Delete `f1-setup-lab/data/demo_telemetry.csv` and `demo_telemetry_ms.csv`
    - Delete `f1-setup-lab/scripts/gen_historical_manifest.py`, `import_historical.py`, `inspect_historical_session.py`, `refresh_openf1_fixtures.py`, and `_common.py` unless a remaining script imports it
    - Remove `data/openf1-cache/` and `f1-setup-lab/data/historical/` from `.gitignore`; do not touch any local `data/openf1-cache/` directory
    - Remove `certifi`, `python-multipart`, `pandas` and `numpy` from `f1-setup-lab/pyproject.toml` only where no import remains in `f1-setup-lab/backend` or `f1-setup-lab/tests` (search before deleting each)
    - Clean `scripts/start-f1.sh`, `scripts/lib/common.sh`, `package.json` and `scripts/sync_kiro_config.py` of `openf1`, `historical`, `telemetry import`, `telemetry-import` and `csv` mentions; remove the `RUN_NETWORK_TESTS` OpenF1 live step from `scripts/check-release.sh`
    - Delete OpenF1 and CSV screenshots under `f1-setup-lab/test-results/`
    - Update `test_verification_scripts.py` for the changed scripts
    - _Requirements: 14.1, 14.2, 14.3, 14.4, 14.6, 14.7, 14.8, 14.9, 17.2_
  - [x] 4.5 Prune and delete the remaining listed tests
    - Delete every file in Requirement 17.1 that still exists (`test_ui_openf1*.py`, `test_prop_setup_link.py`, `test_setup_link_basic.py`, `test_report_gaps_trends_weather.py`, `csv_fixtures/`, `csv_strategies.py`, `fixtures/openf1/`, `fixtures/historical_routes.json`, `fixtures/phase1_*`, `restoration_manifest.json`, `restored_schema.json`, `schema_pre_restoration.json`)
    - Remove every Removed_Feature reference from `conftest.py`, `nav_helpers.py`, `test_api_workflow.py`, `test_backend_restoration.py`, `test_frontend_setup_lab.py`, `test_frontend_build.py`, `test_provenance.py`, `test_vehicle_and_telemetry.py` (keep the vehicle model half), `test_notices.py`, `test_notice_locations.py`, `test_verification_scripts.py`, `test_prop_demo_names.py`, `test_prop_unexpected_errors.py`, `test_analysis_purity.py` and `test_continuous_analysis.py`
    - Delete the Frontend reference script `gen_baseline.py` route section for removed routes if no longer meaningful, keeping `baseline_routes.json`
    - Run `test_retained_coverage.py` and confirm no recorded name is missing
    - _Requirements: 17.1, 17.3, 17.4_

- [ ] 5. Checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

- [x] 6. Database: frozen DDL, model cleanup and Migration 16
  - [x] 6.1 Convert migrations 2, 3, 7, 14 and 15 to Frozen_DDL
    - Rewrite the five migrations in `db/migrations/versions.py` so they issue literal `CREATE TABLE`, `ALTER TABLE` and `CREATE INDEX` statements written from `db/tests/fixtures/schema_0_to_15.json`, with no import of `db.models` historical classes (pattern of `_M006_DDL` and `game_data.py`)
    - Keep migration numbers, names and effect unchanged
    - Run the schema-equivalence test of task 1.4: 0 to 15 with the new code equals the snapshot exactly
    - _Requirements: 15.4, 15.6_
  - [x] 6.2 Review migrations 8, 9, 10 and `game_data.py`
    - Confirm by test that migrations 8, 9 and 10 produce the same schema and data as before from a database at the preceding version; change them only if they import a model that task 6.3 deletes
    - Update `tests/test_migrate_to_root_db.py`, `test_migration6_11_schema.py`, `test_migration9_*.py`, `test_models_migration9.py` and `test_migration10_game_removal.py` so they reference no removed model
    - _Requirements: 15.5, 15.9_
  - [x] 6.3 Delete the historical models and guard entries
    - Remove every model for a Historical_Table from `db/models/f1.py` (including the `_frame_table` factory classes and `ImportJob`), keeping the setup-experiment ownership model unchanged
    - Remove the `historical` domain and `HISTORICAL_TABLES` from `db/guard.py`, keeping the `setup` domain unchanged
    - Update `tests/test_app_scoping.py`, `test_write_guard.py` and `test_docs_restoration.py`
    - _Requirements: 15.1, 15.2, 15.9_
  - [x] 6.4 Delete `db/frames.py` and the root pandas dependency
    - Delete `db/frames.py` and any helper only it used
    - Remove `pandas>=2.0` from the root `pyproject.toml` after confirming no `import pandas` or `import numpy` remains under `db/`
    - Add a test that `db`, `db.scoped` and `db.migrations.game_data` import in a process where `pandas` is blocked
    - _Requirements: 15.3_
  - [x] 6.5 Implement Migration 16 and its backup
    - Add `_m016_remove_historical_and_telemetry` and register `Migration(16, ...)` as the last entry in `MIGRATIONS`, so `latest_version()` returns 16
    - Relabel imported-CSV measurement provenance to `"imported measurement (source removed)"` by parsing the JSON and editing only the provenance marker, using the formats recorded in task 1.5; remove telemetry wording; delete no run
    - Follow the decision recorded in task 2.1; if the user chose delete, implement that alternative and document its consequences
    - Drop `f1_hist_*`, `f1_csv_upload`, `f1_import_job` and every per-frame table with `DROP TABLE IF EXISTS`, children before parents, in the same transaction as the relabel
    - Add `16` to `BACKUP_MIGRATIONS` in `db/backup.py` (file `trialforge.before-migration-16.db` under `data/backups/<YYYYMMDDTHHMMSSZ>/`); a backup failure aborts before any statement runs
    - Touch no SDK table, `ww_*` table or `app_experiment_owner`
    - _Requirements: 15.7, 15.8, 15.11, 15.12, 16.1, 16.2, 16.3, 16.4, 16.5, 16.6, 16.7, 16.8, 16.9, 16.11_
  - [x] 6.6 Write the Migration 16 example tests
    - Cover a fresh database (0 to 16, no Historical_Table, version 16), an upgrade from 15 with real rows in every Historical_Table, an upgrade with WATTWISE data present, a backup whose per-table row counts match the source, a re-run at 16 that changes nothing and creates no backup, a database with some tables already absent, a backup failure (version stays 15, no complete-looking backup), and a mid-migration failure (rollback to 15, error names the failing statement)
    - Assert every non-Historical_Table keeps identical row SHA-256 hashes and F1 experiment and measurement row counts
    - Assert both apps answer `/api/health` with HTTP 200 on a version 16 database
    - _Requirements: 15.7, 15.8, 15.11, 15.12, 16.2, 16.3, 16.4, 16.5, 16.6, 16.7, 16.8, 16.12, 16.13_
  - [x] 6.7 Write property tests for Migration 16
    - **Property 12: Migration 16 is idempotent and transactional**
    - **Property 13: Migration 16 preserves every non-historical row**
    - **Property 14: Imported-CSV provenance relabelling is total and idempotent**
    - **Validates: Requirements 15.7, 15.8, 15.11, 15.12, 16.1, 16.4, 16.5, 16.6, 16.7, 16.8, 16.9**
  - [x] 6.8 Delete the superseded migration test
    - Delete `tests/test_migration_f1_openf1_only.py` after confirming that the Migration 16 tests cover the cleanup it checked
    - _Requirements: 15.10_

- [ ] 7. Checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

- [x] 8. Provenance module and simulation modes
  - [x] 8.1 Create `f1lab/provenance.py`
    - Define `LABEL_SYNTHETIC = "SYNTHETIC"`, `LABEL_SPEED_DREAMS = "SPEED DREAMS SIMULATION"`, `MODES = ("synthetic", "speed_dreams")`, `notice_for(mode)` (unknown value raises, no default) and `guard_synthetic`
    - Use the Speed Dreams notice text of Requirement 8.3 and keep the existing synthetic notice
    - Move all uses from `f1lab/__init__.py` to the new module, remove the old constants including `LABEL_IMPORTED` and `LABEL_MIXED`, and import nothing from a removed module
    - _Requirements: 8.1, 8.2, 8.3, 8.4, 12.6_
  - [x] 8.2 Write unit tests for the provenance module
    - Exactly two labels, both notices verbatim, `notice_for` raises on any other value including `imported`, `guard_synthetic` behaviour, no forbidden phrase ("Formula 1 car", real team names) in either notice
    - Update `test_provenance.py`, `test_notices.py`, `test_notice_locations.py`
    - _Requirements: 8.1, 8.2, 8.3, 8.4, 8.7_

- [x] 9. Factor mapping
  - [x] 9.1 Implement parameter references, unit conversion and Setup_File reading
    - Create `f1lab/adapters/speed_dreams/__init__.py` and `factor_mapping.py` with `ParameterRef(section, attribute, unit, min, max)`, `to_sim_unit` and `from_sim_unit` (pure functions), and `FactorMapping.mapped_factors(car)` reading min, max and unit from the car's Setup_File using the structure recorded in task 3.3
    - Raise an error naming the car and the missing item when the file is missing, unreadable, or lacks a minimum or maximum; apply no default range
    - Enforce one parameter per Mapped_Factor and no two factors on the same section and attribute pair; expose Discovered_Parameters with their real range and unit
    - Import only from the top level of `trialforge` where `trialforge` is used
    - _Requirements: 5.1, 5.2, 5.3, 5.4, 5.6, 5.12_
  - [x] 9.2 Write property test for unit conversion
    - **Property 1: Factor-mapping unit round trip**
    - **Validates: Requirements 5.3**
  - [x] 9.3 Implement Setup_File writing and read-back
    - Add writer and reader: write every parameter the configuration sets and leave all other parameters at the car's own value; a value outside the range raises, writes no clamped value and leaves an existing file unmodified
    - Tests build car setup XML in a temporary directory from the recorded structure, never from a committed Speed Dreams file
    - _Requirements: 5.9, 5.10, 5.11_
  - [x] 9.4 Write property test for the Setup_File round trip
    - **Property 2: Setup_File write/read round trip**
    - **Validates: Requirements 5.9, 5.10**
  - [x] 9.5 Implement configuration validation
    - Add `validate_configuration(car, config)`: accept values equal to min or max, reject out-of-range values, unknown parameters and Unmapped_Factors with an `AdapterError` naming every offender and its value, before anything is written
    - _Requirements: 5.5, 5.7, 5.8_
  - [x] 9.6 Write property test for rejection
    - **Property 5: Out-of-range and unmapped configurations are rejected before any process starts**
    - Assert no Run_Directory is created and every Setup_File is unchanged
    - **Validates: Requirements 5.5, 5.8**
  - [x] 9.7 Write property test for boundary acceptance
    - **Property 6: Boundary values are accepted**
    - **Validates: Requirements 5.7**

- [x] 10. Runner abstraction
  - [x] 10.1 Implement the Runner protocol and the FakeRunner
    - Create `f1lab/adapters/speed_dreams/runner.py` with `Runner`, `RunHandle`, `RunOutcome` and `FakeRunner`
    - `FakeRunner` writes result and log files in the shape of the real captured fixtures (or, when fixtures are "not captured", the format recorded in the findings), with configurable delay, exit code and crash mode, and needs no subprocess, display or network
    - _Requirements: 11.1, 7.6_
  - [x] 10.2 Implement the RealRunner
    - Use `SPEED_DREAMS_BIN` first, then the settings field; start the process with the command line recorded in task 3.1 in a new process group with an isolated `--localdir` inside the Run_Directory
    - Capture stdout and stderr into the Run_Directory; enforce the per-run timeout (10 to 3600 seconds, default 600)
    - On timeout or cancel send a graceful stop, kill the group after 10 seconds, keep captured output; on shutdown terminate every started process and its children within 15 seconds
    - Apply the `xvfb-run` or display fallback only as recorded in the Discovery_Findings
    - _Requirements: 7.1, 7.2, 7.3, 7.4, 7.5, 7.6, 4.10_
  - [x] 10.3 Write runner tests with a stub executable
    - Use a small script generated in a temporary directory (not a Speed Dreams file) to test normal exit, timeout, cancel (status `cancelled` within 15 seconds), kill after 10 seconds, shutdown cleanup (list child processes after shutdown), output capture after exit, timeout, cancel and kill, executable missing and not executable, and `SPEED_DREAMS_BIN` precedence
    - _Requirements: 7.1, 7.2, 7.3, 7.4, 7.5, 7.6, 7.7_

- [ ] 11. Checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

- [x] 12. Status probe, result parser and Speed_Dreams_Adapter
  - [x] 12.1 Implement the SimulatorStatusProbe
    - Create `f1lab/adapters/speed_dreams/status.py` with `SimulatorStatus` and `SimulatorStatusProbe.check(timeout_s=5.0)`: exactly one reason in the order executable missing, not executable, version unsupported, data directory missing; empty car, track and AI driver lists on failure; no Speed Dreams session is started; ISO 8601 time with offset; a timeout reports "check timed out" and keeps the previous successful result
    - Read the supported versions from the Discovery_Findings values
    - _Requirements: 9.1, 9.4, 9.6, 9.7, 9.9, 7.8_
  - [x] 12.2 Implement the result parser
    - Create `result_parser.py` with `parse_result(run_dir)` returning raw per-lap and per-run values with units and event flags, applying no rounding, correction or dropping, raising `AdapterError` naming the expected path or the first parse error
    - Implement only the metrics that the Discovery_Findings mark as Derivable_Metric, documenting each formula in the module docstring
    - _Requirements: 6.1, 6.2, 6.3, 6.4, 6.6, 6.8, 6.9, 7.10, 7.11_
  - [x] 12.3 Implement SpeedDreamsAdapter
    - Create `f1lab/adapters/speed_dreams_adapter.py` implementing `metadata`, `capabilities`, `validate`, `prepare`, `execute_run`, `execute`, `collect_result`, `status`, `cancel` and `shutdown`, importing only from the top level of `trialforge`
    - Metadata: `synthetic=False`, `domain="motorsport setup"`, description "Speed Dreams racing simulator (open source, not Formula 1)"; capabilities `max_concurrency` from the findings (1 unless confirmed), `idempotent=True`, `retryable=True`, `resumable` per the findings and the restart test
    - Derive the Simulation_Seed from `run_id` alone; return the cached result for a repeated `run_id` without starting a process; create a fresh empty Run_Directory outside the user's Speed Dreams directory per run and keep it until the experiment is deleted; share no mutable state between runs
    - Return `ExecutionResponse(completed=True, ...)` with version, car, track and Run_Directory path in metadata, and measurements with source `speed-dreams <version>`; record off-track, crash and damage events in lap measurement metadata
    - Raise the `AdapterError` types and retryability of the design's error table: validation and missing items not retried, non-zero exit and timeout retryable, missing or unparseable result not retried, and a missing metric names the metric
    - _Requirements: 3.1, 3.2, 3.3, 3.5, 3.6, 3.7, 3.8, 3.9, 3.10, 3.11, 4.1, 4.2, 4.4, 4.5, 4.6, 4.7, 4.8, 4.9, 6.1, 6.7, 6.10, 7.7, 7.8, 7.9, 7.10, 7.11, 7.12_
  - [x] 12.4 Write property tests for idempotency and isolation
    - **Property 3: Idempotent execution with no duplicate process**
    - **Property 4: Concurrent runs share no mutable state**
    - **Validates: Requirements 3.8, 3.9, 4.2**
  - [x] 12.5 Write property test for the seed and adapter validation
    - **Property 9: Simulation_Seed is a pure function of run_id**
    - Re-assert Properties 5 and 6 through the adapter `validate` with the FakeRunner
    - **Validates: Requirements 4.5, 5.5, 5.7, 5.8**
  - [x] 12.6 Write property tests for measurement integrity
    - **Property 7: Measurements are passed through unmodified**
    - **Property 8: Off-track/crash/damage flags are preserved, never dropped**
    - **Validates: Requirements 3.10, 3.11, 6.10**
  - [x] 12.7 Write property tests for failure handling
    - **Property 10: A missing or unparseable result file always raises, never partially succeeds**
    - **Property 11: Timeout always terminates the process and never returns success**
    - **Validates: Requirements 4.9, 7.3, 7.10, 7.11**
  - [x] 12.8 Write the adapter contract tests
    - Base them on `skeleton/packages/trialforge-core/tests/contracts/test_adapter_contract.py`, using the FakeRunner with no installation, no display and network blocked
    - Cover protocol conformance, metadata, `validate`, units, determinism, concurrency limits, cancellation, timeout, and a complete experiment through `ExperimentService`
    - Add an architecture test that the adapter source imports only from the top level of `trialforge`, a duplicate `AdapterRegistry` name test, and a restart test that decides `resumable`
    - Add a test that `skeleton` source contains no Speed Dreams knowledge and that the Synthetic_Adapter output is identical to the baseline
    - _Requirements: 3.1, 3.2, 3.4, 3.5, 3.7, 3.12, 8.10, 11.1, 11.2_
  - [x] 12.9 Write the status, parser and failure-message tests
    - One test for each of Requirement 7.7 to 7.12, each asserting the exact `AdapterError` message; probe reason order, timeout and cached result tests; metric tests (one `lap_time` per lap, greater than 0, units converted with the original unit recorded, absent metric not fabricated)
    - Parser tests run against the real fixtures and fail, never skip, when a fixture is missing
    - _Requirements: 6.1, 6.2, 6.3, 6.6, 6.7, 6.8, 6.9, 7.7, 7.8, 7.9, 7.10, 7.11, 7.12, 9.4, 9.6, 11.3, 11.5_

- [x] 13. LabService wiring and API
  - [x] 13.1 Wire the Speed Dreams source into LabService
    - Add `_build_speed_dreams_spec` (factors from `FactorMapping.mapped_factors(car)`, metadata `mode`, car, track, ai_driver, session_type, laps) and select the adapter through `ExperimentSpec.adapter_name`; keep `_build_synthetic_spec` behaviour unchanged
    - `measurement_definitions()` for `speed_dreams` offers only Derivable_Metrics
    - Validate `run_budget` as a whole number from 1 to the largest N whose total duration fits the maximum experiment duration setting, and compute the estimated total run time in minutes rounded up
    - Make `mode` immutable once stored
    - _Requirements: 1.7, 1.10, 3.12, 6.5, 6.6, 10.1, 10.6, 10.7, 10.8_
  - [x] 13.2 Add status caching, startup check, shutdown and recovery
    - Cache the last `SimulatorStatus`; run the probe in the background at startup (at most 5 seconds of startup delay) and on demand
    - Call the adapter shutdown from `LabService.shutdown`
    - On restart call `recover()` within 30 seconds; resume resumable runs, retry others once, mark runs that cannot be resumed `failed` with a reason, keep completed results and continue the remaining runs
    - _Requirements: 9.2, 9.3, 9.8, 10.4, 10.5, 7.5_
  - [x] 13.3 Update the request schemas
    - `ExperimentRequest.mode` becomes `Literal["speed_dreams", "synthetic"]`; add the optional session options (car, track, laps 1 to 100, ai_driver, session_type), required for `speed_dreams` and forbidden for `synthetic`
    - A rejected `mode` (including `imported`) names the values `speed_dreams` and `synthetic`; a `speed_dreams` request while status is unavailable states the status reason; an empty list option names the option
    - _Requirements: 1.4, 1.5, 1.8, 1.9, 10.7_
  - [x] 13.4 Add the API routes
    - Add `GET /api/meta/simulator-status` (read-only, writes no Speed Dreams file) and `POST /api/meta/simulator-status/check`; add `modes` with both sources and `session_options` (empty lists when unavailable) to `/api/meta`
    - Return the failure reason and a diagnostics link for failed runs in the run list
    - _Requirements: 1.1, 9.1, 9.2, 9.5, 9.7, 7.13_
  - [x] 13.5 Write API tests and property tests for modes
    - **Property 15: An unknown Simulation_Source is always rejected before any write**
    - **Property 16: `mode` is immutable after creation**
    - Add example tests for create with each valid mode, default preselection from status, and speed_dreams rejected while unavailable
    - **Validates: Requirements 1.2, 1.3, 1.7, 1.8, 1.9, 1.10**
  - [x] 13.6 Write status route tests
    - Status route read-only, check re-run within 5 seconds, 5-second timeout shows "check timed out" and keeps the previous result, failure keeps every Synthetic_Adapter feature identical, lists empty on failure
    - _Requirements: 9.2, 9.4, 9.5, 9.7, 9.8_
  - [x] 13.7 Write run budget and recovery tests
    - Run budget range and rejection message, estimate computation, a complete Speed Dreams experiment through `LocalBackgroundRunner` with the FakeRunner, restart recovery and failed-run continuation
    - _Requirements: 10.1, 10.3, 10.4, 10.5, 10.6, 10.7, 10.8_

- [ ] 14. Frontend: source choice, session options and Simulator_Status
  - [x] 14.1 Show provenance labels and notices in the fixed header
    - Show `SYNTHETIC` or `SPEED DREAMS SIMULATION` with the matching notice from the selected experiment, fully visible at widths 1024 to 1920 pixels; update within 500 ms on experiment switch and never show the previous label
    - Update the brand subtitle and banner text (none of "race analysis", "OpenF1", "historical data", "telemetry import")
    - _Requirements: 8.3, 8.4, 8.5, 8.9_
  - [ ] 14.2 Add the Simulation_Source choice and Session_Options to the new-experiment form
    - Exactly two sources, one selected; preselect per the recorded default decision and status; disabled `speed_dreams` shows a reason of 1 to 200 characters and a pointer to the install instructions
    - For `speed_dreams` show car, track, laps (1 to 100), AI driver and session type from the installation, block submission with a message naming an empty list option while keeping other values, show only the Mapped_Factors of the selected car within 1 second, offer Discovered_Parameters as optional factors, show run budget, the maximum experiment duration and the estimated total time
    - For `synthetic` hide the session options and show the four factors with the `vehicle_model.FACTORS` ranges
    - Optional comparison across sources only on user request, with a Provenance_Label on every series
    - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 1.11, 5.4, 5.6, 10.6, 10.8_
  - [ ] 14.3 Add the Simulator_Status panel and navigation
    - Panel with installed indicator, version, absolute path, ISO 8601 last check time, and a "Check again" button; reachable within 2 clicks from any page
    - Navigation still lists exactly "Dashboard" and "Experiments"
    - _Requirements: 9.1, 9.2, 9.10, 13.2_
  - [ ] 14.4 Update the Run_Monitor
    - Show status (`queued`, `running`, `completed`, `failed`), progress 0 to 100%, latest diagnostics and failure reason, refreshed at most every 5 seconds; failed runs show the `AdapterError` reason and a diagnostics link, and retry only when the error is retryable
    - _Requirements: 7.13, 10.3_
  - [ ] 14.5 Write frontend tests
    - Node tests in the style of the existing `test_frontend_*_node.py`: form behaviour for both sources, header labels, nav items, former hash routes show the Dashboard with 0 console errors, no dangling references to deleted files, functions or element ids
    - _Requirements: 1.1, 1.3, 1.4, 1.5, 8.3, 8.4, 8.5, 13.2, 13.6, 13.8_

- [ ] 15. Checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

- [ ] 16. Report, narrative, recommendation and export wording
  - [ ] 16.1 Update the report HTML, narrative and report JSON
    - `report_html.py`, `narrative.py` and `report.json` state the Simulation_Source, that data is not Formula 1 data, not real-car data, and valid for the simulator's model only
    - Remove every remaining telemetry or historical mention from these files
    - _Requirements: 8.6, 8.7_
  - [ ] 16.2 Label recommendations and CSV exports
    - Label recommendations for Speed Dreams experiments as predictions that need a measured run, in screen text, report HTML and report JSON
    - Every analysis CSV export (including one with zero data rows) carries the experiment's Provenance_Label
    - _Requirements: 8.8, 8.11_
  - [ ] 16.3 Write report wording tests
    - Both sources: required statements present, forbidden phrases absent ("Formula 1 car", real team names, driver names, real current car names) on screens, reports, labels and API responses
    - _Requirements: 8.6, 8.7, 8.11_
  - [ ] 16.4 Write export tests
    - CSV label present with data rows and with zero rows; the synthetic report and analysis output identical to the baseline
    - _Requirements: 8.8, 10.2_

- [ ] 17. Opt-in real-simulator validation
  - [ ] 17.1 Add the opt-in test module
    - Create `f1-setup-lab/tests/opt_in/test_speed_dreams_real.py`, collected only when `RUN_SPEEDDREAMS_TESTS=1` and an installation is present
    - Complete experiment on the real simulator that passes only when it completes and at least one lap time is recorded
    - Hash comparison of every file and the path set of the user's Speed Dreams configuration directory before and after a run
    - Process cleanup test that lists child processes after shutdown
    - _Requirements: 11.6, 4.3, 7.5_
  - [ ] 17.2 Add the repeatability test
    - Run one configuration at least 5 times; record the sample standard deviation and each lap time
    - _Requirements: 11.9_
  - [ ] 17.3 Add the directional test
    - Compare a baseline against increased downforce, asserting the sign of the change in top speed and lap time given by the Discovery_Findings, failing when a sign is reversed
    - _Requirements: 11.10_
  - [ ] 17.4 Wire the Release_Suite steps
    - In `scripts/check-release.sh` add exactly three Speed Dreams steps: the Fake_Runner contract tests, the opt-in real check, and the Completion_Audit (added in task 19.3)
    - Opt-in step: SKIPPED with the reason `opt-in: RUN_SPEEDDREAMS_TESTS=1` when unset; PASSED or FAILED (non-zero exit) when set; never PASSED when the installation is absent (SKIPPED with the reason)
    - _Requirements: 11.7, 11.8, 11.12, 14.8_
  - [ ] 17.5 Run on a real install and record results (manual)
    - Run the opt-in tests on the developer machine and record repeatability, directional results, ISO date, Speed Dreams version, operating system, CPU model and RAM in GB in `design.md` and `proof-of-run/PROOF_OF_RUN.md`
    - Do not claim results for machines on which they were not run
    - _Requirements: 11.11_

- [ ] 18. Documentation and metadata
  - [ ] 18.1 Update the root `README.md`
    - Describe one workspace, Setup Engineering, with two simulation sources; remove all OpenF1, historical F1, FastF1 and `data/openf1-cache/` text
    - Ensure the code blocks that `tests/test_readme_sdk_guide.py` runs still pass
    - _Requirements: 17.5, 17.6_
  - [ ] 18.2 Update `f1-setup-lab/README.md`
    - Speed Dreams install, `SPEED_DREAMS_BIN` and the settings field, the default timeout in seconds, limitations, the GPL position (not bundled, copied or modified), that Speed Dreams is not Formula 1, every Provenance_Label and every table; state that `data/openf1-cache/` is no longer used and may be deleted
    - _Requirements: 14.4, 17.7, 7.2, 1.3_
  - [ ] 18.3 Clean `skeleton/README.md` and the example adapter docs
    - Remove telemetry-CSV import text from `skeleton/README.md` and `skeleton/examples/f1_simulator_adapter/*` without touching `trialforge-core/src`; the Public_API_Snapshot test passes
    - Leave `trialforge/errors/__init__.py` byte-for-byte unchanged
    - _Requirements: 17.8, 17.9, 18.6_
  - [ ] 18.4 Delete and edit old specs
    - Delete `.kiro/specs/f1-historical-phase1/` and `.kiro/specs/f1-unified-telemetry-import/`
    - In `.kiro/specs/f1-setup-lab-restoration/` remove telemetry and historical text except in sections headed "Superseded" that reference this spec
    - _Requirements: 17.10, 17.11_
  - [ ] 18.5 Clean Kiro configuration
    - Remove every Removed_Feature reference from `.kiro/agents/`, `.kiro/hooks/`, `skeleton/.kiro/` and `scripts/sync_kiro_config.py`; `tests/test_kiro_config.py` passes
    - _Requirements: 17.12_
  - [ ] 18.6 Set the version and final dependencies
    - Set `f1-setup-lab/pyproject.toml` to version 3.0.0 with a description naming Setup Engineering with Speed Dreams and the synthetic model; re-check each dependency has at least one import
    - Regenerate or ignore tracked egg-info metadata that lists a removed module
    - _Requirements: 14.5, 14.6, 14.11_
  - [ ] 18.7 Write documentation tests
    - README tests for the required topics and for the absence of Removed_Feature text; `test_readme_sdk_guide.py` exits 0; `test_kiro_config.py` passes
    - _Requirements: 17.5, 17.6, 17.7, 17.12_

- [ ] 19. Completion audit and final checks
  - [ ] 19.1 Implement the Completion_Audit
    - Add `scripts/completion_audit.py` and `tests/test_completion_audit.py`; search every text file case-insensitively for the 17 Audit_Terms
    - Declare the 9 excluded paths as one named constant, and the Audit_Allowlist exactly as in Requirement 19.3
    - Each finding lists file, line and term, and the exit status is non-zero on any finding
    - _Requirements: 19.1, 19.2, 19.3, 19.4, 19.5_
  - [ ] 19.2 Add the dependency, empty directory and frontend reference audits
    - Compare each `pyproject.toml` dependency with the imports of its package, with a documented exceptions list stating a reason per exception
    - Report every directory with no file at any depth outside the excluded paths
    - Report file, line and reference of every frontend reference to a missing file, function or element id
    - _Requirements: 19.7, 19.8, 19.9, 14.10, 13.8_
  - [ ] 19.3 Add the release suite steps
    - In `scripts/check-release.sh` add the Completion_Audit step, `ruff check` on every Python package (0 unused imports, variables and undefined names), `node --check` on every JavaScript file, and the final summary: 0 FAILED, every SKIPPED and UNAVAILABLE check listed with name and reason, non-zero exit when any check FAILED
    - _Requirements: 19.5, 19.6, 19.10, 13.7_
  - [ ] 19.4 Add startup smoke tests
    - Test `pnpm run start` on a fresh database and on a database upgraded from 15: both apps answer `/api/health` with 200 within 60 seconds; a failed upgrade exits non-zero, leaves the database unchanged and reports no healthy app
    - _Requirements: 18.4, 18.5, 16.13_
  - [ ] 19.5 Add the unchanged-areas check
    - Check that `git diff --stat` against the base commit of task 1.2 is empty for `skeleton/packages/trialforge-core/src` and `wattwise-lab/`, the Public_API_Snapshot file is byte-identical, the WATTWISE test identifiers and pass counts equal `baseline_wattwise_tests.json`, and `vehicle_model.py` results are numerically identical
    - _Requirements: 18.1, 18.2, 18.3, 18.6_
  - [ ] 19.6 Run the audits and fix every finding
    - Run all audits and the retained-coverage check, remove every leftover reference, unused import, dependency and empty directory found, and re-run until 0 findings
    - _Requirements: 19.2, 19.6, 19.7, 19.8, 19.9, 14.10_

- [ ] 20. Regenerate proof of run
  - [ ] 20.1 Run the full Release_Suite and regenerate `proof-of-run/`
    - Run `scripts/check-release.sh` on the final tree and regenerate `proof-of-run/` from that run, including `PROOF_OF_RUN.md` with the results of task 17.5
    - _Requirements: 17.13, 19.10_
  - [ ] 20.2 Delete old logs
    - Delete logs and files in `proof-of-run/` and `.run/` that describe a Removed_Feature (for example `check-release-task10*.log`); keep nothing that mentions OpenF1, historical data or telemetry import
    - _Requirements: 17.13_

- [ ] 21. Final checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

## Notes

- Tasks marked with `*` are optional test sub-tasks and can be skipped for a faster MVP. Requirement 11 expects them for a full release, so run them before task 19.
- Tasks 2, 3.1, 3.2 and 17.5 are manual gates. Do not start task 8 onward, or any adapter code, before task 3 completes. Task 6.5 depends on the decision recorded in task 2.1, and task 14.2 on the default-source decision.
- Task 1 must land before any other change, because the snapshots must describe current behaviour. Task 1.5 captures information that the removal tasks delete.
- Migrations 1 to 15 keep their numbers and names. Task 6.1 changes only how they build tables, and the schema snapshot of task 1.4 proves the result is identical.
- No file of Speed Dreams is stored in the repository except real captured result and log fixtures.
- Each property test is its own sub-task and cites the property number from `design.md`.

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1", "1.2", "1.3", "1.4", "1.5"] },
    { "id": 1, "tasks": ["2.1"] },
    { "id": 2, "tasks": ["3.1"] },
    { "id": 3, "tasks": ["3.2"] },
    { "id": 4, "tasks": ["3.3"] },
    { "id": 5, "tasks": ["3.4"] },
    { "id": 6, "tasks": ["4.1"] },
    { "id": 7, "tasks": ["4.2"] },
    { "id": 8, "tasks": ["4.3"] },
    { "id": 9, "tasks": ["4.4"] },
    { "id": 10, "tasks": ["4.5"] },
    { "id": 11, "tasks": ["6.1"] },
    { "id": 12, "tasks": ["6.2"] },
    { "id": 13, "tasks": ["6.3"] },
    { "id": 14, "tasks": ["6.4"] },
    { "id": 15, "tasks": ["6.5"] },
    { "id": 16, "tasks": ["6.6", "6.7"] },
    { "id": 17, "tasks": ["6.8"] },
    { "id": 18, "tasks": ["8.1"] },
    { "id": 19, "tasks": ["8.2"] },
    { "id": 20, "tasks": ["9.1"] },
    { "id": 21, "tasks": ["9.2", "9.3"] },
    { "id": 22, "tasks": ["9.4", "9.5"] },
    { "id": 23, "tasks": ["9.6", "9.7"] },
    { "id": 24, "tasks": ["10.1"] },
    { "id": 25, "tasks": ["10.2"] },
    { "id": 26, "tasks": ["10.3"] },
    { "id": 27, "tasks": ["12.1", "12.2"] },
    { "id": 28, "tasks": ["12.3"] },
    { "id": 29, "tasks": ["12.4", "12.5", "12.6", "12.7", "12.8", "12.9"] },
    { "id": 30, "tasks": ["13.1"] },
    { "id": 31, "tasks": ["13.2", "13.3"] },
    { "id": 32, "tasks": ["13.4"] },
    { "id": 33, "tasks": ["13.5", "13.6", "13.7"] },
    { "id": 34, "tasks": ["14.1"] },
    { "id": 35, "tasks": ["14.2"] },
    { "id": 36, "tasks": ["14.3"] },
    { "id": 37, "tasks": ["14.4"] },
    { "id": 38, "tasks": ["14.5"] },
    { "id": 39, "tasks": ["16.1", "16.2"] },
    { "id": 40, "tasks": ["16.3", "16.4"] },
    { "id": 41, "tasks": ["17.1"] },
    { "id": 42, "tasks": ["17.2", "17.3"] },
    { "id": 43, "tasks": ["17.4"] },
    { "id": 44, "tasks": ["17.5"] },
    { "id": 45, "tasks": ["18.1", "18.2", "18.3", "18.4", "18.5", "18.6"] },
    { "id": 46, "tasks": ["18.7"] },
    { "id": 47, "tasks": ["19.1"] },
    { "id": 48, "tasks": ["19.2"] },
    { "id": 49, "tasks": ["19.3", "19.4", "19.5"] },
    { "id": 50, "tasks": ["19.6"] },
    { "id": 51, "tasks": ["20.1"] },
    { "id": 52, "tasks": ["20.2"] }
  ]
}
```
