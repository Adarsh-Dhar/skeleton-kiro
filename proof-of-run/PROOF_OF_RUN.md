# Proof of run — F1 SETUP LAB with Speed Dreams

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
