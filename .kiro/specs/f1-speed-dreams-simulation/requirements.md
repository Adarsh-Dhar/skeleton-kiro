# Requirements Document

## Introduction

F1 SETUP LAB (`f1-setup-lab/`, package `f1lab`, port 8001) has two workspaces today. **Setup Engineering** runs experiments on an invented response surface (`f1lab/adapters/vehicle_model.py`, `f1lab/adapters/sim_adapter.py`) or on CSV telemetry attached to an experiment (`f1lab/adapters/telemetry.py`). **Historical F1** imports real sessions from OpenF1 (`f1lab/integrations/historical/*`, tables `f1_hist_*`, `f1_csv_upload`, `f1_import_job`).

This feature has two parts that ship together.

**Part A, Speed Dreams as the simulator.** Setup Engineering gains a new simulation source: [Speed Dreams](https://www.speed-dreams.net), a free, open-source (GPL) racing simulator. A new app-owned adapter launches Speed Dreams as an external process, applies the run's setup to a real car setup file, runs one session and returns real measurements. Budget is the priority: no paid software, licence or data. Speed Dreams is not a Formula 1 game and has no authentic current F1 cars, so every screen, report and label says the data comes from the Speed Dreams racing simulator and never implies real F1 cars or teams. The integration is not assumed to work: a documented discovery phase comes first and a validation phase proves it.

**Part B, removal.** Everything about OpenF1, historical F1 data and the telemetry features is deleted, with nothing left behind: code, routes, screens, database tables, scripts, tests, fixtures, docs, specs, configuration and mentions. The experiment report (SDK report, `report.json`, `report.html`, analysis CSV exports) stays.

Hard rules that hold throughout: the SDK (`skeleton/packages/trialforge-core`) is frozen and its public API snapshot test stays green; both apps import only `from trialforge import ...`; all data lives in the one SQLite database `data/trialforge.db`; migrations 1 to 15 never change behaviour and are never renumbered; WATTWISE LAB is unaffected.

This spec follows the conventions of `f1-historical-phase1`, `f1-unified-telemetry-import` and `f1-setup-lab-restoration`. Those first two specs are deleted by Requirement 17, and `f1-setup-lab-restoration` is edited by the same requirement.

## Glossary

- **F1_Setup_Lab**: The application in `f1-setup-lab/` (Python package `f1lab`, port 8001), after this feature a single-workspace application.
- **Setup_Engineering**: The one remaining workspace of F1_Setup_Lab, in which the user designs, runs, analyses, optimises and reports setup experiments.
- **Speed_Dreams**: The free, open-source racing simulator from speed-dreams.net, released under the GPL, installed separately by the user.
- **Speed_Dreams_Installation**: A Speed Dreams executable and its data files found through configuration on the machine running F1_Setup_Lab.
- **Speed_Dreams_Adapter**: The new adapter class in `f1lab/adapters/speed_dreams_adapter.py` that implements the TRIALFORGE adapter protocol for Speed_Dreams.
- **Synthetic_Adapter**: The existing `F1SimulatorAdapter` in `f1lab/adapters/sim_adapter.py` with the invented response surface of `f1lab/adapters/vehicle_model.py`. This feature does not change its mathematics.
- **Simulation_Source**: The choice made when an experiment is created: `speed_dreams` or `synthetic`. Stored in the experiment spec metadata as `mode`.
- **Discovery_Phase**: The documented spike of Requirement 2, whose findings are written into `design.md`.
- **Discovery_Findings**: The section of `design.md` that records, per question of Requirement 2, a confirmed capability, an unconfirmed capability, or a fallback.
- **Speed_Dreams_Runner**: The component inside the Speed_Dreams_Adapter that starts, monitors, stops and kills the Speed_Dreams process for one run.
- **Fake_Runner**: A stand-in executable and fixture set used by tests. It writes realistic result files without Speed_Dreams being installed.
- **Run_Directory**: The isolated per-run working and configuration directory created for one run, never shared with another run and never the user's own Speed Dreams configuration directory.
- **Setup_File**: The Speed Dreams car setup file (XML) that the Speed_Dreams_Adapter writes into a Run_Directory.
- **Session_Config**: The Speed Dreams race or practice session configuration (XML or equivalent) that the Speed_Dreams_Adapter writes into a Run_Directory.
- **Session_Options**: The per-experiment settings: car, track, number of laps, AI driver, session type and Simulation_Seed inputs.
- **Simulation_Seed**: The deterministic seed derived from the run id.
- **Factor_Mapping**: The layer that maps the app factors (`front_wing`, `rear_wing`, `suspension`, `tyre_pressure_psi`, today `vehicle_model.FACTORS`) to Speed Dreams setup parameters of the chosen car, with unit conversion and range limits read from the car's Setup_File.
- **Mapped_Factor**: An app factor that has a real Speed Dreams setup parameter in the chosen car.
- **Unmapped_Factor**: An app factor with no real Speed Dreams equivalent for the chosen car.
- **Discovered_Parameter**: A Speed Dreams setup parameter found in the Setup_File that no app factor maps to. It may be offered as an optional factor.
- **Offered_Metric**: A metric that the experiment form lets the user select as an objective, constraint or measured quantity for a Simulation_Source.
- **Derivable_Metric**: A metric whose value can be computed from data actually extracted from a Speed_Dreams result with a documented formula.
- **Simulator_Status**: The record of whether a Speed_Dreams_Installation is available, with version, path and time of the last check.
- **Provenance_Label**: The label shown on screens and reports for the origin of data. The values are `SYNTHETIC` and `SPEED DREAMS SIMULATION`.
- **Provenance_Module**: The new small module `f1lab/provenance.py` that holds the Provenance_Labels, `notice_for` and `guard_synthetic`, renamed for the two Simulation_Sources.
- **Experiment_Report**: The SDK report, `report.json`, `report.html` (`f1lab/services/report_html.py`), narrative (`f1lab/services/narrative.py`) and analysis CSV exports. It is retained.
- **Removed_Features**: OpenF1 import, Historical F1 browsing and analysis, CSV telemetry import, preview and attach, Setup_Link, the per-experiment Telemetry tab, the Import telemetry run action, telemetry demo CSVs, and the historical and telemetry CSV and HTML exports.
- **Setup_Link**: The removed workflow that fed historical sessions into setup experiments.
- **Historical_Tables**: `f1_hist_session`, `f1_hist_frame`, `f1_hist_lap`, `f1_hist_weather`, `f1_hist_telemetry`, `f1_hist_position`, `f1_hist_dataset`, `f1_hist_column_mapping`, `f1_csv_upload`, `f1_import_job`, and every other table created for the Removed_Features that the repository search finds.
- **Root_DB**: The package `db/` and the single database file `data/trialforge.db`.
- **Migration_16**: The new Root_DB migration that drops the Historical_Tables.
- **Frozen_DDL**: SQL table definitions written out as literal statements inside a migration, so that the migration no longer depends on the current models (the pattern already used by migrations 6 and 9, see `db/migrations/game_data.py`).
- **Backup_Hook**: The existing `db/backup.py` function that copies the database to `data/backups/<UTC time>/` before a migration runs.
- **Release_Suite**: The script `scripts/check-release.sh` and every test and check it runs.
- **Completion_Audit**: The repository-wide search of Requirement 19, implemented as a test and as a step in the Release_Suite.
- **Audit_Terms**: The case-insensitive strings listed in Requirement 19.
- **Audit_Allowlist**: The files and directories in which Audit_Terms are allowed, listed in Requirement 19.
- **Opt_In_Simulator_Tests**: Tests that run only when the environment variable `RUN_SPEEDDREAMS_TESTS=1` is set and a Speed_Dreams_Installation is present.
- **Run_Monitor**: The existing screen that shows per-run status for an experiment.
- **Public_API_Snapshot**: The existing SDK test that fixes the names exported by `trialforge`.

## Assumptions

1. "Telemetry report" in the brief means every user-facing telemetry feature of the old app (telemetry import screen, CSV import, preview and attach flow, per-experiment Telemetry tab, Import telemetry run action, demo telemetry CSVs, and the telemetry and historical session CSV and HTML exports). It does not mean the Experiment_Report, which is kept. Telemetry-like data that the Speed_Dreams_Adapter reads from Speed Dreams is an internal measurement source and is kept.
2. The Synthetic_Adapter stays as the default when no Speed_Dreams_Installation is detected, as the offline demo, and as the fast engine for default tests. Speed Dreams becomes the default Simulation_Source when a working installation is detected. The user confirms this at the review of this document.
3. The SDK is frozen and WATTWISE LAB is untouched. Its use of the word "historical" (household meter history) is out of scope.
4. The user installs Speed Dreams separately (Flathub on Linux). The repository never contains, copies, patches or vendors Speed Dreams files, because of the GPL.
5. Existing setup experiments in the database are kept. Experiments that contain imported-CSV runs keep their experiments and measurements, with provenance relabelled without telemetry wording (Requirement 16 states the default and the alternative, which the design presents for decision).
6. Linux is the first supported platform for Speed_Dreams. Windows and macOS support is recorded by the Discovery_Phase, and the Synthetic_Adapter remains available on every platform.
7. Speed Dreams may not offer headless execution, per-sector data, tyre data or deterministic results. The requirements below are written so that each such gap results in a documented fallback or in a metric that is not offered, never in an invented value.
8. Real Speed Dreams runs take seconds to minutes each. Default tests use the Fake_Runner, so the default suite needs no installation, display or network.
9. The speed_dreams mode becomes the value of `mode` in the spec metadata together with `synthetic`. The old `imported` or CSV mode is removed. Existing experiments that carry the old value are mapped by the relabelling rule of Requirement 16.
10. The user is the developer who validates the integration on their own machine. Physical-sanity results (repeatability, directional effects) are recorded from a real run and are not claimed for machines on which they were not run.
11. A major version bump of `f1-setup-lab` (to 3.0.0) is the right signal, because routes, screens and tables are removed.

## Requirements

### Requirement 1: Simulation source choice

**User Story:** As a setup engineer, I want to choose between the Speed Dreams simulator and the synthetic model when I create an experiment, so that I can run on a real physics simulator when I have one and still work offline when I do not.

#### Acceptance Criteria

1. THE F1_Setup_Lab "Create new experiment" form SHALL offer exactly two Simulation_Sources, "Speed Dreams simulator" with the value `speed_dreams` and "Synthetic model" with the value `synthetic`, and SHALL have exactly one of them selected at all times.
2. WHEN the Simulator_Status is available, THE F1_Setup_Lab form SHALL preselect `speed_dreams`.
3. WHILE the Simulator_Status is not available, THE F1_Setup_Lab form SHALL preselect `synthetic`, SHALL show the `speed_dreams` choice disabled, and SHALL show next to it a reason text of 1 to 200 characters and a pointer to the install instructions in `f1-setup-lab/README.md`.
4. WHEN the user selects `speed_dreams`, THE F1_Setup_Lab form SHALL show the Session_Options car, track, number of laps, AI driver and session type, each populated from the Speed_Dreams_Installation, and SHALL accept a number of laps only as a whole number from 1 to 100.
5. IF the Speed_Dreams_Installation returns an empty list for a Session_Option that is a list (car, track, AI driver or session type), THEN THE F1_Setup_Lab form SHALL keep the form unsubmitted, SHALL show a message that names the empty Session_Option, and SHALL preserve every other value the user has entered.
6. WHEN the user selects `synthetic`, THE F1_Setup_Lab form SHALL hide the Session_Options and SHALL show the four factors `front_wing`, `rear_wing`, `suspension` and `tyre_pressure_psi` with the ranges of `vehicle_model.FACTORS`.
7. WHEN an experiment is created, THE F1_Setup_Lab SHALL store the Simulation_Source in the spec metadata as `mode` with the value `speed_dreams` or `synthetic`, and SHALL select the matching adapter through `ExperimentSpec.adapter_name`.
8. IF a create request carries a `mode` value other than `speed_dreams` or `synthetic`, including `imported` and any CSV value, THEN THE F1_Setup_Lab SHALL reject the request with an error that names the accepted values `speed_dreams` and `synthetic`, and SHALL create no experiment.
9. IF a create request names `speed_dreams` while the Simulator_Status is not available, THEN THE F1_Setup_Lab SHALL reject the request with an error that states the reason from the Simulator_Status, and SHALL create no experiment.
10. IF a request tries to change the `mode` of an existing experiment, THEN THE F1_Setup_Lab SHALL reject the request with an error and SHALL leave the stored `mode` value unchanged.
11. WHERE the user asks to compare experiments of different Simulation_Sources, THE F1_Setup_Lab SHALL show the comparison with a Provenance_Label on every series, and SHALL show no comparison of different Simulation_Sources without that request.

### Requirement 2: Speed Dreams discovery findings

**User Story:** As the developer who must validate the integration, I want a documented discovery phase before the adapter is built, so that the design rests on confirmed behaviour of Speed Dreams and not on assumptions.

#### Acceptance Criteria

1. THE Discovery_Phase SHALL complete before any adapter code is written, and THE Discovery_Findings SHALL be written into `.kiro/specs/f1-speed-dreams-simulation/design.md`.
2. THE Discovery_Findings SHALL record for every finding the Speed Dreams version or commit, the install method, and the mark "confirmed" or "not confirmed".
3. THE Discovery_Findings SHALL record for the non-interactive launch of one session on Linux the full command line, whether a display is needed (one of "yes", "no", "virtual only"), and the exit code of a completed session.
4. THE Discovery_Findings SHALL mark, separately for Windows and for macOS, each of non-interactive launch, setup injection and result extraction as "confirmed" or "not confirmed".
5. THE Discovery_Findings SHALL record where Speed_Dreams reads the car Setup_File and the Session_Config, the XML structure of each, and the minimum, maximum and unit of each parameter that a Mapped_Factor or Discovered_Parameter uses.
6. THE Discovery_Findings SHALL record where Speed_Dreams writes results and logs, and SHALL classify each of lap time, sector time, speed, damage and tyre data as "extractable", "derivable" or "not available", with the source file for each classification other than "not available".
7. THE Discovery_Findings SHALL list each existing community telemetry or logging project that was evaluated, with the decision "adopt" or "reject" and the reason.
8. THE Discovery_Findings SHALL record whether two runs with the same setup, Simulation_Seed and AI driver give identical results, and SHALL record the lap-time noise as the standard deviation over at least 10 runs of one configuration.
9. THE Discovery_Findings SHALL record the session duration as the mean wall-clock time of at least 3 runs, together with the CPU model and the core count of the measuring machine.
10. THE Discovery_Findings SHALL record the result of a parallel test with at least 2 Speed_Dreams instances, and the Run_Directory mechanism that makes parallel runs safe or the reason it is not safe.
11. IF a capability named in criteria 3 to 10 is not confirmed, THEN THE Discovery_Findings SHALL state what was tried, the outcome, and a fallback design.
12. THE Discovery_Findings SHALL state for each of lap_time, sector_1, sector_2, sector_3, top_speed, stability and tyre_degradation whether the metric is a Derivable_Metric, with the source data and the formula.
13. THE Discovery_Findings SHALL name the default car and the default track, each justified by at least one verified fact.
14. WHEN a real Speed Dreams run is captured, THE Discovery_Phase SHALL store its result file and log under `f1-setup-lab/tests/fixtures/speed_dreams/` with the Speed Dreams version recorded next to each file.
15. IF no real Speed Dreams run can be captured, THEN THE Discovery_Findings SHALL mark the fixtures "not captured" with the reason, and THE Discovery_Phase SHALL store no synthetic or hand-written file under `f1-setup-lab/tests/fixtures/speed_dreams/`.

### Requirement 3: Speed_Dreams_Adapter contract

**User Story:** As a developer, I want the Speed Dreams integration to be an ordinary TRIALFORGE adapter, so that design, execution, analysis, optimisation and reporting work on it exactly as they do on the synthetic model.

#### Acceptance Criteria

1. THE Speed_Dreams_Adapter SHALL implement every member of the TRIALFORGE adapter protocol that the Synthetic_Adapter implements: `metadata`, `capabilities`, `validate`, `prepare`, `execute_run`, `execute`, `collect_result`, `status` and `cancel`.
2. THE Speed_Dreams_Adapter source SHALL contain imports from the top level of `trialforge` only, and SHALL contain zero imports of `trialforge` submodules.
3. THE Speed_Dreams_Adapter metadata SHALL set `synthetic=False`, `domain="motorsport setup"` and the description "Speed Dreams racing simulator (open source, not Formula 1)".
4. THE Speed_Dreams_Adapter SHALL be registered in an `AdapterRegistry` under a unique name per experiment, and IF a registration uses a name that is already registered, THEN THE `AdapterRegistry` SHALL reject the second registration with an error and SHALL keep the existing registration.
5. THE Speed_Dreams_Adapter capabilities SHALL declare `max_concurrency=1`, and SHALL declare an integer of 2 or more only WHEN the Discovery_Findings confirm that number of parallel instances.
6. THE Speed_Dreams_Adapter capabilities SHALL declare `idempotent=True`, keyed on `run_id`, and `retryable=True`.
7. THE Speed_Dreams_Adapter capabilities SHALL declare `resumable=True` only WHEN a test shows that `status` and `collect_result` return the same values after an application restart as before it, and SHALL declare `resumable=False` otherwise.
8. WHEN `execute_run` is called a second time with the same `run_id`, THE Speed_Dreams_Adapter SHALL return a result equal to the stored result of the first call and SHALL start no Speed_Dreams process.
9. WHEN `execute_run` is called concurrently with different `run_id` values, THE Speed_Dreams_Adapter SHALL share no mutable state between the calls, and each call SHALL return only the measurements of its own run.
10. THE Speed_Dreams_Adapter SHALL return measured values, units and the lap count equal to what Speed_Dreams reported, and SHALL NOT modify, correct, round or drop a measured value, so that the SDK measurement engine remains the only component that flags outliers, duplicates and unit mismatches.
11. WHEN a lap carries an off-track, crash or damage event in the Speed_Dreams result, THE Speed_Dreams_Adapter SHALL record the event type (`off-track`, `crash` or `damage`) in the metadata of every measurement of that lap.
12. THE Synthetic_Adapter SHALL produce for a given configuration and `run_id` an output identical value for value to its output before this feature.

### Requirement 4: Run execution and isolation

**User Story:** As a setup engineer, I want each run to execute one Speed Dreams session with my setup applied, in isolation, so that runs are comparable and my own Speed Dreams settings are never touched.

#### Acceptance Criteria

1. WHEN `execute_run` is called, THE Speed_Dreams_Adapter SHALL create a new, empty Run_Directory, write the Setup_File and the Session_Config into it, and start exactly one Speed_Dreams session from it.
2. THE Speed_Dreams_Adapter SHALL create each Run_Directory outside the user's Speed Dreams configuration directory and outside the tracked files of the repository.
3. WHEN an Opt_In_Simulator_Test runs a session, THE Opt_In_Simulator_Test SHALL compare the SHA-256 hash of every file and the set of file paths of the user's Speed Dreams configuration directory before and after the run, and SHALL fail on any difference.
4. THE Speed_Dreams_Adapter SHALL apply the same car, track, AI driver, session type and lap count to every run of one experiment, so that the runs of one experiment differ only in the Setup_File content and the Simulation_Seed.
5. THE Speed_Dreams_Adapter SHALL derive the Simulation_Seed from the `run_id` with a fixed algorithm that depends on no other input, so that the same `run_id` gives the same Simulation_Seed in every process.
6. WHEN a run finishes or fails, THE Speed_Dreams_Adapter SHALL keep the result and log files of the Run_Directory until the experiment is deleted.
7. IF `prepare` finds a missing Speed_Dreams_Installation, car, track or AI driver, THEN THE Speed_Dreams_Adapter SHALL raise an `AdapterError` that names every missing item, SHALL create no Run_Directory and SHALL start no session.
8. WHEN `execute_run` succeeds, THE Speed_Dreams_Adapter SHALL return `ExecutionResponse(completed=True, measurements=[...])` with `metadata` that holds the Speed_Dreams version, car, track and Run_Directory path.
9. IF the Speed_Dreams process exits with a non-zero status, ends without a result file, or exceeds the session time limit (default 600 seconds), THEN THE Speed_Dreams_Adapter SHALL terminate the process and SHALL raise an `AdapterError` that names the cause and the Run_Directory, and SHALL NOT return `completed=True`.
10. WHERE the Discovery_Findings show that a result file appears only after the session window closes, THE Speed_Dreams_Runner SHALL implement the fallback documented in the Discovery_Findings.
11. THE repository SHALL contain no file that belongs to Speed_Dreams, and THE Speed_Dreams_Adapter SHALL read no file from the repository as a Speed_Dreams file.

### Requirement 5: Factor mapping layer

**User Story:** As a setup engineer, I want each factor I vary to correspond to a real Speed Dreams setup parameter with its real limits, so that a result is a result of the setup I think I tested.

#### Acceptance Criteria

1. THE Factor_Mapping SHALL map each Mapped_Factor to exactly one Speed Dreams setup parameter of the chosen car, recorded as a section and attribute pair of the Setup_File, and SHALL map no two Mapped_Factors to the same section and attribute pair.
2. THE Factor_Mapping SHALL read the minimum and maximum of each Mapped_Factor from the chosen car's Setup_File only, and SHALL NOT use the ranges of `vehicle_model.FACTORS` for a Speed Dreams experiment.
3. THE Factor_Mapping SHALL convert between the unit of the app factor and the unit of the Speed Dreams parameter, with a conversion that returns the original value across the whole range within a relative error of 1e-9, or within an absolute error of 1e-12 when the original value is zero.
4. WHEN the user selects a car, THE F1_Setup_Lab SHALL show within 1 second only the Mapped_Factors of that car and SHALL show no Unmapped_Factor.
5. IF a Speed_Dreams experiment spec contains an Unmapped_Factor, THEN THE Speed_Dreams_Adapter `validate` SHALL raise an `AdapterError` that names every Unmapped_Factor, SHALL substitute no other parameter and SHALL start no process.
6. WHERE a car's Setup_File contains Discovered_Parameters, THE F1_Setup_Lab SHALL offer each of them as an optional factor with its real minimum, maximum and unit, and SHALL include a Discovered_Parameter in an experiment only WHEN the user selects it.
7. WHEN `validate` is called, THE Speed_Dreams_Adapter SHALL accept a value equal to the minimum or the maximum of its parameter.
8. IF a configuration holds a value below the minimum, a value above the maximum or an unknown parameter, THEN THE Speed_Dreams_Adapter `validate` SHALL reject it with an `AdapterError` that names the parameter and the value, before any Speed_Dreams process starts and with every Setup_File unchanged.
9. WHEN the Factor_Mapping writes a Setup_File, THE Factor_Mapping SHALL write every parameter that the configuration sets and SHALL leave every other parameter at the value of the car's own setup.
10. WHEN a Setup_File written by the Factor_Mapping is read back, THE Factor_Mapping SHALL return the configuration that was written, within the tolerance of criterion 3 (round-trip property).
11. IF a value outside the range of a parameter reaches the Setup_File writer through an internal call, THEN THE Factor_Mapping SHALL raise an error, SHALL write no clamped value and SHALL leave an existing file unmodified.
12. IF the Setup_File of the chosen car is missing or unreadable, or lacks the minimum or the maximum of a parameter, THEN THE Factor_Mapping SHALL raise an error that names the car and the missing item, and SHALL apply no default range.

### Requirement 6: Measurements and metrics

**User Story:** As a setup engineer, I want every metric I see to come from real simulator data, so that I never optimise against a number that was invented.

#### Acceptance Criteria

1. THE Speed_Dreams_Adapter SHALL return every measurement as an SDK `Measurement` with a non-empty `metric`, a finite numeric `value`, a non-empty `unit`, an ISO 8601 `timestamp`, the `source` `speed-dreams <version>`, and metadata that marks the provenance as Speed Dreams.
2. THE Speed_Dreams_Adapter SHALL return exactly one `lap_time` measurement per completed lap, in seconds, with a value greater than 0 and with the lap number, counted from 1, in the metadata.
3. WHERE the Discovery_Findings confirm sector data, THE Speed_Dreams_Adapter SHALL return `sector_1`, `sector_2` and `sector_3` per lap in seconds with values greater than 0.
4. WHERE the Discovery_Findings list `top_speed`, `stability` or `tyre_degradation` as a Derivable_Metric, THE Speed_Dreams_Adapter SHALL return exactly one measurement of that metric per run, computed with the formula of the Discovery_Findings and documented in the adapter docstring.
5. THE F1_Setup_Lab SHALL offer for a Speed_Dreams experiment only the Offered_Metrics that are Derivable_Metrics according to the Discovery_Findings.
6. IF a metric is not a Derivable_Metric, THEN THE Speed_Dreams_Adapter SHALL return no measurement for it, and THE F1_Setup_Lab SHALL display no zero, estimate or default for it.
7. IF a requested metric is missing from a Speed_Dreams result, THEN THE Speed_Dreams_Adapter SHALL raise an `AdapterError` that names the metric, SHALL store no measurement of that run, and the SDK `strict_required_metrics` behaviour SHALL apply.
8. IF a lap time or sector value is not numeric, not finite or not greater than 0, THEN THE Speed_Dreams_Adapter SHALL raise an `AdapterError` that names the metric and the lap number.
9. WHEN the unit of Speed Dreams data differs from the unit of the `MeasurementDefinition`, THE Speed_Dreams_Adapter SHALL convert the value and SHALL record the original unit in the measurement metadata, and SHALL convert no value otherwise.
10. WHEN the Speed_Dreams result flags a lap as off-track, crashed or damaged, THE Speed_Dreams_Adapter SHALL still return the measurements of that lap, with the flags in the metadata.

### Requirement 7: Process management, cancellation and failures

**User Story:** As an operator, I want the simulator process to be started, stopped and reported on reliably, so that a crash, a hang or a shutdown never leaves orphaned processes or silent failures.

#### Acceptance Criteria

1. WHEN the environment variable `SPEED_DREAMS_BIN` is set and non-empty, THE Speed_Dreams_Runner SHALL use it as the executable path, and SHALL otherwise use the settings field.
2. THE Speed_Dreams_Runner SHALL enforce a timeout per run that is configurable from 10 to 3600 seconds with a default of 600 seconds, and THE default value SHALL be stated in `f1-setup-lab/README.md`.
3. IF a run exceeds its timeout, THEN THE Speed_Dreams_Runner SHALL send a graceful stop signal, SHALL kill the process 10 seconds later if the process is alive, SHALL keep the captured output, and SHALL raise an `AdapterError` that states the timeout in seconds.
4. WHEN `cancel` is called for a running run, THE Speed_Dreams_Runner SHALL send a graceful stop signal and SHALL kill the process after 10 seconds if the process is alive, and THE run status SHALL be `cancelled` within 15 seconds of the call.
5. WHEN the application shuts down, THE Speed_Dreams_Runner SHALL terminate every Speed_Dreams process that the application started, including child processes, within 15 seconds, as verified by a test that lists child processes after shutdown.
6. THE Speed_Dreams_Runner SHALL capture standard output and standard error of each run into the Run_Directory, and the captured files SHALL be readable after normal exit, timeout, cancellation and kill.
7. IF the executable is not found or not executable, THEN THE Speed_Dreams_Adapter SHALL raise an `AdapterError` with the message "Speed Dreams is not installed" followed by the configured path, and SHALL start no process.
8. IF the Speed_Dreams version is not among the supported versions of the Discovery_Findings, THEN THE Speed_Dreams_Adapter SHALL raise an `AdapterError` that states the found version and the supported versions.
9. IF the Speed_Dreams process exits with a non-zero status or ends before a result is written, THEN THE Speed_Dreams_Adapter SHALL raise a retryable `AdapterError` that states the exit status and the last 20 lines of the captured output, or all lines when fewer than 20 exist.
10. IF the result file is missing after a zero exit status, THEN THE Speed_Dreams_Adapter SHALL raise an `AdapterError` that names the expected path, and the SDK SHALL NOT retry the run.
11. IF the result file cannot be parsed, THEN THE Speed_Dreams_Adapter SHALL raise an `AdapterError` that names the file and the first parse error, and the SDK SHALL NOT retry the run.
12. IF a configuration fails `validate`, THEN THE Speed_Dreams_Adapter SHALL raise an `AdapterError` that the SDK does not retry, and SHALL start no process.
13. WHEN a run fails, THE Run_Monitor SHALL show the failure reason from the `AdapterError` and a link to the diagnostics of the run, and THE retry flow SHALL retry the run only IF the error is retryable.

### Requirement 8: Provenance and honesty labels

**User Story:** As a reader of a report, I want every screen and report to say where the data came from, so that no one mistakes a simulator result for real Formula 1 data.

#### Acceptance Criteria

1. THE Provenance_Module SHALL define exactly two Provenance_Labels, `SYNTHETIC` and `SPEED DREAMS SIMULATION`, and SHALL provide `notice_for` and `guard_synthetic` for the two Simulation_Sources.
2. IF `notice_for` receives a value other than the two Simulation_Sources, THEN THE Provenance_Module SHALL raise an error and SHALL return no default notice.
3. WHILE a Speed_Dreams experiment is shown, THE F1_Setup_Lab SHALL display the label `SPEED DREAMS SIMULATION` and the notice "Data from the Speed Dreams racing simulator (open source, not Formula 1). Not real car or team data. Valid for the simulator's model only." in the fixed header, fully visible without scrolling at viewport widths from 1024 to 1920 pixels.
4. WHILE a synthetic experiment is shown, THE F1_Setup_Lab SHALL display the label `SYNTHETIC` and the existing synthetic notice in the fixed header, fully visible without scrolling at viewport widths from 1024 to 1920 pixels.
5. WHEN the user switches from one experiment to another, THE F1_Setup_Lab SHALL show the label and notice of the new experiment within 500 milliseconds, and SHALL NOT show the label of the previous experiment afterwards.
6. THE Experiment_Report (`report_html.py`, `narrative.py`, the report JSON and the recommendation caveats) SHALL state the Simulation_Source, that the data is not Formula 1 data, that the data is not real-car data, and that results hold for the simulator's model only.
7. THE F1_Setup_Lab SHALL NOT use the phrase "Formula 1 car", a real team name, a driver name of a real team or the name of a real current car to describe Speed_Dreams data on any screen, report, label or API response.
8. WHEN the user exports an analysis CSV file, THE F1_Setup_Lab SHALL include the Provenance_Label of the experiment in the export, including an export with zero data rows.
9. THE F1_Setup_Lab brand subtitle and banner text SHALL describe setup experiments on a simulator and SHALL contain none of "race analysis", "OpenF1", "historical data" and "telemetry import".
10. THE SDK source and the SDK report engine SHALL contain no Speed Dreams knowledge, so that `skeleton/.kiro/steering/domain-independence.md` and its architecture test remain satisfied.
11. WHERE a recommendation is produced for a Speed_Dreams experiment, THE F1_Setup_Lab SHALL label the recommendation as a prediction that needs a measured run before it is claimed, in the screen text, the report HTML and the report JSON.

### Requirement 9: Simulator status and configuration

**User Story:** As a user, I want to see whether Speed Dreams is installed and working, so that I know which Simulation_Source I can use and what to fix when I cannot.

#### Acceptance Criteria

1. THE F1_Setup_Lab SHALL show a Simulator_Status panel with an installed indicator, the Speed_Dreams version, the absolute executable path and the time of the last check in ISO 8601 with a timezone offset.
2. WHEN the user opens the panel or presses "Check again", THE F1_Setup_Lab SHALL re-run the check and show the result within 5 seconds.
3. WHEN the application starts, THE F1_Setup_Lab SHALL run the check in the background, and the check SHALL delay the usability of the application by at most 5 seconds.
4. IF a check takes longer than 5 seconds, THEN THE F1_Setup_Lab SHALL show "check timed out" with the time of the attempt and SHALL keep the previous successful result.
5. THE F1_Setup_Lab SHALL expose the Simulator_Status and the lists of available cars, tracks and AI drivers through `/api/meta` or a dedicated read-only route, and the route SHALL write no Speed Dreams file.
6. IF the check fails, THEN THE F1_Setup_Lab SHALL show exactly one reason, the first that applies in the order executable missing, not executable, version unsupported, data directory missing, together with a pointer to the install instructions.
7. IF the check fails, THEN THE F1_Setup_Lab SHALL return empty lists of cars, tracks and AI drivers and SHALL state the reason in the status.
8. IF the check fails, THEN THE F1_Setup_Lab SHALL keep every Synthetic_Adapter feature available with results identical to those before the failure.
9. THE F1_Setup_Lab check SHALL start no Speed_Dreams session.
10. THE F1_Setup_Lab navigation SHALL contain "Dashboard" and "Experiments", and the Simulator_Status panel SHALL be reachable within 2 clicks from any page.

### Requirement 10: Experiment flow unchanged

**User Story:** As a setup engineer, I want design, monitoring, analysis, optimisation and reporting to work the same on Speed Dreams data as on synthetic data, so that I learn one workflow.

#### Acceptance Criteria

1. WHEN a Speed_Dreams experiment is created, THE F1_Setup_Lab SHALL design, execute through `LocalBackgroundRunner`, analyse, optimise and report it through `ExperimentService`, and THE change SHALL alter no SDK signature and no SDK return type.
2. THE analysis, optimisation, recommendation and Experiment_Report results for the Synthetic_Adapter SHALL be identical to those before this feature, and 100% of the retained tests SHALL pass.
3. WHILE a Speed_Dreams experiment executes, THE Run_Monitor SHALL show for each run the status (`queued`, `running`, `completed` or `failed`), a progress value from 0 to 100%, the latest diagnostics and the failure reason, refreshed at most every 5 seconds.
4. WHEN the application restarts while a Speed_Dreams experiment has queued or running runs, THE F1_Setup_Lab SHALL call `recover()` within 30 seconds, SHALL resume each resumable run and SHALL retry each other run once from the start.
5. IF a run cannot be resumed or retried, THEN THE F1_Setup_Lab SHALL mark the run `failed` with a reason, SHALL preserve the completed results and SHALL continue the remaining runs.
6. THE F1_Setup_Lab SHALL accept for a Speed_Dreams experiment a `run_budget` that is a whole number from 1 to the largest N for which N times the measured per-run duration is at most the maximum experiment duration, and the form SHALL show that maximum experiment duration.
7. IF a `run_budget` is outside the accepted range, THEN THE F1_Setup_Lab SHALL reject it with a message that states the range, and SHALL NOT start the experiment.
8. WHEN the user opens a Speed_Dreams experiment form or changes the run count, THE F1_Setup_Lab SHALL show within 1 second the estimated total run time, computed from the run count and the measured session duration, in minutes rounded up.

### Requirement 11: Validation of the integration

**User Story:** As the developer who must validate the integration, I want tests that run without Speed Dreams and tests that run against the real simulator, so that regressions are caught by default and physical plausibility is proven on a real install.

#### Acceptance Criteria

1. THE default test suite SHALL run the Speed_Dreams_Adapter against the Fake_Runner with no Speed_Dreams_Installation, no display and network access blocked.
2. THE adapter contract tests SHALL contain at least one test for each of protocol conformance, metadata, `validate`, units, determinism, concurrency limits, cancellation, timeout and a complete experiment through `ExperimentService`, and SHALL be based on `skeleton/packages/trialforge-core/tests/contracts/test_adapter_contract.py`.
3. THE parser tests SHALL run against the real captured fixtures of Requirement 2 criterion 14, and IF a fixture is missing, THEN THE parser tests SHALL fail and SHALL NOT be skipped.
4. THE test suite SHALL contain Hypothesis property-based tests for the Factor_Mapping covering the round trip of Requirement 5 criterion 10, rejection of out-of-range values and invertibility of unit conversion, each running at least 100 examples.
5. THE test suite SHALL contain one test for each failure of Requirement 7 criteria 7 to 11, and each test SHALL assert the exact `AdapterError` message.
6. WHERE `RUN_SPEEDDREAMS_TESTS=1` is set and a Speed_Dreams_Installation is present, THE Opt_In_Simulator_Tests SHALL run a complete experiment on the real simulator and SHALL pass only WHEN the experiment completes and at least one lap time is recorded.
7. WHILE `RUN_SPEEDDREAMS_TESTS` is not set, THE Release_Suite SHALL report one separate SKIPPED check with the reason "opt-in: RUN_SPEEDDREAMS_TESTS=1".
8. WHILE `RUN_SPEEDDREAMS_TESTS=1` is set and the Opt_In_Simulator_Tests pass, THE Release_Suite SHALL report the check as PASSED, and IF they fail, THEN THE Release_Suite SHALL report FAILED and exit with a non-zero status.
9. THE Opt_In_Simulator_Tests SHALL include a repeatability test that runs one configuration at least 5 times and records the sample standard deviation and each lap time.
10. THE Opt_In_Simulator_Tests SHALL include a directional test that compares a baseline against an increased downforce parameter, asserts the sign of the change in top speed and in lap time as predicted by the Discovery_Findings, and fails WHEN a sign is reversed.
11. THE physical-sanity results SHALL be recorded in `design.md` and in `proof-of-run/PROOF_OF_RUN.md` with the ISO date, the Speed_Dreams version, the operating system, the CPU model and the RAM in GB.
12. IF the Speed_Dreams_Installation is absent, THEN THE Release_Suite SHALL report no real-simulator check as PASSED and SHALL report each as SKIPPED with the reason.

### Requirement 12: Removal of backend code

**User Story:** As a maintainer, I want all code for the Removed_Features deleted from the backend, so that the codebase describes only what the application does.

#### Acceptance Criteria

1. WHEN the removal is complete, THE repository SHALL contain no directory `f1-setup-lab/backend/f1lab/integrations/`, including `historical/`, the OpenF1 client, importer and normalizer, the CSV importer and normalizer, analysis, repository, service, jobs, providers and schema modules.
2. WHEN the removal is complete, THE repository SHALL contain no file `f1lab/adapters/telemetry.py`.
3. WHEN the removal is complete, a search of `f1lab/services/lab.py` SHALL find zero occurrences of `telemetry_preview`, `import_session`, `attach_telemetry`, `telemetry`, `session_lap_values`, `setup_link`, `linked_experiments`, `LABEL_IMPORTED` and any CSV notice, and SHALL find no imported-run logic.
4. WHEN the removal is complete, THE F1_Setup_Lab SHALL answer HTTP 404 for every HTTP method on every path under `/api/historical/`, on `/api/telemetry/preview`, on `/api/experiments/{id}/telemetry`, on `/api/experiments/{id}/runs/{run_id}/telemetry` and on `/api/demo/*.csv`, for existing and for non-existing ids.
5. WHEN the removal is complete, a search of `api/schemas.py`, the exception handlers, `main.py`, `__init__.py` and `/api/meta` SHALL find zero entries for a Removed_Feature, including `OpenF1Error`, the CSV limit errors and `telemetry_columns`.
6. THE Provenance_Module SHALL hold the Provenance_Labels, `notice_for` and `guard_synthetic`, and SHALL import nothing from a removed module.
7. WHEN the removal is complete, THE F1_Setup_Lab SHALL keep the routes and services for setup experiments, the Simulator_Status, the Experiment_Report and the synthetic demo with unchanged behaviour, as checked by the retained tests.
8. WHEN `f1lab.api.app` is imported in a fresh process, THE F1_Setup_Lab SHALL import without error, and `sys.modules` SHALL contain no module whose name contains `historical`, `openf1` or `csv_`.
9. IF any remaining file references a removed module, function or route, THEN THE lint step or the test suite SHALL fail and SHALL name the file.

### Requirement 13: Removal of frontend code

**User Story:** As a user, I want a navigation that shows only what exists, so that no screen leads to a removed feature.

#### Acceptance Criteria

1. WHEN the removal is complete, THE repository SHALL contain no `hist_analysis.js`, `hist_picker.js` or `hist_race.js`, and `index.html` SHALL contain zero script tags that reference them.
2. WHEN the removal is complete, THE F1_Setup_Lab navigation SHALL list exactly "Dashboard" and "Experiments", with no "Historical F1" group and no "Telemetry import" link.
3. WHEN the removal is complete, a search of `app.js` SHALL find zero routes or views for `#/hist`, `#/sessions`, `#/standings`, `#/season` and `#/telemetry`.
4. WHEN the removal is complete, a search of `setup_lab.js` SHALL find zero telemetry tabs, import panels, "Import telemetry" run actions and Setup_Link views.
5. WHEN the removal is complete, every function in `charts.js` and every rule in `style.css` SHALL be referenced by a remaining view, as checked by a search for each function name and class name.
6. WHEN a user opens a former historical or telemetry hash route, including a sub-path of it, THE F1_Setup_Lab frontend SHALL show the Dashboard within 1 second, with 0 console errors and with only the Dashboard navigation item active.
7. WHEN `node --check` runs on every remaining JavaScript file, THE Release_Suite SHALL report exit status 0 for each file.
8. IF the frontend references a deleted file, function or element id, THEN THE frontend build test SHALL fail and SHALL report the file name and the line number of each dangling reference.

### Requirement 14: Removal of data, scripts and configuration

**User Story:** As a maintainer, I want the data files, scripts and configuration of the Removed_Features deleted, so that no dependency or setting remains for something that no longer exists.

#### Acceptance Criteria

1. WHEN the removal is complete, `git ls-files` SHALL return 0 matches for `f1-setup-lab/data/demo_telemetry.csv` and `f1-setup-lab/data/demo_telemetry_ms.csv`.
2. WHEN the removal is complete, `git ls-files` SHALL return 0 matches for `f1-setup-lab/scripts/gen_historical_manifest.py`, `import_historical.py`, `inspect_historical_session.py` and `refresh_openf1_fixtures.py`, and SHALL return 0 matches for `f1-setup-lab/scripts/_common.py` unless a remaining script imports it.
3. WHEN the removal is complete, `.gitignore` SHALL contain 0 entries for `data/openf1-cache/` and `f1-setup-lab/data/historical/`, and `git ls-files` SHALL return 0 files under `data/openf1-cache/`.
4. WHERE a local `data/openf1-cache/` directory exists, THE removal SHALL leave the directory untouched, and THE `f1-setup-lab/README.md` SHALL state that the directory is no longer used and may be deleted.
5. THE `f1-setup-lab/pyproject.toml` SHALL carry the version 3.0.0 and a description that names Setup Engineering with Speed Dreams and the synthetic model.
6. WHEN the removal is complete, THE `f1-setup-lab/pyproject.toml` SHALL list each of `certifi`, `python-multipart`, `pandas` and `numpy` only IF at least 1 import statement of it remains in `f1-setup-lab/backend` or `f1-setup-lab/tests`.
7. WHEN the removal is complete, a case-insensitive search of `scripts/start-f1.sh`, `scripts/check-release.sh`, `scripts/lib/common.sh`, `package.json` and `scripts/sync_kiro_config.py` SHALL find 0 matches for `openf1`, `historical`, `telemetry import`, `telemetry-import` and `csv`, and THE design SHALL record any conflict between the `csv` search and the retained analysis CSV exports and its resolution.
8. THE Release_Suite SHALL contain no `RUN_NETWORK_TESTS` OpenF1 live check, and SHALL contain exactly three Speed Dreams steps: the Fake_Runner contract tests, the opt-in real-simulator check of Requirement 11, and the Completion_Audit.
9. WHEN `scripts/start-f1.sh start` runs, THE script SHALL start F1_Setup_Lab with no OpenF1 or historical setting, and IF F1_Setup_Lab cannot start, THEN THE script SHALL exit with a non-zero status and write the cause to standard error.
10. WHEN the removal is complete, `find . -type d -empty` excluding `.git` SHALL return 0 directories.
11. WHEN the removal is complete, no tracked generated metadata file (egg-info or equivalent) SHALL list a removed module, and the metadata SHALL be regenerated or ignored by `.gitignore`.

### Requirement 15: Removal of database models and earlier-migration safety

**User Story:** As a maintainer, I want the historical models deleted without breaking a fresh database, so that a new install migrates from 1 to 16 and an old install upgrades cleanly.

#### Acceptance Criteria

1. WHEN the removal is complete, THE `db/models/f1.py` SHALL contain no model for a Historical_Table and SHALL keep the setup-experiment ownership model unchanged.
2. WHEN the removal is complete, THE `db/guard.py` SHALL contain no `historical` domain and no `HISTORICAL_TABLES`, and SHALL keep the `setup` domain unchanged.
3. WHEN the removal is complete, THE repository SHALL contain no `db/frames.py` and no code that only `db/frames.py` used, and the imports of `db/__init__.py`, `db/scoped.py` and `db/migrations/game_data.py` SHALL succeed.
4. THE migrations 2, 3, 7, 14 and 15 SHALL build their tables and columns from Frozen_DDL and SHALL contain zero imports of a deleted model.
5. THE migrations 8, 9 and 10 SHALL produce the same schema and the same data as before this feature on a database at the version before each of them.
6. THE migrations 1 to 15 SHALL keep their numbers and names, and the schema produced by migrating from 0 to 15 with the old code and with the new code SHALL be identical in tables, columns, types, nullability, defaults, indexes and constraints.
7. WHEN a fresh database is migrated from 0 to 16, THE Root_DB SHALL complete without error, SHALL report version 16 and SHALL contain no Historical_Table.
8. WHEN a database at version 15 with at least one row in each Historical_Table is migrated, THE Root_DB SHALL complete without error and SHALL keep the row count of every other table.
9. THE Root_DB tests `tests/test_app_scoping.py`, `test_write_guard.py`, `test_docs_restoration.py`, `test_migrate_to_root_db.py`, `test_migration6_11_schema.py`, `test_migration9_*.py`, `test_models_migration9.py` and `test_migration10_game_removal.py` SHALL reference no removed model and SHALL keep covering the behaviour that remains.
10. WHEN the Migration_16 tests cover the cleanup that `tests/test_migration_f1_openf1_only.py` checked, THE repository SHALL contain no `tests/test_migration_f1_openf1_only.py`.
11. IF a statement fails in the middle of a migration, THEN THE Root_DB SHALL roll back to version 15 and SHALL report an error that identifies migration 16.
12. WHEN the migration runs on a database at version 16, THE Root_DB SHALL make no change.

### Requirement 16: Migration 16 safety

**User Story:** As a user with an existing database, I want the cleanup to be safe and reversible from a backup, so that my setup experiments and my WATTWISE data survive.

#### Acceptance Criteria

1. THE Migration_16 SHALL drop `f1_hist_*`, `f1_csv_upload`, `f1_import_job` and every per-frame table created for the Removed_Features, and SHALL delete their data.
2. WHEN Migration_16 is pending on a file database, THE Backup_Hook SHALL copy the database to `data/backups/<UTC time>/` with the time in the form `YYYYMMDDTHHMMSSZ` before the migration starts, and every table of the copy SHALL have the same row count as the source.
3. IF the backup fails, THEN THE Root_DB SHALL abort before any migration statement runs, SHALL report an error that names the failure, SHALL leave the database at version 15 and SHALL leave no backup that looks complete.
4. THE Migration_16 SHALL run in one transaction, and IF a statement fails, THEN THE Root_DB SHALL roll back the whole migration, leave the database at version 15 with all rows unchanged, and report an error that names the failing statement.
5. WHEN Migration_16 runs on a database at version 16, THE Root_DB SHALL make no change and SHALL create no backup.
6. IF some Historical_Tables are already absent, THEN THE Migration_16 SHALL drop the remaining ones without error.
7. THE Migration_16 SHALL leave every SDK table, every `ww_*` table and `app_experiment_owner` unchanged, with an identical SHA-256 hash for every row.
8. THE Migration_16 SHALL keep every F1_Setup_Lab experiment and measurement, including experiments that contain imported-CSV runs, with equal row counts before and after.
9. WHEN an experiment contains imported-CSV runs, THE Migration_16 SHALL replace the imported or CSV provenance marker with the text "imported measurement (source removed)", SHALL remove telemetry wording from the provenance, and SHALL NOT delete the runs.
10. WHERE the user prefers to delete experiments that contain imported-CSV runs, THE design document SHALL present that alternative with its consequences, and the choice of the user SHALL be recorded in `design.md` before implementation.
11. THE Migration_16 SHALL be registered as `Migration(16, ...)` as the last entry in `MIGRATIONS`, and `latest_version()` SHALL return 16.
12. THE Migration_16 tests SHALL cover a fresh database, an upgrade from 15 with real historical rows, an upgrade with WATTWISE data present, a created backup that matches the source, a re-run that changes nothing, a database with some tables already absent, a backup failure and a mid-migration failure.
13. WHEN a database at version 16 is opened, THE F1_Setup_Lab and THE WATTWISE LAB SHALL both answer `/api/health` with HTTP 200 within 30 seconds.

### Requirement 17: Removal of tests, fixtures, docs and specs

**User Story:** As a maintainer, I want tests, fixtures, documentation and specs of the Removed_Features gone, and the retained tests intact, so that the repository tells one consistent story and loses no coverage of what remains.

#### Acceptance Criteria

1. WHEN the removal is complete, `git ls-files` SHALL return 0 matches under `f1-setup-lab/tests/` for `test_openf1*.py`, `openf1_fakes.py`, `fixtures/openf1/`, `test_historical_repository.py`, `test_ui_openf1*.py`, `test_ui_csv_import.py`, `test_frontend_csv_import.py`, `test_frontend_hist_analysis_node.py`, `test_frontend_setup_link_node.py`, `test_csv_*.py`, `test_prop_csv_*.py`, `csv_fixtures/`, `csv_strategies.py`, `test_phase1_*.py`, `test_prop_phase1_*.py`, `test_prop_historical_*.py`, `test_prop_setup_link.py`, `test_setup_link_basic.py`, `test_job_row_progress.py`, `test_report_gaps_trends_weather.py`, `fixtures/historical_routes.json`, `fixtures/phase1_*`, `restoration_manifest.json`, `restored_schema.json` and `schema_pre_restoration.json`.
2. WHEN the removal is complete, `git ls-files` SHALL return 0 OpenF1 or CSV screenshots under `f1-setup-lab/test-results/`.
3. WHEN the removal is complete, THE tests `conftest.py`, `nav_helpers.py`, `test_api_workflow.py`, `test_backend_restoration.py`, `test_frontend_setup_lab.py`, `test_frontend_build.py`, `test_provenance.py`, `test_vehicle_and_telemetry.py`, `test_notices.py`, `test_notice_locations.py`, `test_verification_scripts.py`, `test_prop_demo_names.py`, `test_prop_unexpected_errors.py`, `test_analysis_purity.py` and `test_continuous_analysis.py` SHALL exist, SHALL contain zero references to a Removed_Feature and SHALL be collected without import errors.
4. WHEN the removal is complete, THE retained tests SHALL cover each of the synthetic model, experiment design, Run_Monitor, analysis, optimisation and Experiment_Report with at least the tests of a pre-removal list recorded by test name, and IF a recorded name is missing, THEN THE check SHALL fail and SHALL list the missing names.
5. WHEN the removal is complete, THE root `README.md` SHALL describe one workspace, Setup Engineering, with two simulation sources, and a search SHALL find zero rows, paragraphs or notes about OpenF1, historical F1 analysis, FastF1, OpenF1 migrations 8, 9 and 10, and `data/openf1-cache/`.
6. WHEN the removal is complete, THE root `README.md` code blocks that `tests/test_readme_sdk_guide.py` runs SHALL still run, and that test SHALL exit with status 0.
7. THE `f1-setup-lab/README.md` SHALL describe the Speed Dreams install, the configuration through `SPEED_DREAMS_BIN` and the settings field, the timeout in seconds, the limitations, the GPL position (Speed Dreams is not bundled, copied or modified), that Speed Dreams is not Formula 1, and every Provenance_Label and every table.
8. WHEN the removal is complete, `skeleton/README.md` and `skeleton/examples/f1_simulator_adapter/*` SHALL contain 0 matches for telemetry-CSV import text, and the Public_API_Snapshot test SHALL pass.
9. THE `trialforge/errors/__init__.py` mention of "historical modules" SHALL be byte-for-byte unchanged.
10. WHEN the removal is complete, THE repository SHALL contain no `.kiro/specs/f1-historical-phase1/` and no `.kiro/specs/f1-unified-telemetry-import/`.
11. WHEN the removal is complete, THE spec `.kiro/specs/f1-setup-lab-restoration/` SHALL contain no telemetry or historical text except in sections headed "Superseded" that reference this spec.
12. WHEN the removal is complete, a search of `.kiro/agents/`, `.kiro/hooks/`, `skeleton/.kiro/` and `scripts/sync_kiro_config.py` SHALL find 0 references to a Removed_Feature, and `tests/test_kiro_config.py` SHALL pass.
13. WHEN the final Release_Suite run completes, THE `proof-of-run/` directory SHALL be regenerated from that run, and old logs that describe a Removed_Feature SHALL be deleted.

### Requirement 18: Unchanged areas

**User Story:** As a maintainer, I want the boundaries of this change to be explicit, so that nothing outside them is altered by accident.

#### Acceptance Criteria

1. THE change SHALL leave `skeleton/packages/trialforge-core/src` and `wattwise-lab/` byte-identical to the base commit, as shown by an empty `git diff --stat` for both paths.
2. THE WATTWISE LAB test suite SHALL run the same test identifiers with the same pass counts before and after the change.
3. THE `f1lab/adapters/vehicle_model.py` SHALL return numerically identical results before and after the change.
4. WHEN `pnpm run start` runs on a fresh database and on a database upgraded from version 15, THE workspace SHALL boot both apps and both SHALL answer `/api/health` with HTTP 200 within 60 seconds.
5. IF an upgrade fails, THEN THE workspace SHALL exit with a non-zero status, SHALL leave the database unchanged and SHALL report no healthy app.
6. THE Public_API_Snapshot test SHALL pass with the snapshot file byte-identical to the base commit.

### Requirement 19: Completion audit

**User Story:** As the owner of the repository, I want an automatic check that nothing of the Removed_Features is left behind, so that "nothing left behind" is verified and stays true.

#### Acceptance Criteria

1. THE Completion_Audit SHALL search every text file of the repository, case-insensitively, for each of these 17 Audit_Terms: `openf1`, `open f1`, `f1_hist`, `HistoricalRepository`, `hist_picker`, `hist_analysis`, `hist_race`, `/api/historical`, `integrations/historical`, `telemetry import`, `telemetry report`, `csv_importer`, `csv_normalizer`, `demo_telemetry`, `FastF1`, `headshot` and `Setup_Link`.
2. IF an Audit_Term appears outside the Audit_Allowlist, THEN THE Completion_Audit SHALL list the file, the line and the Audit_Term, and SHALL exit with a non-zero status.
3. THE Audit_Allowlist SHALL contain exactly: the files in `db/migrations/` that name dropped tables, the directory `.kiro/specs/f1-speed-dreams-simulation/`, the Speed_Dreams_Adapter files and the Speed Dreams documentation (for the terms `telemetry import` and `telemetry report` only, and only where telemetry describes simulator data), the Migration_16 test files, the test and the script of the Completion_Audit, and `wattwise-lab/`.
4. THE Completion_Audit SHALL exclude exactly 9 paths, `.git`, `.venv`, `.run`, `.hypothesis`, `.pytest_cache`, `.ruff_cache`, `node_modules`, `build` and `data/`, declared in the source of the audit as one named constant.
5. THE Completion_Audit SHALL exist as a test under `tests/` and as a step in `scripts/check-release.sh` that fails the Release_Suite on a finding.
6. WHEN `ruff check` runs on every Python package of the workspace, THE Release_Suite SHALL report 0 unused imports, 0 unused variables and 0 undefined names.
7. THE Completion_Audit SHALL compare each dependency declared in a `pyproject.toml` with the imports of its package, and SHALL list each dependency without an import that is not in a documented exceptions list, where every exception states its reason.
8. THE Completion_Audit SHALL report every directory that contains no file at any depth, outside the excluded paths.
9. THE Completion_Audit SHALL list the file, the line and the reference for every frontend reference to a file, function or element id that does not exist.
10. WHEN the final Release_Suite run finishes, THE Release_Suite SHALL report 0 FAILED, SHALL list every SKIPPED and UNAVAILABLE check with its name and reason, and SHALL exit with a non-zero status IF the number of FAILED checks is greater than 0.

## Open Points For Review

These points rest on assumptions above and are decided by the user at review, before design.

1. Default Simulation_Source when Speed Dreams is detected (Assumption 2: Speed Dreams).
2. Treatment of imported-CSV runs in existing experiments (Requirement 16 criteria 8 and 9: keep and relabel is the default).
3. The "telemetry report" interpretation (Assumption 1).
4. Whether a maximum experiment duration (Requirement 10 criterion 5) is fixed in the requirements or set after the Discovery_Phase measures run time.
