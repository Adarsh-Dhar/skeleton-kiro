# F1 SETUP LAB

F1 SETUP LAB is the **Setup Engineering** workspace: plan and analyse car-setup experiments built on the TRIALFORGE SDK.
Every experiment runs on one of two simulation sources, chosen when the experiment is created and fixed afterwards:

* **Synthetic model** — an invented vehicle response surface for fast screening. All of its data is labelled `SYNTHETIC`.
* **Speed Dreams** — the open-source Speed Dreams racing simulator. Each run launches a real simulator session and reads
  its result files. All of its data is labelled `SPEED DREAMS SIMULATION`.

Speed Dreams is **not Formula 1** and its cars and tracks are not F1 cars: its results describe the simulator's model
only and are valid for that model alone.

### Setup Engineering

This workspace covers car-setup experiments: choosing factors and levels, running measured sessions, analysing
responses and optimising toward an objective. It manages experiments only; it does not provide vehicle dynamics,
telemetry prediction or any real-F1 data.

## Screens

Dashboard (with a Speed Dreams status panel and a "Check again" button), Experiments (list and "Create new experiment"),
and per experiment: Setup design, Run monitor, Analysis, Optimisation and Report.

## Speed Dreams

### Install

Install Speed Dreams 2.x on a supported Linux system (the adapter was verified with **Speed Dreams v2.4.2**; native macOS
and Windows operation is not verified — there the simulator source stays unavailable). On macOS or Windows, run F1 SETUP
LAB in the provided Docker container instead; it installs Speed Dreams from Flathub inside a Linux image and shares the
repository's `data/trialforge.db` with the native apps:

```bash
pnpm run start-f1-docker   # build/start the container (first run installs Speed Dreams, several minutes)
pnpm run logs-f1-docker    # follow container logs
pnpm run stop-f1-docker    # stop the container
```

Point the app at the executable, either with the environment variable or the settings field:

```bash
export SPEED_DREAMS_BIN=/path/to/speed-dreams-2     # takes precedence
export SPEED_DREAMS_DATADIR=/path/to/speed-dreams-2 # optional; otherwise derived from the executable
```

The status probe runs `<executable> --version` and reads the data directory; it never starts a session and writes no
Speed Dreams file. `/api/meta` reports `installed`, `version`, the executable path, the last check time, the discovered
cars, tracks, AI drivers and session types, and the install instructions pointer.

The base Speed Dreams data ships only one car (`sc-cavallo-360`) and one track (`jarama`); the rest of the roster is
distributed as downloadable asset packs (the same catalog the simulator's own download manager uses). To add them,
run `scripts/install_speed_dreams_assets.py` against the data directory — it verifies each pack's sha256 and unpacks
it where the simulator looks for it:

```bash
python3 scripts/install_speed_dreams_assets.py --datadir /app/share/games/speed-dreams-2            # all cars
python3 scripts/install_speed_dreams_assets.py --datadir /app/share/games/speed-dreams-2 --kind tracks
python3 scripts/install_speed_dreams_assets.py --datadir /app/share/games/speed-dreams-2 --filter sc-lynx --dry-run
```

Installed cars appear in the car selector after "Check again" on the Dashboard.

### What a Speed Dreams experiment varies

For the selected car, the app lists that car's **mapped factors** — app factors that correspond to a real setup
parameter in the car's own `Setup_File`, with the parameter's real minimum, maximum and unit read from the car's files
(e.g. tyre pressure and suspension spring stiffness on `sc-cavallo-360`; that car has no wing angles, so wing factors do
not appear). **Discovered parameters** — other adjustable parameters found in the Setup_File — can be added as optional
extra factors. Only measured simulator output is reported: **lap time** (required) and **top speed**. There is no
stability score, no sector times and no tyre-degradation measurement for Speed Dreams runs, so no stability constraint
is applied and none is displayed.

Each run writes an isolated copy of the car's setup file; the user's own Speed Dreams configuration is never modified.
Runs are bounded by a maximum experiment duration (default 3600 s, `SPEED_DREAMS_MAX_EXPERIMENT_SECONDS`); the form shows
the accepted run budget and the estimated run time.

### Licence position

Speed Dreams is GPL-licensed free software. It is **not bundled, copied or modified** by this application: the app only
launches the installed executable and reads its result files.

## Provenance labels

| Label | Meaning |
|---|---|
| `SYNTHETIC` | invented vehicle model output; not real telemetry |
| `SPEED DREAMS SIMULATION` | Speed Dreams simulator output; not Formula 1 or real-car data |

Every experiment, run, report and CSV export carries its source's label and notice. Optimiser proposals are model
predictions; only measured runs are evidence.

## SDK dependency

F1 SETUP LAB is built on the TRIALFORGE SDK: it imports only the SDK's public top-level API from the installed
`trialforge-core` wheel, never from the source tree. All experiment machinery — design, execution, measurement
ingest, analysis, optimisation and reports — comes from the SDK; the app owns only its adapters, services and UI.

## Run it

Requires Python 3.11+. The simplest way is the start script at the repository root (`scripts/start-f1.sh` or
`pnpm run start-f1`, see the root README): it creates `f1-setup-lab/.venv`, installs the SDK wheel and everything else
and starts the server. By hand:

```bash
cd f1-setup-lab
python -m venv .venv && . .venv/bin/activate
pip install ../skeleton/dist/trialforge_core-*.whl   # the SDK wheel (build it first; the start script does this)
pip install -e ..                  # the root database package (trialforge-db)
pip install -e .
f1-setup-lab                       # or: python -m f1lab
```

Open <http://127.0.0.1:8001>. **All state lives in the repository's single root database** `data/trialforge.db`
(set `TRIALFORGE_DB` to use another file), shared with WATTWISE LAB. The older `data/openf1-cache/` directory is no
longer used by this app and may be deleted. Interactive API docs: <http://127.0.0.1:8001/api/docs>.

## Statistical analysis

Synthetic factors are continuous, so the regression and the Type II ANOVA code them as numbers from -1 to +1, and the
Level comparisons table is shown only for discrete and categorical factors. The analysis screen has a model summary
(parameters, rank, residual degrees of freedom, replication, pure error, squared terms). A random design uses only its
run count, so replicates and centre points are greyed out for it.

## Tests

```bash
cd f1-setup-lab && ../.venv/bin/python -m pytest -q
```

The default suite uses a `FakeRunner` for Speed Dreams and never launches the simulator. The opt-in real-simulator
suite runs only with `RUN_SPEEDDREAMS_TESTS=1` and an installed Speed Dreams (`tests/opt_in/`).

## Limitations

The synthetic model is an invented response surface. Speed Dreams is verified on Linux with v2.4.2; its measured
per-run duration is small, so experiments are capped by the maximum experiment duration. FastF1 and any live F1
telemetry feed are not supported. Single-process server, SQLite storage, no authentication.
