# Design Document

## Overview

This feature changes F1 SETUP LAB (`f1-setup-lab/`, package `f1lab`, port 8001) from a two-workspace application (Setup Engineering + Historical F1/OpenF1) into a single-workspace application: Setup Engineering with two Simulation_Sources, `synthetic` (unchanged, invented response surface) and `speed_dreams` (new, a real open-source racing simulator run as an external process). Historical F1, OpenF1 import, CSV telemetry import/attach/preview and their database tables, routes, screens, scripts and tests are deleted with nothing left behind.

Two things ship together because they are two sides of one change: the new simulator source only makes sense once the telemetry/historical surface it would otherwise sit next to is gone, and the removal only makes sense once there is a second real Simulation_Source to justify keeping the "setup experiment" workflow at all.

Grounding for this design comes from reading the current code (listed per component below) and from the Speed Dreams Discovery_Phase (Requirement 2, tasks 3.1 to 3.3), which installed and ran Speed Dreams v2.4.2 inside a Linux x86_64 container on 2026-11-28 - see [Discovery Findings](#discovery-findings). Everything Speed Dreams does in this document is either measured there or explicitly marked **not confirmed** with a fallback; nothing here claims results on a machine where Speed Dreams was not run.

### Sources consulted

Code (current repository):
- `f1-setup-lab/backend/f1lab/adapters/sim_adapter.py`, `vehicle_model.py`, `telemetry.py` — the existing adapter pattern, `FACTORS`, `METRIC_UNITS`, `AdapterCapabilities`.
- `f1-setup-lab/backend/f1lab/services/lab.py` (725 lines) — `LabService`, `ADAPTER_PREFIX`, `_register_adapter`, `build_spec`, telemetry/Setup_Link methods to be deleted.
- `f1-setup-lab/backend/f1lab/api/app.py`, `api/schemas.py` — every route, `ExperimentRequest`, `/api/meta` shape.
- `f1-setup-lab/backend/f1lab/__init__.py` — `notice_for`, `provenance_notice`, `NOTICES`, label constants (the model for the new `provenance.py`).
- `f1-setup-lab/frontend/index.html`, `app.js`, `setup_lab.js`, `charts.js`, `hist_*.js` — nav, router, banner, SVG/chart helpers.
- `db/migrations/versions.py`, `game_data.py`, `runner.py`, `backup.py`, `guard.py`, `frames.py` — migration list 1–15, the Frozen_DDL pattern (migrations 6, 9), `backup_hook`, the table allow-list guard.
- `db/models/f1.py` — `HistSession`, `HistColumnMapping`, `CsvUpload`, the `_frame_table` factory, `ImportJob` (all removed).
- `skeleton/packages/trialforge-core/src/trialforge/adapters/contracts.py`, `execution/service.py`, `execution/background.py`, `tests/contracts/test_adapter_contract.py` — the adapter protocol, retry/timeout/cancel semantics, the shared contract suite.
- `scripts/check-release.sh`, `scripts/start-f1.sh`, `f1-setup-lab/pyproject.toml`, root `pyproject.toml`, `package.json`, `.gitignore` — release steps and dependency graph.

Public Speed Dreams documentation (GPL v2+, not bundled or vendored by this repository, per Assumption 4):
- Man page, `speed-dreams-2(6)`: command-line flags `-s/--startrace <raceman name>`, `-x/--textonly` ("suitable for a headless computer"), `-l/--localdir`, `-t/--tracestream`, `-e/--tracelevel`. https://www.mankier.com/6/speed-dreams-2
- SourceForge wiki, "SetupFilesSystem" (Wolf-Dieter): car category and car-type setup files are XML under `data/cars/categories/<Category>/<Category>.xml` and `data/cars/models/<Marker>-<Type>/<Marker>-<Type>.xml`; driver/robot setups live under the user settings directory, merge with car-type defaults, and adjustable parameters carry `min`/`max`; fixed parameters carry neither. https://sourceforge.net/p/speed-dreams/wiki/SetupFilesSystem/
- SourceForge wiki, "BaselineSetupMethod" (Wolf-Dieter): the setup screen groups parameters as suspension (bellcrank/spring stiffness, front/rear balance), wings (front/rear angle), anti-roll bars, brake balance, differential, gearing. https://sourceforge.net/p/speed-dreams/wiki/BaselineSetupMethod/
- SourceForge wiki, "RacingModes": the "Practice" mode races alone on one track with one session; "Results-only" display mode "doesn't show any graphics when the race is running, and thus runs many times quicker"; career results live under `~/.speed-dreams/results/career/*.xml`. https://sourceforge.net/p/speed-dreams/wiki/RacingModes/
- Flathub: `org.speed_dreams.SpeedDreams`, the recommended Linux install path (Assumption 4: no PPA, no vendoring). https://flathub.org/en/apps/org.speed_dreams.SpeedDreams
- GitHub `speed-dreams-simuv5` README: GPLv2-or-later code, Free Art License data, Linux/Windows build targets; confirms there is no first-class macOS build path (consistent with Assumption 6: Linux first). https://github.com/brhndursun/speed-dreams-simuv5

None of these sources show an actual results-file schema, a worked car setup XML, or measured run durations — only the man page's flag semantics and the wiki's description of the setup-file *system* (paths, merge order, `min`/`max` convention) are treated as more firmly supported than "not confirmed"; even those are re-verified in task 1 against the exact installed version, because the wiki is unversioned community documentation, not shipped reference docs.

Content from the above pages was rephrased for compliance with licensing restrictions; no more than 30 consecutive words from any source are reproduced here.

### Decisions pending user review

Per the brief, requirements Assumptions/Open Points are treated as accepted for this design, with the following provisional values to confirm at review:

| # | Topic | Default applied in this design | Status |
|---|---|---|---|
| 1 | Default Simulation_Source | `speed_dreams` when `Simulator_Status.installed`, else `synthetic` (Requirement 1.2–1.3) | **confirmed 2026-11-28**: default `speed_dreams` when detected, else `synthetic` |
| 2 | Imported-CSV runs in existing experiments | kept, relabelled `"imported measurement (source removed)"` (Requirement 16.9); delete-instead alternative documented in [Migration 16](#migration-16-removal-and-relabelling) with consequences | **confirmed 2026-11-28**: keep and relabel (delete-instead rejected) |
| 3 | "Telemetry report" scope | import/CSV/tab/export features only; Experiment_Report (`report.json`, `report.html`, analysis CSV) stays | **confirmed 2026-11-28**: import/CSV/tab/export features only; Experiment_Report stays |
| 4 | Maximum experiment duration | **3600 s**, stored as a configurable setting (`SPEED_DREAMS_MAX_EXPERIMENT_SECONDS`, default 3600), set from the Discovery measurement of per-run duration (Requirement 10.6; the first draft had 8 hours) | **confirmed 2026-11-28**: set after Discovery. Task 3.3 replaced the 8 h placeholder with **3600 s (1 h)**, derived from the measured run times in [Maximum experiment duration](#maximum-experiment-duration-and-run-timeout-requirement-106) |
| 5 | `f1-setup-lab` version | 3.0.0 (Requirement 14.5, Assumption 11) | accepted |

## Architecture

```mermaid
graph TB
    subgraph "F1 SETUP LAB (single workspace: Setup Engineering)"
        UI["frontend: index.html, app.js, setup_lab.js, charts.js<br/>(hist_*.js, telemetry UI deleted)"]
        API["api/app.py (FastAPI)<br/>/api/experiments, /api/meta/simulator, /api/experiments/.../*"]
        LAB["services/lab.py: LabService<br/>(telemetry/Setup_Link methods deleted)"]
        PROV["provenance.py<br/>SYNTHETIC / SPEED DREAMS SIMULATION"]
        STATUS["speed_dreams/status.py<br/>SimulatorStatusProbe"]

        subgraph "adapters"
            SIM["sim_adapter.py<br/>F1SimulatorAdapter (unchanged)"]
            SDA["speed_dreams_adapter.py<br/>SpeedDreamsAdapter"]
            FM["speed_dreams/factor_mapping.py<br/>FactorMapping"]
            RES["speed_dreams/result_parser.py<br/>parse_result()"]
            subgraph "runner abstraction"
                RBASE["speed_dreams/runner.py<br/>Runner protocol"]
                REAL["RealRunner<br/>subprocess + process group"]
                FAKE["FakeRunner<br/>writes fixture-shaped results, no subprocess"]
            end
        end
    end

    UI -->|fetch JSON| API
    API --> LAB
    API --> STATUS
    LAB --> PROV
    LAB -->|AdapterRegistry.register| SIM
    LAB -->|AdapterRegistry.register| SDA
    SDA --> FM
    SDA --> RES
    SDA --> RBASE
    RBASE -.implements.-> REAL
    RBASE -.implements.-> FAKE
    REAL -->|spawn, new process group| SDPROC["speed-dreams-2 process<br/>-x -s <raceman>"]
    SDPROC -->|writes| RUNDIR["Run_Directory<br/>(outside user's ~/.speed-dreams-2)"]
    RES -->|reads| RUNDIR

    LAB -->|AdapterRegistry, ExperimentSpec| SVC["trialforge.ExperimentService"]
    SVC --> RUNNER["trialforge.LocalBackgroundRunner"]
    SVC --> REPO["ScopedExperimentRepository<br/>(SDK tables, data/trialforge.db)"]

    classDef removed fill:#fee,stroke:#c00,stroke-dasharray: 4 4;
    HIST["integrations/historical/*<br/>(deleted)"]:::removed
    TEL["adapters/telemetry.py<br/>(deleted)"]:::removed
```

Design principles, in order of priority:

1. **The Speed_Dreams_Adapter is an ordinary TRIALFORGE adapter** (Requirement 3). It is registered in the same `AdapterRegistry` as `F1SimulatorAdapter`, under a per-experiment name (`ADAPTER_PREFIX + exp_id`, exactly as today), and goes through the same `ExperimentService` / `LocalBackgroundRunner` path. `LabService`, `ExperimentService`, `LocalBackgroundRunner` and the SDK persistence layer are **not modified**; only `LabService._register_adapter` and `_build_*_spec` gain a branch on `mode`.
2. **A runner abstraction separates "talk to a real external process" from "produce adapter-shaped results."** `Runner` is a small protocol (`start`, `wait`, `cancel`, `kill`) implemented by `RealRunner` (subprocess) and `FakeRunner` (writes a result file matching the captured-fixture schema, no subprocess, no display, no network — Requirement 11.1). The adapter depends only on `Runner`; which implementation it gets is a constructor argument, so the default test suite never launches Speed Dreams.
3. **Everything Speed-Dreams-specific is behind the new adapter package** `f1lab/adapters/speed_dreams/` (runner, factor_mapping, result_parser, status). The rest of `f1lab` (routes, `LabService`, report/narrative, provenance) only sees the adapter's public surface: construct it, register it, read `Simulator_Status`.
4. **Status probing is a read-only, no-session operation** (`SimulatorStatusProbe`, Requirement 9.9), run at startup in the background and on demand, cached as `Simulator_Status` and exposed read-only through `/api/meta` or a dedicated route.
5. **Removal is structural, not a flag.** There is no "historical mode off" switch; the historical/telemetry code, tables, routes, scripts, docs and tests are deleted outright (Requirements 12–17, 19).

## Discovery Findings

This section is the output format required by Requirement 2. Task 3.1 ran real Speed Dreams sessions (2026-11-28) inside a Linux x86_64 container on an Apple M1 Mac. Rows marked **confirmed** were measured in that run. Rows marked **not confirmed** state what was tried and the fallback. Items 2.8 to 2.10 and 2.13 were measured in task 3.2, and 2.12, 2.14 and 2.15 plus the Factor Mapping, Metric Derivation and duration settings were completed in task 3.3 (2026-11-28). Observations from 3.1 that bear on them are listed under "Observations handed to 3.2 and 3.3".

### Install (Requirement 2.1, 2.2)

| Item | Finding | Confirmed? |
|---|---|---|
| Version | Speed Dreams **v2.4.2** (`speed-dreams-2 --version` prints `Speed Dreams v2.4.2`), Flathub commit `12dc365bb617cc4b6bbf21fe31be65533e208041d30f6482f0c0e2fe2a0a6940`, built 2025-06-18 | confirmed |
| Install method | `flatpak install --system flathub org.speed_dreams.SpeedDreams` inside a `debian:trixie` container (`linux/amd64`, emulated on Apple Silicon). Flathub publishes x86_64 only for this app (aarch64 not available), so the arm64 container could not be used. Dockerfile and scripts: `f1-setup-lab/scripts/speed_dreams_discovery/` | confirmed |
| `flatpak info` | Verbatim below | confirmed |
| apt | `speed-dreams` / `speed-dreams-data` are **not** in Debian bookworm, trixie, sid, or Ubuntu 24.04 (`apt-cache search -n 'speed-dreams\|torcs'` returned nothing on all four) | confirmed |
| `flatpak run` | **Does not work** in the container: `bwrap: Can't open source /: Function not implemented` under emulation. The lab runs the installed files directly instead: `/app` symlinked to the app's `files/`, binary `/app/games/speed-dreams-2` started through the runtime's own `ld-linux-x86-64.so.2 --library-path <app libs>:<runtime libs>` (`sd_env.sh`). The `/app/bin/speed-dreams-2` wrapper is a 41-byte shell script that calls `/app/games/speed-dreams-2` | confirmed |

```text
Speed Dreams - Speed Dreams is a 3d cross-platform, open source motorsport
simulation and racing game
          ID: org.speed_dreams.SpeedDreams
         Ref: app/org.speed_dreams.SpeedDreams/x86_64/stable
        Arch: x86_64
      Branch: stable
     Version: 2.4.2
     License: GPL-2.0+ and GPL-3.0
      Origin: flathub
  Collection: org.flathub.Stable
Installation: system
   Installed: 210.8?MB
     Runtime: org.freedesktop.Platform/x86_64/24.08
         Sdk: org.freedesktop.Sdk/x86_64/24.08
      Commit: 12dc365bb617cc4b6bbf21fe31be65533e208041d30f6482f0c0e2fe2a0a6940
      Parent: d4b0aaec366e2f603e7ce66292adeb605739f7c134c4185aa1ab0157aa7498bd
     Subject: Merge pull request #19 from son-link/master (0c9732727711)
        Date: 2025-06-18 05:38:37 +0000
```

Measuring machine for the observations below: Apple M1, 8 logical cores, Docker Desktop, amd64 emulation. Install size: 210 MB app + the freedesktop 24.08 runtime (end-of-life notice printed by flatpak).

### 2.3 — Non-interactive launch on Linux

Run from a fresh `--localdir`, no X server and `DISPLAY` unset:

```text
speed-dreams-2 -lc <localdir> -s practice -x -tl 3 -ts stdout
```

(`-lc` = `--localdir`, `-s` = `--startrace`, `-x` = `--textonly`, `-tl` = `--tracelevel`, `-ts` = `--tracestream`.) The race manager name `practice` is a file name under `<localdir>/config/raceman/`.

| Item | Finding | Confirmed? |
|---|---|---|
| Command line | as above; 3 laps of Jarama with the `simplix` robot finished and wrote a result file | confirmed |
| Display needed | **no**. The run completed with no X server and no `DISPLAY`. Output shows `Display mode : Results-only`. Xvfb was installed in the image but was not needed and was not used | confirmed |
| Exit code of a completed session | **0**, wall time 1.8 to 2.7 s for 3 laps (amd64 emulation, single runs, not the 3.2 measurement) | confirmed |
| Exit code of a failed session | **also 0**. Tried: `-s` with an unknown race manager name (`No such race type 'sdlab'`), a race manager with no driver (`No competitor in this race : cancelled`), and a robot name that does not exist (`Driver not found`). All three exit 0 and write no result file | confirmed |
| Hang case | A session can fail to end. With front and rear `Clift` set to 0 the robot was `eliminated (too long to finish the lap)` after 2 s and the process kept running until an outer `timeout 300` killed it (exit 124). No result file was written | confirmed (one case) |
| Custom race manager name | `-s <name>` accepts only the names of the stock race managers. A copy of `practice.xml` saved as `sdlab.xml` gave `No such race type 'sdlab'`. The adapter must therefore rewrite `config/raceman/practice.xml` in its own localdir | confirmed |
| Fresh localdir | Needs two warm-up launches with the default trace level: run 1 copies the default config, run 2 generates `drivers/simplix/simplix.xml`. With `-tl 3` the robot list stays empty. Robot names are generated per localdir (read idx 0 from `drivers/simplix/simplix.xml`) | confirmed |

Fallbacks adopted in the design (Requirement 2.11): the exit code cannot separate success from failure, so `RealRunner` treats "exit 0 and a parseable result file with the expected number of laps" as success and everything else as `crashed` (Requirement 7.9); the per-run timeout kills the process group (Requirement 4.9 and 7.9 already apply). No `xvfb-run` dependency is needed on Linux.

### 2.4 — Windows and macOS

| Capability | Linux | Windows | macOS |
|---|---|---|---|
| Non-interactive launch | **confirmed** (above) | not confirmed. Not tried: no Windows machine available | **not confirmed natively**. No native build: `brew search speed-dreams`, `brew search --casks dreams` and a filesystem search found nothing. Works only in a Linux x86_64 container (confirmed above) |
| Setup injection | **confirmed** (2.5) | not confirmed (not tried) | not confirmed natively; confirmed inside the container |
| Result extraction | **confirmed** (2.6) | not confirmed (not tried) | not confirmed natively; confirmed inside the container |

Fallback (Requirement 2.11): on Windows and on native macOS the Speed_Dreams_Adapter reports `Simulator_Status.installed = False` with reason "not verified on this platform", and `synthetic` stays the only Simulation_Source there. A macOS user who wants real runs can use the container lab (`f1-setup-lab/scripts/speed_dreams_discovery/run_lab.sh`) as a manual route; it is slow (emulated) and is not a supported runtime for the adapter.

### 2.5 — Setup file and session config location, XML structure, parameter ranges

All Speed Dreams files are `<params>` XML with nested `<section name=...>` and typed leaves `<attnum name unit min max val>` and `<attstr name in val>`. A parameter is adjustable when its leaf has `min` and `max`. Units are in the `unit` attribute; no `unit` attribute means unitless.

| Item | Finding | Confirmed? |
|---|---|---|
| Install layout (Flatpak) | data dir `/app/share/games/speed-dreams-2/` (flat path `/var/lib/flatpak/app/org.speed_dreams.SpeedDreams/x86_64/stable/<commit>/files/share/games/speed-dreams-2/`), libs `lib/games/speed-dreams-2/`, binary `games/speed-dreams-2` | confirmed |
| Session_Config | `<localdir>/config/raceman/<race manager>.xml`, copied from the data dir's `config/raceman/` on first run. For `practice.xml`: `Tracks/1/name` + `category` (track), `Practice/laps`, `Practice/rain`, `clouds`, `time of day`, `season`, `weather`, `Starting Grid/*`, `Drivers/<n>/{module, idx, driver name}`. Edited and re-read successfully (3 laps, track `jarama`, one `simplix` robot) | confirmed |
| Car base setup (the Setup_File) | `<datadir>/cars/models/<car>/<car>.xml`. This is where the adapter must write: **`--datadir` (`-dd`) points the simulator at a different data tree**, so a Run_Directory can hold a data tree whose `cars/` is a private copy and every other entry is a symlink to the install. Verified: setting all four `Wheel/pressure` to 55 PSI in the copy changed the simulator's tyre pressure from 199948 Pa to 379212 Pa (= 55 PSI) and the lap time from 104.538 s to 104.532 s | confirmed |
| Category ranges | `<datadir>/cars/categories/<Category>.xml` holds the `min`/`max`/`unit` for parameters that the model file lists without a range. `sc-cavallo-360` is category `Supercars` (log: `Merging Supercars specs into sc-cavallo-360 base setup`) | confirmed |
| Robot-specific setup | `<datadir>/drivers/simplix/<car>/default.xml` (plus `<track>.xml`, `<track>-<weather>.xml`, `<track>-<racetype>.xml`, and `drivers/simplix/<idx>/<track>-<racetype>.xml` overrides). This is the robot's own tuning (sections `Features`, `Brake System`, `simplix private`), not the car setup. The same files placed under `<localdir>/drivers/simplix/...` were **ignored** (log: `No override params ...`, lap times unchanged) | confirmed |
| Per-driver human setup | not examined (the experiments use a robot; the `human` driver path `<localdir>/drivers/human/` was not exercised) | not confirmed. Fallback: the adapter never writes a per-driver setup; it writes only the car model file in the private datadir (confirmed above), which the robot reads |
| Effect of injected values | `mass` 1360 to 1000 kg: best lap 104.538 to 100.334 s, top speed 67.085 to 71.204. All four `Suspension/spring` set to 90 kN/m: 104.538 to 104.512 s. Tyre pressure 29 to 55 PSI: 104.538 to 104.532 s. `Car/initial fuel` 95 to 10: **no change**, because the robot sets its own fuel (`simplix private/initial fuel` = -1 = automatic) | confirmed |
| Front and rear wing | **the default car has no wings**: `Front Wing/area` and `Rear Wing/area` are 0 in the model and the Supercars category limits them to `min=0 max=0`. There is no `wing angle` attribute in this car's model file. The aerodynamic knobs are `Aerodynamics/Cx`, `front area`, `front Clift`, `rear Clift`. Setting both Clift values to 0 made the robot get eliminated and the session never ended (see 2.3) | confirmed |

Model file sections found (car `sc-cavallo-360`, 431 leaves in the model, 14 with `min`/`max` in the model itself, many more in the category file): `Car`, `Aerodynamics`, `Front Wing`, `Rear Wing`, `Engine`, `Clutch`, `Gearbox`, `Steer`, `Brake System`, `Front/Rear Axle`, `Rear Differential`, `Front/Rear Right/Left Wheel`, `Front/Rear Anti-Roll Bar`, `Front/Rear Right/Left Suspension`, `Front/Rear Right/Left Brake`. Full lists with min, max, unit: `f1-setup-lab/scripts/speed_dreams_discovery/out/model_adjustable.txt` (model) and `out/category_adjustable.txt` (category).

Ranges for the candidate parameters (from the model file, or from the `Supercars` category where the model gives none):

| Section | Parameter | Unit | Min | Max | Default in model |
|---|---|---|---|---|---|
| `Front/Rear Right/Left Wheel` | `pressure` | PSI | 22 (model) / 20 (category) | 55 | 29.0 |
| `Front/Rear Right/Left Wheel` | `ride height` | mm | 100 | 300 | category default 100 |
| `Front/Rear Right/Left Wheel` | `toe` | deg | -1 (front), -0.25 (rear) | 1 (front), 0.25 (rear) | 0 |
| `Front/Rear Right/Left Suspension` | `spring` | kN/m | 10 | 90 | 67.0 front, 69.0 rear |
| `Front/Rear Right/Left Suspension` | `suspension course` | m | 0 | 0.3 | 0.2 category default |
| `Front/Rear Right/Left Suspension` | `bellcrank` | none | 1.0 | 5 | 1.0 |
| `Front/Rear Right/Left Suspension` | `slow/fast bump`, `slow/fast rebound` | kN/m/s | 0 | 20 | category defaults 4, 1, 8, 2 |
| `Front/Rear Anti-Roll Bar` | `spring` | kN/m | 0 | 90 | 0 |
| `Brake System` | `front-rear brake repartition` | none | 0.4 (model) / 0.3 (category) | 0.7 (model) / 0.8 (category) | 0.54 |
| `Brake System` | `max pressure` | kPa | 100 | 50000 | 18000 |
| `Car` | `mass` | kg | 800 | 2500 (category) | 1360 |
| `Car` | `GC height` | m | 0.15 | 1.0 (category) | category default 0.25 |
| `Car` | `front-rear weight repartition` | none | 0.3 | 0.7 (category) | category default 0.5 |
| `Aerodynamics` | `Cx` | none | 0.20 | 1.0 (category) | 0.32 |
| `Aerodynamics` | `front Clift`, `rear Clift` | none | 0.0 | 1.0 (category) | 0.56, 0.70 |
| `Front/Rear Wing` | `area` | m2 | 0 | 0 | 0 (no wing on this car) |

Where the model lists a parameter with its own `min`/`max` those are the values in the model column; where the model gives only `val`, the range is the category file's. The adapter must merge the same way (model range first, then category). "Category default" in the last column means the model file gives no value for that leaf and the figure is the category file's own default, not a measured value for this car.

Fallback (Requirement 2.11): `FactorMapping` still refuses a car whose setup cannot be read into this `min`/`max`/`unit` structure (Requirement 5.12). The measured Factor Mapping table (Data Models) replaces the provisional one; `front_wing` and `rear_wing` are Unmapped_Factors for this car.

### 2.6 — Result/log location, extractable data, community prior work

One practice session writes, under `<localdir>`:

| Path | Content | Use |
|---|---|---|
| `results/practice/results-<date>-<time>.xml` | per-lap `time`, `best lap time`, `top speed`, `bottom speed`, `damages`, plus `driver name`, `car`, driver `dll name` and `index`. The file name carries a minute timestamp, so two runs in the same minute in one localdir would collide: the adapter needs one localdir per run | **primary result source** |
| stdout (with `-ts stdout`, or a file name for `-ts`) | trace log. At `-tl 3` about 32 KB for 3 laps. At `-tl 5` (debug) about 190 MB for 3 laps and 1.4 million lines | log; tyre data at debug level |
| `drivers/simplix_common/racinglines/simplix/<car>/Statistics-<driver>.txt` | average speed in km/h and m/s, laps, distance, time; `Dammages`; fuel figures | cross-check only (it counts 4 laps for a 3-lap session, so it is not a result source) |
| `Characteristic-<driver>.txt`, `DEBUG1.xml`, `DEBUG2.xml` | robot internal dumps (DEBUG1 is the merged robot setup) | not used |

A real result file and trace are stored in `f1-setup-lab/scripts/speed_dreams_discovery/out/` (`baseline_practice_result.xml`, `baseline_stdout_tl3.log`) as scratch. Both were produced by Speed Dreams v2.4.2 (Flathub commit above). They are copied, with the Setup_File and Session_Config, to `f1-setup-lab/tests/fixtures/speed_dreams/` (see 2.14/2.15).

Result of the base run (car `sc-cavallo-360`, track `jarama`, `simplix` robot idx 0, 3 laps; identical in every run of this setup): lap 1 108.884 s, lap 2 104.552 s, lap 3 104.538 s; top speed per lap 65.1216, 67.0674, 67.085; damages 0.

| Measurement | Class | Source and detail | Confirmed? |
|---|---|---|---|
| Lap time | **extractable** | `results/practice/*.xml`, `Results/Practice/<lap>/time` (seconds, the same value as `best lap time` in practice) | confirmed |
| Sector time | **not available** | the file has no sector or split entries, and the track file `jarama.xml` has an empty `Sectors` section. Not tried: other tracks, and sector times in a non-practice session | confirmed for this car, track and session type |
| Speed | **extractable** (top speed per lap) | `Results/Practice/<lap>/top speed` and `bottom speed`. The unit is not stated in the file. The values are consistent with m/s (the Statistics file gives an average of 35.80 m/s = 128.89 km/h and 67 m/s = 241 km/h) so m/s is inferred, not stated by Speed Dreams. A speed trace is not in the result file | confirmed (unit inferred) |
| Damage | **extractable** | `Results/Practice/<lap>/damages` (0 in every lap of the base run; no crash case was produced, so the non-zero value format is not observed) | confirmed for the zero case |
| Tyre data | **derivable** | no tyre figure in the result file. At `-tl 5` stdout contains one line per wheel per physics step: `SimuV4 wheel tyre updated Grip = <g> - Temperature = <K> - Graining = <x> - Wear = <w> - Optimal = <K>`; wear rose from 0.00000 to 0.02086 and grip from 0.82 to 1.00 in 3 laps. The line has no wheel label (four lines per step); the wheel order and the lap boundary are not identified | confirmed that the data exists; wheel mapping not confirmed. Fallback: no parser is built, `tyre_degradation` is not offered (2.12) |
| Telemetry module | not used | `modules/telemetry/telemetryv1.so` writes `telemetry/<name>.dat` and calls `gnuplot`; it is a human-driver toggle. Only string inspection, never run | not confirmed. Fallback: not used; lap data comes from the result file |

| Item | Finding | Confirmed? |
|---|---|---|
| Where results are written | `<localdir>/results/<race type>/results-<date>-<time>.xml` (localdir set with `-lc`; default `~/.speed-dreams-2/`). Flatpak sets `persistent=.speed-dreams-2` for `~/.var/app/org.speed_dreams.SpeedDreams/` | confirmed (localdir part); Flatpak persistence path is from `metadata`, not run. Fallback: the adapter always passes `-lc <run_dir>/localdir`, so the persistence path is never used |
| Where logs are written | stdout/stderr, or a file named by `-ts`. No log file is written to the localdir by default | confirmed |
| Community telemetry/logging projects evaluated | `gym_torcs`, the TORCS **SCR** patch and its clients (`scr_server`, `UnB-SCR`, `TorcsTool`). Documentation level only, none run | not run |

Community project decision (Requirement 2.7): **reject** all of them for this feature. They target the TORCS live UDP sensor protocol, and the result file already gives lap time, top speed and damage with no extra server, patch or client dependency. Task 3.3 did not build a debug-trace parser (wheel order and lap boundary unknown, 190 MB per 3 laps), so the decision stands.

Fallbacks (Requirement 2.11): `result_parser.py` reads `Results/Practice/<lap>/{time,top speed,damages}` and raises `AdapterError` naming the path it looked at when the file is missing, has no laps, or has fewer laps than requested (Requirement 4.9). `sector_1..3` are not offered (Requirement 6.3). `tyre_degradation` is not offered, never estimated (no debug-trace parser was built in task 3.3).

### Observations handed to 3.2 and 3.3

- Repeated runs of the base setup (at least 6 launches in reused localdirs and in fresh localdirs, including one through `baseline_run.sh`) gave byte-identical lap times (108.884, 104.552, 104.538). This is a hint of determinism without any `--norandom`, and the formal 12-run measurement in task 3.2 confirmed it (see 2.8). The mass change shows the metric does respond to the setup.
- Wall time for 3 laps was 1.8 to 2.7 s, about 40 to 60 times faster than the 104 s lap time. The 2.9 measurement needs at least 3 timed runs with a CPU model (this host: Apple M1, 8 cores, emulated amd64).
- The parallel test (2.10) was run in task 3.2. `-lc <localdir>` and `-dd <datadir>` give a way to isolate each run, as `Run_Directory` needs; the result file name has only minute resolution, so shared localdirs are not safe.
- Only one car (`sc-cavallo-360`, category `Supercars`) and one track (`jarama`, circuit, length 3821.5 m, width 12 m) exist in the Flathub install; the stock race managers name the track `espie`, which is absent, so every raceman file must be edited. These are the facts task 3.2 can use for 2.13. The car's category is not an F1 category; no open-wheel car ships in this install.
- Only the text-only path (`-x`) was run. The GUI path (no `-x`, with Xvfb and software GL) was not tried.

### 2.8 — Determinism and noise
Measured in task 3.2 (2026-11-28), same host and container as 3.1 (Apple M1, 8 logical cores, Docker Desktop, `linux/amd64` emulation; the container reports `VirtualApple @ 2.50GHz`, 8 CPUs). Script: `f1-setup-lab/scripts/speed_dreams_discovery/measure_3_2.sh`; raw lines: `out/task32_measurements.txt`. Configuration: car `sc-cavallo-360`, track `jarama`, one `simplix` robot (idx 0), 3-lap practice, default setup. Each run used a fresh localdir (copied from a warmed template) and its own `--datadir`, launched `-s practice -x -tl 3 -ts stdout`, no `--norandom`.
| Measurement | Result | Confirmed? |
|---|---|---|
| Repeat runs, identical config | **12 runs** (sequential, fresh localdir and datadir each). Lap times 108.884, 104.552, 104.538 s, top speeds 65.1216, 67.0674, 67.085 and damages 0 were **identical to every printed digit in all 12 runs** (md5 of the extracted lap values equal in all 12). Standard deviation of every metric: **0.0** (spread max - min = 0.000 s) | confirmed |
| Seed behaviour | `--norandom` / `-nr` ("Force reproducible random sequences for every game session", default off) exists. **5 more runs with `-nr`** gave the same values as the 12 runs without it. So the stock simplix robot on this car and track is deterministic with or without the flag; the flag made no measurable difference. There is no seed parameter, only the on/off flag | confirmed |
| Setup change still has an effect | `mass` 1360 to 1000 kg gave 104.100, 100.404, 100.334 s (all three laps changed, top speed 69.6117 to 71.2035), so zero noise is not a symptom of ignored inputs | confirmed |
| Lap 1 depends on the session length | the first lap of a 1-lap session was 108.832 s, of a 3-lap session 108.884 s, of a 10-lap session 109.110 s, of a 30-lap session 109.600 s (each identical across its 3 repeats). The cause was not investigated (fuel load is a candidate, not tested). A comparison must therefore use the same lap count in every run | confirmed (cause not confirmed) |
| Scope | one car, one track, one robot, one session type, one machine. Determinism on other cars, tracks, robots, in GUI mode, in a race with several cars (traffic, starts), or on another CPU/emulation is **not confirmed** | not confirmed |
Consequences: measured noise standard deviation is 0 in this configuration, so the directional sanity test (Requirement 11.10) needs no noise band beyond float equality for repeated identical runs; it must not assume this for other configurations. Adapter-level idempotency (cached first result per `run_id`, Requirement 3.8) is kept regardless. `resumable=True` is still not claimed (an interrupted session writes no result and a re-run takes 2 to 11 s, so re-running is cheaper than resuming). Fallback for the unconfirmed scope (Requirement 2.11): the adapter treats the simulator as possibly non-deterministic outside the measured configuration and does not rely on bit-identical results for anything but its own `run_id` cache.
### 2.9 — Session duration
Measured wall-clock time of the whole `sd` process (start to exit, includes start-up, fresh localdir copy excluded), same configuration as 2.8, sequential, `amd64` emulation on Apple M1 (8 cores), `-tl 3`, text-only. Three timed runs per session length:
| Laps (simulated time) | Wall time per run (s) | Mean (s) |
|---|---|---|
| 1 (about 109 s) | 4.898 (first run after template build, cold), 1.855, 2.424 | 3.06 (median 2.42) |
| 3 (about 318 s) | 12 sequential runs: min 2.399, max 2.906 | 2.52 |
| 10 (about 1,050 s) | 5.342, 4.853, 4.724 | 4.97 |
| 30 (about 3,160 s) | 10.939, 11.013, 10.713 | 10.89 |
Fit from the 10 and 30 lap means: about 0.30 s per lap plus about 2 s fixed start-up. A 30-lap session runs about 290 times faster than the simulated time. The 600 s `run_timeout` placeholder is about 55 times the longest measured run (30 laps, 11 s); the hang case in 2.3 (a session that never ends) is the case the timeout exists for. Recommended defaults from this measurement: `run_timeout` 120 s for sessions of up to 30 laps (more than 10 times the measured 11 s, covers 4 to 5 times slowdown from 8 parallel runs), kept configurable. Final values: see [Maximum experiment duration and run timeout](#maximum-experiment-duration-and-run-timeout-requirement-106). Not measured: other tracks (longer tracks scale roughly with lap length, not confirmed), a native amd64 or native arm64 host (not available), GUI mode, races with more than one car, and `-tl 5` debug tracing (3.1 saw 190 MB of output for 3 laps, duration not timed). Fallback for these unmeasured cases: the per-run timeout and the maximum experiment duration setting stay user-configurable, the defaults are taken only from the measured configuration, and `debug tracing` is not used by the adapter.
### 2.10 — Parallel safety
Measured with the `Run_Directory` mechanism: each concurrent instance got its own copied localdir (`-lc`) and its own datadir clone (`-dd`, symlinks to the install except a private `cars/`; `mk_datadir.sh`), all started at the same moment inside one container (8 CPUs), same configuration as 2.8.
| Test | Result | Confirmed? |
|---|---|---|
| 4 concurrent instances, separate localdir and datadir | all 4 exit 0, all 4 results identical to the single-run values (same md5); wall 5.615 to 5.755 s each (single run about 2.5 s) | confirmed |
| 8 concurrent instances, separate localdir and datadir | all 8 exit 0, all 8 results identical to the single-run values; wall 7.289 to 7.558 s each. Throughput 8 runs in about 7.4 s, about 1.08 runs/s, against about 0.40 runs/s sequential (2.7 times) | confirmed |
| 2 concurrent instances with different setups (datadir A default, datadir B `mass` 1000 kg) | A returned the default values (108.884, 104.552, 104.538 s), B returned 104.100, 100.404, 100.334 s. Setups did not leak between instances | confirmed |
| 2 concurrent instances sharing **one localdir** (separate datadirs) | both exit 0 and neither reported failure, but only **one** result file `results-<date>-<HH-MM>.xml` existed afterwards (the second overwrote the first, as the name has minute resolution). A caller cannot tell which instance produced it, so a shared localdir is **not safe** | confirmed |
| Warm-up of a fresh localdir | in about 4 of 9 template builds in this task the second warm-up launch left `drivers/simplix/simplix.xml` without a robot list (the failure in 3.1 notes, `make_raceman.py` then crashed). Rebuilding the template fixed it. Cause not identified. The adapter must verify the robot list exists after warm-up and retry, or copy a pre-warmed template instead of warming per run | confirmed (cause not confirmed) |
Result: concurrency is safe with one localdir and one datadir per run (Run_Directory). Measured up to 8 concurrent instances on 8 CPUs; more than 8 is **not confirmed**. Recommended `max_concurrency` from this measurement: the number of CPU cores, capped at 4 by default (the 4-instance run slowed each run to 2.3 times the single wall time while throughput rose 1.7 times), set in the capabilities block in Components (section 5). On another machine with fewer cores, not confirmed. Fallback (Requirement 2.11): if a platform cannot isolate runs, `max_concurrency=1`.
### 2.12 — Derivable metrics

Source data are the real fixture `result_practice_jarama_3laps.xml` and the downforce probe `out/task33_downforce.txt`. `<Track>` is the capitalised track section name in the result file (`Jarama`); the parser must find it, not hard-code it.

| Metric | Derivable_Metric? | Source data | Formula | Confirmed? |
|---|---|---|---|---|
| `lap_time` | **yes** (extractable) | `Results/<Track>/Results/Practice/<n>/time`, seconds | one measurement per completed lap, value as reported, lap number `n` in metadata (Requirement 6.2). Lap 1 is a standing start and was 4.3 s slower than lap 2 in the base run, so analysis uses the same lap rule for every run; this is a note for the experiment definition, not a transform in the adapter | confirmed |
| `sector_1/2/3` | **no** (not available) | none: the result file has no sector entries and `jarama.xml` has an empty `Sectors` section | not offered (Requirement 6.3, 6.6) | confirmed for this car, track, session type. Fallback: not offered, never estimated |
| `top_speed` | **yes** (extractable) | `Results/<Track>/Results/Practice/<n>/top speed` | `max over laps of top speed`, converted `x 3.6` to km/h, original unit recorded in metadata (Requirement 6.9). Speed Dreams does not state the unit; m/s is inferred from the robot's Statistics file (35.80 m/s = 128.89 km/h) | confirmed, unit inferred |
| `stability` | **no** | none. It is the synthetic model's own invented score. `damages` per lap exists but measures contact, not stability, and was 0 in every undisturbed run | not offered (Requirement 6.5, 6.6). Fallback: not offered; per-run `damages` is not renamed to `stability` | confirmed (decision) |
| `tyre_degradation` | **no** | wear exists only in the `-tl 5` trace (about 190 MB per 3 laps), four unlabelled lines per step, lap boundary not identified | not offered. Fallback: no parser built; revisit only after a run labels the wheels and laps | not confirmed. Fallback stated |

`damages` per lap is extractable (0 in the base run, 0 to 69 in the downforce probe) and may be offered later as an extra metric; it is not one of the seven metrics of Requirement 2.12.

#### Physical-sanity prediction (Requirement 11.10)

Measured with the Clift coefficients (the only aerodynamic knobs with a range on this car), 3 laps, lap-3 values, default is front 0.56 / rear 0.70. Raw lines: `out/task33_downforce.txt`.

| front / rear Clift | lap time lap 3 (s) | top speed lap 3 (m/s) | damages |
|---|---|---|---|
| 0.30 / 0.40 | 107.460 | 66.7544 | 0 |
| 0.46 / 0.60 | 106.052 | 66.9864 | 0 |
| **0.56 / 0.70 (default)** | **104.538** | **67.0850** | 0 |
| **0.66 / 0.80** | **104.076** | **67.2155** | 0 |
| 0.76 / 0.90 | 104.284 | 67.3050 | 1 |
| 0.80 / 0.90 | 110.456 | 67.3117 | 4 |
| 1.00 / 1.00 | 109.668 | 67.4174 | 69 |

Prediction for the opt-in directional test: from the default, **adding 0.10 to both Clift values (0.66 / 0.80) decreases lap time (-0.462 s) and increases top speed (+0.1305 m/s)**; both signs were stable because the simulator is deterministic here (std 0). Limits that the test must respect: top speed rises with Clift over the whole measured range, but lap time is not monotonic. Beyond about +0.20 the robot touches the track limits (damages > 0) and lap time gets worse, and lowering Clift also makes laps slower. The rise in top speed with downforce is the opposite of the usual real-car expectation (extra drag). It is what this model does because `Cx` is a separate parameter that was not changed; the test asserts the measured sign, not a physical law. Scope: one car, one track, one robot; each point run once except 1.00 / 1.00 (twice, identical). Not confirmed on other cars or tracks. The test must use the exact configuration above, never a larger step.

### 2.13 — Default car and track
Default car: **`sc-cavallo-360`** (display name "Cavallo 360", category `Supercars`). Verified facts: it is the only car in the Flathub v2.4.2 install (3.1); its model file exposes the setup parameters listed in 2.5 with min/max/unit after merging the `Supercars` category; setting `mass` in a private datadir changed the result (104.538 to 100.334 s best lap). It has no wings and is not an open-wheel car; the wing-angle factors are not offered (2.5).
Default track: **`jarama`** (circuit, length 3821.5 m, width 12 m). Verified facts: it is the only track in the install, and a 3-lap session finished in 2.4 to 2.9 s wall time (12 runs), a 30-lap session in 10.7 to 11.0 s (2.9). The stock race managers name `espie`, which is absent, so the adapter always rewrites `practice.xml` (2.3).
### 2.14/2.15 — Fixtures

**Captured** (task 3.3, 2026-11-28). Real files from Speed Dreams v2.4.2 (Flathub commit `12dc365bb617cc4b6bbf21fe31be65533e208041d30f6482f0c0e2fe2a0a6940`), car `sc-cavallo-360`, track `jarama`, 3-lap practice, `simplix` idx 0, stored unmodified in `f1-setup-lab/tests/fixtures/speed_dreams/`. Each file has a `<name>.version` file next to it naming the version and commit.

| File | Role | Origin |
|---|---|---|
| `setup_sc-cavallo-360.xml` | Setup_File | `<datadir>/cars/models/sc-cavallo-360/sc-cavallo-360.xml` read from the installed Flatpak |
| `category_Supercars.xml` | category ranges merged into the Setup_File | `<datadir>/cars/categories/Supercars.xml` |
| `session_config_practice.xml` | Session_Config | `<localdir>/config/raceman/practice.xml` as edited by `make_raceman.py` for the captured run |
| `result_practice_jarama_3laps.xml` | result file | `<localdir>/results/practice/results-<date>-<time>.xml` |
| `stdout_practice_jarama_3laps_tl3.log` | log | stdout, `-tl 3 -ts stdout` |

Limits: the result file holds only a zero-damage, three-lap, one-driver practice run. No crash, no failed or hung session produced a result file, so the fixtures cannot test the non-zero `damages` format or a missing result (those failure tests build the case by deleting or truncating a copy in a temporary directory). The result and log contain the absolute Flatpak install path of the lab container. `README.md` in the fixture directory lists the files.

## Components and Interfaces

### 1. `f1lab/adapters/speed_dreams/runner.py` — the runner abstraction

```python
class Runner(Protocol):
    async def start(self, run_dir: Path, raceman: str, timeout_s: float) -> RunHandle: ...
    async def wait(self, handle: RunHandle) -> RunOutcome:  # exit_code, duration_s, stdout_path, stderr_path
    async def cancel(self, handle: RunHandle) -> None:      # graceful stop, then kill after 10s
    async def kill(self, handle: RunHandle) -> None:
```

- `RealRunner`: spawns `speed-dreams-2 -x -s <raceman> --localdir <run_dir>/localdir` (flag set confirmed only to man-page level; see Discovery 2.3) in a **new process group** (`start_new_session=True` on POSIX) so `cancel`/`kill`/shutdown can signal the whole tree, satisfying Requirement 7.5 (terminate every started process, including children, within 15 seconds). Captures stdout/stderr into `<run_dir>/stdout.log` / `stderr.log` (Requirement 7.6).
- `FakeRunner`: writes a result file and log shaped exactly like the captured fixtures of Requirement 2.14 into `run_dir`, with a configurable delay, exit code, and "crash" mode for testing failure paths — no subprocess, no display, no network (Requirement 11.1). This is what the default test suite and the contract suite exercise.
- Both are injected into `SpeedDreamsAdapter.__init__`; `LabService` constructs `RealRunner` in production and tests construct `FakeRunner` (mirroring how `F1SimulatorAdapter` already takes `latency_seconds`/`fault_rate` as constructor args).

### 2. `f1lab/adapters/speed_dreams/factor_mapping.py` — `FactorMapping`

Reads a car's setup XML (path resolved through `Simulator_Status`), returns `{factor_name: ParameterRef(section, attribute, unit, min, max)}` for every Mapped_Factor of that car, writes a Setup_File with a configuration dict, and reads one back for the round-trip property (Requirement 5.10). See [Factor Mapping](#factor-mapping-provisional) below for the (provisional) table.

### 3. `f1lab/adapters/speed_dreams/result_parser.py` — `parse_result(run_dir) -> ParsedResult`

Reads the Run_Directory's result file (and, if the Discovery_Phase confirms it is needed, the log) and returns per-lap and per-run raw values with units, doing no correction, rounding or outlier handling (Requirement 3.10 — that is the SDK `MeasurementEngine`'s job, not the adapter's).

### 4. `f1lab/adapters/speed_dreams/status.py` — `SimulatorStatusProbe`

```python
@dataclass(frozen=True)
class SimulatorStatus:
    installed: bool
    version: str | None
    executable_path: str | None
    checked_at: datetime       # ISO 8601 with offset
    reason: str | None         # first applicable: "executable missing" | "not executable" | "version unsupported" | "data directory missing"
    cars: list[str]
    tracks: list[str]
    ai_drivers: list[str]

class SimulatorStatusProbe:
    def check(self, timeout_s: float = 5.0) -> SimulatorStatus: ...
```

Resolves the executable from `SPEED_DREAMS_BIN` first, then a settings field (Requirement 7.1); never starts a session (Requirement 9.9); runs with its own timeout and reports `"check timed out"` while keeping the previous successful result on timeout (Requirement 9.4). `LabService` caches the last `SimulatorStatus`, re-runs the probe in a background task at startup (bounded to 5 seconds of startup delay, Requirement 9.3) and on `/api/meta/simulator-status` (`GET`) or a "check again" call.

### 5. `f1lab/adapters/speed_dreams_adapter.py` — `SpeedDreamsAdapter`

Implements the full `ExperimentAdapter` protocol the same way `F1SimulatorAdapter` does (`metadata`, `capabilities`, `validate`, `prepare`, `execute_run`, `execute`, `collect_result`, `status`, `cancel`), importing only from the top level of `trialforge` (Requirement 3.1–3.2):

```python
class SpeedDreamsAdapter:
    capabilities = AdapterCapabilities(
        immediate_execution=True, concurrent=True, max_concurrency=min(os.cpu_count() or 1, 4),  # Discovery 2.10: safe with one localdir + datadir per run, measured to 8
        retryable=True, idempotent=True, resumable=False,                # Discovery 2.8: deterministic here, but a re-run costs 2 to 11 s, so resume is not worth claiming
        cancellation=True,
    )
    def __init__(self, name, *, runner: Runner, factor_mapping: FactorMapping,
                 status: SimulatorStatus, car: str, track: str, laps: int,
                 ai_driver: str, session_type: str, run_timeout_seconds: float = 120): ...
```

- `metadata.synthetic = False`, `domain = "motorsport setup"`, `description = "Speed Dreams racing simulator (open source, not Formula 1)"` (Requirement 3.3).
- `validate(config)`: rejects Unmapped_Factors and out-of-range values via `FactorMapping`, before any process starts (Requirement 5.5, 5.7–5.8).
- `execute_run(ctx)`: derives `Simulation_Seed` from `ctx.run_id` alone (pure function, Requirement 4.5), checks an in-memory idempotency cache keyed by `run_id` before starting any process (Requirement 3.8), creates a fresh empty Run_Directory (Requirement 4.1–4.2), writes Setup_File + Session_Config via `FactorMapping`, calls `Runner.start`/`wait` under the `ExecutionPolicy.run_timeout_seconds` the SDK already enforces (`asyncio.wait_for` in `execution/service.py`), parses the result, and returns `ExecutionResponse(completed=True, measurements=[...], metadata={version, car, track, run_dir})` (Requirement 4.8). No adapter-level mutable state is shared across concurrent `run_id`s (Requirement 3.9) — all per-run state lives in local variables and the Run_Directory.
- `cancel(run_id)`: delegates to `Runner.cancel` (graceful stop, kill after 10s, Requirement 7.4).

### 6. `f1lab/provenance.py` (new; replaces the `historical`-era notices in `f1lab/__init__.py`)

```python
LABEL_SYNTHETIC = "SYNTHETIC"
LABEL_SPEED_DREAMS = "SPEED DREAMS SIMULATION"
MODES = ("synthetic", "speed_dreams")

def notice_for(mode: str) -> str: ...        # unknown mode -> ValueError, no default (Requirement 8.2)
def guard_synthetic(mode: str, synthetic: bool) -> bool: ...  # same pattern as historical/providers.py, renamed
```

Replaces `NOTICES = {"synthetic": ..., "historical": ...}` and the `LABEL_IMPORTED`/`LABEL_MIXED` machinery with the two-source model; the imported-CSV relabelling (Decision 2) keeps a measurement-level note but is no longer a top-level provenance *label*, since Requirement 16.9 only asks for text replacement on existing rows, not a third live Simulation_Source.

### 7. `f1lab/services/lab.py` (edited, not rewritten)

- `ExperimentRequest.mode` becomes `Literal["speed_dreams", "synthetic"]` (Requirement 1.8); `_build_spec` branches: `_build_synthetic_spec` (existing, unchanged behaviour — Requirement 3.12, 10.2) or new `_build_speed_dreams_spec`, which builds `Factor` objects from `FactorMapping.mapped_factors(car)` instead of `vehicle_model.FACTORS`, and reads/writes `metadata={"mode": "speed_dreams", "car":..., "track":..., ...}`.
- `_register_adapter` branches on `spec.metadata["mode"]` the same way, constructing `SpeedDreamsAdapter` with a `RealRunner` in production.
- Mode is immutable once stored (Requirement 1.10): `create()` already builds a fresh spec per experiment; no update-mode path is added anywhere.
- All telemetry/Setup_Link methods (`telemetry_preview`, `import_session`, `attach_telemetry`, `telemetry`, `session_lap_values`, `setup_link_options`, `setup_link`, `linked_experiments`, `_check_mapping`, `_purge_run`, `source_facts`, `require_source_facts`, `MissingSourceField`, `SetupLinkError`) are deleted (Requirement 12.3).
- `csv_export`/`_with_source` keep working for the retained Experiment_Report CSV exports (Requirement 18's "report stays"), now labelling rows with `LABEL_SYNTHETIC` / `LABEL_SPEED_DREAMS` instead of `LABEL_IMPORTED`/`LABEL_MIXED`.

### 8. `f1lab/api/app.py` and `api/schemas.py`

See [API and UI Changes](#api-and-ui-changes) below for the full route table. New: `GET /api/meta/simulator-status` (or folded into `/api/meta`, final call left to implementation — both satisfy Requirement 9.5) and `POST /api/meta/simulator-status/check`. Removed: every `/api/historical/*`, `/api/telemetry/*`, `/api/experiments/{id}/telemetry`, `/api/experiments/{id}/runs/{run_id}/telemetry`, `/api/demo/*.csv`.

### 9. Frontend

- `index.html`: drop the "Historical F1" nav group and the "Telemetry import" link (Requirement 13.2); drop `hist_race.js`, `hist_picker.js`, `hist_analysis.js` `<script>` tags.
- `app.js`: drop `showNotice('synthetic')` hardcoding in favour of `showNotice(experiment.mode)`; the router's `#/hist`, `#/sessions`, `#/standings`, `#/season`, `#/telemetry` branches are removed, each replaced by a redirect-to-dashboard fallback (Requirement 13.6).
- `setup_lab.js`: `viewNew` gains the Simulation_Source radio/select (Requirement 1.1), the Session_Options block shown only for `speed_dreams` (Requirement 1.4), and the per-car Mapped_Factor list (Requirement 5.4) replacing the static `META.factors` loop when `mode === 'speed_dreams'`. `sourceBadge`/`expHeader` swap `LABEL_IMPORTED`/`LABEL_MIXED` for `LABEL_SPEED_DREAMS`. A new Simulator_Status panel view is added, reachable from the nav (Requirement 9.10).
- `charts.js`: unchanged (its functions are reused by the retained Setup Engineering views; `trackMap`, used only by `hist_race.js`'s historical view, becomes dead code and is removed along with its only caller — see the removal plan).
- `style.css`: the `.banner` rule is reused for both notices; no historical-only CSS classes are known to exist from the audit (none found referencing `hist-*`), so no CSS removal beyond what `hist_*.js`'s removal makes unreachable.

## Data Models

### Spec metadata (`ExperimentSpec.metadata`, unchanged SDK model, app-defined keys)

```json
{"app": "f1-setup-lab", "mode": "speed_dreams", "car": "...", "track": "...", "ai_driver": "...",
 "session_type": "...", "laps": 10, "min_stability": null, "design_settings": {...}}
```

`mode: "synthetic"` keeps today's shape (`synthetic: true, lab: {...}, min_stability, design_settings`).

### Factor Mapping (measured, car `sc-cavallo-360`, Speed Dreams v2.4.2)

Source: the fixtures `setup_sc-cavallo-360.xml` and `category_Supercars.xml`, plus injection tests in 2.5 and 3.2. Range rule: the model leaf's `min`/`max` if present, otherwise the category file's (confirmed in 2.5); if neither exists the factor is Unmapped (Requirement 5.12), no default range.

| App factor | Speed Dreams section | Attribute | Unit conversion | Range | Status |
|---|---|---|---|---|---|
| `tyre_pressure_psi` | the four `Front/Rear Right/Left Wheel` sections | `pressure` | none: file unit is PSI, same as the app. One value is written to all four wheels (55 PSI gave 379212 Pa, which is 55 PSI) | 22 to 55 PSI (model leaf) | **mapped**, measured effect small (29 to 55 PSI: lap 104.538 to 104.532 s) |
| `suspension` | the four `Front/Rear Right/Left Suspension` sections | `spring` | none: file unit is kN/m. The app value is taken as kN/m, written to all four corners | 10 to 90 kN/m (category) | **mapped**, 67 to 90 kN/m front and 69 to 90 rear gave 104.538 to 104.512 s. Unit of the app's `suspension` factor is chosen by the app, not by Speed Dreams |
| `front_wing` | `Front Wing` | only `area` exists, `min=0 max=0` | not applicable | none | **Unmapped_Factor** for this car: no wing angle attribute exists (2.5). Fallback: the factor is not shown for `speed_dreams` experiments |
| `rear_wing` | `Rear Wing` | only `area` exists, `min=0 max=0` | not applicable | none | **Unmapped_Factor** for this car, same reason and fallback |

Discovered_Parameters offered as optional extra factors for this car (real ranges, 1:1 units; Requirement 5.5):

| Factor name | Section | Attribute | Unit | Range | Default in model | Note |
|---|---|---|---|---|---|---|
| `front_clift` | `Aerodynamics` | `front Clift` | none | 0.0 to 1.0 (category) | 0.56 | the downforce knobs of the directional test (2.12). Setting both to 0 got the robot eliminated and the session never ended (2.3), so the runner timeout is mandatory |
| `rear_clift` | `Aerodynamics` | `rear Clift` | none | 0.0 to 1.0 (category) | 0.70 | as above |
| `mass` | `Car` | `mass` | kg | 800 to 2500 (category) | 1360 | 1360 to 1000 kg: lap 104.538 to 100.334 s |
| `brake_balance` | `Brake System` | `front-rear brake repartition` | none | 0.4 to 0.7 (model) | 0.54 | range measured, effect not measured |
| `front_ride_height`, `rear_ride_height`, `toe`, `bellcrank`, `anti-roll bar spring`, `cx` | see the range table in 2.5 | | | | | ranges measured in 2.5, effect not measured |

`Car/initial fuel` is **not** offered: the robot sets its own fuel (`simplix private/initial fuel = -1`), and changing the model value had no effect (2.5). The conversion for every mapped factor is the identity, so the round-trip property (Requirement 5.3, 5.10) is tested on the generic `to_sim_unit`/`from_sim_unit` pair and on the XML write/read round trip. No kPa conversion is needed (the first draft assumed one).

Not confirmed: other cars. Only `sc-cavallo-360` ships in the Flathub install, so the mapping for any other car (for example one with wing angles) is not measured. Fallback (Requirement 2.11): `FactorMapping` resolves the table above by section and attribute name per car and treats every factor it cannot read with `min`, `max` and unit as Unmapped.

### Per-run directory layout

```
<data_dir>/speed_dreams_runs/<experiment_id>/<run_id>/
    localdir/                  # --localdir: an isolated Speed Dreams user-settings tree, never the user's own
        config/raceman/<raceman_name>.xml   # Session_Config (track, laps, AI driver, session type)
        drivers/.../setup.xml                # Setup_File (the factor mapping's output)
    stdout.log
    stderr.log
    result.xml                 # or whatever extension Discovery 2.6 confirms; result_parser.py is told the exact name
    metadata.json               # {speed_dreams_version, car, track, simulation_seed, started_at, finished_at}
```

`localdir` makes each run's settings tree fully isolated (Requirement 4.1–4.2); nothing is written under the real `~/.speed-dreams-2` (verified directly by the Opt_In_Simulator_Test of Requirement 4.3, which hashes every file there before and after a real run). The whole per-run directory is kept until the experiment is deleted (Requirement 4.6); `data_dir` is the same directory `LabService` already resolves (`db.config.sqlite_file_path(url).parent`), so no new configuration surface is needed beyond `SPEED_DREAMS_BIN` and the timeout setting.

## Metric Derivation

Measured in Discovery 2.12 (the table there carries the source and the confirmation status). Summary used by the adapter and `measurement_definitions()`:

| Metric | Derivable_Metric? | Source in the result file | Formula | Unit |
|---|---|---|---|---|
| `lap_time` | yes | `Results/<Track>/Results/Practice/<n>/time` | as reported, one per completed lap, `n` in metadata | s |
| `sector_1`, `sector_2`, `sector_3` | no (not available) | none | not offered | |
| `top_speed` | yes | `.../<n>/top speed` | `max over laps` of the reported value `x 3.6` (file unit inferred m/s, original unit recorded in metadata) | km/h |
| `stability` | no | none | not offered | |
| `tyre_degradation` | no | wear only in `-tl 5` trace, wheels and laps not identified | not offered | |

A metric that is not a Derivable_Metric is never estimated, defaulted or zero-filled (Requirement 6.6). For a `speed_dreams` experiment `LabService.measurement_definitions()` lists `lap_time` (required) and `top_speed` (optional) only.

### Maximum experiment duration and run timeout (Requirement 10.6)

Measured wall time per run (3.2, amd64 emulation on Apple M1, 8 cores): 3 laps mean 2.52 s (12 runs, max 2.906 s), 10 laps mean 4.97 s, 30 laps mean 10.89 s (max 11.013 s). Fit from the 10 and 30 lap means: `duration_s = 2 + 0.30 x laps`.

| Setting | Default | Derivation |
|---|---|---|
| `SPEED_DREAMS_RUN_TIMEOUT_SECONDS` (`run_timeout_seconds`) | **120 s** | more than 10 times the longest measured run (11.0 s for 30 laps); also covers the 4 to 5 times slowdown seen with 8 parallel runs. A session that hangs (2.3) is killed after 120 s |
| `SPEED_DREAMS_MAX_EXPERIMENT_SECONDS` | **3600 s** (replaces the provisional 28800) | 3600 s holds about 1,200 sequential 3-lap runs (`3600 / 3`) or about 330 sequential 30-lap runs (`3600 / 11`); one hung run costs 120 s of the budget. It is a setting, not a measured limit |
| `max_concurrency` | **`min(cpu cores, 4)`** | measured safe up to 8 instances on 8 cores (2.10); 4 instances gave 1.7 times the throughput of one |
| `run_budget` range | `1` to `floor(MAX_EXPERIMENT_SECONDS / per_run_seconds)` | Requirement 10.6, with `per_run_seconds = ceil(2 + 0.30 x laps)`, run sequentially (concurrency not assumed, so the estimate is conservative). For 3 laps: 1 to 1,200 (`per_run_seconds = 3`); for 30 laps: 1 to 327 (`per_run_seconds = 11`) |
| Estimated total time (Requirement 10.8) | `ceil(runs x per_run_seconds / 60)` minutes | same `per_run_seconds` |

Not measured: other tracks (a longer track is expected to scale with lap length, not confirmed), native amd64 or arm64 hosts, GUI mode, more than one car. On a slower host the settings stay configurable.

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system — essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

Prework (acceptance-criteria testability analysis) was performed before writing these properties, covering Requirements 1, 3, 4, 5, 6, 7, 16 (the criteria with input variation and pure/adapter-level logic) and excluding criteria that are UI copy, infrastructure wiring, or one-time configuration checks (classified EXAMPLE/SMOKE/INTEGRATION — see the Testing Strategy's "not a property" list below). Logically redundant candidates were merged: separate "unmapped factor rejected" and "out-of-range value rejected" properties were kept distinct (they test different inputs and different validation branches), but "idempotent re-execution returns the same result" and "no process is started on the second call" were combined into Property 3 below, since the second is a precondition the test for the first already has to assert to be meaningful.

### Property 1: Factor-mapping unit round trip

*For any* Mapped_Factor and any value within its confirmed Speed Dreams range, converting the value to the simulator's unit and back to the app's unit returns the original value within a relative error of 1e-9 (or absolute error of 1e-12 at zero).

**Validates: Requirements 5.3**

### Property 2: Setup_File write/read round trip

*For any* valid configuration of Mapped_Factors for a car, writing it to that car's Setup_File and reading the file back returns the same configuration, within the tolerance of Property 1, and every parameter the configuration does not set keeps the car's own original value.

**Validates: Requirements 5.9, 5.10**

### Property 3: Idempotent execution with no duplicate process

*For any* `run_id` and configuration, calling `execute_run` twice with the same `run_id` returns an equal result on both calls, and the Runner's `start` is invoked exactly once across both calls.

**Validates: Requirements 3.8**

### Property 4: Concurrent runs share no mutable state

*For any* set of distinct `run_id` values executed concurrently through the same adapter instance, each call's returned measurements belong only to its own `run_id`, and the per-run Run_Directory of one call is never read or written by another call.

**Validates: Requirements 3.9, 4.2**

### Property 5: Out-of-range and unmapped configurations are rejected before any process starts

*For any* configuration containing either a value outside its parameter's confirmed min/max or a parameter name that is not a Mapped_Factor for the chosen car, `validate` raises `AdapterError` naming the offending parameter(s), and no Run_Directory is created and no process is started as a result of that call.

**Validates: Requirements 5.5, 5.8**

### Property 6: Boundary values are accepted

*For any* Mapped_Factor, a configuration whose value equals exactly the parameter's minimum or maximum is accepted by `validate`.

**Validates: Requirements 5.7**

### Property 7: Measurements are passed through unmodified

*For any* parsed Speed Dreams result, the measurements the adapter returns have values, units and lap numbers equal to what the parser extracted, with no rounding, correction or dropping applied by the adapter.

**Validates: Requirements 3.10**

### Property 8: Off-track/crash/damage flags are preserved, never dropped

*For any* lap whose parsed result carries an off-track, crash or damage event, the adapter still returns that lap's measurements, with the event type recorded in their metadata.

**Validates: Requirements 3.11, 6.10**

### Property 9: Simulation_Seed is a pure function of `run_id`

*For any* `run_id`, deriving the Simulation_Seed twice (including from two different adapter instances/processes) yields the same seed, and the seed does not change when any other input (configuration, car, track) changes while `run_id` stays fixed.

**Validates: Requirements 4.5**

### Property 10: A missing or unparseable result file always raises, never partially succeeds

*For any* Run_Directory in which the expected result file is absent, empty, or fails to parse, `execute_run` raises `AdapterError` naming the path or the parse error, and returns no `completed=True` response.

**Validates: Requirements 4.9, 7.10, 7.11**

### Property 11: Timeout always terminates the process and never returns success

*For any* run whose Runner does not finish within the configured timeout, the adapter sends a graceful stop, kills the process if it is still alive after 10 seconds, keeps the captured output, and raises `AdapterError` stating the timeout — never `completed=True`.

**Validates: Requirements 4.9, 7.3**

### Property 12: Migration 16 is idempotent and transactional

*For any* database state at version 15 or 16 (including one where some Historical_Tables are already absent), running Migration_16 to completion leaves the database at version 16 with every Historical_Table absent, and if any single statement of the migration is made to fail, the whole migration rolls back, leaving the database unchanged at its prior version.

**Validates: Requirements 15.7, 15.8, 15.11, 15.12, 16.1, 16.4, 16.5, 16.6**

### Property 13: Migration 16 preserves every non-historical row

*For any* database containing SDK tables, `ww_*` tables, `app_experiment_owner` rows and F1 experiments (including ones with imported-CSV runs), running Migration_16 leaves the row count and SHA-256 hash of every row of every non-Historical_Table unchanged, and keeps every F1 experiment and measurement.

**Validates: Requirements 16.7, 16.8**

### Property 14: Imported-CSV provenance relabelling is total and idempotent

*For any* measurement whose metadata carries the old imported/CSV provenance marker, after Migration_16 its provenance marker reads `"imported measurement (source removed)"` with no telemetry wording, and running the relabelling step again makes no further change.

**Validates: Requirements 16.9**

### Property 15: An unknown Simulation_Source is always rejected before any write

*For any* string value of `mode` other than `"speed_dreams"` or `"synthetic"`, creating an experiment with that value is rejected with an error naming the two accepted values, and no experiment, adapter registration or database row is created.

**Validates: Requirements 1.8**

### Property 16: `mode` is immutable after creation

*For any* existing experiment and any attempted change to its stored `mode`, the request is rejected and the stored `mode` value is unchanged afterwards.

**Validates: Requirements 1.10**

## Error Handling

### `AdapterError` taxonomy (Speed_Dreams_Adapter)

| Condition | Retryable (SDK `max_retries`) | Message content |
|---|---|---|
| Unmapped factor or out-of-range value (`validate` failure) | No — `_NoRetry` path in `execution/service.py` already treats `ValidationError`/`AdapterError` from `validate` as non-retryable | names every offending parameter and its value |
| Missing Speed_Dreams_Installation, car, track or AI driver (`prepare`/`validate`) | No | names every missing item |
| Executable not found / not executable | No | `"Speed Dreams is not installed"` + configured path |
| Unsupported version | No | found version + supported versions |
| Non-zero exit / no result file after non-zero exit | Yes (retryable — transient process failure) | exit status + last 20 lines of captured output |
| Zero exit but result file missing | No | expected path |
| Result file present but unparseable | No | file path + first parse error |
| Timeout exceeded | Yes (retryable — treated like any other execution failure by the SDK's existing timeout branch) | timeout in seconds |
| Cancelled | not an error — `RunStatus.CANCELLED`, SDK path unchanged | — |

This reuses the SDK's existing `execution/service.py` retry loop (`max_attempts = 1 + policy.max_retries if adapter.capabilities.retryable`) and its `_NoRetry` wrapper for configuration-stage failures — no SDK change is needed; the adapter only has to raise the right exception type at the right stage, exactly as `F1SimulatorAdapter` already does for its injected faults.

### Process lifecycle and cleanup

- **Normal completion**: `Runner.wait` returns `RunOutcome(exit_code=0, ...)`; `result_parser.parse_result` is called; success or `AdapterError` (missing/unparseable result) follows from that.
- **Timeout**: the SDK's `asyncio.wait_for(coro, policy.run_timeout_seconds)` raises `TimeoutError`, which the service's existing `except TimeoutError` branch catches and calls `adapter.cancel(run.run_id)` — so `SpeedDreamsAdapter.cancel` is the single code path for both explicit cancellation and timeout cleanup (Requirement 7.3–7.4 share one implementation).
- **Cancel**: `Runner.cancel` sends `SIGTERM` to the process group, waits up to 10 seconds, then `SIGKILL`s the group if still alive (Requirement 7.4).
- **Application shutdown**: `LabService.shutdown` already calls `self.registry.shutdown_all()`; `SpeedDreamsAdapter.shutdown()` (an `ExperimentAdapter` optional hook) is added to track every `RunHandle` it started and call `Runner.kill` on each still-alive one, satisfying the 15-second whole-tree termination (Requirement 7.5) — verified by the Opt_In_Simulator_Test that lists child processes after shutdown.
- **Crash mid-run**: handled identically to non-zero exit above.

## API and UI Changes

### Routes — removed

| Method & path | Reason |
|---|---|
| `GET /api/historical/events`, `/event-sessions`, `/drivers`, `/openf1/cache` (+`DELETE`) | OpenF1 (Requirement 12.4) |
| `POST /api/historical/import` | OpenF1 import |
| `POST /api/historical/csv/preview`, `POST .../csv/validate`, `GET .../csv/session-exists` | CSV import |
| `GET /api/historical/imports`, `GET .../{id}`, `POST .../{id}/cancel`, `POST .../{id}/retry`, `POST .../{id}/decision` | import jobs |
| `DELETE /api/historical/sessions/{id}`, `GET /sessions`, `GET /sessions/{id}`, `.../drivers`, `.../laps`, `.../telemetry`, `.../position`, `.../datasets/{name}`, `.../weather`, `.../track-map`, `.../tyre-degradation`, `.../mini-sectors`, `.../export.csv`, `.../report.html` | historical session views |
| `GET /sessions/{id}/setup-link/options`, `POST /sessions/{id}/setup-link` | Setup_Link |
| `POST /api/historical/compare-sessions`, `POST /sessions/{id}/compare` | historical comparison |
| `POST /api/telemetry/preview` | CSV telemetry preview |
| `GET /api/experiments/{id}/telemetry`, `POST /api/experiments/{id}/runs/{run_id}/telemetry` | telemetry attach |
| `GET /api/demo/{name}.csv` | bundled demo telemetry CSVs |

All 404 for every HTTP method, existing or non-existing id (Requirement 12.4).

### Routes — unchanged

`GET /api/health`, `GET /api/meta`, `GET/POST /api/experiments`, `GET /api/experiments/{id}`, `GET .../runs`, `POST .../execute`, `POST .../cancel`, `POST .../retry`, `POST .../analysis`, `GET .../recommendation`, `POST .../optimise/suggest`, `POST .../optimise/apply`, `GET .../optimise/history`, `GET .../report`, `GET .../report.json`, `GET .../report.html`, `GET .../export/{kind}.csv`, `GET /api/frontend-build`.

### Routes — added

| Method & path | Purpose |
|---|---|
| `GET /api/meta/simulator-status` (or folded into the existing `GET /api/meta` response as a `simulator_status` key — implementation's choice, either satisfies Requirement 9.5) | `Simulator_Status` + available cars/tracks/AI drivers |
| `POST /api/meta/simulator-status/check` | re-run the probe on demand (Requirement 9.2) |

### `/api/meta` response changes

- `modes`: `[{"id": "synthetic", ...}, {"id": "speed_dreams", ...}]` replaces the single-entry list.
- `telemetry_columns` key removed.
- `modules` key removed (was `[{"historical"}, {"setup"}]`; there is only one module now).
- `provider`/`first_year` (OpenF1) removed.
- new `session_options: {cars: [...], tracks: [...], ai_drivers: [...], session_types: [...]}`, populated from `Simulator_Status` (empty lists when unavailable, Requirement 9.7).

### `ExperimentRequest` schema changes (`api/schemas.py`)

- `mode: Literal["speed_dreams", "synthetic"]` (was `Literal["synthetic"]`).
- new optional `session: SpeedDreamsSessionOptions | None` (car, track, laps `1..100`, ai_driver, session_type), required by a model validator when `mode == "speed_dreams"`, forbidden when `mode == "synthetic"`.
- `factors` becomes the existing `FactorSetting` dict for `synthetic`, or for `speed_dreams` a list of selected Mapped_Factor names plus optional Discovered_Parameter selections — exact shape finalized once Discovery 2.5 confirms what a "parameter" looks like.
- `SetupLinkRequest`, `TelemetryRequest`, all `Csv*` schemas deleted.

### Nav — before / after

| Before | After |
|---|---|
| Dashboard, Experiments, Historical F1 (▾ Import from OpenF1, Imported sessions, Standings, Season comparison), Telemetry import | Dashboard, Experiments |

Simulator_Status is reachable within 2 clicks from any page (Requirement 9.10) — e.g. a status chip in the fixed header (always visible, 0 clicks to see, 1 click to open the detail panel) or a dashboard link, implementation's choice.

## Database Migration Plan

### Frozen-DDL conversion (migrations 2, 3, 7, 14, 15)

Following the pattern already used by migrations 6 and 9 (`db/migrations/versions.py` `_M006_DDL`, `db/migrations/game_data.py` `DDL`): `_m002_f1_historical`, `_m003_f1_import_jobs`, `_m007_f1_hist_datasets`, `_m014_f1_csv_upload` and `_m015_f1_hist_csv_metadata` currently call `create_tables(conn, "f1_hist_session", ...)`, which imports `db.models` and builds from the *current* SQLAlchemy model classes. Once `db/models/f1.py`'s `HistSession`, `HistColumnMapping`, `CsvUpload`, `HistFrame`, `HistDataset`, `_frame_table`-built classes and `ImportJob` are deleted, those five migrations would break (`Base.metadata.tables[name]` would `KeyError`). Each is rewritten to issue the literal `CREATE TABLE`/`ALTER TABLE`/`CREATE INDEX` statements the current models would have produced at that migration's released version, exactly as `_m006_ww_meter_library` and `create_game_tables` already do — a mechanical, behaviour-preserving conversion with no schema change, verified by Property 12/13 and by comparing `sqlite_master` DDL text for a database migrated 0→15 before and after the conversion.

### Review of migrations 8, 9, 10 and `game_data.py`

- **Migration 8** (`_m008_f1_openf1_only`) deletes F1 SDK experiment rows and non-OpenF1 historical sessions/import jobs, and drops `F1_RETIRED_TABLES` (= `GAME_TABLES`, the Live Simulator tables already removed once before). It references `SDK_EXPERIMENT_TABLES` and `F1_RETIRED_TABLES` from `game_data.py`, not from `db/models/f1.py` — **no change needed**; it keeps working once `db/models/f1.py` loses its historical classes, since migration 8 never imports those classes directly (it uses raw `text()` SQL against table names).
- **Migration 9** (`_m009_f1_setup_restored`) creates `app_experiment_owner` (via `create_tables`, which still works — that model is retained) and the six `GAME_TABLES` via Frozen_DDL (`create_game_tables`). **No change needed.**
- **Migration 10** (`_m010_remove_game_data`) uses `SDK_EXPERIMENT_TABLES` and `GAME_TABLES`, both from `game_data.py`, and raw SQL. **No change needed.**
- **`game_data.py`** is untouched — it has no dependency on the historical models being removed.

### Migration 16 — removal and relabelling

```python
def _m016_remove_historical_and_telemetry(conn: Connection) -> None:
    """Drop every Historical_Table (frozen DDL table-name list, not model-derived) and relabel imported-CSV
    measurement provenance. Runs inside the same BEGIN IMMEDIATE transaction as every other migration
    (db/migrations/runner.py); a failing statement rolls the whole migration back, leaving the database
    at version 15 (Requirement 16.4)."""
    HISTORICAL_TABLES = (
        "f1_hist_frame", "f1_hist_lap", "f1_hist_weather", "f1_hist_telemetry", "f1_hist_position",
        "f1_hist_dataset", "f1_hist_column_mapping", "f1_hist_session",   # children before the parent
        "f1_csv_upload", "f1_import_job",
    )
    _relabel_imported_measurements(conn)   # Decision 2 default: keep + relabel (see below)
    for table in HISTORICAL_TABLES:
        conn.execute(text(f'DROP TABLE IF EXISTS "{table}"'))
```

Steps, in the order Requirement 16 and the runner's transaction model require:

1. **Backup first** (`db/backup.py`): `BACKUP_MIGRATIONS` gains `16`; `backup_file_name(16)` → `trialforge.before-migration-16.db`, written to `data/backups/<UTC time>/` before migration 16's transaction opens (Requirement 16.2). A failed backup raises `BackupError` → `MigrationError`, aborting before any migration statement runs, leaving the database at version 15 (Requirement 16.3).
2. **One transaction** (already guaranteed by `db/migrations/runner.py`'s per-migration `immediate_transaction`): relabel, then drop, in that order, so a mid-migration failure after relabelling but before dropping still rolls both back together (Requirement 16.4).
3. **Already-partial state is tolerated**: every `DROP TABLE` uses `IF EXISTS` (Requirement 16.6); running migration 16 again at version 16 is a no-op with no new backup (checked by the existing `if m.version <= _version_in(conn): continue` guard in `runner.py`, Requirement 16.5).
4. **Non-historical rows are untouched**: no statement in migration 16 references an SDK table, `ww_*` table or `app_experiment_owner` (Requirement 16.7).
5. **Imported-CSV runs are kept, not deleted** (Decision 2 default): `_relabel_imported_measurements` finds every `measurements` row whose `payload_json` metadata carries the old `imported`/provenance-status markers, and rewrites the provenance text in place to `"imported measurement (source removed)"`, leaving the run and every other field of the row untouched (Requirement 16.8–16.9). This is a `payload_json` text/JSON edit via `UPDATE measurements SET payload_json = :new WHERE measurement_id = :id`, computed in Python from the parsed JSON — not a blind string replace, so it cannot corrupt an unrelated field.
   - **Alternative presented for user decision**: delete every run that contains at least one imported-CSV measurement (and its measurements), instead of relabelling. Consequences: simpler migration (just more rows added to the existing per-table `DELETE` pattern migration 8 already uses), but it destroys historical setup-engineering data the user might have relied on for a report, and it changes run counts and possibly "best run" results for affected experiments. **Default remains keep-and-relabel** pending final confirmation at review (Decision 2).
6. **Registration**: `Migration(16, "remove historical/telemetry tables; relabel imported-CSV provenance", _m016_remove_historical_and_telemetry)` appended to `MIGRATIONS`; `latest_version()` returns 16 automatically (Requirement 16.11).

### Schema equivalence test approach

A test migrates a fresh in-memory-backed file database from 0→15 with the pre-change code and, separately, with the post-change code (frozen-DDL migrations 2/3/7/14/15), then diffs `sqlite_master`'s `sql` column per table (names, columns, types, nullability, defaults, indexes, constraints) — this is `tests/test_migration6_11_schema.py`'s existing technique (it already does this for migration 6 vs. the old model-based migration), extended to the newly-frozen migrations. A second test migrates 0→16 on a fresh database and asserts no Historical_Table exists and version 16 is reported. A third seeds a 15-version database with real rows in every Historical_Table plus WATTWISE and F1 setup-experiment rows, migrates to 16, and asserts row counts/hashes per Property 13.

### R14.7 — the "csv" search term conflict

Requirement 14.7 asks for a case-insensitive search of shell/config scripts for `csv` (among other terms) to find zero matches, while the retained Experiment_Report keeps analysis CSV exports (`/api/experiments/{id}/export/{kind}.csv`, `ReportEngine.to_csv`). **Resolution**: the Requirement 14.7 search is scoped to the five named files (`scripts/start-f1.sh`, `scripts/check-release.sh`, `scripts/lib/common.sh`, `package.json`, `scripts/sync_kiro_config.py`) — none of which mention CSV exports today (confirmed by inspection: none of these files contain the word "csv" at all, historical or otherwise) — so the check passes naturally without needing an allowlist carve-out in *that* search. The separate, broader Completion_Audit (Requirement 19) does carry a general `csv_importer`/`csv_normalizer`/`demo_telemetry` term list (not bare `csv`), which by construction does not match `export/{kind}.csv` route strings or `ReportEngine.measurements_csv`/`effects_csv` identifiers. No conflict requiring a design decision actually arises once the two different term lists (14.7's five literal scripts vs. 19's Audit_Terms) are read precisely; this is recorded here because the brief asked for the resolution to be documented even though inspection shows the two requirements do not collide in practice.

## Removal Plan

Order: **frontend → API/service → backend package → scripts/config → tests/docs/specs**, so that at every intermediate commit the app that still runs has no dangling reference one layer up from what was just deleted.

1. **Frontend**
   - Delete `frontend/hist_race.js`, `frontend/hist_picker.js`, `frontend/hist_analysis.js`.
   - Edit `frontend/index.html`: remove the "Historical F1" `<nav>` group, the "Telemetry import" link, and the three deleted `<script>` tags.
   - Edit `frontend/app.js`: remove `#/hist`, `#/sessions`, `#/standings`, `#/season`, `#/telemetry` router branches; replace with a redirect-to-dashboard fallback for any former hash route.
   - Edit `frontend/setup_lab.js`: remove telemetry tabs/import panels/Setup_Link views (`importPanelHtml`, `previewHtml`, `lapTable`, `bindImport`, `viewTelemetryStandalone`, `viewExpTelemetry`, `importModal`, `setupLinkBadge`, `setupLinkMetricsHtml`, `setupLinkFactorsHtml`, `setupLinkMissingFactors`, `setupLinkSuccessHtml`, `setupLinkFailureHtml`, `viewSetupLink`), add Simulation_Source + Session_Options + Simulator_Status UI.
   - Audit `frontend/charts.js` for now-unreferenced functions (e.g. `trackMap`, used only by the deleted `hist_race.js`) and remove them (Requirement 13.5).

2. **API / service layer**
   - `f1lab/api/app.py`: delete every `/api/historical/*`, `/api/telemetry/*`, `/api/experiments/{id}/*telemetry*`, `/api/demo/*` route and the `OpenF1Error`/`CsvLimitError`/`StorageError` exception handlers; delete the `HistoricalService` construction and `hist.*` lifespan calls; add the Simulator_Status route(s).
   - `f1lab/api/schemas.py`: delete `SetupLinkRequest`, `TelemetryRequest`, every `Csv*` class; edit `ExperimentRequest`.
   - `f1lab/services/lab.py`: delete the telemetry/Setup_Link methods listed in Components §7; edit `build_spec`/`_register_adapter`/`measurement_definitions`.

3. **Backend package**
   - **Root `db` package (Requirement 15.3)**. Evidence from a repository-wide search outside `.venv`, `build` and `.git`: `db/frames.py` (the pandas DataFrame to table-row helpers `schema_of`, `write_frame`, `read_frame` and private `_restore`, `_column_values`, `_py`, `CHUNK`) has exactly one importer, `f1-setup-lab/backend/f1lab/integrations/historical/repository.py` (`from db.frames import read_frame, schema_of, write_frame`), which is deleted by the next step. The only other references are monkeypatches of `write_frame` in `test_historical_repository.py` and `test_prop_historical_imports.py`, both deleted. `db/__init__.py`, `db/scoped.py`, `db/guard.py`, `db/migrations/*` and `wattwise-lab` do not import it. Steps: (a) delete `db/frames.py`; (b) `db/__init__.py` exports nothing from `frames` (its `__all__` lists only config, engine and migration names), so no export edit is needed; (c) delete the code only `frames.py` served: the `HistFrame` model and the `_frame_table` factory with `HistLap`, `HistWeather`, `HistTelemetry`, `HistPosition` in `db/models/f1.py` (part of the Historical_Table model removal); no other helper in `db/` is used only by `frames.py`; (d) edit the root `pyproject.toml` and remove `pandas>=2.0` from `dependencies`, because `db/frames.py` holds the only `pandas`/`numpy` import under `db/` (`numpy` was never declared there, only pulled in transitively). After removal, 0 `import pandas` or `import numpy` statements remain under `db/`, and importing `db`, `db.scoped` and `db.migrations.game_data` in an environment without pandas must succeed. No deviation from Requirement 15.3 is needed.
   - Delete `f1lab/backend/f1lab/integrations/` entirely (`historical/openf1_client.py`, `service.py`, `importer.py`, `analysis.py`, `csv_normalizer.py`, `jobs.py`, `providers.py`, `openf1_importer.py`, `schemas.py`, `openf1_normalizer.py`, `repository.py`, `csv_importer.py`, `__init__.py`).
   - Delete `f1lab/adapters/telemetry.py`.
   - Add `f1lab/adapters/speed_dreams/{__init__.py,runner.py,factor_mapping.py,result_parser.py,status.py}` and `f1lab/adapters/speed_dreams_adapter.py`.
   - Rewrite `f1lab/__init__.py` → move to `f1lab/provenance.py` (Components §6); update the module docstring, drop `HISTORICAL_NOTICE`.

4. **Scripts / configuration**
   - Delete `f1-setup-lab/scripts/gen_historical_manifest.py`, `import_historical.py`, `inspect_historical_session.py`, `refresh_openf1_fixtures.py`.
   - Delete `f1-setup-lab/scripts/_common.py` only if nothing else imports it (confirmed: nothing else in the tree imports it today) — else keep it and drop only the unused pieces.
   - Delete `f1-setup-lab/data/demo_telemetry.csv`, `demo_telemetry_ms.csv`.
   - Edit `f1-setup-lab/pyproject.toml`: version → `3.0.0`, description updated, drop `python-multipart` (no remaining `UploadFile`/`File(`/`Form(`/multipart usage found anywhere in `f1-setup-lab/backend` once the CSV upload route is gone — confirmed by repository search), drop `certifi` (its only use is `openf1_client.py`'s `import certifi`, deleted) and `pandas`/`numpy` **only if** nothing else in `f1-setup-lab/backend` imports them after `integrations/historical/*` is gone — confirmed by search: `historical/*` modules are the only `f1lab` backend importers of `pandas`/`numpy`; test files importing them are themselves deleted in step 5. **Verified dependency result: `certifi` and `python-multipart` are removed; `pandas` and `numpy` are removed from `f1-setup-lab`'s own dependencies** (the `skeleton` SDK keeps its own `pandas`/`numpy` dependencies for its analysis engine and is untouched; the root `pyproject.toml`'s `pandas` dependency existed only for `db/frames.py` and is removed in the root `db` package step above, per Requirement 15.3).
   - Edit `.gitignore`: drop `f1-setup-lab/data/historical/` and `data/openf1-cache/` entries (Requirement 14.3); leave a note in `f1-setup-lab/README.md` that any existing local `data/openf1-cache/` directory is no longer used (Requirement 14.4) — confirmed no `data/openf1-cache/` files are tracked by git today, so this is a pure documentation/ignore-file change, not a deletion of tracked data.
   - `scripts/check-release.sh`: drop the `RUN_NETWORK_TESTS` OpenF1 live-import step; add the three Speed Dreams steps (Fake_Runner contract tests, opt-in `RUN_SPEEDDREAMS_TESTS` real check, Completion_Audit) (Requirement 14.8).
   - `scripts/start-f1.sh`: no textual OpenF1/historical reference exists in the script body itself beyond its header comment, which is edited to drop "historical F1 data from OpenF1".

5. **Tests, fixtures, docs, specs**
   - Delete every file listed in Requirement 17.1 (OpenF1 tests, CSV tests, phase1 tests, Setup_Link tests, historical fixtures) under `f1-setup-lab/tests/`.
   - Delete OpenF1/CSV screenshots under `f1-setup-lab/test-results/`.
   - Keep and clean `conftest.py`, `nav_helpers.py`, `test_api_workflow.py`, `test_backend_restoration.py`, `test_frontend_setup_lab.py`, `test_frontend_build.py`, `test_provenance.py`, `test_vehicle_and_telemetry.py` (renamed or edited to drop the telemetry half — the vehicle-model half stays), `test_notices.py`, `test_notice_locations.py`, `test_verification_scripts.py`, `test_prop_demo_names.py`, `test_prop_unexpected_errors.py`, `test_analysis_purity.py`, `test_continuous_analysis.py` of every historical/telemetry reference.
   - Delete `.kiro/specs/f1-historical-phase1/`, `.kiro/specs/f1-unified-telemetry-import/`.
   - Edit `.kiro/specs/f1-setup-lab-restoration/` to remove telemetry/historical text except under headings marked "Superseded".
   - Regenerate `proof-of-run/` from the final Release_Suite run; delete older logs describing a Removed_Feature.
   - Add `f1-setup-lab/tests/fixtures/speed_dreams/` (populated by task 1's Discovery_Phase, not by this removal step).

## Testing Strategy

**PBT applicability**: the Speed_Dreams_Adapter's `FactorMapping` (pure unit conversion, round-trip read/write), the Simulation_Seed derivation (pure function of `run_id`), and the adapter's config validation are pure-function-shaped and have a large, structured input space — property-based testing applies directly (Correctness Properties 1, 2, 5, 6, 9 above). The Runner subprocess boundary, the result parser's dependence on real captured fixtures, and the migration/backup machinery are integration-shaped (external process, real files, real SQLite transactions) — these get example-based and fixture-based tests, not PBT, per the "When PBT Is NOT Appropriate" guidance (I/O boundaries, infrastructure, one-shot operations).

### Default suite (no Speed Dreams installation, no display, network blocked)

- `SpeedDreamsAdapter` + `FakeRunner`: full adapter contract suite modelled on `skeleton/packages/trialforge-core/tests/contracts/test_adapter_contract.py` — protocol conformance, metadata, `validate`, units, determinism/idempotency, concurrency limit (`max_concurrency=min(cpu cores, 4)`), cancellation, timeout, and one complete experiment run through `ExperimentService` (Requirement 11.2).
- Hypothesis property tests (≥100 examples each, tagged `Feature: f1-speed-dreams-simulation, Property N: <text>`) for Properties 1, 2, 5, 6, 9 above (Requirement 11.4).
- One example test per failure mode of Requirement 7.7–7.11, each asserting the exact `AdapterError` message (Requirement 11.5).
- Parser tests run only against the real captured fixtures of Requirement 2.14; if a fixture file is missing, the test **fails**, it does not skip (Requirement 11.3) — this is a deliberate exception to "PBT over fixtures" because a parser for an external, undocumented format must be proven against real output, not synthesized structure.
- Migration tests: schema-equivalence (0→15 old vs. new code), fresh 0→16, upgrade-with-data 15→16 (Property 12, 13, 14), backup-failure abort, mid-migration-failure rollback, already-absent-tables tolerance, re-run no-op — mirroring the existing `test_migration9_*.py` family's structure for the new migration 16.
- Completion_Audit as a `tests/` test (Requirement 19.5) plus a `scripts/check-release.sh` step.
- Retained-test coverage check (Requirement 17.4): a list of test names that existed pre-removal for the synthetic model, experiment design, Run_Monitor, analysis, optimisation and Experiment_Report, asserted still present and passing post-removal.

### Opt-in (`RUN_SPEEDDREAMS_TESTS=1`, real installation present)

- One full experiment through the real simulator, passing only if it completes with at least one real lap time (Requirement 11.6).
- Repeatability test: same configuration run ≥5 times, sample standard deviation and every lap time recorded (Requirement 11.9).
- Directional test: baseline vs. increased-downforce configuration, asserting the sign of the top-speed and lap-time change matches the Discovery_Findings' prediction (Requirement 11.10).
- The "untouched user Speed Dreams config directory" hash-comparison test (Requirement 4.3).
- The "every process terminated within 15s of shutdown" test (Requirement 7.5).
- Results recorded in `design.md` (this document, once task 1 completes) and `proof-of-run/PROOF_OF_RUN.md` with ISO date, Speed Dreams version, OS, CPU model, RAM (Requirement 11.11).

### Release_Suite integration

`scripts/check-release.sh` reports, when `RUN_SPEEDDREAMS_TESTS` is unset, exactly one SKIPPED check with reason `"opt-in: RUN_SPEEDDREAMS_TESTS=1"` (Requirement 11.7); when set, PASSED or FAILED with non-zero exit on failure (Requirement 11.8); when the installation is absent, no real-simulator check is ever reported PASSED (Requirement 11.12).

### Not property tests (classified EXAMPLE/SMOKE/INTEGRATION in prework, listed for traceability)

- UI copy/placement requirements (Requirement 8.3–8.4, 8.7, 8.9 wording, 13.2) — example/snapshot tests on rendered text and nav structure.
- `/api/health` after migration, startup-smoke both-apps-healthy (Requirement 16.13, 18.4) — integration tests (`scripts/check-release.sh`'s existing startup-smoke block already does this shape of check for other migrations).
- Simulator_Status probe timing/caching (Requirement 9.2–9.4) — behavior doesn't vary meaningfully with input; example tests with a fake clock.
- Completion_Audit term search and empty-directory search (Requirement 19.1–19.4, 19.8) — deterministic text search over the repo; a handful of fixture-directory examples, not PBT.

## Risks and Rollback

### Risks

| Risk | Mitigation |
|---|---|
| Speed Dreams version drift changes the result/setup file format between the Discovery_Phase and later use | `Simulator_Status` records and checks the installed version against a supported-versions list (Requirement 7.8); an unsupported version is reported, not silently parsed |
| Determinism cannot be confirmed (Discovery 2.8) | Idempotency is implemented at the adapter layer (result cache keyed by `run_id`), independent of simulator-level determinism; `resumable` defaults to `False` until proven otherwise |
| Headless/non-interactive mode does not work as the man page implies | `xvfb-run` fallback documented in Discovery 2.3; `Simulator_Status` reports which display mode is active |
| Parallel runs are unsafe (shared user-settings state) | Measured safe (Discovery 2.10): `max_concurrency=min(cpu cores, 4)`, one localdir and one datadir per run, never a shared localdir. `max_concurrency=1` remains the fallback on a platform that cannot isolate runs (Requirement 3.5) |
| GPL / bundling risk | The repository never contains, copies, patches or vendors Speed Dreams files (Assumption 4); `f1-setup-lab/README.md` documents the Flathub install path and this policy explicitly (Requirement 17.7) |
| A confirmed metric formula later turns out wrong (e.g. `tyre_degradation`) | Every derived metric's formula is documented in the adapter docstring and `design.md`'s findings (Requirement 6.4), so it is auditable and revisable without touching the SDK or other metrics |
| Migration 16 removes data a user still wanted (Decision 2) | Backup-before-migration (Requirement 16.2) makes restoration possible from `data/backups/<timestamp>/trialforge.before-migration-16.db` even if the keep-and-relabel default turns out wrong for a given install |

### Rollback plan

1. **Pre-migration**: `db/backup.py`'s `backup_hook` writes a full-database copy before migration 16 runs. Restoring is `cp data/backups/<timestamp>/trialforge.before-migration-16.db data/trialforge.db` (app stopped), which returns the database to version 15 with the Historical_Tables intact.
2. **Code rollback**: `git revert` of the feature's commits restores the deleted historical/telemetry code paths; since migration 16 only *drops* tables and relabels text (no destructive rewrite of SDK/`ww_*` rows), a reverted codebase running against a database already migrated to 16 still boots — it simply shows no historical data, which matches the dropped tables. Full data rollback requires the version-15 backup from step 1.
3. **No destructive action is taken without the step-1 backup existing first** — `backup_hook` runs inside `db.migrate`'s `before_apply` callback, which aborts the entire migration (not just logs a warning) if the backup fails (Requirement 16.3).
