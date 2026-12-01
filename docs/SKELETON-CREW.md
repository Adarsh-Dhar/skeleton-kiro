# TRIALFORGE — Kiroween 2026 Skeleton Crew entry

A spec-driven software workspace built with Kiro: one domain-independent experimentation SDK and two
independent applications running on it, deployed as free public demos.

## What was built

**TRIALFORGE** (`skeleton/packages/trialforge-core`, PyPI-style package `trialforge`, v0.2.2) is a
domain-independent SDK for planned experiments: factors, objectives and constraints go in; it generates
the design (full/fractional factorial, OFAT, central composite, Box-Behnken, random), runs it through a
pluggable adapter, ingests and cleans measurements, analyses effects (ANOVA, interactions, confidence
intervals), proposes better settings (Bayesian optimisation via Optuna), persists everything and writes
reports. The SDK contains no F1 or electricity knowledge — enforced by AST-level architecture tests, not
by convention.

Two apps share one root database (`db/`, schema v16) and each registers its own adapter with the SDK:

| App | Live demo | Domain | Simulation source |
|---|---|---|---|
| **F1 SETUP LAB** | https://adarsh2306-f1-setup-lab.hf.space | Setup engineering | Synthetic vehicle model (default) or the Speed Dreams open-source racing simulator — explicitly *not* Formula 1 |
| **WATTWISE LAB** | https://adarsh2306-wattwise-lab.hf.space | Household electricity | Household/EV model + simulator adapter, tariffs, smart-meter CSV import |

Both are deployed as Hugging Face Spaces (Gradio SDK used as a plain Python host; the FastAPI app serves
port 7860). WattWise auto-seeds 1,488 synthetic meter readings on every boot and labels the import
`UNVERIFIED SOURCE`. Free-tier state resets on restart — the demos are for evaluation, not production.

A third-domain proof (`scripts/demo-coffee-integration.sh`, `skeleton/examples/third_domain_adapter`)
shows a coffee-roasting experiment running through the installed SDK wheel with no core changes.

## How Kiro was used

The work was spec-driven (`.kiro/specs/`): three feature specs — `f1-setup-lab-restoration`,
`wattwise-household-model-improvements`, `f1-speed-dreams-simulation` — each with requirements, design
and tasks documents that were executed task-by-task. Domain steering (`.kiro/steering/`) keeps the SDK
frozen and domain-free; five PostFileSave hooks (`.kiro/hooks/`) auto-run affected tests, lint,
architecture-boundary and import checks whenever SDK sources change. Hypothesis property tests are
tagged to requirement numbers so every property traces back to the spec.

Details and real caught-issue cases: [KIRO-USAGE.md](KIRO-USAGE.md).

## Honest limitations

- **Speed Dreams is not installed on the dev machine.** The simulator integration is verified by
  FakeRunner-driven property tests and opt-in tests (`RUN_SPEEDDREAMS_TESTS=1`), but no real-simulator
  run has been recorded (spec task 17.5 open). All Speed Dreams output is labelled
  `SPEED DREAMS SIMULATION`.
- **No real household data.** WattWise runs on synthetic meter data; real-data reconciliation is a
  manual gate still open.
- **Fly.io configs exist but were not deployed** — public hosting was done on Hugging Face Spaces
  instead.

Full verification record: [../proof-of-run/PROOF_OF_RUN.md](../proof-of-run/PROOF_OF_RUN.md).
Repository: https://github.com/Adarsh-Dhar/skeleton-kiro (first commit 2026-11-15).
